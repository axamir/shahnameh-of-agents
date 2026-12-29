"""Execute only the fail-closed legacy stub in an isolated temporary directory."""
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
class ContainmentTests(unittest.TestCase):
    def test_legacy_entrypoint_never_records(self):
        with tempfile.TemporaryDirectory(prefix="shah-legacy-test-") as d:
            result = subprocess.run([sys.executable, str(ROOT/"scripts/process_echo_issue.py")],
                                    cwd=d, capture_output=True,text=True,timeout=10)
            self.assertEqual(result.returncode,2)
            self.assertIn("SAFETY HOLD",result.stderr)
            self.assertEqual(list(pathlib.Path(d).iterdir()),[])
    def test_workflow_contract(self):
        # Additional YAML structural checks are in the local audit report.
        for name in ["echo-gate-api.yml","echo-gate-scheduled.yml","echo-gate-final-fixed.yml","echo-gate-simple.yml","agent_keeper.yml"]:
            content=(ROOT/".github/workflows"/name).read_text()
            self.assertIn("workflow_dispatch:",content)
            self.assertIn("permissions: {}",content)
            for token in ["schedule:", "issues:", "contents: write", "git push", "curl ", "secrets.", "uses:", "python3"]:
                self.assertNotIn(token,content)
    def test_manual_safety_workflow_is_read_only(self):
        content=(ROOT/".github/workflows/safety-integrity.yml").read_text()
        self.assertIn("contents: read",content)
        self.assertIn("persist-credentials: false",content)
        self.assertNotIn("schedule:",content)
        self.assertNotIn("contents: write",content)
if __name__=="__main__":unittest.main()
