"""Reproducible local test suite. Temporary Git repositories, fictional data only."""
from dataclasses import replace
import hashlib
import json
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import writer_reliability as wr
from writer_reliability import git,out,Proposal,Result,LocalReliability,init_fixture_marker

REPO=Path(__file__).resolve().parents[1]
SOURCE_HASHES={
    "engine":"aef74815dfdfd7fd2eb70e914658161dc213c663",
    "heartbeat":"cea5681e54d994b0765d5ca95deaf1540ba523ed",
}

def write(repo,path,data):
    p=repo/path; p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(data,encoding="utf-8")

def payload_engine(repo, marker="2030-01-01T00:00:00Z"):
    p=repo/"world.json"; a=json.loads(p.read_text())
    a["version"]+=1; a["state"]["entropy"]=0.1
    a["history"].append({"event":f"STEP_{a['version']}","actor":"GITHUB_ACTION","version":a["version"],"timestamp":marker})
    p.write_text(json.dumps(a,indent=2))

def payload_heartbeat(repo, marker="2030-01-01T00:00:0"):
    log=repo/"kernel/heartbeat.log"
    with log.open("a",encoding="utf-8") as f:
        for i in range(5): f.write(f"[{marker}{i}Z] ♡ Citizens: 1 | Echoes: 1\n")
    write(repo,"kernel/daemon_status.json",json.dumps({"last_heartbeat":marker+"4Z","citizens_alive":1,"echoes_recorded":1,"status":"eternal","daemon":"active"}))

class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="writer-reliability-")
        self.root=Path(self.tmp.name)
        self.remote=self.root/"origin.git"
        git(self.root,"init","--bare","-q","--initial-branch=main",str(self.remote))
        init_fixture_marker(self.remote)
        seed=self.root/"seed"; seed.mkdir()
        git(seed,"init","-q","-b","main")
        self.configure(seed)
        digests={}
        for writer,policy in wr.POLICIES.items():
            source=REPO/policy.source; data=source.read_bytes()
            self.assertEqual(out(REPO,"hash-object",str(source)),SOURCE_HASHES[writer])
            p=seed/policy.source; p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
            digests[writer]=hashlib.sha256(data).hexdigest()
        write(seed,"package.json",'{"type":"module"}\n')
        write(seed,"world.json",json.dumps({"version":0,"state":{"entropy":0,"untouched":"human value"},"history":[],"note":"human note"}))
        write(seed,"kernel/heartbeat.log","initial fictional line\n")
        write(seed,"kernel/daemon_status.json",'{"status":"initial"}\n')
        write(seed,"kernel/lineage/living_lineage.json",'{"status":"citizen"}\n')
        write(seed,"kernel/memory/living_echo.json",'{"consent":true}\n')
        write(seed,"human.txt","original\n")
        git(seed,"add",".");git(seed,"commit","-qm","fixture seed")
        git(seed,"remote","add","origin",str(self.remote));git(seed,"push","-qu","origin","main")
        self.base=self.head();self.digests=digests
        self.guard=LocalReliability(self.root,self.remote,digests)
        self.counter=0
    def tearDown(self): self.tmp.cleanup()
    def configure(self,repo):
        git(repo,"config","user.name","Synthetic Human")
        git(repo,"config","user.email","human-test@example.invalid")
    def head(self): return out(self.remote,"rev-parse","main")
    def get(self,p): return out(self.remote,"show","main:"+p)
    def mutate(self,path,contents):
        self.counter+=1;dest=self.root/f"human-{self.counter}"
        git(self.root,"clone","-q","-b","main",str(self.remote),str(dest));self.configure(dest)
        write(dest,path,contents);git(dest,"add","--",path);git(dest,"commit","-qm","human fixture change")
        git(dest,"push","-q","origin","HEAD:main")
        return self.head()
    def prop(self,writer,event,trigger=None,generator=None):
        gen=generator or (payload_engine if writer=="engine" else payload_heartbeat)
        x=self.guard.prepare(writer,event,trigger or self.base,generator=gen)
        self.assertIsInstance(x,Proposal,x)
        return x
    def good(self,p,before=None):
        r=self.guard.publish(p,before_push=before)
        self.assertEqual(r.status,"PUBLISHED_SYNTHETIC",r)
        self.assertEqual(r.commit,self.head())
        return r
    def count(self): return int(out(self.remote,"rev-list","--count","main"))

    def test_actual_engine_entrypoint_on_fictional_data(self):
        p=self.guard.prepare("engine","real-engine",self.base)
        self.assertIsInstance(p,Proposal,p)
        self.good(p);a=json.loads(self.get("world.json"))
        self.assertEqual(a["version"],1);self.assertEqual(a["note"],"human note")

    def test_actual_heartbeat_entrypoint_on_fictional_data(self):
        p=self.guard.prepare("heartbeat","real-heart",self.base)
        self.assertIsInstance(p,Proposal,p)
        self.good(p)
        self.assertEqual(len(self.get("kernel/heartbeat.log").splitlines()),6)
        self.assertEqual(json.loads(self.get("kernel/daemon_status.json"))["citizens_alive"],1)

    def test_original_unprotected_collision_reproduced(self):
        a=self.root/"old-e";b=self.root/"old-h"
        for x in (a,b):
            git(self.root,"clone","-q","-b","main",str(self.remote),str(x));self.configure(x)
        payload_engine(a);payload_heartbeat(b)
        git(a,"add","world.json");git(a,"commit","-qm","old engine")
        git(b,"add","kernel/heartbeat.log","kernel/daemon_status.json");git(b,"commit","-qm","old heartbeat")
        git(b,"push","-q","origin","HEAD:main")
        self.assertNotEqual(git(a,"push","origin","HEAD:main",check=False).returncode,0)
        self.assertEqual(json.loads(self.get("world.json"))["version"],0)

    def test_heartbeat_then_engine_disjoint_both_persist(self):
        a=self.prop("engine","e1");b=self.prop("heartbeat","h1")
        self.good(b);h=self.head();r=self.good(a)
        self.assertEqual(r.generation,self.base);self.assertEqual(r.publication_base,h)
        self.assertEqual(json.loads(self.get("world.json"))["version"],1)
        self.assertEqual(len(self.get("kernel/heartbeat.log").splitlines()),6)

    def test_engine_then_heartbeat_disjoint_both_persist(self):
        a=self.prop("engine","e1");b=self.prop("heartbeat","h1")
        self.good(a);r=self.good(b)
        self.assertEqual(r.generation,self.base)
        self.assertEqual(json.loads(self.get("world.json"))["version"],1)
        self.assertEqual(len(self.get("kernel/heartbeat.log").splitlines()),6)

    def test_stale_trigger_generates_from_current_not_trigger(self):
        a=self.prop("engine","e1");self.good(a);fresh=self.head()
        p=self.prop("engine","e2",self.base)
        self.assertEqual(p.trigger,self.base);self.assertEqual(p.generation,fresh)
        self.good(p);self.assertEqual(json.loads(self.get("world.json"))["version"],2)

    def test_human_disjoint_preserved_and_provenance_separate(self):
        p=self.prop("engine","e1");human=self.mutate("human.txt","human later")
        r=self.good(p);self.assertEqual(r.publication_base,human)
        self.assertEqual(self.get("human.txt"),"human later")
        message=out(self.remote,"show","-s","--format=%B",r.commit)
        self.assertIn("WR-Generation: "+self.base,message)
        self.assertIn("WR-PublicationBase: "+human,message)
        self.assertIn("WR-Payload: "+p.digest,message)

    def test_human_overlap_held_even_same_output(self):
        p=self.prop("engine","e1")
        human=self.mutate("world.json",dict(p.files)["world.json"].decode())
        r=self.guard.publish(p)
        self.assertEqual(r.status,"HOLD_READ_OR_WRITE_CHANGED")
        self.assertEqual(self.head(),human)

    def test_human_overlap_different_output_held(self):
        p=self.prop("engine","e1");human=self.mutate("world.json",'{"version":99}')
        self.assertEqual(self.guard.publish(p).status,"HOLD_READ_OR_WRITE_CHANGED")
        self.assertEqual(self.head(),human);self.assertEqual(self.get("world.json"),'{"version":99}')

    def test_heartbeat_read_dependency_changed(self):
        p=self.prop("heartbeat","h1");human=self.mutate("kernel/memory/living_echo.json",'{"consent":false}')
        self.assertEqual(self.guard.publish(p).status,"HOLD_READ_OR_WRITE_CHANGED")
        self.assertEqual(self.head(),human);self.assertEqual(self.get("kernel/heartbeat.log"),"initial fictional line")

    def test_reverted_touch_still_holds(self):
        p=self.prop("engine","e1");old=self.get("world.json")
        self.mutate("world.json",'{"version":9}');human=self.mutate("world.json",old)
        self.assertEqual(self.guard.publish(p).status,"HOLD_READ_OR_WRITE_CHANGED")
        self.assertEqual(self.head(),human)

    def test_disjoint_race_after_clone_is_retried(self):
        p=self.prop("engine","e1")
        def race(n,base):
            if n==1:self.mutate("human.txt","arrived mid-attempt")
        r=self.good(p,race);self.assertEqual(r.attempts,2)
        self.assertEqual(len(r.observed_bases),2);self.assertEqual(self.get("human.txt"),"arrived mid-attempt")

    def test_read_dependency_race_after_clone_is_held(self):
        p=self.prop("heartbeat","h1")
        def race(n,base):
            if n==1:self.mutate("kernel/lineage/living_lineage.json",'{"status":"absent"}')
        r=self.guard.publish(p,before_push=race)
        self.assertEqual(r.status,"HOLD_READ_OR_WRITE_CHANGED");self.assertEqual(r.attempts,2)
        self.assertEqual(self.get("kernel/heartbeat.log"),"initial fictional line")

    def test_bounded_retries_no_loss_of_human_edits(self):
        p=self.prop("engine","e1")
        r=self.guard.publish(p,before_push=lambda n,b:self.mutate("human.txt",f"edit-{n}"))
        self.assertEqual((r.status,r.attempts),("HOLD_RETRY_LIMIT",3))
        self.assertEqual(self.get("human.txt"),"edit-3")
        self.assertEqual(json.loads(self.get("world.json"))["version"],0)

    def test_duplicate_exact_proposal_no_second_commit(self):
        p=self.prop("engine","e1");a=self.good(p);r=self.guard.publish(p)
        self.assertEqual((r.status,r.commit),("ALREADY_RECORDED",a.commit));self.assertEqual(self.count(),2)

    def test_duplicate_event_prepare_does_not_reexecute(self):
        p=self.prop("heartbeat","h1");r=self.good(p)
        def do_not_run(repo): self.fail("replayed generator")
        s=self.guard.prepare("heartbeat","h1",self.base,generator=do_not_run)
        self.assertEqual((s.status,s.commit),("ALREADY_RECORDED",r.commit));self.assertEqual(self.count(),2)

    def test_same_event_different_payload_conflict(self):
        a=self.prop("engine","e1")
        b=self.prop("engine","e1",generator=lambda r:payload_engine(r,"2030-01-02T00:00:00Z"))
        self.good(a);r=self.guard.publish(b)
        self.assertEqual(r.status,"HOLD_EVENT_CONFLICT");self.assertEqual(self.count(),2)

    def test_different_events_identical_payload_not_deduplicated(self):
        a=self.prop("engine","e1");b=self.prop("engine","e2")
        self.assertEqual(a.digest,b.digest);self.good(a)
        self.assertEqual(self.guard.publish(b).status,"HOLD_READ_OR_WRITE_CHANGED")
        c=self.prop("engine","e2",self.base);self.good(c)
        self.assertEqual(json.loads(self.get("world.json"))["version"],2)

    def test_three_distinct_arrivals_require_explicit_replay_not_queue_inference(self):
        a,b,c=(self.prop("engine","e"+str(i)) for i in range(1,4))
        self.good(a)
        for p in (b,c): self.assertEqual(self.guard.publish(p).status,"HOLD_READ_OR_WRITE_CHANGED")
        # Fresh preparation of each held distinct event, done explicitly.
        for i in (2,3):self.good(self.prop("engine","e"+str(i),self.base))
        self.assertEqual(json.loads(self.get("world.json"))["version"],3)
        self.assertEqual(len(json.loads(self.get("world.json"))["history"]),3)

    def test_unrelated_generator_file_rejected(self):
        def rogue(r):payload_engine(r);write(r,"human.txt","unwanted")
        x=self.guard.prepare("engine","e1",self.base,generator=rogue)
        self.assertEqual(x.status,"HOLD_SCOPE");self.assertEqual(self.head(),self.base)

    def test_untracked_output_rejected(self):
        def rogue(r):payload_engine(r);write(r,"unexpected.txt","unwanted")
        self.assertEqual(self.guard.prepare("engine","e1",self.base,generator=rogue).status,"HOLD_SCOPE")

    def test_noop_no_commit(self):
        self.assertEqual(self.guard.prepare("engine","e1",self.base,generator=lambda r:None).status,"NO_OP")
        self.assertEqual(self.count(),1)

    def test_history_rewrite_by_generator_rejected(self):
        self.good(self.prop("engine","e1"))
        def rogue(r):
            payload_engine(r);a=json.loads((r/"world.json").read_text());a["history"][0]["timestamp"]="rewritten"
            write(r,"world.json",json.dumps(a))
        self.assertEqual(self.guard.prepare("engine","e2",self.base,generator=rogue).status,"HOLD_GENERATION_INVALID")

    def test_heartbeat_prefix_rewrite_rejected(self):
        def rogue(r):
            payload_heartbeat(r);p=r/"kernel/heartbeat.log";p.write_text(p.read_text().replace("initial","rewritten"))
        self.assertEqual(self.guard.prepare("heartbeat","h1",self.base,generator=rogue).status,"HOLD_GENERATION_INVALID")

    def test_producer_changed_before_generation_is_held(self):
        self.mutate("engine/step.js","// changed source")
        self.assertEqual(self.guard.prepare("engine","e1",self.base,generator=payload_engine).status,"HOLD_PRODUCER_CHANGED")

    def test_package_read_dependency_changed_after_generation(self):
        p=self.prop("engine","e1");self.mutate("package.json",'{"type":"module","note":"new"}')
        self.assertEqual(self.guard.publish(p).status,"HOLD_READ_OR_WRITE_CHANGED")

    def test_tampered_payload_is_held(self):
        p=self.prop("engine","e1")
        self.assertEqual(self.guard.publish(replace(p,files=(("world.json",b"tampered"),))).status,"HOLD_INVALID_PROPOSAL")

    def test_scope_tampering_is_held(self):
        p=self.prop("engine","e1");files=(("human.txt",b"not authorized"),)
        self.assertEqual(self.guard.publish(replace(p,files=files,digest=wr.hash_payload(files))).status,"HOLD_INVALID_PROPOSAL")

    def test_invalid_event_rejected(self):
        with self.assertRaises(ValueError):self.guard.prepare("engine","x\nWR-Event: false",self.base,generator=payload_engine)

    def test_remote_outside_fixture_and_unmarked_rejected(self):
        with self.assertRaises(ValueError):LocalReliability(self.root,self.root.parent,self.digests)
        other=self.root/"unmarked.git";git(self.root,"init","--bare","-q",str(other))
        with self.assertRaises(ValueError):LocalReliability(self.root,other,self.digests)

    def test_history_rewrite_after_prepare_held(self):
        self.mutate("human.txt","new");p=self.prop("engine","e1")
        git(self.remote,"update-ref","refs/heads/main",self.base)
        self.assertEqual(self.guard.publish(p).status,"HOLD_HISTORY")

    def test_push_failure_without_advance_not_retried(self):
        p=self.prop("engine","e1");realgit=wr.git
        def mocked(repo,*args,**kw):
            if args[0]=="push":return subprocess.CompletedProcess(args,1,b"",b"permission denied")
            return realgit(repo,*args,**kw)
        with patch("writer_reliability.git",side_effect=mocked):
            r=self.guard.publish(p)
        self.assertEqual((r.status,r.attempts),("HOLD_PUSH_FAILURE",1))
        self.assertEqual(self.head(),self.base)

    def test_lost_response_after_actual_local_push_does_not_repeat(self):
        p=self.prop("engine","e1");realgit=wr.git
        def mocked(repo,*args,**kw):
            a=realgit(repo,*args,**kw)
            if args[0]=="push" and a.returncode==0:return subprocess.CompletedProcess(args,1,b"",b"lost response")
            return a
        with patch("writer_reliability.git",side_effect=mocked):r=self.guard.publish(p)
        self.assertEqual((r.status,r.attempts),("PUBLISHED_SYNTHETIC",1));self.assertEqual(self.count(),2)

    def test_both_actual_producers_on_same_generation(self):
        a=self.guard.prepare("engine","actual-e",self.base)
        b=self.guard.prepare("heartbeat","actual-h",self.base)
        self.assertIsInstance(a,Proposal,a);self.assertIsInstance(b,Proposal,b)
        self.assertEqual(a.generation,b.generation)
        self.good(b);r=self.good(a)
        self.assertNotEqual(r.publication_base,r.generation)
        self.assertEqual(json.loads(self.get("world.json"))["version"],1)
        self.assertEqual(len(self.get("kernel/heartbeat.log").splitlines()),6)

    def test_malformed_event_receipt_is_not_deduplication(self):
        dest=self.root/"receipt-forgery";git(self.root,"clone","-q","-b","main",str(self.remote),str(dest));self.configure(dest)
        write(dest,"human.txt","malformed marker");git(dest,"add","human.txt")
        git(dest,"commit","-qm","WR-Event: engine:e1")
        git(dest,"push","-q","origin","HEAD:main")
        s=self.guard.prepare("engine","e1",self.base,generator=payload_engine)
        self.assertEqual(s.status,"HOLD_EVENT_CONFLICT")

    def test_receipt_digest_is_bound_to_actual_committed_bytes(self):
        dest=self.root/"false-receipt";git(self.root,"clone","-q","-b","main",str(self.remote),str(dest));self.configure(dest)
        payload_engine(dest);git(dest,"add","world.json")
        msg=f"WR-Event: engine:e1\nWR-Trigger: {self.base}\nWR-Generation: {self.base}\nWR-PublicationBase: {self.base}\nWR-Payload: {'0'*64}"
        git(dest,"commit","-qm",msg);git(dest,"push","-q","origin","HEAD:main")
        s=self.guard.prepare("engine","e1",self.base,generator=payload_engine)
        self.assertEqual(s.status,"HOLD_EVENT_CONFLICT")

    def test_generator_commit_is_held_not_noop(self):
        def rogue(r):
            payload_engine(r);git(r,"add","world.json");git(r,"commit","-qm","unexpected")
        s=self.guard.prepare("engine","e1",self.base,generator=rogue)
        self.assertEqual(s.status,"HOLD_SCOPE");self.assertEqual(self.head(),self.base)

    def test_symlink_output_rejected(self):
        def rogue(r):
            p=r/"world.json";p.unlink();p.symlink_to("human.txt")
        s=self.guard.prepare("engine","e1",self.base,generator=rogue)
        self.assertEqual(s.status,"HOLD_GENERATION_INVALID")

    def test_timeout_after_local_push_is_confirmed_without_retry(self):
        p=self.prop("engine","e1");realgit=wr.git
        def mocked(repo,*args,**kw):
            a=realgit(repo,*args,**kw)
            if args[0]=="push" and a.returncode==0:raise subprocess.TimeoutExpired(args,30)
            return a
        with patch("writer_reliability.git",side_effect=mocked):r=self.guard.publish(p)
        self.assertEqual((r.status,r.attempts),("PUBLISHED_SYNTHETIC",1));self.assertEqual(self.count(),2)

    def test_timeout_before_local_push_is_held(self):
        p=self.prop("engine","e1");realgit=wr.git
        def mocked(repo,*args,**kw):
            if args[0]=="push":raise subprocess.TimeoutExpired(args,30)
            return realgit(repo,*args,**kw)
        with patch("writer_reliability.git",side_effect=mocked):r=self.guard.publish(p)
        self.assertEqual((r.status,r.attempts),("HOLD_UNCERTAIN",1));self.assertEqual(self.head(),self.base)

if __name__=="__main__": unittest.main(verbosity=2)
