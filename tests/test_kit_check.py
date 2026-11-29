"""Tests for scripts/kit_check.py (stdlib only)."""
import os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "scripts", "kit_check.py")
DEFAULTS = [".kit/harness/AGENTS.base.md", ".kit/template/standards/INDEX.md"]


def run(*args):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True)


def put(root, rel, text="rules\n"):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)


class KitCheck(unittest.TestCase):
    def test_passes_when_both_present(self):
        with tempfile.TemporaryDirectory() as d:
            for rel in DEFAULTS:
                put(d, rel)
            r = run("--root", d)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("kit_check: ok", r.stdout)
            for rel in DEFAULTS:
                self.assertIn(rel, r.stdout)

    def test_fails_when_missing(self):
        with tempfile.TemporaryDirectory() as d:
            put(d, DEFAULTS[0])
            r = run("--root", d)
            self.assertEqual(r.returncode, 1)
            self.assertIn("missing: " + DEFAULTS[1], r.stderr)

    def test_fails_when_empty(self):
        with tempfile.TemporaryDirectory() as d:
            put(d, DEFAULTS[0])
            put(d, DEFAULTS[1], "")
            r = run("--root", d)
            self.assertEqual(r.returncode, 1)
            self.assertIn("empty: " + DEFAULTS[1], r.stderr)

    def test_paths_override(self):
        with tempfile.TemporaryDirectory() as d:
            put(d, "x/y.md")
            self.assertEqual(run("--root", d, "--paths", "x/y.md").returncode, 0)
            self.assertEqual(run("--root", d, "--paths", "x/none.md").returncode, 1)

    def test_default_root_is_cwd(self):
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, SCRIPT], capture_output=True, text=True, cwd=d)
            self.assertEqual(r.returncode, 1)

    def test_reports_git_version_when_available(self):
        with tempfile.TemporaryDirectory() as d:
            kit = os.path.join(d, ".kit", "harness")
            put(d, DEFAULTS[0])
            put(d, DEFAULTS[1])
            git = ["git", "-C", kit, "-c", "user.name=t", "-c", "user.email=t@example.com"]
            if subprocess.run(["git", "-C", kit, "init", "-q"], capture_output=True).returncode != 0:
                self.skipTest("git unavailable")
            subprocess.run([*git, "add", "."], check=True)
            subprocess.run([*git, "commit", "-q", "-m", "x"], check=True, capture_output=True)
            subprocess.run([*git, "tag", "v9.9.9"], check=True)
            r = run("--root", d)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("(version v9.9.9)", r.stdout)


AGENTS = """schema: 1
harness:
  use_ours: %s
  contract: 1
  memory_rules: %s
template:
  use_ours: %s
memory:
  use_our_kit: %s
  store: example-org/example-memory
  contract: 1
"""
MEMORY_FILE = ".kit/memory/framework/AGENTS-BASE.md"


def agents(d, harness=True, rules=False, template=True, kit=False):
    low = lambda b: "true" if b else "false"
    put(d, "agents.yml", AGENTS % (low(harness), low(rules), low(template), low(kit)))


def contracts(d, kit, key, value):
    put(d, ".kit/%s/contracts.json" % kit, '{"%s": "%s"}\n' % (key, value))


class KitCheckChoices(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.d = self._t.name
        self.addCleanup(self._t.cleanup)

    def full(self):
        put(self.d, DEFAULTS[0])
        put(self.d, DEFAULTS[1])
        contracts(self.d, "harness", "harness_rules", "1.0")

    def edit_agents(self, old, new):
        p = os.path.join(self.d, "agents.yml")
        text = open(p).read()
        self.assertIn(old, text)
        put(self.d, "agents.yml", text.replace(old, new))

    def test_harness_and_template_required(self):
        agents(self.d)
        self.full()
        r = run("--root", self.d)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("memory rules off", r.stdout)
        self.assertIn("kits present: harness, template", r.stdout)

    def test_harness_off_does_not_require_harness(self):
        agents(self.d, harness=False)
        put(self.d, DEFAULTS[1])
        r = run("--root", self.d)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("kits present: template", r.stdout)

    def test_template_off_does_not_require_template(self):
        agents(self.d, template=False)
        put(self.d, DEFAULTS[0])
        contracts(self.d, "harness", "harness_rules", "1.0")
        self.assertEqual(run("--root", self.d).returncode, 0)

    def test_missing_required_kit_fails(self):
        agents(self.d)
        put(self.d, DEFAULTS[1])
        r = run("--root", self.d)
        self.assertEqual(r.returncode, 1)
        self.assertIn("missing: " + DEFAULTS[0], r.stderr)

    def test_memory_kit_required_only_when_chosen(self):
        agents(self.d, kit=True)
        self.full()
        r = run("--root", self.d)
        self.assertEqual(r.returncode, 1)
        self.assertIn("missing: " + MEMORY_FILE, r.stderr)
        put(self.d, MEMORY_FILE)
        contracts(self.d, "memory", "memory_store", "1.0")
        r = run("--root", self.d)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("kits present: harness, template, memory", r.stdout)

    def test_harness_contract_major_mismatch_fails(self):
        agents(self.d)
        self.full()
        contracts(self.d, "harness", "harness_rules", "2.0")
        r = run("--root", self.d)
        self.assertEqual(r.returncode, 1)
        self.assertIn("contract mismatch", r.stderr)

    def test_memory_contract_major_mismatch_fails(self):
        agents(self.d, kit=True)
        self.full()
        put(self.d, MEMORY_FILE)
        contracts(self.d, "memory", "memory_store", "3.1")
        r = run("--root", self.d)
        self.assertEqual(r.returncode, 1)
        self.assertIn("memory_store", r.stderr)

    def test_missing_or_bad_contracts_file_fails(self):
        agents(self.d)
        put(self.d, DEFAULTS[0])
        put(self.d, DEFAULTS[1])
        r = run("--root", self.d)
        self.assertEqual(r.returncode, 1)
        self.assertIn("missing: .kit/harness/contracts.json", r.stderr)
        put(self.d, ".kit/harness/contracts.json", "{nope")
        self.assertIn("invalid: .kit/harness/contracts.json", run("--root", self.d).stderr)

    def test_newer_minor_warns_and_seen_silences(self):
        agents(self.d)
        self.full()
        contracts(self.d, "harness", "harness_rules", "1.2")
        self.edit_agents("  contract: 1\n  memory_rules", "  contract: 1\n  contract_minor_seen: 0\n  memory_rules")
        r = run("--root", self.d)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("::warning::harness_rules contract 1.2", r.stdout)
        self.edit_agents("contract_minor_seen: 0", "contract_minor_seen: 2")
        self.assertNotIn("::warning::", run("--root", self.d).stdout)

    def test_memory_rules_need_store(self):
        agents(self.d, rules=True)
        self.full()
        self.edit_agents("  store: example-org/example-memory\n", "")
        r = run("--root", self.d)
        self.assertEqual(r.returncode, 1)
        self.assertIn("memory.store is required", r.stderr)

    def test_store_name_is_never_printed(self):
        agents(self.d, rules=True)
        self.full()
        r = run("--root", self.d)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("memory rules on", r.stdout)
        self.assertNotIn("example-memory", r.stdout + r.stderr)

    def test_invalid_agents_yml_fails(self):
        put(self.d, "agents.yml", "schema: 9\n")
        r = run("--root", self.d)
        self.assertEqual(r.returncode, 1)
        self.assertIn("invalid: agents.yml", r.stderr)

    def test_copier_answers_disagreement_fails(self):
        agents(self.d, rules=True)
        self.full()
        put(self.d, ".copier-answers.yml", "_commit: v1.0.0\nuse_our_harness: true\nuse_our_memory_kit: false\nharness_memory_rules: false\n")
        r = run("--root", self.d)
        self.assertEqual(r.returncode, 1)
        self.assertIn("copier update", r.stderr)
        self.assertIn("harness_memory_rules", r.stderr)
        put(self.d, ".copier-answers.yml", "use_our_harness: false\nuse_our_memory_kit: true\nharness_memory_rules: true\n")
        r = run("--root", self.d)
        self.assertIn("use_our_harness", r.stderr)
        self.assertIn("use_our_memory_kit", r.stderr)

    def test_copier_answers_agreeing_or_partial_passes(self):
        agents(self.d, rules=True)
        self.full()
        put(self.d, ".copier-answers.yml", "use_our_harness: true\nharness_memory_rules: true\nproject_name: Example\n")
        self.assertEqual(run("--root", self.d).returncode, 0)
        put(self.d, ".copier-answers.yml", "project_name: Example\n")
        self.assertEqual(run("--root", self.d).returncode, 0)

    def test_paths_still_override_file_checks(self):
        agents(self.d)
        self.full()
        put(self.d, "x/y.md")
        self.assertEqual(run("--root", self.d, "--paths", "x/y.md").returncode, 0)
        self.assertEqual(run("--root", self.d, "--paths", "x/none.md").returncode, 1)

    def test_no_agents_yml_keeps_legacy_behaviour(self):
        put(self.d, DEFAULTS[0])
        put(self.d, DEFAULTS[1])
        r = run("--root", self.d)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("memory rules", r.stdout)


if __name__ == "__main__":
    unittest.main()
