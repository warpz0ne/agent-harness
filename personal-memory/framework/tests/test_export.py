"""tools/export_framework.py: the framework exports alone, its own tests pass there, and no private token is in it.
Run: python3 -m unittest discover -s framework/tests
"""
import contextlib, io, json, os, shutil, subprocess, sys, tempfile, unittest
FRAMEWORK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, FRAMEWORK)
import tools.config as config
import tools.export_framework as ex
import tools.privacy_tokens as pt

def _walk(src):
    """Every regular file under src (forward slashes), caches skipped: what git would track in a clean checkout."""
    out = []
    for d, dirs, names in os.walk(src):
        dirs[:] = [x for x in dirs if x != "__pycache__"]
        out += [os.path.relpath(os.path.join(d, n), src).replace(os.sep, "/") for n in names if not n.endswith(".pyc")]
    return sorted(out)

class Export(unittest.TestCase):
    def test_export_passes(self):
        if not pt.real_data(config.load_config()):
            self.skipTest("data layer is absent (standalone framework or template data): nothing private to scan for")
        log, real = [], ex.tracked_files
        try: real()
        except ex.ExportError:                                # not a git checkout (e.g. a fresh copy): list files instead
            ex.tracked_files = lambda *a, **k: _walk(config.FRAMEWORK_DIR)
        try:
            with tempfile.TemporaryDirectory() as t:
                target = os.path.join(t, "framework-export")
                code = ex.export(target, out=log.append)
                names = set(os.listdir(target))
        finally: ex.tracked_files = real
        self.assertEqual(code, 0, "\n".join(log))
        self.assertIn("tools", names); self.assertIn("tests", names); self.assertIn(config.CONFIG_NAME, names)
        self.assertNotIn("framework", names); self.assertNotIn(".git", names)
        self.assertNotIn("AGENTS.md", names)                  # root pointer files of the memory repository stay behind

    def test_action_pin_mask_never_hides_private_tokens(self):
        """The mask covers the identifier scan only: a private name or amount inside a masked action pin is still a hit."""
        sha = "11bd71901bbe5b1630ceea73d27597364c9af683"
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(os.path.join(t, "templates", "workflows"))
            with open(os.path.join(t, "templates", "workflows", "x.yml"), "w", encoding="utf-8") as f:
                f.write(f"      - uses: zebulon/checkout@{sha} # v4.2.2\n")
            self.assertEqual(ex.scan(t, {"names": set(), "dates": set(), "amounts": set()}), [])   # pin alone: no hit
            hits = ex.scan(t, {"names": {"zebulon"}, "dates": set(), "amounts": {"27597364"}})
            self.assertTrue(any("private name 'zebulon'" in h for h in hits), hits)
            self.assertTrue(any("private amount '27597364'" in h for h in hits), hits)
            self.assertFalse(any("identifier" in h for h in hits), hits)

    def test_failed_export_leaves_nothing_behind(self):
        log, real = [], (ex.scan, ex.tracked_files, ex.run_tests)
        ex.scan = lambda target, tokens: ["notes.md:1: forced hit"]
        ex.tracked_files = lambda *a, **k: ["tools/config.py"]          # no git needed (also runs in an export)
        ex.run_tests = lambda target: (0, "OK")
        try:
            with tempfile.TemporaryDirectory() as t:
                target = os.path.join(t, "framework-export")
                with contextlib.redirect_stdout(io.StringIO()): code = ex.export(target, out=log.append, allow_no_data=True)
                self.assertFalse(os.path.exists(target), "\n".join(log))
        finally: ex.scan, ex.tracked_files, ex.run_tests = real
        self.assertEqual(code, 1); self.assertTrue(any("removed" in l for l in log))

    def test_refuses_a_symlink_target(self):
        with tempfile.TemporaryDirectory() as t:
            real = os.path.join(t, "real"); os.makedirs(real); link = os.path.join(t, "link"); os.symlink(real, link)
            log = []
            self.assertEqual(ex.export(link, out=log.append, allow_no_data=True), 2)
            self.assertEqual(os.listdir(real), [])

    def test_refuses_without_a_data_layer(self):
        """No data layer configured: exit 2 before anything is copied, unless allow_no_data is passed."""
        log = []
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as t:
            os.makedirs(os.path.join(root, "data"))
            with open(os.path.join(root, config.CONFIG_NAME), "w") as f: json.dump({"data_dir": "data"}, f)
            old = os.environ.get("MEMORY_ROOT"); os.environ["MEMORY_ROOT"] = root
            try: code = ex.export(os.path.join(t, "out"), out=log.append)
            finally:
                if old is None: os.environ.pop("MEMORY_ROOT", None)
                else: os.environ["MEMORY_ROOT"] = old
            self.assertFalse(os.path.exists(os.path.join(t, "out")))
        self.assertEqual(code, 2)
        self.assertIn("--allow-no-data", log[-1])
        with contextlib.redirect_stdout(io.StringIO()): self.assertEqual(ex.main(["export_framework.py", "x", "--unknown"]), 2)

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_copies_tracked_files_only_and_refuses_symlinks(self):
        with tempfile.TemporaryDirectory() as t:
            src, dst = os.path.join(t, "src"), os.path.join(t, "dst")
            os.makedirs(os.path.join(src, "sub"))
            for rel in ("a.md", "sub/b.py", "untracked.txt"):
                with open(os.path.join(src, *rel.split("/")), "w") as f: f.write("x\n")
            run = lambda *a: subprocess.run(["git", *a], cwd=src, check=True, capture_output=True)
            run("init", "-q"); run("add", "a.md", "sub/b.py")
            rels = ex.tracked_files(src)
            self.assertEqual(rels, ["a.md", "sub/b.py"])
            ex.copy_framework(dst, rels, src)
            self.assertEqual(sorted(os.listdir(dst)), ["a.md", "sub"])
            os.symlink(os.path.join(t, "outside.txt"), os.path.join(src, "link.md"))
            run("add", "link.md")
            with self.assertRaisesRegex(ex.ExportError, "symbolic links: link.md"): ex.tracked_files(src)
            os.remove(os.path.join(src, "link.md")); run("rm", "-q", "--cached", "link.md")
            os.symlink(os.path.join(src, "sub"), os.path.join(src, "sublink"))
            subprocess.run(["git", "update-index", "--add", "--cacheinfo", "100644",
                            run("hash-object", "-w", "a.md").stdout.decode().strip(), "sublink/b.py"], cwd=src, check=True)
            with self.assertRaisesRegex(ex.ExportError, "symbolic links: sublink"): ex.tracked_files(src)
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaisesRegex(ex.ExportError, "git ls-files failed"): ex.tracked_files(t)

    def test_refuses_a_non_empty_target(self):
        with tempfile.TemporaryDirectory() as t:
            open(os.path.join(t, "x"), "w").close()
            self.assertEqual(ex.export(t, out=lambda *_: None), 2)

    def test_scan_reports_file_and_line(self):
        """The scan on an invented directory: each kind of token is reported with file:line; tests/ skips shape checks."""
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(os.path.join(t, "tests"))
            with open(os.path.join(t, "notes.md"), "w") as f:
                f.write("clean line\nZebulon was here on March 3, 1971\npaid $12,345\ncall 555-123-4567\n")
            with open(os.path.join(t, "tests", "fixture.py"), "w") as f: f.write("PHONE = '555-123-4567'\n")
            with open(os.path.join(t, "blob.bin"), "wb") as f: f.write(b"\xff\xfe\x00")
            hits = ex.scan(t, {"names": {"zebulon"}, "dates": {"1971-03-03"}, "amounts": {"12345"}})
        self.assertEqual(hits, ["blob.bin: not UTF-8 text, cannot be scanned",
                                "notes.md:2: private name 'Zebulon'", "notes.md:2: private date 'March 3, 1971'",
                                "notes.md:3: private amount '$12,345'", "notes.md:4: identifier (phone) '555-123-4567'"])

if __name__ == "__main__":
    unittest.main()
