"""Tests for tools/agents-config (stdlib only)."""
import json, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "tools", "agents-config", "agents_config.py")
sys.path.insert(0, os.path.dirname(TOOL))
import agents_config as ac  # noqa: E402

FULL = """schema: 1
harness:
  use_ours: true          # template choice (a)
  contract: 1
  memory_rules: true
template:
  use_ours: true
memory:
  use_our_kit: false
  store: example-org/example-memory
  contract: 1
"""


def run(*args):
    return subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True)


def write(root, text):
    with open(os.path.join(root, "agents.yml"), "w") as f:
        f.write(text)


class Parse(unittest.TestCase):
    def test_full_example(self):
        d = ac.parse(FULL)
        self.assertEqual(d["harness"], {"use_ours": True, "contract": 1, "memory_rules": True})
        self.assertEqual(d["memory"]["store"], "example-org/example-memory")
        self.assertIs(d["memory"]["use_our_kit"], False)

    def test_scalars_and_comments(self):
        d = ac.parse('a: "x # not a comment"  # real\nb: \'q\'\nc: 12\nd: bare words\ne:\n')
        self.assertEqual(d, {"a": "x # not a comment", "b": "q", "c": 12, "d": "bare words", "e": ""})

    def test_rejections(self):
        for text in ("a:\n  - x\n", "a: [1, 2]\n", "a: &x 1\n", "a: |\n", "a: 1\n  b: 2\n", "a:\n   b: 1\n",
                     "a:\n\tb: 1\n", "a: 1\na: 2\n", "just text\n", "a:b\n", "a: 'open\n", "1bad: 2\n"):
            with self.assertRaises(ac.ConfigError, msg=text):
                ac.parse(text)

    def test_dedent_to_outer_mapping(self):
        d = ac.parse("a:\n  b:\n    c: 1\n  d: 2\ne: 3\n")
        self.assertEqual(d, {"a": {"b": {"c": 1}, "d": 2}, "e": 3})


class Validate(unittest.TestCase):
    def cfg(self, text):
        return ac.validate(ac.parse(text))

    def test_defaults(self):
        c = self.cfg("schema: 1\n")
        self.assertEqual(c["harness"], {"use_ours": True, "contract": 1, "memory_rules": False,
                                        "agents_merge_on_green": False})
        self.assertFalse(ac.effective(c)["agents_merge_on_green"])

    def test_agents_merge_on_green_is_opt_in(self):
        c = self.cfg("schema: 1\nharness:\n  agents_merge_on_green: true\n")
        self.assertTrue(ac.effective(c)["agents_merge_on_green"])
        c = self.cfg("schema: 1\nharness:\n  use_ours: false\n  agents_merge_on_green: true\n")
        self.assertFalse(ac.effective(c)["agents_merge_on_green"])
        with self.assertRaises(ac.ConfigError):
            self.cfg("schema: 1\nharness:\n  agents_merge_on_green: yes\n")
        self.assertEqual(c["memory"], {"use_our_kit": False, "store": "", "contract": 1})
        self.assertEqual(c["template"], {"use_ours": True})

    def test_errors(self):
        for text in ("harness:\n  use_ours: true\n", "schema: 2\n", "schema: true\n", "schema: 1\nextra: 1\n",
                     "schema: 1\nharness:\n  use_ours: yes\n", "schema: 1\nharness:\n  nope: 1\n",
                     "schema: 1\nharness:\n  contract: one\n", "schema: 1\nharness:\n  contract: -1\n",
                     "schema: 1\nharness: 3\n"):
            with self.assertRaises(ac.ConfigError, msg=text):
                self.cfg(text)

    def test_memory_rules_ignored_without_harness(self):
        c = self.cfg("schema: 1\nharness:\n  use_ours: false\n  memory_rules: true\n")
        self.assertFalse(ac.effective(c)["memory_rules"])
        self.assertEqual(ac.check_config(c), [])

    def test_store_required_and_shaped(self):
        c = self.cfg("schema: 1\nharness:\n  memory_rules: true\n")
        self.assertIn("memory.store is required", ac.check_config(c)[0])
        c = self.cfg("schema: 1\nharness:\n  memory_rules: true\nmemory:\n  store: not-a-store\n")
        self.assertIn("owner/name", ac.check_config(c)[0])
        c = self.cfg("schema: 1\nharness:\n  memory_rules: false\n")
        self.assertEqual(ac.check_config(c), [])

    def test_flat_values(self):
        t = "_commit: v1.0.0\nuse_our_harness: true\nuse_our_memory_kit: false\nother: [x]\n"
        self.assertEqual(ac.flat_values(t, ("use_our_harness", "use_our_memory_kit", "other")),
                         {"use_our_harness": True, "use_our_memory_kit": False})


class Cli(unittest.TestCase):
    def test_check_ok_show_and_json(self):
        with tempfile.TemporaryDirectory() as d:
            write(d, FULL)
            r = run("check", "--root", d)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("memory rules on", r.stdout)
            r = run("show", "--root", d)
            self.assertEqual(r.returncode, 0)
            self.assertIn("harness.use_ours: true", r.stdout)
            r = run("show", "--root", d, "--json")
            out = json.loads(r.stdout)
            self.assertTrue(out["effective"]["memory_rules"])
            self.assertEqual(out["memory"]["store"], "example-org/example-memory")

    def test_effective_false_when_harness_off(self):
        with tempfile.TemporaryDirectory() as d:
            write(d, FULL.replace("use_ours: true          # template choice (a)", "use_ours: false"))
            out = json.loads(run("show", "--root", d, "--json").stdout)
            self.assertFalse(out["effective"]["memory_rules"])

    def test_invalid_and_missing(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run("check", "--root", d).returncode, 0)
            self.assertEqual(run("show", "--root", d).returncode, 1)
            write(d, "schema: 3\n")
            r = run("check", "--root", d)
            self.assertEqual(r.returncode, 1)
            self.assertIn("schema must be 1", r.stderr)
            write(d, "schema: 1\nharness:\n  memory_rules: true\n")
            self.assertEqual(run("check", "--root", d).returncode, 1)

    def test_usage_error(self):
        self.assertEqual(run().returncode, 2)
        self.assertEqual(run("bogus").returncode, 2)


if __name__ == "__main__":
    unittest.main()
