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


if __name__ == "__main__":
    unittest.main()
