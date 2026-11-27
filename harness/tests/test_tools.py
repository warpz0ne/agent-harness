"""Smoke tests for the harness helper tools (stdlib only)."""
import json, os, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); TOOLS = os.path.join(HERE, "..", "tools")

def run(*args, env=None):
    return subprocess.run([sys.executable, *args], capture_output=True, text=True, env={**os.environ, **(env or {})})

class RunStatus(unittest.TestCase):
    def test_emit_then_show(self):
        with tempfile.TemporaryDirectory() as d:
            tool = os.path.join(TOOLS, "runstatus", "runstatus.py")
            self.assertEqual(run(tool, "emit", "acme/widget", "7", "built", "--head", "a" * 40, env={"RUNSTATUS_DIR": d}).returncode, 0)
            out = run(tool, "show", "acme/widget", "7", env={"RUNSTATUS_DIR": d, "RUNSTATUS_LEDGER": os.path.join(d, "none")})
            self.assertEqual(out.returncode, 0); self.assertIn("built", out.stdout)

    def test_rejects_free_text_repo(self):
        with tempfile.TemporaryDirectory() as d:
            tool = os.path.join(TOOLS, "runstatus", "runstatus.py")
            r = run(tool, "emit", "not a repo", "7", "built", "--strict", env={"RUNSTATUS_DIR": d})
            self.assertNotEqual(r.returncode, 0); self.assertEqual(os.listdir(d), [])

class LedgerGuard(unittest.TestCase):
    def test_warns_when_a_line_changes(self):
        with tempfile.TemporaryDirectory() as d:
            tool = os.path.join(TOOLS, "ledger-guard", "ledger_guard.py")
            led, st = os.path.join(d, "l.jsonl"), os.path.join(d, "s", "state.json")
            with open(led, "w") as f: f.write(json.dumps({"card": "DEMO-1"}) + "\n")
            self.assertEqual(run(tool, "check", "--ledger", led, "--state", st).returncode, 0)
            with open(led, "w") as f: f.write(json.dumps({"card": "DEMO-1", "x": 1}) + "\n")
            r = run(tool, "check", "--ledger", led, "--state", st)
            self.assertEqual(r.returncode, 0); self.assertTrue(r.stderr.strip())

if __name__ == "__main__":
    unittest.main()
