"""CI cost and merge-on-green: tools/shard-run, tools/merge-gate, the reusable workflow's gate, and the rules."""
import json, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "tools", "shard-run"))
sys.path.insert(0, os.path.join(ROOT, "tools", "merge-gate"))
import shard_run as sr  # noqa: E402
import merge_gate as mg  # noqa: E402


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


class ShardRun(unittest.TestCase):
    TESTS = ["t%d" % i for i in range(11)]

    def test_every_test_in_exactly_one_share(self):
        for of in (1, 2, 3, 4, 5, 11, 12):
            shares = [sr.share_of(self.TESTS, i + 1, of) for i in range(of)]
            self.assertEqual(sorted(sum(shares, [])), sorted(self.TESTS), of)

    def test_bad_shares_refused(self):
        for shard, of in ((0, 4), (5, 4), (1, 0), (True, 1), ("1", 2)):
            with self.assertRaises(ValueError):
                sr.share_of(self.TESTS, shard, of)

    def test_list_file(self):
        self.assertEqual(sr.read_list("# c\n\n a \nb\n"), ["a", "b"])
        with self.assertRaises(ValueError):
            sr.read_list("a\na\n")

    def test_retry_once_and_flag_flaky(self):
        calls = {}

        def runner(t):
            calls[t] = calls.get(t, 0) + 1
            return {"ok": True, "flaky": calls[t] > 1, "bad": False}[t]
        out = []
        failed, flaky = sr.run_share(["ok", "bad", "flaky"], runner, out=out.append, ci=True, clock=lambda: 0)
        self.assertEqual((failed, flaky), (["bad"], ["flaky"]))
        self.assertEqual(calls, {"ok": 1, "bad": 2, "flaky": 2})   # every test runs; a failure runs once more
        self.assertIn("::warning::flaky failed once and passed when run again (flaky)", out)
        self.assertTrue(any(x.startswith("::error::bad failed twice") for x in out))

    def test_cli(self):
        with tempfile.TemporaryDirectory() as d:
            lst = os.path.join(d, "tests.txt")
            marker = os.path.join(d, "m")
            with open(lst, "w") as f:
                f.write("true\n# skip\ntest -e %s || { touch %s; false; }\nfalse\n" % (marker, marker))
            tool = os.path.join(ROOT, "tools", "shard-run", "shard_run.py")
            env = {**os.environ, "GITHUB_ACTIONS": "", "E2E_SHARD": "", "E2E_SHARDS": ""}
            r = subprocess.run([sys.executable, tool, "--shard", "2", "--of", "3", lst], capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("warning: test -e", r.stdout)
            r = subprocess.run([sys.executable, tool, "--shard", "3", "--of", "3", lst], capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 1)
            r = subprocess.run([sys.executable, tool, "--list", lst], capture_output=True, text=True,
                               env={**env, "E2E_SHARD": "1", "E2E_SHARDS": "3"})
            self.assertEqual(r.stdout.split("\n")[0], "true")
            r = subprocess.run([sys.executable, tool, "--shard", "4", "--of", "3", lst], capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 2)


RULES = [{"type": "pull_request"},
         {"type": "required_status_checks", "parameters": {"required_status_checks": [
             {"context": "ci / ci-ok"}, {"context": "independent-review"}]}}]
PR = {"state": "open", "draft": False, "mergeable": True, "base": {"ref": "main"}, "head": {"sha": "a" * 40}}


def run_(i, name, status="completed", conclusion="success"):
    return {"id": i, "name": name, "status": status, "conclusion": conclusion}


class MergeGate(unittest.TestCase):
    def test_required_checks_from_rulesets_and_protection(self):
        self.assertEqual(mg.required_checks(RULES), ["ci / ci-ok", "independent-review"])
        self.assertEqual(mg.required_checks([], {"contexts": ["scan"], "checks": [{"context": "x"}]}), ["scan", "x"])

    def test_gate_not_reported_yet_is_pending_not_ready(self):
        # The early jobs are all green, but the ci-ok gate has not reported: merging now would be too early.
        runs = [run_(1, "ci / checks"), run_(2, "independent-review")]
        verdict, lines = mg.decide(PR, mg.required_checks(RULES), runs, [])
        self.assertEqual(verdict, "pending")
        self.assertIn("pending  ci / ci-ok", lines)

    def test_ready_only_when_every_required_check_succeeded(self):
        runs = [run_(1, "ci / ci-ok"), run_(2, "independent-review")]
        self.assertEqual(mg.decide(PR, mg.required_checks(RULES), runs, [])[0], "ready")
        runs = [run_(1, "ci / ci-ok", conclusion="skipped"), run_(2, "independent-review")]
        self.assertEqual(mg.decide(PR, mg.required_checks(RULES), runs, [])[0], "blocked")
        runs = [run_(1, "ci / ci-ok", status="in_progress", conclusion=None), run_(2, "independent-review")]
        self.assertEqual(mg.decide(PR, mg.required_checks(RULES), runs, [])[0], "pending")

    def test_newest_run_wins_after_rerun_failed_jobs(self):
        runs = [run_(5, "ci / ci-ok", conclusion="failure"), run_(9, "ci / ci-ok"), run_(2, "independent-review")]
        self.assertEqual(mg.decide(PR, mg.required_checks(RULES), runs, [])[0], "ready")
        runs = [run_(9, "ci / ci-ok", conclusion="failure"), run_(5, "ci / ci-ok"), run_(2, "independent-review")]
        self.assertEqual(mg.decide(PR, mg.required_checks(RULES), runs, [])[0], "blocked")

    def test_commit_status_and_blockers(self):
        req = ["legacy"]
        self.assertEqual(mg.decide(PR, req, [], [{"context": "legacy", "state": "success"}])[0], "ready")
        self.assertEqual(mg.decide(PR, req, [], [{"context": "legacy", "state": "pending"}])[0], "pending")
        self.assertEqual(mg.decide(PR, req, [], [{"context": "legacy", "state": "error"}])[0], "blocked")
        self.assertEqual(mg.decide({**PR, "draft": True}, req, [], [])[0], "blocked")
        self.assertEqual(mg.decide({**PR, "mergeable": False}, req, [], [])[0], "blocked")
        self.assertEqual(mg.decide({**PR, "state": "closed"}, req, [], [])[0], "blocked")
        self.assertEqual(mg.decide(PR, [], [], [])[0], "blocked")   # no required checks: refuse

    def fake_api(self, runs_by_call):
        calls = {"n": 0}

        def api(path, paginate=False, jq=None):
            if path.endswith("/pulls/7"):
                return json.dumps(PR)
            if "/rules/branches/" in path:
                return "\n".join(json.dumps(r) for r in RULES)
            if path.endswith("/protection/required_status_checks"):
                raise mg.GateError("404")
            if "/check-runs" in path:
                runs = runs_by_call[min(calls["n"], len(runs_by_call) - 1)]
                calls["n"] += 1
                return "\n".join(json.dumps(r) for r in runs)
            if path.endswith("/status"):
                return json.dumps({"statuses": []})
            raise AssertionError(path)
        return api

    def test_wait_polls_until_the_late_gate_succeeds(self):
        early = [run_(1, "independent-review")]
        late = early + [run_(2, "ci / ci-ok")]
        sleeps = []
        rc = mg.main(["wait", "--pr", "7", "--repo", "o/r", "--interval", "5"], api=self.fake_api([early, early, late]),
                     sleep=sleeps.append, clock=lambda: 0)
        self.assertEqual((rc, len(sleeps)), (0, 2))
        rc = mg.main(["check", "--pr", "7", "--repo", "o/r"], api=self.fake_api([early]))
        self.assertEqual(rc, 3)
        rc = mg.main(["wait", "--pr", "7", "--repo", "o/r"], api=self.fake_api([[run_(1, "ci / ci-ok", conclusion="failure")]]),
                     sleep=lambda s: None, clock=lambda: 0)
        self.assertEqual(rc, 1)
        self.assertEqual(mg.main(["check", "--pr", "7", "--repo", "bad repo"], api=self.fake_api([early])), 2)

    def test_never_merges_or_bypasses(self):
        src = read("tools", "merge-gate", "merge_gate.py")
        self.assertNotIn('"merge"', src)
        self.assertNotIn("--admin\"", src)


class Workflow(unittest.TestCase):
    def gate_script(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML not installed")
        wf = yaml.safe_load(read(".github", "workflows", "project-ci.yml"))
        jobs = wf["jobs"]
        self.assertEqual(set(jobs), {"checks", "plan", "e2e", "ci-ok"})
        self.assertEqual(jobs["ci-ok"]["needs"], ["checks", "plan", "e2e"])
        self.assertIn("always()", jobs["ci-ok"]["if"])
        return jobs["ci-ok"]["steps"][-1]["run"]

    def gate(self, **env):
        script = self.gate_script()
        base = {"CHECKS": "success", "PLAN": "success", "E2E": "success", "NEEDS_E2E": "true", "E2E_ON": "true",
                "EVENT": "pull_request"}
        base.update(env)
        return subprocess.run(["bash", "-e", "-c", script], env={**os.environ, **base}, capture_output=True).returncode

    def test_gate_verdicts(self):
        self.assertEqual(self.gate(), 0)
        self.assertEqual(self.gate(CHECKS="failure"), 1)
        self.assertNotEqual(self.gate(E2E="failure"), 0)
        self.assertNotEqual(self.gate(PLAN="failure", E2E="skipped"), 0)
        # A docs-only pull request that plan cleared may skip e2e ...
        self.assertEqual(self.gate(E2E="skipped", NEEDS_E2E="false"), 0)
        # ... but never a push, and never a pull request plan did not clear.
        self.assertNotEqual(self.gate(E2E="skipped", NEEDS_E2E="false", EVENT="push"), 0)
        self.assertNotEqual(self.gate(E2E="skipped", NEEDS_E2E="true"), 0)
        self.assertNotEqual(self.gate(E2E="cancelled", NEEDS_E2E="true"), 0)
        # Without e2e_cmd the gate is the checks job alone.
        self.assertEqual(self.gate(E2E_ON="false", PLAN="skipped", E2E="skipped", NEEDS_E2E=""), 0)
        self.assertNotEqual(self.gate(E2E_ON="false", CHECKS="cancelled", PLAN="skipped", E2E="skipped"), 0)

    def test_inputs_and_safety_checks(self):
        s = read(".github", "workflows", "project-ci.yml")
        for x in ("e2e_cmd", "e2e_shards", "e2e_skip_paths", "e2e_timeout_minutes", "E2E_SHARD", "fail-fast: false",
                  "github.event.pull_request.base.sha", "inputs.e2e_cmd != ''"):
            self.assertIn(x, s)
        self.assertLess(s.index("  checks:"), s.index("Secret scan (gitleaks)"))


class Rules(unittest.TestCase):
    def test_cost_and_merge_rules(self):
        s = " ".join(read("AGENTS.base.md").split())
        for x in ("every push starts a CI run", "batch related changes into one PR", "One combined PR",
                  "State the cost first", "reproduce only that check locally", "\"Re-run failed jobs\"",
                  "never a re-run of the whole workflow", "Never merge your own pull request",
                  "`harness.agents_merge_on_green: true` (default false)", "never with `--admin`",
                  "reads the required checks from the branch's ruleset", "docs/ci-and-merge.md"):
            self.assertIn(x, s)
        d = " ".join(read("docs", "ci-and-merge.md").split())
        for x in ("Require branches to be up to date before merging", "merge queue", "turning the setting off",
                  "owner's choice", "merge_group"):
            self.assertIn(x, d)


class AppRules(unittest.TestCase):
    def test_app_and_screen_rules(self):
        s = " ".join(read("AGENTS.base.md").split())
        for x in ("## Apps and screens", "AppleAuthenticationButton", "Sign in with Google", "Never restyle them",
                  "strips the entitlement", "beyond the safe-area inset", "One control per action",
                  "anchor the header at the top", "the light theme included", "docs/app-ui.md"):
            self.assertIn(x, s)
        d = read("docs", "app-ui.md")
        self.assertIn("withEntitlementsPlist", d)
        self.assertLess(s.index("## Apps and screens"), s.index("## Diagrams"))


if __name__ == "__main__":
    unittest.main()
