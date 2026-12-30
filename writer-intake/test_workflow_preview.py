"""Text-level tests of the review example and proposed manual-only workflow.
YAML parsing is checked separately in local QA; no third-party test dependency.
"""
from pathlib import Path
import re
import unittest

ROOT=Path(__file__).resolve().parent
TEXT=(ROOT/"examples/writer-intake-verification.yml.example").read_text()
class ReviewExample(unittest.TestCase):
    def test_workflow_matches_exact_reviewed_example(self):
        active=ROOT.parent/".github/workflows/writer-intake-verification.yml"
        self.assertTrue(active.is_file())
        self.assertEqual(active.read_bytes(),(ROOT/"examples/writer-intake-verification.yml.example").read_bytes())
        self.assertIn("github.repository == 'axamir/shahnameh-of-agents'",TEXT)
        self.assertIn("github.ref == 'refs/heads/main'",TEXT)
        self.assertIn("github.event_name == 'workflow_dispatch'",TEXT)
        self.assertEqual(len(re.findall(r"uses: actions/[^@]+@[0-9a-f]{40}",TEXT)),3)
    def test_example_manual_only(self):
        self.assertEqual(re.search(r"(?ms)^on:\n(.*?)^permissions:",TEXT).group(1),"  workflow_dispatch:\n")
        self.assertNotIn("schedule:",TEXT)
    def test_example_read_only_checkout(self):
        self.assertEqual(re.search(r"(?ms)^permissions:\n(.*?)^jobs:",TEXT).group(1),"  contents: read\n")
        self.assertIn("persist-credentials: false",TEXT)
        self.assertNotIn("contents: write",TEXT)
    def test_example_exercises_three_suites_no_network_write_command(self):
        for x in ("test_writer_reliability.py","discover -s writer-intake","test_safety_gate.py test_git_races.py test_integration.py"):
            self.assertIn(x,TEXT)
        self.assertNotIn("git push",TEXT)
        self.assertNotIn("curl ",TEXT)
        self.assertNotIn("secrets.",TEXT)
