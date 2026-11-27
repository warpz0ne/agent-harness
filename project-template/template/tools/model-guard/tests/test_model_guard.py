import contextlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("model_guard", HERE / "model_guard.py")
mg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mg)
ENTRIES = mg.load()


def ids(text):
    return [m for _, _, m, _, _ in mg.scan_text(text, ENTRIES)]


class ListTest(unittest.TestCase):
    def test_list_has_source_date_and_the_trigger_ids(self):
        head = mg.LIST.read_text(encoding="utf-8")
        self.assertIn("platform.claude.com/docs/en/about-claude/model-deprecations", head)
        self.assertRegex(head, r"Last refreshed: \d{4}-\d{2}-\d{2}")
        models = {m for _, m, _, _ in ENTRIES}
        self.assertIn("claude-opus-4-1", models)
        self.assertIn("claude-opus-4-1-20250805", models)


class MatchTest(unittest.TestCase):
    def test_flags_alias_and_dated_id(self):
        self.assertEqual(ids('model="claude-opus-4-1"'), ["claude-opus-4-1"])
        self.assertTrue(ids("for m in ['claude-opus-4-1','x']:"))
        self.assertTrue(ids("claude-opus-4-1-20250805"))
        self.assertTrue(ids("--model claude-sonnet-4-5"))
        self.assertTrue(ids("anthropic.claude-3-haiku-20240307-v1:0"))
        self.assertTrue(ids("claude-instant-1.2"))
        self.assertTrue(ids("We still call claude-opus-4-1."))

    def test_rejects_longer_or_made_up_ids_and_allowed_lines(self):
        for other in ("claude-opus-4-1-202508050", "claude-3-fictional", "claude-opus-4-1x", "claude-2.1.5"):
            self.assertEqual(ids(other), [], other)

    def test_leaves_current_models_alone(self):
        for ok in ("claude-opus-5-5", "claude-opus-4-5", "claude-opus-4-5-20251101", "claude-sonnet-4-6",
                   "claude-sonnet-5-5", "claude-haiku-4-5-20251001", "claude-opus-4-10", "claude-sonnet-4-50"):
            self.assertEqual(ids(f'model: "{ok}"'), [], ok)

    def test_allow_marker(self):
        self.assertEqual(ids("claude-opus-4-1  # model-guard: allow"), [])


class ScanTest(unittest.TestCase):
    def test_cli_prints_path_line_and_id_only_and_skips_deps(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "ok.py").write_text('m = "claude-opus-5-5"\n')
            Path(d, "node_modules").mkdir()
            Path(d, "node_modules", "dep.js").write_text('"claude-3-opus-20240229"')
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(mg.main([d]), 0)
                Path(d, "bad.py").write_text('x = 1\nk = "SENTINEL-not-a-key"; m = "claude-opus-4-1"\n')
                self.assertEqual(mg.main([d]), 1)
            lines = out.getvalue().splitlines()
            self.assertEqual(lines[1:], [f"{Path(d, 'bad.py')}:2: claude-opus-4-1"])
            self.assertNotIn("SENTINEL", out.getvalue())

    def test_skip_files_empty_by_default_and_set_by_env(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "local-store.json").write_text('"claude-opus-4-1"')
            env = {k: v for k, v in os.environ.items() if k != "MODEL_GUARD_SKIP_FILES"}
            cmd = [sys.executable, "-B", str(HERE / "model_guard.py"), d]
            self.assertEqual(subprocess.run(cmd, env=env, capture_output=True).returncode, 1)
            env["MODEL_GUARD_SKIP_FILES"] = "other.json, local-store.json"
            self.assertEqual(subprocess.run(cmd, env=env, capture_output=True).returncode, 0)

    def test_repo_is_clean(self):
        self.assertEqual(mg.scan([HERE.parent.parent], ENTRIES, skip=[mg.LIST, HERE / "tests"]), [])


class SourceTest(unittest.TestCase):
    PAGE = (
        "| claude-opus-5-5 | Active | N/A | Not sooner than September 22, 2027 |\n"
        "| claude-opus-4-1-20250805 | Retired | June 5, 2026 | August 5, 2026 |\n"
        "| November 30, 2026 | `claude-sonnet-4-5-20250929` | `claude-sonnet-5-5` |\n"
    )

    def test_list_matches_sample_page(self):
        bad, missing, wrong = mg.check_source(ENTRIES, self.PAGE)
        self.assertEqual(bad, {"claude-opus-4-1-20250805", "claude-sonnet-4-5-20250929"})
        self.assertEqual((missing, wrong), ([], []))

    def test_new_deprecation_and_active_entry_are_reported(self):
        page = self.PAGE + "| claude-opus-4-6 | Deprecated | Nov 1, 2026 | TBA |\n"
        self.assertEqual(mg.check_source(ENTRIES, page)[1], ["claude-opus-4-6"])
        extra = ENTRIES + [("retired", "claude-opus-5-5", "x", "y")]
        self.assertEqual(mg.check_source(extra, self.PAGE)[2], ["claude-opus-5-5"])


if __name__ == "__main__":
    unittest.main()
