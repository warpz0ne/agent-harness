import contextlib
import importlib.util
import io
import json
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

    def run_guard(self, *args, cwd=None, **env_extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith("MODEL_GUARD_")}
        env.update(env_extra)
        cmd = [sys.executable, "-B", str(HERE / "model_guard.py"), *args]
        return subprocess.run(cmd, env=env, cwd=cwd, capture_output=True, text=True)

    def test_skip_dirs_empty_by_default_and_set_by_env(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "a", "local-folder").mkdir(parents=True)
            Path(d, "a", "local-folder", "x.json").write_text('"claude-opus-4-1"')
            Path(d, "b", "keep").mkdir(parents=True)
            Path(d, "b", "keep", "y.json").write_text('"claude-opus-4-1"')
            self.assertEqual(self.run_guard(d).returncode, 1)
            r = self.run_guard(d, MODEL_GUARD_SKIP_DIRS="other, local-folder")   # a name skips it at any depth
            self.assertEqual(r.returncode, 1)
            self.assertNotIn("local-folder", r.stdout)
            self.assertIn("y.json", r.stdout)
            r = self.run_guard(".", cwd=d, MODEL_GUARD_SKIP_DIRS="local-folder,b/keep")  # a path skips that one folder
            self.assertEqual(r.returncode, 0, r.stdout)

    def test_config_file_skips_dirs_and_files(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "data").mkdir()
            Path(d, "data", "x.md").write_text("claude-opus-4-1")
            Path(d, "store.json").write_text('"claude-opus-4-1"')
            Path(d, "sub").mkdir()
            Path(d, "sub", "store.json").write_text('"claude-opus-4-1"')
            self.assertEqual(self.run_guard(".", cwd=d).returncode, 1)
            Path(d, ".model-guard.json").write_text(json.dumps({"skip_dirs": ["data"], "skip_files": ["store.json"]}))
            self.assertEqual(self.run_guard(".", cwd=d).returncode, 0)         # ./.model-guard.json is read
            with tempfile.TemporaryDirectory() as e:                            # paths resolve from the file's folder
                cfg = Path(e, "guard.json")
                cfg.write_text(json.dumps({"skip_dirs": [str(Path(d, "data"))], "skip_files": ["sub/store.json"]}))
                Path(e, "sub").mkdir()
                r = self.run_guard(d, "--config", str(cfg))
                self.assertEqual(r.returncode, 1)
                self.assertEqual(r.stdout.splitlines(), [f"{Path(d, 'store.json')}:1: claude-opus-4-1",
                                                         f"{Path(d, 'sub', 'store.json')}:1: claude-opus-4-1"])
                cfg.write_text(json.dumps({"skip_dirs": [str(Path(d, "data"))], "skip_files": ["store.json"]}))
                self.assertEqual(self.run_guard(d, MODEL_GUARD_CONFIG=str(cfg)).returncode, 0)

    def test_bad_config_exits_2_without_echoing_values(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d, "c.json")
            for body in ('{"skip_dirs": "SENTINEL-dir"}', '{"other": ["SENTINEL-x"]}', "SENTINEL not json", '[]'):
                cfg.write_text(body)
                r = self.run_guard(d, "--config", str(cfg))
                self.assertEqual(r.returncode, 2, body)
                self.assertNotIn("SENTINEL", r.stdout + r.stderr)
            self.assertEqual(self.run_guard(d, "--config", str(Path(d, "missing.json"))).returncode, 2)

    def test_config_that_is_or_sits_under_a_link_is_refused(self):
        with tempfile.TemporaryDirectory() as outside, tempfile.TemporaryDirectory() as d:
            Path(d, "x.md").write_text("claude-opus-4-1")
            Path(outside, "guard.json").write_text(json.dumps({"skip_dirs": [], "skip_files": ["SENTINEL-x.md", "x.md"]}))
            Path(d, ".model-guard.json").symlink_to(Path(outside, "guard.json"))  # the default name, linked out
            r = self.run_guard(".", cwd=d)
            self.assertEqual(r.returncode, 2, r.stdout)
            self.assertIn("refused", r.stdout)
            self.assertNotIn("SENTINEL", r.stdout + r.stderr)
            Path(d, "linked").symlink_to(outside)
            Path(d, "sub").mkdir()
            for args in (("--config", str(Path(d, ".model-guard.json"))),   # --config naming the link
                         ("--config", str(Path(d, "linked", "guard.json"))),  # a linked folder on the way
                         ("--config", "sub/../.model-guard.json")):           # '..'
                with self.subTest(args):
                    r = self.run_guard(".", *args, cwd=d)
                    self.assertEqual(r.returncode, 2, r.stdout)
                    self.assertNotIn("SENTINEL", r.stdout + r.stderr)
            r = self.run_guard(".", cwd=d, MODEL_GUARD_CONFIG=str(Path(d, "linked", "guard.json")))
            self.assertEqual(r.returncode, 2, r.stdout)
            Path(d, ".model-guard.json").unlink()
            Path(d, ".model-guard.json").write_text(Path(outside, "guard.json").read_text())  # the same content, not a link
            r = self.run_guard(".", cwd=d)
            self.assertEqual(r.returncode, 0, r.stdout)

    def test_config_is_read_through_a_no_follow_descriptor(self):
        calls, real = [], mg.open_named
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d, "c.json")
            cfg.write_text('{"skip_dirs": ["a"]}')
            try:
                mg.open_named = lambda p, *a: calls.append(os.fspath(p)) or real(p, *a)
                self.assertEqual(mg.load_config(cfg), ({"a"}, set()))
            finally:
                mg.open_named = real
            self.assertEqual(calls, [str(cfg)])
            Path(d, "dir.json").mkdir()
            with self.assertRaises(mg.ConfigError):
                mg.load_config(Path(d, "dir.json"))

    def test_symbolic_links_are_never_followed(self):
        with tempfile.TemporaryDirectory() as outside, tempfile.TemporaryDirectory() as d:
            Path(outside, "secret.json").write_text('"claude-opus-4-1"')
            Path(outside, "sub").mkdir()
            Path(outside, "sub", "x.json").write_text('"claude-opus-4-1"')
            Path(d, "ok.py").write_text("x = 1\n")
            Path(d, "link.json").symlink_to(Path(outside, "secret.json"))
            Path(d, "linkdir").symlink_to(Path(outside, "sub"))
            self.assertEqual(list(mg.files([d], set())), [Path(d, "ok.py")])
            r = self.run_guard(d)
            self.assertEqual(r.returncode, 0, r.stdout)
            r = self.run_guard(str(Path(d, "link.json")))
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn("skipped symbolic link", r.stderr)
            for named in ("linkdir/x.json", "linkdir", "./linkdir/x.json"):  # a linked folder on a named path
                r = self.run_guard(named, cwd=d)
                self.assertEqual(r.returncode, 0, (named, r.stdout))
                self.assertIn("skipped symbolic link", r.stderr)
            r = self.run_guard(str(Path(d, "linkdir", "x.json")))          # the same, given as an absolute path
            self.assertEqual(r.returncode, 0, r.stdout)
            Path(d, "real.json").write_text('"claude-opus-4-1"')
            self.assertEqual(self.run_guard(d).returncode, 1)          # a real file is still scanned
            self.assertEqual(self.run_guard("real.json", cwd=d).returncode, 1)

    def test_dotdot_and_linked_top_level_folders_are_refused(self):
        with tempfile.TemporaryDirectory() as outside, tempfile.TemporaryDirectory() as d:
            Path(outside, "private.json").write_text('"claude-opus-4-1"')
            Path(d, "real").mkdir()
            Path(d, "real", "x.json").write_text('"claude-opus-4-1"')
            Path(d, "linkdir").symlink_to(outside)
            for named in ("linkdir/../real/x.json", "real/../real/x.json", "linkdir/..", "./real/.."):
                r = self.run_guard(named, cwd=d)                     # '..' is refused, never normalised away
                self.assertEqual(r.returncode, 0, (named, r.stdout))
                self.assertIn("'..' segment", r.stderr)
            self.assertEqual(self.run_guard("real/x.json", cwd=d).returncode, 1)
            # an absolute path is checked from the filesystem root down, top-level folder included (root= stands in for /)
            with self.assertRaises(mg.Refused):
                mg.open_named("/linkdir/private.json", root=d)
            with self.assertRaises(mg.Refused):
                mg.open_named("/linkdir", root=d)
            fd = mg.open_named("/real/x.json", root=d)
            os.close(fd)
            self.assertEqual(list(mg.files(["linkdir/../real"], set())), [])

    def test_folder_swapped_for_a_link_is_not_followed(self):
        with tempfile.TemporaryDirectory() as outside, tempfile.TemporaryDirectory() as d:
            Path(outside, "private.json").write_text('"claude-opus-4-1"')
            Path(d, "sub").mkdir()
            Path(d, "sub", "ok.txt").write_text("x\n")
            walk = mg._walk([d], set())
            os.rename(Path(d, "sub"), Path(d, "sub-real"))
            Path(d, "sub").symlink_to(outside)
            got = [str(f) for f, _ in walk]
            self.assertFalse(any("private" in g for g in got), got)

    def test_ships_with_no_local_skips(self):
        self.assertEqual(mg.SKIP_DIRS, {".git", "node_modules", ".venv", "venv", "__pycache__", "site-packages"})
        code = ("import importlib.util,sys;s=importlib.util.spec_from_file_location('m',sys.argv[1]);"
                "m=importlib.util.module_from_spec(s);s.loader.exec_module(m);print(len(m.SKIP_FILES),len(m.SKIP_DIR_NAMES))")
        env = {k: v for k, v in os.environ.items() if not k.startswith("MODEL_GUARD_")}
        out = subprocess.run([sys.executable, "-B", "-c", code, str(HERE / "model_guard.py")], env=env,
                             capture_output=True, text=True).stdout.split()
        self.assertEqual(out, ["0", "0"])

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
