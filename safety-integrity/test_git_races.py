"""Disposable local bare-repository simulations. No live repository or network."""
from pathlib import Path
import subprocess
import tempfile
import unittest

def git(repo,*args,check=True):
    return subprocess.run(["git","-C",str(repo),*args],check=check,capture_output=True,text=True)
def val(repo,*args):
    return git(repo,*args).stdout.strip()
def configure(repo):
    git(repo,"config","user.name","Synthetic Test")
    git(repo,"config","user.email","test@example.invalid")
def modify(repo,path,text):
    (Path(repo)/path).write_text(text)
    git(repo,"add",path)
    git(repo,"commit","-m","synthetic update")

class RaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="shah-safety-git-")
        self.root=Path(self.tmp.name)
        self.remote=self.root/"remote.git"
        subprocess.run(["git","init","--bare","-q",str(self.remote)],check=True)
        seed=self.root/"seed";seed.mkdir()
        git(seed,"init","-q","-b","main");configure(seed)
        (seed/"world.json").write_text('{"version":0}\n')
        (seed/"heartbeat.log").write_text("initial\n")
        git(seed,"add",".");git(seed,"commit","-m","initial")
        git(seed,"remote","add","origin",str(self.remote));git(seed,"push","-u","origin","main")
        self.a=self.root/"engine";self.b=self.root/"heartbeat"
        for p in [self.a,self.b]:
            subprocess.run(["git","clone","-q","-b","main",str(self.remote),str(p)],check=True)
            configure(p)
        self.base=val(self.a,"rev-parse","HEAD")

    def tearDown(self):self.tmp.cleanup()

    def try_safe_update(self,repo,base,owned,*,before_push=None):
        """Test-only guarded publish, accepts only local temporary remotes.
        No force, no automatic write on overlapping remote changes.
        """
        assert val(repo,"remote","get-url","origin")==str(self.remote)
        current=val(repo,"rev-parse","HEAD")
        if current==base:return "NO_OP"
        ours=set(val(repo,"diff","--name-only",base,current).splitlines())
        if not ours or not ours<=owned:return "HOLD_SCOPE"
        for attempt in range(3):
            git(repo,"fetch","origin","main")
            latest=val(repo,"rev-parse","origin/main")
            assert git(repo,"merge-base","--is-ancestor",base,latest,check=False).returncode==0
            theirs=set(val(repo,"diff","--name-only",base,latest).splitlines())
            if ours & theirs:return "HOLD_OVERLAP"
            if latest!=base:
                rebase=git(repo,"rebase",latest,check=False)
                if rebase.returncode:
                    git(repo,"rebase","--abort",check=False)
                    return "HOLD_CONFLICT"
                base=latest
            if before_push:
                before_push(attempt)
            pushed=git(repo,"push","origin","HEAD:main",check=False)
            if pushed.returncode==0:return "PUBLISHED_SYNTHETIC"
            # An unrelated remote rejection is not presumed to be a race.
            if not any(s in pushed.stderr for s in ["non-fast-forward","fetch first","failed to push some refs"]):
                return "HOLD_PUSH_FAILURE"
        return "HOLD_RETRY_LIMIT"

    def test_reproduce_unprotected_collision(self):
        modify(self.b,"heartbeat.log","initial\npulse\n");git(self.b,"push")
        modify(self.a,"world.json",'{"version":1}\n')
        self.assertNotEqual(git(self.a,"push",check=False).returncode,0)
        self.assertEqual(val(self.remote,"show","main:world.json"),'{"version":0}')

    def test_disjoint_changes_preserved(self):
        modify(self.b,"heartbeat.log","initial\npulse\n");git(self.b,"push")
        modify(self.a,"world.json",'{"version":1}\n')
        self.assertEqual(self.try_safe_update(self.a,self.base,{"world.json"}),"PUBLISHED_SYNTHETIC")
        self.assertEqual(val(self.remote,"show","main:world.json"),'{"version":1}')
        self.assertIn("pulse",val(self.remote,"show","main:heartbeat.log"))

    def test_overlap_different_state_is_held(self):
        modify(self.b,"world.json",'{"version":2}\n');git(self.b,"push")
        modify(self.a,"world.json",'{"version":1}\n')
        self.assertEqual(self.try_safe_update(self.a,self.base,{"world.json"}),"HOLD_OVERLAP")
        self.assertEqual(val(self.remote,"show","main:world.json"),'{"version":2}')

    def test_overlap_identical_state_is_not_silently_deduplicated(self):
        modify(self.b,"world.json",'{"version":1}\n');git(self.b,"push")
        modify(self.a,"world.json",'{"version":1}\n')
        self.assertEqual(self.try_safe_update(self.a,self.base,{"world.json"}),"HOLD_OVERLAP")
        self.assertEqual(val(self.remote,"rev-list","--count","main"),"2")

    def test_no_change_does_not_create_commit(self):
        self.assertEqual(self.try_safe_update(self.a,self.base,{"world.json"}),"NO_OP")
        self.assertEqual(val(self.remote,"rev-parse","main"),self.base)

    def test_unrelated_file_not_published(self):
        modify(self.a,"heartbeat.log","should not be part of engine\n")
        self.assertEqual(self.try_safe_update(self.a,self.base,{"world.json"}),"HOLD_SCOPE")
        self.assertEqual(val(self.remote,"show","main:heartbeat.log"),"initial")

    def test_retry_when_heartbeat_wins_after_fetch(self):
        modify(self.a,"world.json",'{"version":1}\n')
        def race(attempt):
            if attempt==0:
                modify(self.b,"heartbeat.log","initial\npulse after fetch\n");git(self.b,"push")
        self.assertEqual(self.try_safe_update(self.a,self.base,{"world.json"},before_push=race),"PUBLISHED_SYNTHETIC")
        self.assertEqual(val(self.remote,"show","main:world.json"),'{"version":1}')
        self.assertIn("pulse after fetch",val(self.remote,"show","main:heartbeat.log"))

    def test_overlap_appears_after_fetch(self):
        modify(self.a,"world.json",'{"version":1}\n')
        def race(attempt):
            if attempt==0:
                modify(self.b,"world.json",'{"version":9}\n');git(self.b,"push")
        self.assertEqual(self.try_safe_update(self.a,self.base,{"world.json"},before_push=race),"HOLD_OVERLAP")
        self.assertEqual(val(self.remote,"show","main:world.json"),'{"version":9}')

if __name__=="__main__":unittest.main()
