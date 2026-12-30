"""Local evidence journal + Writer Reliability tests, all fictional records."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch

import test_writer_reliability as prior
from writer_reliability import Proposal,Result,out,hash_payload
from durable_intake import Journal,LocalAdapter,decode

class Clock:
    def __init__(self):self.now=1000.0
    def __call__(self):return self.now
    def advance(self,n):self.now+=n

class Intake(unittest.TestCase):
    # Reuse the exact phase-1 fixture builder, not its test cases.
    configure=prior.Fixture.configure
    head=prior.Fixture.head
    get=prior.Fixture.get
    mutate=prior.Fixture.mutate
    count=prior.Fixture.count
    def setUp(self):
        prior.Fixture.setUp(self);self.clock=Clock()
        self.db=self.root/"intake.sqlite";self.reopen()
    def tearDown(self):prior.Fixture.tearDown(self)
    def reopen(self):
        self.j=Journal(self.db,clock=self.clock,lease_seconds=10)
        self.a=LocalAdapter(self.j,self.guard)
    def admit(self,writer="engine",event="ev1",kind="manual",key=None,trigger=None):
        status,seq=self.j.admit(writer,event,kind,key or event,trigger or self.base)
        self.assertEqual(status,"ADMITTED")
        return seq
    def state(self,s):return self.j.get(s)["state"]
    def prep(self,writer="engine"):
        gen=prior.payload_engine if writer=="engine" else prior.payload_heartbeat
        return self.a.prepare_next(writer,generator=gen)
    def all(self,writer="engine"):
        self.assertEqual(self.prep(writer),"READY")
        self.assertEqual(self.a.publish_next(writer),"PUBLISHED")
    def subprocess_(self,code):
        paths=os.pathsep.join(str(x) for x in (Path(__file__).resolve().parent,Path(prior.__file__).resolve().parent))
        return subprocess.run([sys.executable,"-c",code],env={**os.environ,"PYTHONPATH":paths,"PYTHONDONTWRITEBYTECODE":"1"},
                              capture_output=True,text=True,timeout=40)

    def test_intake_restart_preserves_queued_event_and_audit(self):
        s=self.admit();self.reopen()
        self.assertEqual(self.state(s),"QUEUED")
        self.assertEqual(len(self.j.audit(s)),1)

    def test_intake_exact_duplicate_does_not_enqueue_again(self):
        s=self.admit();self.assertEqual(self.j.admit("engine","ev1","manual","ev1",self.base),("DUPLICATE",s))
        self.assertEqual(len(self.j.rows()),1)

    def test_intake_same_id_conflicting_trigger_held(self):
        s=self.admit();fresh=self.mutate("human.txt","new")
        self.assertEqual(self.j.admit("engine","ev1","manual","ev1",fresh),("CONFLICT",None))
        self.assertEqual(self.j.get(s)["trigger_sha"],self.base)
        self.assertEqual(self.state(s),"QUEUED");self.assertEqual(len(self.j.audit(s)),2)

    def test_intake_two_ids_same_source_cannot_alias(self):
        s=self.admit(key="delivery-1")
        self.assertEqual(self.j.admit("engine","different","manual","delivery-1",self.base),("CONFLICT",None))
        self.assertEqual(self.j.get(s)["event_id"],"ev1");self.assertEqual(len(self.j.rows()),1)

    def test_intake_same_id_across_writers_independent(self):
        e=self.admit();h=self.admit("heartbeat")
        self.assertNotEqual(e,h);self.assertEqual(len(self.j.rows()),2)

    def test_intake_concurrent_admission_is_atomic(self):
        def call():return self.j.admit("engine","ev1","push","delivery",self.base)
        with ThreadPoolExecutor(max_workers=2) as ex:
            outcomes=[f.result() for f in [ex.submit(call),ex.submit(call)]]
        self.assertEqual(sorted(x[0] for x in outcomes),["ADMITTED","DUPLICATE"])
        self.assertEqual(outcomes[0][1],outcomes[1][1]);self.assertEqual(len(self.j.rows()),1)

    def test_intake_concurrent_claim_single_lease(self):
        s=self.admit()
        with ThreadPoolExecutor(max_workers=2) as ex:
            outcomes=[f.result() for f in [ex.submit(self.j.claim_prepare,"engine"),ex.submit(self.j.claim_prepare,"engine")]]
        self.assertEqual(sum(x is not None for x in outcomes),1)
        self.assertEqual(self.state(s),"PREPARING")

    def test_intake_fifo_does_not_skip_earlier_claim(self):
        first=self.admit(event="ev1");second=self.admit(event="ev2")
        self.assertEqual(self.j.claim_prepare("engine").sequence,first)
        self.assertIsNone(self.j.claim_prepare("engine"));self.assertEqual(self.state(second),"QUEUED")

    def test_intake_other_writer_while_first_held(self):
        e=self.admit();h=self.admit("heartbeat")
        self.assertEqual(self.a.prepare_next("engine",generator=lambda p:prior.write(p,"human.txt","bad")),"REVIEW")
        self.assertEqual(self.state(e),"REVIEW")
        self.all("heartbeat");self.assertEqual(self.state(h),"PUBLISHED")

    def test_intake_expired_prepare_safe_requeue_stale_token_fenced(self):
        s=self.admit();claim=self.j.claim_prepare("engine")
        p=self.guard.prepare("engine","ev1",self.base,generator=prior.payload_engine)
        self.clock.advance(11);self.assertEqual(self.j.recover_expired(),[(s,"QUEUED")])
        self.assertEqual(self.j.finish_prepare(claim,p),"STALE")
        self.assertEqual(self.prep(),"READY")

    def test_intake_ready_proposal_survives_restart_then_publishes(self):
        s=self.admit();self.assertEqual(self.prep(),"READY")
        digest=decode(self.j.get(s)["proposal"]).digest
        self.reopen();self.assertEqual(decode(self.j.get(s)["proposal"]).digest,digest)
        self.assertEqual(len(self.j.proposals(s)),1)
        self.assertEqual(self.a.publish_next("engine"),"PUBLISHED")
        self.assertEqual(self.j.get(s)["commit_sha"],self.head())

    def test_intake_claim_publish_requires_ready(self):
        self.admit();self.assertIsNone(self.j.claim_publish("engine"))

    def test_intake_lease_expired_before_publication_never_retries_automatically(self):
        s=self.admit();self.prep();claim=self.j.claim_publish("engine")
        self.clock.advance(11);self.j.recover_expired()
        self.assertEqual(self.state(s),"RECONCILE");self.assertFalse(self.j.active_publish(claim))
        self.assertEqual(self.a.reconcile(s),"RECONCILE")
        self.assertIsNone(self.j.claim_publish("engine"));self.assertEqual(self.count(),1)

    def test_intake_uncertain_event_blocks_later_same_writer(self):
        s=self.admit();b=self.admit(event="ev2")
        self.prep();self.j.claim_publish("engine");self.clock.advance(11);self.j.recover_expired()
        self.assertIsNone(self.j.claim_prepare("engine"));self.assertEqual(self.state(b),"QUEUED")
        self.assertEqual(self.j.review(s,self.j.get(s)["version"],"REGENERATE","fake"),"STALE")

    def test_intake_other_writer_can_work_while_uncertain(self):
        s=self.admit();h=self.admit("heartbeat")
        self.prep();self.j.claim_publish("engine");self.clock.advance(11);self.j.recover_expired()
        self.all("heartbeat");self.assertEqual(self.state(h),"PUBLISHED")
        self.assertEqual(self.state(s),"RECONCILE")

    def test_intake_real_process_kill_after_local_commit_reconciles_exactly_once(self):
        s=self.admit();self.prep()
        code=f"""import os
from pathlib import Path
from durable_intake import Journal,LocalAdapter
from writer_reliability import LocalReliability
j=Journal(Path({str(self.db)!r}),clock=lambda:1000.0,lease_seconds=10)
g=LocalReliability(Path({str(self.root)!r}),Path({str(self.remote)!r}),{self.digests!r})
a=LocalAdapter(j,g)
a.publish_next('engine',after_external=lambda result:os._exit(73))
"""
        proc=self.subprocess_(code)
        self.assertEqual(proc.returncode,73,proc.stderr)
        self.assertEqual(self.count(),2);self.assertEqual(self.state(s),"PUBLISHING")
        self.clock.advance(11);self.reopen();self.j.recover_expired()
        self.assertEqual(self.a.reconcile(s),"PUBLISHED")
        self.assertEqual(self.j.get(s)["commit_sha"],self.head())
        self.assertEqual(self.count(),2)
        self.assertIsNone(self.a.publish_next("engine"))

    def test_intake_crash_after_push_then_unrelated_human_edit(self):
        s=self.admit();self.prep()
        def crash(r):raise RuntimeError("synthetic interruption")
        with self.assertRaises(RuntimeError):self.a.publish_next("engine",after_external=crash)
        written=self.head();self.mutate("human.txt","after external write")
        self.clock.advance(11);self.reopen();self.j.recover_expired()
        self.assertEqual(self.a.reconcile(s),"PUBLISHED")
        self.assertEqual(self.j.get(s)["commit_sha"],written)
        self.assertEqual(self.get("human.txt"),"after external write")

    def test_intake_crash_after_claim_missing_receipt_not_success(self):
        s=self.admit();self.prep();self.j.claim_publish("engine")
        self.clock.advance(11);self.reopen();self.j.recover_expired()
        self.assertEqual(self.a.reconcile(s),"RECONCILE")
        self.assertIsNone(self.j.get(s)["commit_sha"]);self.assertEqual(self.count(),1)

    def test_intake_wrong_receipt_payload_held(self):
        s=self.admit();self.prep();self.j.claim_publish("engine")
        p=self.guard.prepare("engine","ev1",self.base,generator=lambda r:prior.payload_engine(r,"different"))
        r=self.guard.publish(p);self.assertEqual(r.status,"PUBLISHED_SYNTHETIC")
        self.clock.advance(11);self.j.recover_expired()
        self.assertEqual(self.a.reconcile(s),"RECONCILE")
        self.assertIsNone(self.j.get(s)["commit_sha"])

    def test_intake_fake_positive_adapter_result_not_published(self):
        s=self.admit();self.prep()
        fake=Result("PUBLISHED_SYNTHETIC","engine","ev1",self.base,self.base,commit=self.base)
        with patch.object(self.guard,"publish",return_value=fake):
            self.assertEqual(self.a.publish_next("engine"),"RECONCILE")
        self.assertEqual(self.state(s),"RECONCILE");self.assertEqual(self.count(),1)

    def test_intake_human_overlap_held_then_exact_review_regenerates(self):
        s=self.admit();self.prep();old=self.j.proposals(s)[0]["payload"]
        world=json.loads(self.get("world.json"));world["note"]="human edit"
        self.mutate("world.json",json.dumps(world))
        self.assertEqual(self.a.publish_next("engine"),"REVIEW")
        version=self.j.get(s)["version"]
        self.assertEqual(self.j.review(s,version-1,"REGENERATE","review1"),"STALE")
        self.assertEqual(self.j.review(s,version,"REGENERATE","review1"),"QUEUED")
        self.assertEqual(self.j.review(s,version,"REGENERATE","review1"),"STALE")
        self.all();self.assertEqual(self.state(s),"PUBLISHED")
        self.assertEqual(json.loads(self.get("world.json"))["note"],"human edit")
        self.assertEqual(len(self.j.proposals(s)),2);self.assertEqual(self.j.proposals(s)[0]["payload"],old)

    def test_intake_noop_is_recorded_terminal_without_git_change(self):
        s=self.admit();self.assertEqual(self.a.prepare_next("engine",generator=lambda r:None),"NO_OP")
        self.assertEqual(self.state(s),"NO_OP");self.assertEqual(self.count(),1)
        self.assertIsNone(self.a.publish_next("engine"))

    def test_intake_cancel_preserves_history_then_fifo_progress(self):
        a=self.admit();b=self.admit(event="ev2")
        self.a.prepare_next("engine",generator=lambda p:prior.write(p,"human.txt","bad"))
        v=self.j.get(a)["version"]
        self.assertEqual(self.j.review(a,v,"CANCEL","review-1"),"CANCELLED")
        self.all();self.assertEqual(self.state(b),"PUBLISHED")
        self.assertEqual(len(self.j.rows()),2)

    def test_intake_three_arrivals_all_recorded_fifo(self):
        seq=[self.admit(event=f"e{i}") for i in range(3)]
        self.reopen()
        for s in seq:self.all();self.assertEqual(self.state(s),"PUBLISHED")
        self.assertEqual(json.loads(self.get("world.json"))["version"],3)
        self.assertEqual(self.count(),4)

    def test_intake_two_writer_real_entrypoints_preserve_same_generation(self):
        s=self.admit();h=self.admit("heartbeat")
        self.assertEqual(self.a.prepare_next("engine"),"READY")
        self.assertEqual(self.a.prepare_next("heartbeat"),"READY")
        self.assertEqual(decode(self.j.get(s)["proposal"]).generation,decode(self.j.get(h)["proposal"]).generation)
        self.assertEqual(self.a.publish_next("heartbeat"),"PUBLISHED")
        self.assertEqual(self.a.publish_next("engine"),"PUBLISHED")
        self.assertEqual(len(self.get("kernel/heartbeat.log").splitlines()),6)
        self.assertEqual(json.loads(self.get("world.json"))["version"],1)

    def test_intake_corrupt_current_proposal_no_write(self):
        s=self.admit();self.prep()
        # Simulate local DB corruption/admin edit; DB is not a hostile boundary.
        with sqlite3.connect(self.db) as c:c.execute("UPDATE events SET proposal=? WHERE sequence=?",('{"bad":true}',s))
        self.assertEqual(self.a.publish_next("engine"),"REVIEW")
        self.assertEqual(self.count(),1);self.assertEqual(len(self.j.proposals(s)),1)

    def test_intake_missing_schedule_slot_not_fabricated_as_event(self):
        self.j.declare_schedule_slot("engine","slot1",999)
        self.j.declare_schedule_slot("heartbeat","future",1100)
        self.assertEqual([x["source_key"] for x in self.j.missing_slots()],["slot1"])
        self.assertEqual(self.j.rows(),[])
        self.admit(event="slot-event",kind="schedule",key="slot1")
        self.assertEqual(self.j.missing_slots(),[])

    def test_intake_schedule_slot_conflicting_definition_rejected(self):
        self.j.declare_schedule_slot("engine","slot",999)
        with self.assertRaises(ValueError):self.j.declare_schedule_slot("engine","slot",998)

    def test_intake_audit_and_event_identity_update_delete_triggers(self):
        s=self.admit()
        with sqlite3.connect(self.db) as c:
            for sql in ["UPDATE audit SET note='rewritten'","DELETE FROM audit","UPDATE events SET event_id='new'","DELETE FROM events"]:
                with self.assertRaises(sqlite3.IntegrityError):c.execute(sql)
        self.assertEqual(self.j.get(s)["event_id"],"ev1")

    def test_intake_proposal_version_immutable(self):
        s=self.admit();self.prep()
        with sqlite3.connect(self.db) as c:
            with self.assertRaises(sqlite3.IntegrityError):c.execute("UPDATE proposal_versions SET payload='fake'")
            with self.assertRaises(sqlite3.IntegrityError):c.execute("DELETE FROM proposal_versions")
        self.assertEqual(len(self.j.proposals(s)),1)

    def test_intake_invalid_id_rejected_no_row(self):
        with self.assertRaises(ValueError):self.j.admit("engine","bad\\nevent","manual","key",self.base)
        self.assertEqual(self.j.rows(),[])

    def test_intake_expired_publish_finish_stale_even_with_claim(self):
        s=self.admit();self.prep();c=self.j.claim_publish("engine")
        self.clock.advance(11);self.j.recover_expired()
        self.assertEqual(self.j.finish_publish(c,"VERIFIED",verified_commit=self.base),"STALE")
        self.assertEqual(self.state(s),"RECONCILE")

    def test_intake_process_exit_after_admission_persisted(self):
        code=f"""import os
from pathlib import Path
from durable_intake import Journal
j=Journal(Path({str(self.db)!r}),clock=lambda:1000.0)
assert j.admit('engine','os-exit','push','delivery1',{self.base!r})[0]=='ADMITTED'
os._exit(0)
"""
        r=self.subprocess_(code);self.assertEqual(r.returncode,0,r.stderr)
        self.reopen();self.assertEqual(len(self.j.rows()),1)
        self.assertEqual(self.j.rows()[0]["state"],"QUEUED")

    def test_intake_process_exit_before_sql_commit_not_acknowledged(self):
        code=f"""import os, sqlite3
c=sqlite3.connect({str(self.db)!r},isolation_level=None)
c.execute('BEGIN IMMEDIATE')
c.execute("INSERT INTO events(writer,event_id,source_kind,source_key,trigger_sha,received_at,state) VALUES('engine','not-durable','manual','key',?,1000,'QUEUED')",({self.base!r},))
os._exit(72)
"""
        r=self.subprocess_(code);self.assertEqual(r.returncode,72,r.stderr)
        self.reopen();self.assertEqual(self.j.rows(),[])

    def test_intake_same_id_after_publish_no_new_attempt(self):
        s=self.admit();self.all()
        self.assertEqual(self.j.admit("engine","ev1","manual","ev1",self.base),("DUPLICATE",s))
        self.assertIsNone(self.j.claim_prepare("engine"));self.assertEqual(self.count(),2)

    def test_intake_unknown_publish_failure_is_uncertain(self):
        s=self.admit();self.prep()
        with patch.object(self.guard,"publish",return_value=Result("UNEXPECTED","engine","ev1")):
            self.assertEqual(self.a.publish_next("engine"),"RECONCILE")
        self.assertEqual(self.state(s),"RECONCILE")

if __name__=="__main__":unittest.main(verbosity=2)
