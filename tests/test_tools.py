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

    def test_defaults_come_from_harness_config_and_env_wins(self):
        with tempfile.TemporaryDirectory() as d:
            tool = os.path.join(TOOLS, "runstatus", "runstatus.py")
            cfg_dir, env_dir = os.path.join(d, "cfg-runs"), os.path.join(d, "env-runs")
            cfg = os.path.join(d, "config.json")
            with open(cfg, "w") as f:
                json.dump({"runs_dir": cfg_dir, "ledger": os.path.join(d, "none"), "tz": "Asia/Tokyo",
                           "tz_label": "JT", "unrelated": 1}, f)
            base = {"HARNESS_CONFIG": cfg, "RUNSTATUS_DIR": "", "RUNSTATUS_LEDGER": "", "HARNESS_TZ": "", "HARNESS_TZ_LABEL": ""}
            self.assertEqual(run(tool, "emit", "acme/widget", "7", "built", "--head", "a" * 40, env=base).returncode, 0)
            self.assertTrue(os.path.exists(os.path.join(cfg_dir, "acme", "widget", "7.json")))
            with open(os.path.join(cfg_dir, "acme", "widget", "7.json")) as f:
                self.assertRegex(json.load(f)["updated"], r"\+09:00$")                  # the configured zone, not UTC
            out = run(tool, "show", "acme/widget", "7", env=base)
            self.assertEqual(out.returncode, 0); self.assertRegex(out.stdout, r"built at \d+:\d\d [AP]M JT ")
            run(tool, "emit", "acme/widget", "8", "built", env={**base, "RUNSTATUS_DIR": env_dir})
            self.assertTrue(os.path.exists(os.path.join(env_dir, "acme", "widget", "8.json")))
            self.assertFalse(os.path.exists(os.path.join(cfg_dir, "acme", "widget", "8.json")))

    def test_malformed_config_is_ignored_with_one_line(self):
        with tempfile.TemporaryDirectory() as d:
            tool = os.path.join(TOOLS, "runstatus", "runstatus.py")
            cfg = os.path.join(d, "config.json")
            with open(cfg, "w") as f: f.write("SENTINEL [not json")
            r = run(tool, "emit", "acme/widget", "7", "built", env={"HARNESS_CONFIG": cfg, "RUNSTATUS_DIR": os.path.join(d, "r")})
            self.assertEqual(r.returncode, 0); self.assertIn("harness config ignored", r.stderr)
            self.assertNotIn("SENTINEL", r.stderr); self.assertTrue(os.path.exists(os.path.join(d, "r", "acme", "widget", "7.json")))

    def test_bad_tz_label_falls_back_to_zone_abbreviation(self):
        with tempfile.TemporaryDirectory() as d:
            tool = os.path.join(TOOLS, "runstatus", "runstatus.py")
            env = {"RUNSTATUS_DIR": d, "RUNSTATUS_LEDGER": os.path.join(d, "none"), "HARNESS_CONFIG": os.path.join(d, "nope.json"),
                   "HARNESS_TZ": "UTC", "HARNESS_TZ_LABEL": "not a label!"}
            run(tool, "emit", "acme/widget", "7", "built", env=env)
            out = run(tool, "show", "acme/widget", "7", env=env)
            self.assertIn(" UTC ", out.stdout); self.assertNotIn("not a label", out.stdout)

class LedgerGuard(unittest.TestCase):
    def test_paths_from_harness_config_and_env_wins(self):
        with tempfile.TemporaryDirectory() as d:
            tool = os.path.join(TOOLS, "ledger-guard", "ledger_guard.py")
            led, st, st2 = os.path.join(d, "l.jsonl"), os.path.join(d, "s", "state.json"), os.path.join(d, "s2", "state.json")
            with open(led, "w") as f: f.write(json.dumps({"card": "DEMO-1"}) + "\n")
            cfg = os.path.join(d, "config.json")
            with open(cfg, "w") as f: json.dump({"ledger": led, "ledger_guard_state": st}, f)
            env = {"HARNESS_CONFIG": cfg, "LEDGER_GUARD_LEDGER": "", "LEDGER_GUARD_STATE": ""}
            r = run(tool, "check", env=env)
            self.assertEqual(r.returncode, 0); self.assertIn("seeded 1 lines", r.stdout); self.assertTrue(os.path.exists(st))
            r = run(tool, "check", env={**env, "LEDGER_GUARD_STATE": st2})
            self.assertIn("seeded 1 lines", r.stdout); self.assertTrue(os.path.exists(st2))
            with open(cfg, "w") as f: f.write("[]")
            r = run(tool, "check", "--ledger", led, "--state", st, env=env)
            self.assertEqual(r.returncode, 0); self.assertIn("harness config ignored", r.stderr)


    def test_warns_when_a_line_changes(self):
        with tempfile.TemporaryDirectory() as d:
            tool = os.path.join(TOOLS, "ledger-guard", "ledger_guard.py")
            led, st = os.path.join(d, "l.jsonl"), os.path.join(d, "s", "state.json")
            with open(led, "w") as f: f.write(json.dumps({"card": "DEMO-1"}) + "\n")
            self.assertEqual(run(tool, "check", "--ledger", led, "--state", st).returncode, 0)
            with open(led, "w") as f: f.write(json.dumps({"card": "DEMO-1", "x": 1}) + "\n")
            r = run(tool, "check", "--ledger", led, "--state", st)
            self.assertEqual(r.returncode, 0); self.assertTrue(r.stderr.strip())

class LocalOverlay(unittest.TestCase):
    def read(self, *p):
        with open(os.path.join(HERE, "..", *p)) as f: return f.read()

    def test_rulebook_loads_the_local_overlay_right_after_itself(self):
        s = self.read("AGENTS.base.md")
        self.assertIn("Load this file, then `AGENTS.local.md` if it exists beside it, then your project's `AGENTS.md`", s)
        self.assertIn("never shipped or replaced by an upstream update", s)

    def test_readme_documents_every_overlay_and_config_key(self):
        s = self.read("README.md")
        for x in ("`AGENTS.local.md`", "`README.local.md`", "`<name>.local.md`", "`routing.yaml`", "`$HARNESS_ROUTING`",
                  "`~/.harness/config.json`", "`$HARNESS_CONFIG`", "`runs_dir`", "`ledger`", "`tz`", "`tz_label`",
                  "`ledger_guard_state`", "`routing`"):
            self.assertIn(x, s)
        self.assertIn("HARNESS_ROUTING", self.read("examples", "routing.example.yaml"))

    def test_orchestrator_lease_rules(self):
        s = " ".join(self.read("docs", "orchestrator-lease.md").split())
        for x in ("renews the lease by heartbeat, indefinitely, until the owner says it is time for a handoff",
                  "only on the owner's explicit word", "No admin or forced takeover on a missing-holder or stale-job alert",
                  "Alert the owner instead", "covered, superseded or missing", "Missing must be empty",
                  "Nothing is wiped while anything is missing"):
            self.assertIn(x, s)
        self.assertLess(s.index("**Flush.**"), s.index("**Verify.**")); self.assertLess(s.index("**Verify.**"), s.index("**Wipe.**"))
        self.assertIn("docs/orchestrator-lease.md", self.read("AGENTS.base.md"))

    def test_no_local_overlay_file_ships(self):
        for d, _, names in os.walk(os.path.join(HERE, "..")):
            self.assertEqual([n for n in names if ".local." in n], [], d)

if __name__ == "__main__":
    unittest.main()
