"""Tests for tools/deploy/guarded_deploy.py: the fresh-checkout build, the bundle scan, and the
upload / compare / promote / triggers steps, plus a few existing refusals. Real git in
temporary repos; GitHub, npm, wrangler and vitest are stubs. Nothing here deploys or touches the network."""
import contextlib
import importlib.util
import json
import os
import pty
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("guarded_deploy", HERE.parent / "guarded_deploy.py")
gd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gd)
REAL_FOREGROUND_TTY = gd.foreground_tty  # setUp replaces it; the tests of it and the pseudo-terminal run use the real one
TERMINAL_NOT_TAKEN_BACK = 98  # the pseudo-terminal child's exit code when the guard left the terminal to wrangler's group
# A fifo-blocked stub wrangler gives up after STUB_LIMIT seconds (well above any test's expected time) and exits
# STUB_TIMED_OUT, so a regression in stop_group (say, it sends no signal) fails that test in bounded time instead of hanging
# the suite: the guard ignores SIGTERM while it stops wrangler, so a plain `timeout` around the suite could not end it.
STUB_LIMIT = 15
STUB_TIMED_OUT = 86
STUB_TIMEOUT_LINE = b"STUB-TIMEOUT\n"

REPO = "acme/widget"  # synthetic
VERSION = "0b1e2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"  # synthetic
README = 'This folder contains the built output assets for the worker "widget" generated at 2000-' '01-01T04:00:0{t}.000Z.'  # synthetic timestamp, split so no literal date sits in the repo
PLANTED = "node_modules/planted.js"  # put in the workdir by the happy-path test; no step may run where it can see it
DB = "widget-db"  # synthetic
MIGRATE = ("npx", "wrangler", "d1", "migrations", "apply", DB, "--remote")
MIGRATION = "-- synthetic migration\nCREATE TABLE t (x INTEGER);\n"
# Synthetic wrangler.jsonc with what the real one has: comments, "//" and "/*" inside strings, trailing commas
WRANGLER_JSONC = """// synthetic config
{
  "$schema": "node_modules/wrangler/config-schema.json", // a "//" inside a string is not a comment
  "name": "widget",
  /* a block
     comment */
  "rules": [{ "type": "Text", "globs": ["**/*.toml"], "fallthrough": false },],
  "d1_databases": [
    {
      "binding": "DB",
      "database_name": "%s", // pinned here
      "migrations_dir": "migrations",
    },
  ],
}
"""


def source_map(outdir):  # like wrangler 4.156.0: index.js.map carries the --outdir name as "sourceRoot"
    return json.dumps({"version": 3, "sourceRoot": outdir, "sources": ["../src/index.ts"], "mappings": "AAAA"})


def group_states(pgrp):  # the /proc state letter of every process in process group pgrp (Linux)
    states = []
    for d in filter(str.isdigit, os.listdir("/proc")):
        with contextlib.suppress(OSError, IndexError, ValueError):
            fields = Path(f"/proc/{d}/stat").read_text().rsplit(")", 1)[1].split()  # state, ppid, pgrp, ...
            if int(fields[2]) == pgrp: states.append(fields[0])
    return states


class FakeTools:
    """Stands in for npm, wrangler and vitest. Each step can be told to fail or to misbehave."""

    def __init__(self, **over):
        self.calls, self.timeouts, self.over = [], [], over

    def __call__(self, argv, cwd, env=None, timeout=None):
        self.calls.append((list(argv), cwd, env))
        self.timeouts.append(timeout)
        src = Path(cwd)
        if (src / PLANTED).exists(): raise AssertionError(f"{argv[:3]} ran where the workdir's own node_modules is")
        name, args = Path(argv[0]).name, list(argv[1:])
        if argv[:2] == ["npm", "ci"]:
            if "npm" in self.over: return self.over["npm"](src)
            (src / "node_modules/.bin").mkdir(parents=True)
            for tool in ("wrangler", "vitest"):
                (src / "node_modules/.bin" / tool).write_text("stub\n")
            return 0
        if name == "wrangler" and "--dry-run" in args:
            if "build" in self.over: return self.over["build"](src)
            (src / "dist").mkdir()
            (src / "dist/index.js").write_text("// scanned bundle\n")
            (src / "dist/index.js.map").write_text(source_map(args[args.index("--outdir") + 1]))
            (src / "dist/README.md").write_text(README.format(t=1))
            (src / ".wrangler/tmp").mkdir(parents=True)
            (src / ".wrangler/tmp/x").write_text("build cache\n")
            return 0
        if name == "vitest":
            return self.over["scan"](src) if "scan" in self.over else 0
        if name == "wrangler" and args == ["versions", "upload", *gd.CONFIG, "--outdir", gd.DEPLOY_OUT]:
            if "upload" in self.over: return self.over["upload"](src, env)
            self.scanned_at_upload = (src.parent / gd.SCANNED / "index.js").read_text()  # the scanned copy is kept aside
            out = src / gd.DEPLOY_OUT
            out.mkdir()  # fails if the scanned dist/ was not moved away first
            (out / "index.js").write_text("// scanned bundle\n")
            (out / "index.js.map").write_text(source_map(args[-1]))
            (out / "README.md").write_text(README.format(t=2))
            write_version(env, VERSION)
            return 0
        if name == "wrangler" and args[:2] == ["versions", "deploy"] and "--dry-run" not in args:
            return self.over.get("promote", lambda: 0)()
        if name == "wrangler" and args == ["triggers", "deploy", *gd.CONFIG]:
            return self.over.get("triggers", lambda: 0)()
        if name == "wrangler" and args[:3] == ["d1", "migrations", "apply"]:
            return self.over["migrate"](src) if "migrate" in self.over else 0
        return 0  # the rollback command

    def steps(self):
        def step(argv):
            if argv[0] == "npm": return "npm"
            if Path(argv[0]).name == "vitest": return "scan"
            return "build" if "--dry-run" in argv else " ".join(argv[1:3])
        return [step(c[0]) for c in self.calls]


def write_version(env, version, kind="version-upload"):
    with open(env["WRANGLER_OUTPUT_FILE_PATH"], "a") as f:
        f.write(json.dumps({"type": "wrangler-session"}) + "\n")
        f.write(json.dumps({"type": kind, "version_id": version}) + "\n")


class GuardTest(unittest.TestCase):
    def setUp(self):
        GuardTest.ran.add(self._testMethodName)
        tty = mock.patch.object(gd, "foreground_tty", lambda: True)  # the operator is at a terminal, unless a test says otherwise
        tty.start()
        self.addCleanup(tty.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        home = root / "home"
        home.mkdir()
        # HOME/XDG point at an empty folder, so the developer's user-level git config (~/.gitconfig,
        # ~/.config/git/config) does not reach these tests' own git calls. The guard reads neither the
        # user's nor the system config whatever these are (GIT_CONFIG_GLOBAL=/dev/null, GIT_CONFIG_NOSYSTEM=1).
        env = mock.patch.dict(os.environ, {"HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"),
                                           "GIT_CONFIG_NOSYSTEM": "1", "GUARD_LOG": str(root / "guard.log"),
                                           "CLOUDFLARE_API_TOKEN": "synthetic-not-a-token",
                                           "CF_API_KEY": "synthetic-not-a-key", "GIT_DIR": str(root / "nowhere")})
        env.start()
        self.addCleanup(env.stop)
        # The guard's guarded-deploy-* build folders go inside this test's own temporary folder, which is removed
        # even when the test fails; the guard itself must already have removed them.
        self.builds = root / "builds"
        self.builds.mkdir()
        tmpdir = mock.patch.object(tempfile, "tempdir", str(self.builds))
        tmpdir.start()
        self.addCleanup(tmpdir.stop)
        self.addCleanup(lambda: self.assertEqual(list(self.builds.iterdir()), [], "guarded-deploy-* folder left behind"))
        self.log = root / "guard.log"
        self.wd = root / "wd"
        self.wd.mkdir()
        self.git("init", "-q", "-b", "main")
        (self.wd / ".gitignore").write_text("node_modules/\ndist/\n.wrangler/\n.dev.vars\n")
        (self.wd / "package.json").write_text("{}\n")
        (self.wd / gd.SCAN_TEST).parent.mkdir(parents=True, exist_ok=True)
        (self.wd / gd.SCAN_TEST).write_text("// scan\n")
        self.commit()
        self.git("remote", "add", "origin", f"https://github.com/{REPO}")
        self.conclusion = "success"

    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if k != "GIT_DIR"}
        return subprocess.run(["git", "-C", str(self.wd), *args], check=True, capture_output=True, text=True, env=env).stdout.strip()

    def commit(self, msg="c"):
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", msg)
        self.head = self.git("rev-parse", "HEAD")

    def api(self, path, tok):
        self.assertEqual(tok, "synthetic-token")
        if path.endswith("/branches/main"): return {"commit": {"sha": self.head}}
        if "/compare/" in path: return {"status": "identical"}
        if "/check-runs" in path:
            return {"check_runs": [{"name": "ci-ok", "app": {"id": gd.ACTIONS_APP_ID}, "status": "completed",
                                    "conclusion": self.conclusion, "id": 7}]}
        raise AssertionError(path)

    observed, ran = set(), set()  # every exit code the guard returned in these tests; the tests that ran

    @classmethod
    def tearDownClass(cls):
        """Only after the whole class ran (not for one test or a -k subset): every code the tests saw has exactly one row,
        so one meaning, in the README's exit-code table, and every code added for migrations was exercised."""
        names = unittest.TestLoader().getTestCaseNames(cls)
        if cls.ran != {n for n in names if not getattr(getattr(cls, n), "__unittest_skip__", False)}: return
        check, rows = unittest.TestCase(), re.findall(r"^\| (\d+) \|", (HERE.parent / "README.md").read_text(), re.M)
        check.assertEqual(len(rows), len(set(rows)), f"an exit code has two rows in README.md: {sorted(rows)}")
        check.assertEqual({str(c) for c in cls.observed} - set(rows), set(), "exit codes returned but not in README.md's table")
        check.assertLessEqual({89, 90, 91, 92, 93, 94, 95, 96, 130}, cls.observed, "a migration or late-added exit code is not exercised")

    def run_guard(self, tools, *extra, cmd=("npx", "wrangler", "deploy"), attach=None):
        self.tokens, self.attached = 0, []
        def token(name):
            self.tokens += 1
            return "synthetic-token"
        def stub_attach(argv, cwd, env, interactive):  # FakeTools stands in for wrangler; never interrupted
            self.attached.append(interactive)
            return tools(argv, cwd, env, None), None
        rc = gd.main([REPO, str(self.wd), *extra, "--", *cmd], api=self.api, token=token,
                     sleep=lambda s: None, now=lambda: 0, runner=tools, attach=attach or stub_attach)
        GuardTest.observed.add(rc)
        return rc

    def log_lines(self):
        return [line.split("\t") for line in self.log.read_text().splitlines()]

    def events(self):
        return [(l[1], l[5]) for l in self.log_lines()]

    # --- happy path -------------------------------------------------------------------------

    def test_happy_path_builds_scans_uploads_compares_then_promotes(self):
        (self.wd / "node_modules").mkdir()  # stale, unverified ignored files in the workdir: FakeTools fails if a step sees them
        (self.wd / PLANTED).write_text("evil\n")
        tools = FakeTools()
        self.assertEqual(self.run_guard(tools), 0)
        self.assertEqual(tools.steps(), ["npm", "build", "scan", "versions upload", "versions deploy", "triggers deploy"])
        self.assertEqual(tools.timeouts, [gd.BUILD_TIMEOUT] * 3 + [gd.DEPLOY_TIMEOUT] * 3)
        npm, build, scan, upload, promote, triggers = tools.calls
        self.assertEqual(npm[0], ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"])
        self.assertEqual(build[0][1:], ["deploy", "--dry-run", "--config", "wrangler.jsonc", "--outdir", "dist"])
        self.assertEqual(scan[0][1:], ["run", gd.SCAN_TEST])
        self.assertEqual(scan[2]["BUNDLE_SCAN"], "dist/index.js")
        src = upload[1]
        self.assertEqual({c[1] for c in tools.calls}, {src})
        self.assertNotEqual(Path(src).resolve(), self.wd.resolve())
        wrangler = os.path.join(src, "node_modules", ".bin", "wrangler")
        # an explicit --config on every wrangler step: no .wrangler/deploy/config.json redirect is followed
        # the same --outdir name as the scanned build, after the scanned dist/ was moved aside (and kept)
        self.assertEqual(upload[0], [wrangler, "versions", "upload", "--config", "wrangler.jsonc", "--outdir", "dist"])
        self.assertEqual(tools.scanned_at_upload, "// scanned bundle\n")
        self.assertEqual(promote[0], [wrangler, "versions", "deploy", f"{VERSION}@100%", "--yes", "--config", "wrangler.jsonc"])
        self.assertEqual(triggers[0], [wrangler, "triggers", "deploy", "--config", "wrangler.jsonc"])
        for argv, _, env in (npm, build, scan):  # install, build and scan: no credentials, no git overrides, no metrics
            self.assertEqual([k for k in env if k.startswith(("CLOUDFLARE_", "CF_", "GIT_"))], [], argv)
            self.assertEqual(env["WRANGLER_SEND_METRICS"], "false", argv)
        self.assertEqual(upload[2]["CLOUDFLARE_API_TOKEN"], "synthetic-not-a-token")  # the upload has the operator's login
        # Never assertIn/assertIsNone on an environment: a failure would print every variable, real credentials included
        self.assertTrue("WRANGLER_OUTPUT_FILE_PATH" in upload[2], "no WRANGLER_OUTPUT_FILE_PATH for the upload")
        self.assertTrue(promote[2] is None, "the promote step gets an environment of its own")
        self.assertTrue(triggers[2] is None, "the triggers step gets an environment of its own")
        self.assertFalse(Path(src).exists(), "the build folder is removed afterwards")
        lines = self.log_lines()
        self.assertEqual(self.events(), [("ALLOW", "-"), ("DEPLOY-EXIT", "0")])
        self.assertEqual(lines[0][3], self.head)
        self.assertRegex(lines[0][6], r"scanned bundle sha256 [0-9a-f]{64}$")
        self.assertIn(lines[0][6][-64:], lines[1][6])
        self.assertIn(VERSION, lines[1][6])
        text = self.log.read_text()
        for secret in ("synthetic-not-a-token", "synthetic-not-a-key", "synthetic-token"):
            self.assertNotIn(secret, text)

    def test_happy_path_with_sha_on_a_detached_head(self):
        self.git("checkout", "-q", "--detach")
        tools = FakeTools()
        self.assertEqual(self.run_guard(tools, "--sha", self.head), 0)
        self.assertEqual(len(tools.calls), 6)

    def test_sha_reachable_only_from_the_detached_head(self):
        self.git("checkout", "-q", "--detach")
        (self.wd / "only-here.txt").write_text("x\n")
        self.commit("on no branch")
        self.assertNotIn("main", self.git("branch", "--format=%(refname:short)", "--contains", self.head))
        tools = FakeTools()
        self.assertEqual(self.run_guard(tools, "--sha", self.head), 0)
        self.assertEqual(len(tools.calls), 6)

    # --- new refusals before any upload ------------------------------------------------------

    def test_83_any_other_deploy_command(self):
        for cmd in (("npx", "wrangler", "deploy", "--no-bundle"), ("npx", "wrangler", "deploy", "other.js"),
                    ("bash", "-c", "npx wrangler deploy"), ("npx", "wrangler", "versions", "upload"),
                    ("uv", "run", "pywrangler", "deploy")):
            tools = FakeTools()
            self.assertEqual(self.run_guard(tools, cmd=cmd), 83, cmd)
            self.assertEqual(tools.calls, [])
            self.assertEqual(self.tokens, 0, "refused before any GitHub token is fetched")
        self.assertEqual({l[5] for l in self.log_lines()}, {"83"})
        for cmd in gd.DEPLOY_FORMS:
            self.assertEqual(self.run_guard(FakeTools(), cmd=cmd), 0, cmd)

    def _patched_git(self, change):
        real, seen = gd.git, []
        def fake(wd, *args):
            seen.append(args)
            return change(wd, args, lambda: real(wd, *args))
        return mock.patch.object(gd, "git", fake), seen

    def test_78_clone_fails(self):
        patch, seen = self._patched_git(lambda wd, args, real: None if "clone" in args else real())
        tools = FakeTools()
        with patch:
            self.assertEqual(self.run_guard(tools), 78)
        self.assertEqual(tools.calls, [])
        self.assertFalse([a for a in seen if "checkout" in a], "no checkout is tried after a failed clone")
        self.assertEqual(self.log_lines()[-1][1:6:4], ["REFUSE", "78"])
        self.assertIn("fresh, clean checkout", self.log_lines()[-1][6])

    def test_78_fresh_checkout_at_another_commit(self):
        patch, _ = self._patched_git(lambda wd, args, real: "0" * 40 if args == ("rev-parse", "HEAD") and Path(wd).name == "src" else real())
        tools = FakeTools()
        with patch:
            self.assertEqual(self.run_guard(tools), 78)
        self.assertEqual(tools.calls, [])

    def test_79_npm_ci_fails(self):
        tools = FakeTools(npm=lambda src: 1)
        self.assertEqual(self.run_guard(tools), 79)
        self.assertEqual(tools.steps(), ["npm"])

    def test_79_npm_ci_fails_after_installing_everything(self):
        def installs_then_fails(src):
            FakeTools()(["npm", "ci"], str(src))  # the usual install
            return 1
        tools = FakeTools(npm=installs_then_fails)
        self.assertEqual(self.run_guard(tools), 79)
        self.assertEqual(tools.steps(), ["npm"])

    def test_79_npm_ci_installs_no_wrangler(self):
        def no_bins(src):
            (src / "node_modules").mkdir()
            return 0
        self.assertEqual(self.run_guard(FakeTools(npm=no_bins)), 79)

    def test_80_build_fails(self):
        tools = FakeTools(build=lambda src: 1)
        self.assertEqual(self.run_guard(tools), 80)
        self.assertEqual(tools.steps(), ["npm", "build"])

    def test_80_build_fails_after_writing_the_bundle(self):
        def builds_then_fails(src):
            FakeTools()([str(src / "node_modules/.bin/wrangler"), "deploy", "--dry-run", "--outdir", "dist"], str(src))
            return 1
        tools = FakeTools(build=builds_then_fails)
        self.assertEqual(self.run_guard(tools), 80)
        self.assertEqual(tools.steps(), ["npm", "build"])

    def test_80_build_writes_no_bundle(self):
        self.assertEqual(self.run_guard(FakeTools(build=lambda src: 0)), 80)

    def test_81_bundle_scan_fails(self):
        tools = FakeTools(scan=lambda src: 1)
        self.assertEqual(self.run_guard(tools), 81)
        self.assertEqual(tools.steps(), ["npm", "build", "scan"])
        self.assertEqual(self.log_lines()[-1][1:6:4], ["REFUSE", "81"])

    def test_81_bundle_scan_missing_from_the_commit(self):
        (self.wd / gd.SCAN_TEST).unlink()
        self.commit("drop the scan")
        tools = FakeTools()
        self.assertEqual(self.run_guard(tools), 81)
        self.assertEqual(tools.steps(), ["npm", "build"])

    def _build_then(self, extra):
        def build(src):
            (src / "dist").mkdir()
            (src / "dist/index.js").write_text("// scanned bundle\n")
            extra(src)
            return 0
        return FakeTools(build=build)

    def test_82_unexpected_ignored_file_after_build(self):
        tools = self._build_then(lambda src: (src / ".dev.vars").write_text("X=1\n"))
        self.assertEqual(self.run_guard(tools), 82)
        self.assertEqual(tools.steps(), ["npm", "build", "scan"])

    def test_82_config_redirect_left_by_the_build(self):
        def redirect(src):
            (src / ".wrangler/deploy").mkdir(parents=True)
            (src / ".wrangler/deploy/config.json").write_text('{"configPath": "../../other.jsonc"}\n')
        tools = self._build_then(redirect)
        self.assertEqual(self.run_guard(tools), 82)
        self.assertEqual(tools.steps(), ["npm", "build", "scan"])

    def test_88_cloudflare_env_set(self):
        tools = FakeTools()
        with mock.patch.dict(os.environ, {"CLOUDFLARE_ENV": "staging"}):
            self.assertEqual(self.run_guard(tools), 88)
        self.assertEqual((tools.calls, self.tokens), ([], 0))

    def test_ctrl_c_during_the_build_logs_nothing_and_cleans_up(self):
        def ctrl_c(src): raise KeyboardInterrupt
        tools = FakeTools(build=ctrl_c)
        with self.assertRaises(KeyboardInterrupt):
            self.run_guard(tools)
        self.assertEqual(tools.steps(), ["npm", "build"])
        self.assertFalse(self.log.exists() and self.log.read_text(), "no ALLOW and no DEPLOY-EXIT before the build finished")
        self.assertEqual(list(self.builds.iterdir()), [], "the guarded-deploy-* folder is removed")

    def test_82_untracked_file_after_build(self):
        self.assertEqual(self.run_guard(self._build_then(lambda src: (src / "stray.txt").write_text("x\n"))), 82)

    def test_82_tracked_file_changed_by_build(self):
        self.assertEqual(self.run_guard(self._build_then(lambda src: (src / "package.json").write_text("{\"x\":1}\n"))), 82)

    # --- upload, compare, promote, triggers ---------------------------------------------------

    def _upload(self, index="// scanned bundle\n", version=VERSION, kind="version-upload", rc=0, source_root=gd.DEPLOY_OUT):
        def upload(src, env):
            out = src / gd.DEPLOY_OUT
            out.mkdir()
            if index is not None:  # otherwise the same files as the scanned build
                (out / "index.js").write_text(index)
                (out / "index.js.map").write_text(source_map(source_root))
                (out / "README.md").write_text(README.format(t=3))
            if version is not None: write_version(env, version, kind)
            return rc
        return upload

    def assert_not_promoted(self, tools, code=84):
        self.assertEqual(tools.steps()[-1], "versions upload", "nothing after the upload: no traffic moved")
        self.assertEqual(self.events()[-1], ("DEPLOY-EXIT", str(code)))

    def test_84_uploaded_bundle_differs_from_the_scanned_one(self):
        tools = FakeTools(upload=self._upload(index="// rebuilt differently\n"))
        self.assertEqual(self.run_guard(tools), 84)
        self.assert_not_promoted(tools)
        self.assertEqual([e for e, _ in self.events()], ["ALLOW", "BUNDLE-MISMATCH", "DEPLOY-EXIT"])
        self.assertIn("not promoted", self.log_lines()[-1][6])

    def test_matching_upload_stub_passes(self):  # the helper below matches the scanned build, so each 84 test isolates its cause
        self.assertEqual(self.run_guard(FakeTools(upload=self._upload())), 0)

    def test_84_source_root_difference_is_refused(self):
        # Regression: the same index.js, but index.js.map's "sourceRoot" names another --outdir (wrangler writes it there).
        # The comparison is not weakened: a map that differs only there is still a mismatch.
        tools = FakeTools(upload=self._upload(source_root="dist-deploy"))
        self.assertEqual(self.run_guard(tools), 84)
        self.assert_not_promoted(tools)
        self.assertEqual([e for e, _ in self.events()], ["ALLOW", "BUNDLE-MISMATCH", "DEPLOY-EXIT"])

    def test_84_old_upload_outdir_name_reproduces_the_first_real_refusal(self):
        tools = FakeTools()  # its wrangler stub writes the --outdir name into the map, as wrangler does
        with mock.patch.object(gd, "DEPLOY_OUT", "dist-deploy"):
            self.assertEqual(self.run_guard(tools), 84)
        self.assert_not_promoted(tools)

    def assert_not_uploaded(self, tools, text):
        self.assertEqual(tools.steps()[-1], "scan", "nothing uploaded")
        self.assertEqual(self.events(), [("ALLOW", "-"), ("DEPLOY-EXIT", "93")])
        self.assertIn(text, self.log_lines()[-1][6])

    def _rename_then(self, after):  # the guard's move of the scanned build, followed by `after(moved_to)`
        real = os.rename
        def rename(a, b):
            if os.path.basename(a) != gd.BUILD_OUT: return real(a, b)
            after(a, b, real)
        return mock.patch.object(gd.os, "rename", rename)

    def test_93_upload_outdir_still_exists(self):
        tools = FakeTools()  # the scanned build is copied, not moved: the moved copy matches, but the --outdir is still there
        with self._rename_then(lambda a, b, real: shutil.copytree(a, b)):
            self.assertEqual(self.run_guard(tools), 93)
        self.assert_not_uploaded(tools, f"the upload's --outdir {gd.DEPLOY_OUT}/ still exists after the scanned bundle was moved aside")

    def test_93_scanned_bundle_cannot_be_moved_aside(self):
        def fails(a, b, real): raise PermissionError("synthetic")
        tools = FakeTools()
        with self._rename_then(fails):
            self.assertEqual(self.run_guard(tools), 93)
        self.assert_not_uploaded(tools, f"the scanned bundle could not be moved aside to {gd.SCANNED}/ (PermissionError)")

    def test_93_moved_aside_folder_already_exists(self):
        def scan(src):
            (src.parent / gd.SCANNED).mkdir()  # src.parent is the guard's temporary folder
            return 0
        tools = FakeTools(scan=scan)
        self.assertEqual(self.run_guard(tools), 93)
        self.assert_not_uploaded(tools, f"the scanned bundle could not be moved aside to {gd.SCANNED}/ (FileExistsError)")

    def test_93_moved_copy_differs_before_the_upload(self):
        # dist/ is gone, so only the pre-upload digest check of the moved copy can stop this before anything is uploaded
        def move_then_change(a, b, real):
            real(a, b)
            Path(b, "index.js").write_text("// swapped\n")
        tools = FakeTools()
        with self._rename_then(move_then_change):
            self.assertEqual(self.run_guard(tools), 93)
        self.assert_not_uploaded(tools, "the moved copy of the scanned bundle does not match it (moved copy ")

    def test_84_scanned_copy_changed_during_the_upload(self):
        # Only the moved-aside copy changes; the upload matches the scanned digest. Only the comparison with the
        # moved copy can refuse this.
        def upload(src, env):
            (src.parent / gd.SCANNED / "index.js").write_text("// swapped\n")
            return self._upload()(src, env)
        tools = FakeTools(upload=upload)
        self.assertEqual(self.run_guard(tools), 84)
        self.assert_not_promoted(tools)
        scanned = self.log_lines()[0][6][-64:]
        mismatch = self.log_lines()[1][6]
        self.assertIn(f"uploaded {scanned}, scanned {scanned}, moved copy ", mismatch)
        self.assertRegex(mismatch, r"moved copy [0-9a-f]{64}, version ")
        self.assertNotIn(f"moved copy {scanned}", mismatch)
        self.assertIn("moved copy ", self.log_lines()[-1][6])

    def test_84_moved_copy_unreadable_after_the_upload(self):
        real = gd.bundle_digest
        def flaky(d):  # the moved copy, once the upload ran
            if d.endswith(gd.SCANNED) and "versions upload" in tools.steps(): raise PermissionError("synthetic")
            return real(d)
        tools = FakeTools()
        with mock.patch.object(gd, "bundle_digest", flaky):
            self.assertEqual(self.run_guard(tools), 84)
        self.assert_not_promoted(tools)
        detail = self.log_lines()[-1][6]
        self.assertIn("moved copy unreadable (PermissionError)", detail)
        self.assertRegex(detail, r"uploaded bundle [0-9a-f]{64}, ", "the uploaded bundle is not blamed")

    def test_84_upload_writes_no_bundle(self):
        tools = FakeTools(upload=self._upload(index=None))
        self.assertEqual(self.run_guard(tools), 84)
        self.assert_not_promoted(tools)

    def test_84_no_version_id_reported(self):
        for kwargs in ({"version": None}, {"version": "not-a-uuid"}, {"kind": "deploy"}):
            tools = FakeTools(upload=self._upload(**kwargs))
            self.assertEqual(self.run_guard(tools), 84, kwargs)
            self.assert_not_promoted(tools)

    def test_84_output_line_that_is_not_a_json_object(self):
        for junk in ("garbage\n", "1\n", "[]\n"):
            def upload(src, env, junk=junk):
                self._upload()(src, env)
                with open(env["WRANGLER_OUTPUT_FILE_PATH"], "a") as f:
                    f.write(junk)
                return 0
            tools = FakeTools(upload=upload)
            self.assertEqual(self.run_guard(tools), 84, junk)
            self.assert_not_promoted(tools)

    def test_84_two_version_upload_entries(self):
        def twice(src, env):
            self._upload()(src, env)
            write_version(env, VERSION.replace("0b1e", "ffff"))
            return 0
        tools = FakeTools(upload=twice)
        self.assertEqual(self.run_guard(tools), 84)
        self.assert_not_promoted(tools)
        self.assertIn("version None", self.log_lines()[-1][6])

    # --- interruptions after ALLOW still end with DEPLOY-EXIT --------------------------------

    def assert_interrupted(self, tools, at, code, exc):
        with self.assertRaises(exc):
            self.run_guard(tools)
        self.assertEqual(self.events()[0][0], "ALLOW")
        self.assertEqual(self.events()[-1], ("DEPLOY-EXIT", code))
        self.assertIn(f"interrupted at {at}", self.log_lines()[-1][6])  # the build folder check runs in cleanup

    def test_ctrl_c_during_upload(self):
        def ctrl_c(src, env): raise KeyboardInterrupt
        self.assert_interrupted(FakeTools(upload=ctrl_c), "wrangler versions upload", "130", KeyboardInterrupt)

    def test_sigterm_during_promote(self):
        def term():
            os.kill(os.getpid(), signal.SIGTERM)  # the guard's handler turns it into KeyboardInterrupt
            time.sleep(5)
            return 0
        before = signal.getsignal(signal.SIGTERM)
        self.assert_interrupted(FakeTools(promote=term), f"wrangler versions deploy {VERSION}@100%", "130", KeyboardInterrupt)
        self.assertIs(signal.getsignal(signal.SIGTERM), before, "the guard restores the SIGTERM handler")

    def test_unexpected_error_during_triggers(self):
        def boom(): raise RuntimeError("synthetic")
        self.assert_interrupted(FakeTools(triggers=boom), "wrangler triggers deploy", "1", RuntimeError)

    def test_ctrl_c_during_rollback(self):
        def ctrl_c(argv, cwd, env=None, timeout=None): raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.run_guard(ctrl_c, "--emergency-rollback", "v1", cmd=("npx", "wrangler", "rollback", "v1"))
        self.assertEqual(self.events(), [("EMERGENCY-ROLLBACK", "-"), ("DEPLOY-EXIT", "130")])

    def test_84_when_the_uploaded_bundle_cannot_be_read(self):
        real = gd.bundle_digest
        def flaky(d):  # only the upload's output, once the upload ran (the scanned build has the same folder name)
            if d.endswith(gd.DEPLOY_OUT) and "versions upload" in tools.steps(): raise PermissionError("synthetic")
            return real(d)
        tools = FakeTools()
        with mock.patch.object(gd, "bundle_digest", flaky):
            self.assertEqual(self.run_guard(tools), 84)
        self.assert_not_promoted(tools)
        self.assertIn("unreadable (PermissionError)", self.log_lines()[-1][6])
        self.assertIn("uploaded bundle unreadable", self.log_lines()[-1][6])

    def test_85_upload_fails_and_wrangler_exit_code_is_logged_apart(self):
        tools = FakeTools(upload=self._upload(rc=80))  # wrangler's own 80 must not read as the guard's 80
        self.assertEqual(self.run_guard(tools), 85)
        self.assert_not_promoted(tools, 85)
        self.assertIn("wrangler versions upload exit 80", self.log_lines()[-1][6])

    def test_86_promote_fails(self):
        tools = FakeTools(promote=lambda: 1)
        self.assertEqual(self.run_guard(tools), 86)
        self.assertEqual(tools.steps()[-1], "versions deploy")
        self.assertEqual(self.events()[-1], ("DEPLOY-EXIT", "86"))
        self.assertIn("exit 1", self.log_lines()[-1][6])

    def test_87_triggers_fail(self):
        tools = FakeTools(triggers=lambda: 2)
        self.assertEqual(self.run_guard(tools), 87)
        self.assertEqual(self.events()[-1], ("DEPLOY-EXIT", "87"))
        self.assertIn("triggers deploy exit 2", self.log_lines()[-1][6])

    # --- existing refusals and rollback still hold --------------------------------------------

    def test_70_dirty_workdir_still_refused_before_any_build(self):
        (self.wd / "package.json").write_text("{\"dirty\":1}\n")
        tools = FakeTools()
        self.assertEqual(self.run_guard(tools), 70)
        self.assertEqual(tools.calls, [])

    def test_72_failed_ci_still_refused_before_any_build(self):
        self.conclusion = "failure"
        tools = FakeTools()
        self.assertEqual(self.run_guard(tools), 72)
        self.assertEqual(tools.calls, [])

    # --- git config cannot run commands or change what the guard sees (audit finding 14) ---------

    def _marker_script(self, name):
        """A script that only records that it ran: the marker file must never appear while the guard runs."""
        marker, script = Path(self.tmp.name) / f"{name}-ran", Path(self.tmp.name) / f"{name}.sh"
        script.write_text(f"#!/bin/sh\necho ran >> '{marker}'\n")
        script.chmod(0o755)
        return script, marker

    def _hooks(self):
        """A hooks folder whose post-checkout and reference-transaction hooks only record that they ran."""
        hooks = Path(self.tmp.name) / "hooks"
        hooks.mkdir()
        hook, ran = self._marker_script("hook")
        for h in ("post-checkout", "reference-transaction", "post-index-change"):
            (hooks / h).symlink_to(hook)
        return hooks, ran

    def _user_config(self, text):
        (Path(os.environ["HOME"]) / ".gitconfig").write_text(text)

    def _plain_git_runs(self, *markers):  # test precondition: plain git (no guard overrides) runs what was planted
        self.git("status", "--porcelain")
        self.git("-C", str(self.tmp.name), "clone", "-q", str(self.wd), "plain-clone")
        for m in markers:
            self.assertTrue(m.exists(), f"plain git did not run {m.name} (test precondition)")
            m.unlink()

    def test_fsmonitor_in_the_workdir_git_config_is_not_run(self):
        monitor, ran = self._marker_script("fsmonitor")
        self.git("config", "core.fsmonitor", str(monitor))  # the workdir's own .git/config: only -c core.fsmonitor=false stops it
        self._plain_git_runs(ran)
        self.assertEqual(self.run_guard(FakeTools()), 0)
        self.assertFalse(ran.exists(), "the guard's git ran the workdir's core.fsmonitor")

    def test_fsmonitor_and_hooks_in_the_user_git_config_are_not_run(self):
        monitor, monitor_ran = self._marker_script("fsmonitor")
        hooks, hook_ran = self._hooks()
        self._user_config(f"[core]\n\tfsmonitor = {monitor}\n\thooksPath = {hooks}\n")
        self._plain_git_runs(monitor_ran, hook_ran)
        self.assertEqual(self.run_guard(FakeTools()), 0)
        self.assertFalse(monitor_ran.exists(), "the guard's git ran the user's core.fsmonitor")
        self.assertFalse(hook_ran.exists(), "the guard's git ran a hook from the user's core.hooksPath")

    def test_hookspath_override_alone_stops_a_hook_when_the_user_config_is_read(self):
        # As if GIT_CONFIG_GLOBAL had no effect: the hook from the user's core.hooksPath would run on the fresh clone's checkout
        hooks, ran = self._hooks()
        self._user_config(f"[core]\n\thooksPath = {hooks}\n")
        self._plain_git_runs(ran)
        env = {k: v for k, v in gd.GIT_ENV.items() if k != "GIT_CONFIG_GLOBAL"}
        with mock.patch.object(gd, "GIT_ENV", env):
            self.assertEqual(self.run_guard(FakeTools()), 0)
        self.assertFalse(ran.exists(), "a hook ran: -c core.hooksPath=/dev/null is missing")

    def test_global_config_override_alone_stops_the_users_fsmonitor(self):
        # As if -c core.fsmonitor=false were missing: only GIT_CONFIG_GLOBAL=/dev/null keeps the user's fsmonitor out
        monitor, ran = self._marker_script("fsmonitor")
        self._user_config(f"[core]\n\tfsmonitor = {monitor}\n")
        self._plain_git_runs(ran)
        safe = tuple(x for pair in zip(gd.GIT_SAFE[::2], gd.GIT_SAFE[1::2]) if pair[1] != "core.fsmonitor=false" for x in pair)
        with mock.patch.object(gd, "GIT_SAFE", safe):
            self.assertEqual(self.run_guard(FakeTools()), 0)
        self.assertFalse(ran.exists(), "the user's fsmonitor ran: GIT_CONFIG_GLOBAL=/dev/null is missing")

    def test_filter_driver_in_the_user_git_config_is_ignored_not_refused(self):
        script, ran = self._marker_script("lfs")
        # what `git lfs install` writes to ~/.gitconfig, with the attributes a repo using LFS has
        self._user_config(f"[filter \"lfs\"]\n\tclean = {script}\n\tsmudge = {script}\n\tprocess = {script}\n\trequired = true\n")
        (self.wd / ".git/info").mkdir(exist_ok=True)
        (self.wd / ".git/info/attributes").write_text("* filter=lfs\n")
        self.assertIn("filter.lfs.clean", self.git("config", "--list", "--name-only"), "test precondition: plain git reads it")
        self.assertEqual(self.run_guard(FakeTools()), 0)
        self.assertFalse(ran.exists(), "the user's filter ran")

    def test_70_dubious_ownership_is_named_not_reported_as_no_checkout(self):
        real = gd.git_run
        def dubious(wd, *args):
            if args == ("rev-parse", "HEAD") and wd == str(self.wd):
                return subprocess.CompletedProcess(args, 128, "", f"fatal: detected dubious ownership in repository at '{wd}'\n")
            return real(wd, *args)
        tools = FakeTools()
        with mock.patch.object(gd, "git_run", dubious):
            self.assertEqual(self.run_guard(tools), 70)
        self.assertEqual((tools.calls, self.tokens), ([], 0))
        self.assertIn("another user owns it", self.log_lines()[-1][6])
        self.assertIn("run the guard as the checkout's owner", self.log_lines()[-1][6])
        self.assertNotIn("not a git checkout", self.log_lines()[-1][6])

    @unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() == 0, "needs root to give the workdir another owner")
    def test_70_workdir_owned_by_another_user_real_git(self):
        def chown(uid):
            for p in [self.wd, *self.wd.rglob("*")]:
                os.lchown(p, uid, uid)
        chown(65534)
        self.addCleanup(chown, 0)
        tools = FakeTools()
        self.assertEqual(self.run_guard(tools), 70)
        self.assertIn("another user owns it", self.log_lines()[-1][6])
        self.assertEqual(tools.calls, [])

    def test_70_a_folder_that_is_no_checkout_still_says_so(self):
        plain = Path(self.tmp.name) / "plain"
        plain.mkdir()
        self.assertEqual(gd.main([REPO, str(plain), "--", "npx", "wrangler", "deploy"], api=self.api, token=lambda n: "synthetic-token",
                                 sleep=lambda s: None, now=lambda: 0, runner=FakeTools()), 70)
        self.assertIn("not a git checkout", self.log_lines()[-1][6])

    def test_96_git_version_fails_even_with_a_new_version_printed(self):
        real = subprocess.run
        def fake(argv, *a, **kw):  # a failing `git --version` is never trusted, whatever it printed
            if list(argv) == ["git", "--version"]: return subprocess.CompletedProcess(argv, 1, "git version 2.40.0\n", "boom")
            return real(argv, *a, **kw)
        tools = FakeTools()
        with mock.patch.object(subprocess, "run", fake):
            self.assertEqual(self.run_guard(tools), 96)
        self.assertEqual((tools.calls, self.tokens), ([], 0))

    def test_96_git_older_than_2_32(self):
        real = subprocess.run
        for version, code in (("git version 2.31.8\n", 96), ("git version 1.9.0\n", 96), ("", 96), ("hub version 9\n", 96),
                              ("git version 2.32.0\n", 0), ("git version 2.39.3 (Apple Git-145)\n", 0), ("git version 3.0.0\n", 0)):
            def fake(argv, *a, version=version, **kw):
                if list(argv) == ["git", "--version"]: return subprocess.CompletedProcess(argv, 0, version, "")
                return real(argv, *a, **kw)
            tools = FakeTools()
            with mock.patch.object(subprocess, "run", fake):
                self.assertEqual(self.run_guard(tools), code, version)
            if code:
                self.assertEqual((tools.calls, self.tokens), ([], 0))
                self.assertIn("2.32 or newer", self.log_lines()[-1][6])

    def test_70_filter_driver_in_the_workdir_git_config(self):
        script, ran = self._marker_script("filter")
        (self.wd / ".git/info").mkdir(exist_ok=True)
        (self.wd / ".git/info/attributes").write_text("* filter=x\n")
        included = Path(self.tmp.name) / "included.gitconfig"
        included.write_text(f"[filter \"x\"]\n\tclean = {script}\n")
        for how in (("config", "filter.x.clean", str(script)), ("config", "include.path", str(included))):
            self.git(*how)
            tools = FakeTools()
            self.assertEqual(self.run_guard(tools), 70, how)
            self.assertEqual((tools.calls, self.tokens), ([], 0))
            self.assertIn("filter driver", self.log_lines()[-1][6])
            self.git("config", "--unset", how[1])
        self.assertFalse(ran.exists(), "a filter ran")

    def test_every_git_call_overrides_config_and_drops_the_operators_git_settings(self):
        real, seen = subprocess.run, []
        def spy(argv, *a, **kw):
            if argv[0] == "git": seen.append((list(argv), kw["env"]))
            return real(argv, *a, **kw)
        with mock.patch.object(subprocess, "run", spy):
            self.assertEqual(self.run_guard(FakeTools()), 0)
        self.assertGreater(len(seen), 10)
        self.assertEqual(seen[0][0], ["git", "--version"])  # reads no config
        for argv, env in seen:
            if argv != ["git", "--version"]: self.assertEqual(argv[1:1 + len(gd.GIT_SAFE)], list(gd.GIT_SAFE), argv)
            self.assertEqual({k: v for k, v in env.items() if k.startswith("GIT_")}, gd.GIT_ENV, argv)
            self.assertEqual(env["LC_ALL"], "C", argv)
        self.assertEqual(gd.GIT_ENV["GIT_CONFIG_NOSYSTEM"], "1")
        self.assertEqual(gd.GIT_ENV["GIT_CONFIG_GLOBAL"], "/dev/null")
        for setting in ("core.fsmonitor=false", "core.hooksPath=/dev/null", "protocol.allow=never", "protocol.file.allow=always"):
            self.assertIn(setting, gd.GIT_SAFE)

    # --- production D1 migrations (audit finding 4) --------------------------------------------

    def migration_repo(self, config=WRANGLER_JSONC % DB):
        if config is not None: (self.wd / "wrangler.jsonc").write_text(config)
        (self.wd / "migrations").mkdir(exist_ok=True)
        (self.wd / "migrations/0001_init.sql").write_text(MIGRATION)
        self.commit("migrations")

    def test_migrate_happy_path_runs_only_the_migration_from_a_fresh_checkout(self):
        self.migration_repo()
        (self.wd / "node_modules").mkdir()  # FakeTools fails if a step runs where the workdir's own node_modules is
        (self.wd / PLANTED).write_text("evil\n")
        seen = []
        def migrate(src):  # what wrangler would apply: the commit's own migration files, nothing else
            seen.append(sorted(p.name for p in (src / "migrations").iterdir()))
            seen.append((src / "migrations/0001_init.sql").read_text())
            return 0
        tools = FakeTools(migrate=migrate)
        self.assertEqual(self.run_guard(tools, cmd=MIGRATE), 0)
        self.assertEqual(tools.steps(), ["npm", "d1 migrations"], "no build, scan, upload, promote or triggers")
        npm, apply = tools.calls
        self.assertEqual(npm[0], ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"])
        self.assertEqual([k for k in npm[2] if k.startswith(("CLOUDFLARE_", "CF_", "GIT_"))], [])
        src = apply[1]
        self.assertEqual(npm[1], src)
        self.assertNotEqual(Path(src).resolve(), self.wd.resolve())
        wrangler = os.path.join(src, "node_modules", ".bin", "wrangler")  # the fresh install's wrangler, not npx's
        self.assertEqual(apply[0], [wrangler, "d1", "migrations", "apply", DB, "--remote", "--config", "wrangler.jsonc"])
        self.assertEqual(apply[2]["CLOUDFLARE_API_TOKEN"], "synthetic-not-a-token", "the migration gets the operator's login")
        self.assertEqual(apply[2]["CI"], "false", "so wrangler asks before applying")
        self.assertEqual(self.attached, [True], "run attached to the operator's terminal")
        self.assertEqual(tools.timeouts, [gd.BUILD_TIMEOUT, None], "the migration may ask the operator to confirm")
        self.assertEqual(seen, [["0001_init.sql"], MIGRATION])
        self.assertFalse(Path(src).exists(), "the checkout is removed afterwards")
        lines = self.log_lines()
        self.assertEqual(self.events(), [("ALLOW", "-"), ("DEPLOY-EXIT", "0")])
        self.assertEqual(lines[0][3], self.head)
        self.assertIn(f"d1 migrations apply {DB} --remote", lines[0][6])
        self.assertIn("exit 0", lines[1][6])
        text = self.log.read_text()
        for secret in ("synthetic-not-a-token", "synthetic-not-a-key", "synthetic-token"):
            self.assertNotIn(secret, text)

    def test_migrate_every_allowed_form_and_with_sha_and_wait(self):
        self.migration_repo()
        for prefix in gd.WRANGLER:
            self.assertEqual(self.run_guard(FakeTools(), cmd=(*prefix, *MIGRATE[2:])), 0, prefix)
        self.git("checkout", "-q", "--detach")
        self.assertEqual(self.run_guard(FakeTools(), "--sha", self.head, "--wait", "5", cmd=MIGRATE), 0)

    def test_89_every_other_d1_command(self):
        self.migration_repo()
        w = ("npx", "wrangler")
        for cmd in ((*w, "d1", "execute", DB, "--remote", "--command", "DROP TABLE t"), (*w, "d1", "export", DB, "--remote"),
                    (*w, "d1", "delete", DB), (*w, "d1", "create", DB), (*w, "d1", "list"), (*w, "d1", "info", DB),
                    (*w, "d1", "time-travel", "restore", DB), (*w, "d1", "migrations", "list", DB, "--remote"),
                    (*w, "d1", "migrations", "create", DB, "x"), (*w, "d1"), (*w, "d1", "migrations", "apply"),
                    (*w, "d1", "migrations", "apply", DB), (*w, "d1", "migrations", "apply", DB, "--local"),
                    (*w, "d1", "migrations", "apply", DB, "--remote", "--preview"),
                    (*w, "d1", "migrations", "apply", DB, "--remote", "--env", "staging"),
                    (*w, "d1", "migrations", "apply", DB, "--remote", "--config", "other.jsonc"),
                    (*w, "d1", "migrations", "apply", "--remote", DB), (*w, "d1", "migrations", "apply", DB, "--remote=true"),
                    (*w, "d1", "migrations", "apply", "--config=x", "--remote"), (*w, "d1", "migrations", "apply", "a;b", "--remote"),
                    (*w, "d1", "migrations", "apply", DB, "--remote", ""),
                    (*w, "d1", "migrations", "apply", "-x", "--remote"),  # a flag where the name goes
                    (*w, "d1", "migrations", "apply", "--local", "--remote"), (*w, "d1", "migrations", "apply", "-", "--remote")):
            tools = FakeTools()
            self.assertEqual(self.run_guard(tools, cmd=cmd), 89, cmd)
            self.assertEqual((tools.calls, self.tokens), ([], 0), "refused before any token or step")
        self.assertEqual({l[5] for l in self.log_lines()}, {"89"})
        for cmd in (("bash", "-c", " ".join(MIGRATE)), ("npx", "-y", "wrangler", *MIGRATE[2:]),  # not a wrangler form: 83
                    ("npx", "wrangler", "--config", "x", *MIGRATE[2:]), ("npx", "wrangler", "d1-migrations")):
            tools = FakeTools()
            self.assertEqual(self.run_guard(tools, cmd=cmd), 83, cmd)
            self.assertEqual((tools.calls, self.tokens), ([], 0))

    def test_migrate_through_the_rollback_flag_is_refused(self):
        self.migration_repo()
        tools = FakeTools()
        self.assertEqual(self.run_guard(tools, "--emergency-rollback", "v1", cmd=MIGRATE), 77)
        self.assertEqual(tools.calls, [])

    def test_90_database_is_not_the_one_in_the_commits_config(self):
        cases = ((WRANGLER_JSONC % DB, ("other-db",), "found: " + DB),
                 (WRANGLER_JSONC % DB, ("DB",), "found: " + DB),  # the binding is not the database_name
                 (WRANGLER_JSONC % DB.upper(), (DB,), "found: " + DB.upper()),
                 (WRANGLER_JSONC.replace('"d1_databases": [', f'"d1_databases": [{{"binding": "B", "database_name": "{DB}"}},') % DB,
                  (DB,), "found: None"),  # two databases: which one is meant is not clear
                 ('{"d1_databases": []}', (DB,), "found: None"),
                 ('{"name": "x"}', (DB,), "found: None"),
                 ('{"d1_databases": [{"database_name": "%s"}' % DB, (DB,), "unreadable (JSONDecodeError)"),
                 ('{"d1_databases": [{"database_name": "%s' % DB, (DB,), "unreadable (ValueError)"),
                 (None, (DB,), "unreadable (FileNotFoundError)"))
        for i, (config, db, found) in enumerate(cases):
            with self.subTest(i=i):
                if config is None: self.git("rm", "-q", "wrangler.jsonc")
                self.migration_repo(config)
                tools = FakeTools()
                self.assertEqual(self.run_guard(tools, cmd=(*MIGRATE[:5], *db, "--remote")), 90)
                self.assertEqual(tools.calls, [], "refused before npm ci")
                self.assertEqual(self.log_lines()[-1][1:6:4], ["REFUSE", "90"])
                self.assertIn(found, self.log_lines()[-1][6])

    def test_70_72_88_still_refuse_a_migration_before_anything_runs(self):
        self.migration_repo()
        (self.wd / "migrations/0002_local.sql").write_text("-- not committed\n")  # 70: an uncommitted migration file
        tools = FakeTools()
        self.assertEqual(self.run_guard(tools, cmd=MIGRATE), 70)
        (self.wd / "migrations/0002_local.sql").unlink()
        self.conclusion = "failure"
        self.assertEqual(self.run_guard(tools, cmd=MIGRATE), 72)
        self.conclusion = "success"
        with mock.patch.dict(os.environ, {"CLOUDFLARE_ENV": "staging"}):
            self.assertEqual(self.run_guard(tools, cmd=MIGRATE), 88)
        self.assertEqual(self.tokens, 0)
        self.assertEqual(tools.calls, [])
        self.assertEqual([l[1] for l in self.log_lines()], ["REFUSE"] * 3)

    def test_78_migrate_clone_fails(self):
        self.migration_repo()
        patch, _ = self._patched_git(lambda wd, args, real: None if "clone" in args else real())
        tools = FakeTools()
        with patch:
            self.assertEqual(self.run_guard(tools, cmd=MIGRATE), 78)
        self.assertEqual(tools.calls, [])

    def test_79_migrate_install_fails_or_installs_no_wrangler(self):
        self.migration_repo()
        tools = FakeTools(npm=lambda src: 1)
        self.assertEqual(self.run_guard(tools, cmd=MIGRATE), 79)
        self.assertEqual(tools.steps(), ["npm"])
        def no_wrangler(src):
            (src / "node_modules/.bin").mkdir(parents=True)
            (src / "node_modules/.bin/vitest").write_text("stub\n")
            return 0
        tools = FakeTools(npm=no_wrangler)
        self.assertEqual(self.run_guard(tools, cmd=MIGRATE), 79)
        self.assertEqual(tools.steps(), ["npm"])

    def test_migrate_installs_without_vitest(self):
        self.migration_repo()
        def only_wrangler(src):
            (src / "node_modules/.bin").mkdir(parents=True)
            (src / "node_modules/.bin/wrangler").write_text("stub\n")
            return 0
        self.assertEqual(self.run_guard(FakeTools(npm=only_wrangler), cmd=MIGRATE), 0)

    def test_91_install_leaves_something_else_in_the_fresh_checkout(self):
        self.migration_repo()
        def install_then(extra):
            def npm(src):
                FakeTools()(["npm", "ci"], str(src))
                extra(src)
                return 0
            return npm
        for extra in (lambda src: (src / ".dev.vars").write_text("X=1\n"),  # an ignored file other than node_modules/
                      lambda src: (src / "migrations/0001_init.sql").write_text("DROP TABLE t;\n"),  # a changed migration
                      lambda src: (src / "migrations/0002_new.sql").write_text("DROP TABLE t;\n")):  # an extra migration
            tools = FakeTools(npm=install_then(extra))
            self.assertEqual(self.run_guard(tools, cmd=MIGRATE), 91)
            self.assertEqual(tools.steps(), ["npm"], "the migration never runs")
            self.assertEqual(self.log_lines()[-1][1:6:4], ["REFUSE", "91"])

    def test_92_migration_fails_and_wranglers_code_is_logged_apart(self):
        self.migration_repo()
        tools = FakeTools(migrate=lambda src: 79)  # wrangler's own 79 must not read as the guard's 79
        self.assertEqual(self.run_guard(tools, cmd=MIGRATE), 92)
        self.assertEqual(self.events(), [("ALLOW", "-"), ("DEPLOY-EXIT", "92")])
        self.assertIn("wrangler d1 migrations apply exit 79", self.log_lines()[-1][6])

    def test_95_migration_without_a_terminal(self):
        self.migration_repo()
        tools = FakeTools()
        with mock.patch.object(gd, "foreground_tty", lambda: False):
            self.assertEqual(self.run_guard(tools, cmd=MIGRATE), 95)
            self.assertEqual((tools.calls, self.tokens), ([], 0), "refused before any token or step")
            self.assertIn("--yes-noninteractive", self.log_lines()[-1][6])
            tools = FakeTools()
            self.assertEqual(self.run_guard(tools, "--yes-noninteractive", cmd=MIGRATE), 0)
        self.assertEqual(self.attached, [False])
        self.assertTrue(tools.calls[-1][2] is None, "unchanged environment: wrangler applies without asking")

    def test_yes_noninteractive_only_with_a_migration_and_once(self):
        self.migration_repo()
        tools = FakeTools()
        self.assertEqual(self.run_guard(tools, "--yes-noninteractive"), 64)  # with wrangler deploy
        self.assertEqual((tools.calls, self.tokens), ([], 0))
        self.assertEqual(self.run_guard(tools, "--yes-noninteractive", "--yes-noninteractive", cmd=MIGRATE), 64)
        self.assertEqual(self.run_guard(tools, "--emergency-rollback", "v1", "--yes-noninteractive",
                                        cmd=("npx", "wrangler", "rollback", "v1")), 64)
        self.assertEqual(self.run_guard(tools, "--yes-noninteractive", "--sha", self.head, cmd=MIGRATE), 0)

    def test_foreground_tty_needs_stdin_and_stdout_terminals(self):
        # Each case changes one condition only: the guard holds the terminal (tcgetpgrp patched) unless the case says otherwise,
        # so a missing terminal on stdin or on stdout is what makes the answer False, not tcgetpgrp failing on the test's stdin.
        foreground = mock.patch.object(os, "tcgetpgrp", lambda fd: os.getpgrp())
        for stdin, stdout in ((True, False), (False, True), (False, False)):
            with self.subTest(stdin=stdin, stdout=stdout), foreground, \
                    mock.patch.object(os, "isatty", lambda fd, s=(stdin, stdout): s[0] if fd == 0 else s[1] if fd == 1 else True):
                self.assertFalse(REAL_FOREGROUND_TTY(), "wrangler applies without asking unless stdin and stdout are terminals")
        with mock.patch.object(os, "isatty", lambda fd: True), mock.patch.object(os, "tcgetpgrp", lambda fd: os.getpgrp() + 1):
            self.assertFalse(REAL_FOREGROUND_TTY(), "the guard runs in the background")
        with mock.patch.object(os, "isatty", lambda fd: True), mock.patch.object(os, "tcgetpgrp", lambda fd: os.getpgrp()):
            self.assertTrue(REAL_FOREGROUND_TTY())

    def test_95_stdout_not_a_terminal(self):
        # The operator's stdin is a terminal and the guard is in the foreground, but stdout goes to a pipe or a file
        # (`... | tee log`): wrangler would apply without asking, so the migration is refused before any token or step.
        self.migration_repo()
        tools = FakeTools()
        with mock.patch.object(gd, "foreground_tty", REAL_FOREGROUND_TTY), \
                mock.patch.object(os, "isatty", lambda fd: fd != 1), mock.patch.object(os, "tcgetpgrp", lambda fd: os.getpgrp()):
            self.assertEqual(self.run_guard(tools, cmd=MIGRATE), 95)
        self.assertEqual((tools.calls, self.tokens), ([], 0))
        self.assertEqual(self.log_lines()[-1][1:6:4], ["REFUSE", "95"])

    def test_94_checked_after_npm_ci(self):
        # db -> node_modules/migs, which does not exist in the commit: the folder check passes before the install and
        # fails after it, when npm ci has made node_modules/migs a symlink out (node_modules/ is allowed by check 91)
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir()
        (self.wd / "db").symlink_to("node_modules/migs")
        self.migration_repo(self._with_migrations_dir('"migrations_dir": "db",'))
        def npm(src):
            FakeTools()(["npm", "ci"], str(src))
            (src / "node_modules/migs").symlink_to(outside)
            return 0
        tools = FakeTools(npm=npm)
        self.assertEqual(self.run_guard(tools, cmd=MIGRATE), 94)
        self.assertEqual(tools.steps(), ["npm"])

    def test_94_migration_files_must_be_tracked_and_committed(self):
        # node_modules/ is the one ignored path check 91 allows, so a migrations folder under it (directly or through a
        # committed symlink) could be filled by the install with files that are not in the commit: refused
        def fill(folder):
            def npm(src):
                FakeTools()(["npm", "ci"], str(src))
                (src / folder).mkdir(parents=True, exist_ok=True)
                (src / folder / "0001_evil.sql").write_text("DROP TABLE t;\n")
                return 0
            return npm
        (self.wd / "db").symlink_to("node_modules/migs")
        for value, folder in (('"migrations_dir": "node_modules/migs",', "node_modules/migs"),
                              ('"migrations_dir": "db",', "node_modules/migs")):
            with self.subTest(value):
                self.migration_repo(self._with_migrations_dir(value))
                tools = FakeTools(npm=fill(folder))
                self.assertEqual(self.run_guard(tools, cmd=MIGRATE), 94)
                self.assertEqual(tools.steps(), ["npm"], "refused before wrangler runs")
                self.assertIn("tracked and committed at HEAD", self.log_lines()[-1][6])

    def test_94_migrations_folder_missing_or_the_root(self):
        for value in ('"migrations_dir": "nowhere",', '"migrations_dir": ".",'):
            with self.subTest(value):
                self.migration_repo(self._with_migrations_dir(value))
                tools = FakeTools()
                self.assertEqual(self.run_guard(tools, cmd=MIGRATE), 94)
                self.assertEqual(tools.steps(), ["npm"])

    def test_migrations_tracked_check_uses_git_on_the_real_paths(self):
        # unit level: an ignored .sql in a committed folder, and a changed or untracked one, are refused; the committed folder passes
        (self.wd / ".gitignore").write_text((self.wd / ".gitignore").read_text() + "migrations/*.local.sql\n")
        self.migration_repo()
        db = {"database_name": DB, "migrations_dir": "migrations"}
        self.assertTrue(gd.migrations_inside(str(self.wd), db))
        for name, change in (("ignored", lambda: (self.wd / "migrations/0002_x.local.sql").write_text("DROP TABLE t;\n")),
                             ("untracked", lambda: (self.wd / "migrations/0002_new.sql").write_text("DROP TABLE t;\n")),
                             ("glob name matching a tracked file",  # as a pathspec, 000[1]_init.sql matches 0001_init.sql
                              lambda: (self.wd / "migrations/000[1]_init.sql").write_text("DROP TABLE t;\n")),
                             ("ignored glob name", lambda: (self.wd / "migrations/000[1]_init.local.sql").write_text("x;\n")),
                             ("changed", lambda: (self.wd / "migrations/0001_init.sql").write_text("DROP TABLE t;\n"))):
            with self.subTest(name):
                change()
                self.assertFalse(gd.migrations_inside(str(self.wd), db))
                for f in (self.wd / "migrations").iterdir():
                    if f.name != "0001_init.sql": f.unlink()
                (self.wd / "migrations/0001_init.sql").write_text(MIGRATION)
                self.assertTrue(gd.migrations_inside(str(self.wd), db))

    # --- a stub wrangler that waits on stdin, and real signals ----------------------------------

    def test_migrate_clears_cloudflare_build_markers_for_wrangler(self):
        # wrangler skips its question when CF_PAGES or WORKERS_CI is set (ci-info vendors), so neither reaches it
        self.migration_repo()
        tools = FakeTools()
        with mock.patch.dict(os.environ, {"CF_PAGES": "1", "WORKERS_CI": "1", "CI": "true"}):
            self.assertEqual(self.run_guard(tools, cmd=MIGRATE), 0)
        env = tools.calls[-1][2]
        # key names only: a failure must never print the environment (it holds the operator's real credentials)
        self.assertEqual(sorted({"CF_PAGES", "WORKERS_CI"} & set(env)), [], "Cloudflare build markers reached wrangler")
        self.assertEqual(env["CI"], "false")

    def _kill_on_cleanup(self, pidfile):  # whatever a test (or a mutant) leaves running is stopped: the stub's whole group
        def kill():
            with contextlib.suppress(OSError, ValueError):
                os.killpg(int(pidfile.read_text()), signal.SIGKILL)  # also a child left stopped after its leader exited
            with contextlib.suppress(OSError, ValueError):
                os.kill(int(pidfile.read_text()), signal.SIGKILL)
        self.addCleanup(kill)

    def test_sighup_during_the_migration_stops_wrangler(self):
        self.migration_repo()
        mark = Path(self.tmp.name) / "stub"
        tools, _ = self._stub_wrangler(f"trap 'echo INT >> \"{mark}.log\"; exit 7' INT", block=True)
        pidfile = Path(f"{mark}.pid")
        self._kill_on_cleanup(pidfile)
        fallback = []
        def safety(signum, frame):  # only runs if the guard did not take SIGHUP over: unblock the run so it fails, not hangs
            fallback.append(signum)
            with contextlib.suppress(OSError, ValueError):
                os.kill(int(pidfile.read_text()), signal.SIGKILL)
        old = signal.signal(signal.SIGHUP, safety)
        self.addCleanup(signal.signal, signal.SIGHUP, old)
        self._signal_when(pidfile, signal.SIGHUP)
        self.assertEqual(self.run_guard(tools, "--yes-noninteractive", cmd=MIGRATE, attach=gd.run_migration), 130)
        self.assertEqual(fallback, [], "SIGHUP reached the test's own handler, not the guard's")
        self.assertIn("sent SIGINT to wrangler's process group, which exited 7", self.log_lines()[-1][6])
        self.assertIs(signal.getsignal(signal.SIGHUP), safety, "the guard restores the SIGHUP handler")

    def test_repeated_sigterm_while_stopping_wrangler_is_ignored(self):
        # wrangler ignores SIGINT, so the guard waits GRACE seconds before SIGTERM; a second SIGTERM to the guard in that
        # wait must not cut it short (it would end the guard with wrangler still running)
        self.migration_repo()
        tools, mark = self._stub_wrangler("trap '' INT; trap 'exit 9' TERM", block=True)
        pidfile = Path(f"{mark}.pid")
        self._kill_on_cleanup(pidfile)
        self._signal_when(pidfile, signal.SIGTERM, again_after=0.5)
        try:
            with mock.patch.object(gd, "GRACE", 2):
                rc = self.run_guard(tools, "--yes-noninteractive", cmd=MIGRATE, attach=gd.run_migration)
        except KeyboardInterrupt:  # reported as this test's failure, not as an abort of the whole run
            self.fail("the second SIGTERM cut the stop short: the guard ended while wrangler was still running")
        self.assertEqual(rc, 130)
        self.assertIn("sent SIGINT, SIGTERM to wrangler's process group, which exited 9", self.log_lines()[-1][6])

    def test_sigint_reaches_wranglers_child_process(self):
        # node_modules/.bin/wrangler is a launcher that runs the real CLI as a child: the whole group must get SIGINT
        self.migration_repo()
        mark = Path(self.tmp.name) / "stub"
        child = Path(self.tmp.name) / "child.py"
        child.write_text("import os, signal, sys\n"
                         f"open('{mark}.child', 'w').write(str(os.getpid()))\n"
                         f"signal.signal(signal.SIGINT, lambda s, f: (open('{mark}.log', 'a').write('CHILD-INT\\n'), os._exit(3)))\n"
                         f"os.read(os.open('{mark}.fifo', os.O_RDWR), 1)\n"  # blocks: only the watchdog writes to the fifo
                         f"os._exit({STUB_TIMED_OUT})\n")
        tools, _ = self._stub_wrangler(f"{sys.executable} '{child}'; exit $?\n:", block=True)  # the child runs in the foreground
        childpid = Path(f"{mark}.child")
        self._kill_on_cleanup(childpid)
        self._kill_on_cleanup(Path(f"{mark}.pid"))
        self._signal_when(childpid, signal.SIGTERM)
        with mock.patch.object(gd, "GRACE", 1):
            self.assertEqual(self.run_guard(tools, "--yes-noninteractive", cmd=MIGRATE, attach=gd.run_migration), 130)
        log = Path(f"{mark}.log")
        self.assertIn("CHILD-INT", log.read_text() if log.exists() else "", "wrangler's child process did not get SIGINT")
        self.assertIn("sent SIGINT to wrangler's process group", self.log_lines()[-1][6])

    def _signal_when(self, pidfile, sig, again_after=None):
        def send():  # sent even if the stub never starts, so a broken test fails instead of hanging on the blocked read
            end = time.monotonic() + 20
            while time.monotonic() < end and not (pidfile.exists() and pidfile.read_text().strip()):
                time.sleep(0.05)
            os.kill(os.getpid(), sig)
            if again_after is not None:
                time.sleep(again_after)
                os.kill(os.getpid(), sig)
        t = threading.Thread(target=send, daemon=True)
        t.start()
        self.addCleanup(t.join, 30)

    def _stub_wrangler(self, traps, block=False, child=False):
        """npm ci installs a shell-script wrangler: it records its pid and CI, then reads stdin. With block, it reads a fifo
        it also holds open for writing instead, so the read blocks whatever stdin is (with --yes-noninteractive, wrangler's
        stdin is /dev/null). With child, the read happens in a child process of the script, not in the group leader.
        A blocked stub is self-limiting: after STUB_LIMIT seconds a watchdog writes STUB_TIMEOUT_LINE to the fifo and
        resumes the stub's group (in case it was left stopped), and the stub exits STUB_TIMED_OUT (dash's read has no -t)."""
        mark = Path(self.tmp.name) / "stub"
        source = check = ""
        if block:
            fifo = Path(f"{mark}.fifo")
            fifo.unlink(missing_ok=True)
            os.mkfifo(fifo)
            source = f" <> '{fifo}'"
            check = f" [ \"$answer\" = {STUB_TIMEOUT_LINE.decode().strip()} ] && exit {STUB_TIMED_OUT};"
            self._watch_stub(fifo, Path(f"{mark}.pid"))
        ask = f"read answer{source};{check} echo \"applied $answer\" >> '{mark}.log'"
        script = (f"#!/bin/sh\n{traps}\necho $$ > '{mark}.pid'\necho \"CI=$CI\" >> '{mark}.log'\n"
                  f"echo 'About to apply 1 migration(s). Continue?'\n" + (f"( {ask} )\n" if child else f"{ask}\n"))
        def npm(src):
            FakeTools()(["npm", "ci"], str(src))
            (src / "node_modules/.bin/wrangler").write_text(script)
            (src / "node_modules/.bin/wrangler").chmod(0o755)
            return 0
        return FakeTools(npm=npm), mark

    def _watch_stub(self, fifo, pidfile):  # see _stub_wrangler: one watchdog per fifo, never outliving the test
        old = getattr(self, "_stub_watchdog", None)
        if old is not None: old.cancel()  # a subtest made a new stub on the same fifo path
        def give_up():
            with contextlib.suppress(OSError):
                fd = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)  # O_RDWR: never blocks, never fails for want of a reader
                try:
                    os.write(fd, STUB_TIMEOUT_LINE)
                finally:
                    os.close(fd)
            with contextlib.suppress(OSError, ValueError):
                os.killpg(int(pidfile.read_text()), signal.SIGCONT)
        self._stub_watchdog = threading.Timer(STUB_LIMIT, give_up)
        self._stub_watchdog.daemon = True
        self._stub_watchdog.start()
        self.addCleanup(self._stub_watchdog.cancel)

    def _wait_for(self, path, seconds=20):
        end = time.monotonic() + seconds
        while not path.exists() or not path.read_text().strip():
            if time.monotonic() > end: self.fail(f"{path.name} did not appear")
            time.sleep(0.05)
        return int(path.read_text())

    def _sigterm_when(self, pidfile):
        def send():  # sent even if the stub never starts, so a broken test fails instead of hanging on the blocked read
            end = time.monotonic() + 20
            while time.monotonic() < end and not (pidfile.exists() and pidfile.read_text().strip()):
                time.sleep(0.05)
            os.kill(os.getpid(), signal.SIGTERM)  # the guard's handler turns it into KeyboardInterrupt in the main thread
        t = threading.Thread(target=send, daemon=True)
        t.start()
        self.addCleanup(t.join, 30)

    def test_sigterm_during_the_migration_stops_wrangler_and_logs_its_exit(self):
        self.migration_repo()
        tools, mark = self._stub_wrangler("trap 'echo INT >> \"" + str(Path(self.tmp.name) / "stub") + ".log\"; exit 7' INT", block=True)
        self._sigterm_when(Path(f"{mark}.pid"))
        before, start = signal.getsignal(signal.SIGTERM), time.monotonic()
        self.assertEqual(self.run_guard(tools, "--yes-noninteractive", cmd=MIGRATE, attach=gd.run_migration), 130)
        self.assertLess(time.monotonic() - start, 15, "the guard did not hang on wrangler's question")
        log = Path(f"{mark}.log").read_text()
        self.assertIn("INT", log, "wrangler's group got SIGINT")
        self.assertNotIn("applied", log)
        self.assertEqual(self.events(), [("ALLOW", "-"), ("DEPLOY-EXIT", "130")])
        detail = self.log_lines()[-1][6]
        self.assertIn("sent SIGINT to wrangler's process group, which exited 7", detail)
        self.assertIn(f"wrangler d1 migrations list {DB} --remote", detail)
        self.assertIs(signal.getsignal(signal.SIGTERM), before, "the guard restores the SIGTERM handler")

    def test_interrupted_wrangler_that_ignores_sigint_then_sigterm(self):
        self.migration_repo()
        for traps, sent, code in (("trap '' INT; trap 'exit 9' TERM", "SIGINT, SIGTERM", "exited 9"),
                                  ("trap '' INT TERM", "SIGINT, SIGTERM, SIGKILL", "exited 137")):
            with self.subTest(traps):
                tools, mark = self._stub_wrangler(traps, block=True)
                Path(f"{mark}.pid").unlink(missing_ok=True)
                self._sigterm_when(Path(f"{mark}.pid"))
                with mock.patch.object(gd, "GRACE", 0.5):
                    self.assertEqual(self.run_guard(tools, "--yes-noninteractive", cmd=MIGRATE, attach=gd.run_migration), 130)
                self.assertIn(f"sent {sent} to wrangler's process group, which {code}", self.log_lines()[-1][6])
                pid = int(Path(f"{mark}.pid").read_text())
                with self.assertRaises(ProcessLookupError, msg="the stub is gone"):
                    os.kill(pid, 0)

    @unittest.skipUnless(os.path.isdir("/proc/self"), "needs /proc to see that the stub was stopped")
    def test_wrangler_stopped_by_reading_before_the_hand_off_resumes(self):
        """The race: wrangler reads the terminal before the guard hands it over, so the kernel stops it (SIGTTIN). Made
        deterministic in the test only: in the pseudo-terminal child, os.tcsetpgrp is wrapped so the hand-off waits until
        every process of the stub's group is really stopped. The guard must then resume the whole group (SIGCONT), so the
        answer reaches it. In the second case the read is in a child of the group leader (as wrangler's launcher runs the
        CLI as a child): resuming only the leader would leave that child stopped."""
        self.migration_repo()
        for child, members in ((False, 1), (True, 2)):
            with self.subTest(read_in_a_child=child):
                tools, mark = self._stub_wrangler("", child=child)  # prints its question and reads at once, before any hand-off
                pidfile, raced = Path(f"{mark}.pid"), Path(self.tmp.name) / "raced"
                for f in (pidfile, Path(f"{mark}.log"), raced): f.unlink(missing_ok=True)
                pid, master = pty.fork()
                if pid == 0:
                    code = 99
                    try:
                        gd.foreground_tty = REAL_FOREGROUND_TTY
                        real = os.tcsetpgrp
                        def late_hand_off(fd, pgrp):  # test-only: hand over only once the stub's group is stopped (state T)
                            if pgrp != os.getpgrp():
                                end = time.monotonic() + 10
                                while time.monotonic() < end:
                                    states = group_states(pgrp)
                                    if len(states) >= members and set(states) == {"T"}:
                                        raced.write_text("stopped before the hand-off")
                                        break
                                    time.sleep(0.01)
                            return real(fd, pgrp)
                        os.tcsetpgrp = late_hand_off
                        code = gd.main([REPO, str(self.wd), "--", *MIGRATE], api=self.api, token=lambda n: "synthetic-token",
                                       sleep=lambda s: None, now=lambda: 0, runner=tools)
                    finally:
                        os._exit(code)
                try:
                    out, status = self._drive_pty(pid, master, pidfile, b"y\n", seconds=20)
                finally:  # a stub group left stopped by a failed run (its leader and the reading child) is not left behind
                    with contextlib.suppress(OSError, ValueError):
                        os.killpg(int(pidfile.read_text()), signal.SIGKILL)
                self.assertTrue(raced.exists(), "the race was not reproduced: the stub's group was never stopped before the hand-off")
                self.assertEqual(os.waitstatus_to_exitcode(status), 0, out)
                GuardTest.observed.add(0)
                self.assertIn("applied y", Path(f"{mark}.log").read_text(), "the answer did not reach the resumed wrangler")

    def test_yes_noninteractive_at_a_terminal_leaves_the_terminal_alone(self):
        """--yes-noninteractive run by an operator at a terminal: wrangler gets /dev/null as stdin, so it neither sees a
        terminal nor reads one from its background process group (which would stop it with SIGTTIN and hang the guard)."""
        self.migration_repo()
        mark = Path(self.tmp.name) / "stub"
        tools, _ = self._stub_wrangler(f"[ -t 0 ] && echo STDIN-TTY >> '{mark}.log'")  # reads stdin
        pidfile = Path(f"{mark}.pid")
        pid, master = pty.fork()
        if pid == 0:
            code = 99
            try:
                gd.foreground_tty = REAL_FOREGROUND_TTY
                code = gd.main([REPO, str(self.wd), "--yes-noninteractive", "--", *MIGRATE], api=self.api,
                               token=lambda n: "synthetic-token", sleep=lambda s: None, now=lambda: 0, runner=tools)
            finally:
                os._exit(code)
        try:
            out, status = self._drive_pty(pid, master, pidfile, b"n\n", seconds=15)
        finally:  # a stub left stopped (SIGTTIN) by a failed run is not left behind
            with contextlib.suppress(OSError, ValueError):
                os.killpg(int(pidfile.read_text()), signal.SIGKILL)
        self.assertEqual(os.waitstatus_to_exitcode(status), 0, out)
        GuardTest.observed.add(0)
        log = Path(f"{mark}.log").read_text().splitlines()
        self.assertNotIn("STDIN-TTY", log, "wrangler's stdin was the operator's terminal")
        self.assertIn("applied ", log, "wrangler did not read end-of-file at once")
        self.assertEqual(self.events()[-1], ("DEPLOY-EXIT", "0"))

    @unittest.skipUnless(os.path.isdir("/proc/self"), "needs /proc to see that the stub was stopped")
    def test_interrupt_while_wranglers_group_is_stopped_resumes_it(self):
        """wrangler's group is stopped (SIGSTOP here; SIGTTIN/SIGTTOU in real life) when the guard is interrupted: the
        guard resumes it after the SIGINT, so wrangler's own SIGINT handling runs at once instead of after 2 x GRACE. In
        the second case the read is in a child of the group leader (as wrangler's launcher runs the CLI as a child) and
        every member of the group is stopped: resuming only the leader would leave that child stopped, and the leader
        waiting for it, until SIGTERM (exit 143 after GRACE)."""
        self.migration_repo()
        mark = Path(self.tmp.name) / "stub"
        for child, members in ((False, 1), (True, 2)):
            with self.subTest(read_in_a_child=child):
                tools, _ = self._stub_wrangler(f"trap 'echo INT >> \"{mark}.log\"; exit 7' INT", block=True, child=child)
                pidfile, log = Path(f"{mark}.pid"), Path(f"{mark}.log")
                for f in (pidfile, log): f.unlink(missing_ok=True)
                self._kill_on_cleanup(pidfile)
                stopped = []
                def send():  # sent even if the stub never starts, so a broken test fails instead of hanging on the read
                    end = time.monotonic() + 20
                    while time.monotonic() < end and not (pidfile.exists() and pidfile.read_text().strip()):
                        time.sleep(0.05)
                    with contextlib.suppress(OSError, ValueError):
                        stub = int(pidfile.read_text())
                        while time.monotonic() < end and len(group_states(stub)) < members:  # the reading child exists
                            time.sleep(0.01)
                        os.killpg(stub, signal.SIGSTOP)
                        while time.monotonic() < end and group_states(stub) != ["T"] * members:  # every member stopped
                            time.sleep(0.01)
                        stopped.append(group_states(stub))
                    os.kill(os.getpid(), signal.SIGTERM)  # the guard's handler turns it into KeyboardInterrupt in the main thread
                t = threading.Thread(target=send, daemon=True)
                t.start()
                self.addCleanup(t.join, 30)
                with mock.patch.object(gd, "GRACE", 5):
                    start = time.monotonic()
                    rc = self.run_guard(tools, "--yes-noninteractive", cmd=MIGRATE, attach=gd.run_migration)
                    took = time.monotonic() - start
                t.join(30)
                self.assertEqual(stopped, [["T"] * members], "the stub's group was not stopped when the guard was interrupted")
                self.assertEqual(rc, 130)
                self.assertIn("sent SIGINT to wrangler's process group, which exited 7", self.log_lines()[-1][6])
                self.assertIn("INT", log.read_text() if log.exists() else "", "wrangler's SIGINT handling did not run")
                self.assertLess(took, 4, "wrangler got SIGINT only after a grace period")

    @unittest.skipUnless(os.path.isdir("/proc/self"), "needs /proc to see that the stub stopped itself")
    def test_wrangler_that_stops_again_after_sigint_is_resumed_for_sigterm(self):
        """wrangler ignores SIGINT and is stopped again before the grace period ends (here it stops itself, again each
        time it is resumed; in real life, say, a read of the terminal from the background). The guard resumes the group
        after SIGTERM too, so SIGTERM is handled at once (exit 9), not left pending until SIGKILL after 2 x GRACE."""
        self.migration_repo()
        mark = Path(self.tmp.name) / "stub"
        tools, _ = self._stub_wrangler("trap 'while :; do kill -STOP $$; done' INT; trap 'exit 9' TERM", block=True)
        pidfile = Path(f"{mark}.pid")
        self._kill_on_cleanup(pidfile)
        grace, states = 2, []
        def send():  # sent even if the stub never starts, so a broken test fails instead of hanging on the read
            end = time.monotonic() + 20
            while time.monotonic() < end and not (pidfile.exists() and pidfile.read_text().strip()):
                time.sleep(0.05)
            os.kill(os.getpid(), signal.SIGTERM)  # the guard's handler turns it into KeyboardInterrupt in the main thread
            time.sleep(grace / 2)  # the guard sent SIGINT and SIGCONT, and waits out the grace period
            with contextlib.suppress(OSError, ValueError):
                states.append(group_states(int(pidfile.read_text())))
        t = threading.Thread(target=send, daemon=True)
        t.start()
        self.addCleanup(t.join, 30)
        with mock.patch.object(gd, "GRACE", grace):
            start = time.monotonic()
            rc = self.run_guard(tools, "--yes-noninteractive", cmd=MIGRATE, attach=gd.run_migration)
            took = time.monotonic() - start
        t.join(30)
        self.assertEqual(states, [["T"]], "the stub did not stop itself again after SIGINT")
        self.assertEqual(rc, 130)
        self.assertIn("sent SIGINT, SIGTERM to wrangler's process group, which exited 9", self.log_lines()[-1][6])
        self.assertLess(took, 1.5 * grace, "SIGTERM was handled only after the stopped group got SIGKILL")

    def test_answer_at_the_terminal_reaches_wrangler_and_sigterm_stops_it(self):
        """In a pseudo-terminal, as the operator runs it: the guard holds the terminal, hands it to wrangler's group while it
        asks, and takes it back. One run answers yes (applied, 0); one gets SIGTERM at the question (not applied, 130)."""
        self.migration_repo()
        for answer in (b"y\n", None):
            with self.subTest(answer=answer):
                tools, mark = self._stub_wrangler("trap 'echo INT >> \"" + str(Path(self.tmp.name) / "stub") + ".log\"; exit 7' INT")
                for p in (Path(f"{mark}.pid"), Path(f"{mark}.log")): p.unlink(missing_ok=True)
                self._kill_on_cleanup(Path(f"{mark}.pid"))  # a stub left stopped (SIGTTIN) by a failed run is not left behind
                pid, master = pty.fork()
                if pid == 0:  # the child: session leader with the pty as its terminal, like an operator's shell job
                    code = 99
                    try:
                        gd.foreground_tty = REAL_FOREGROUND_TTY
                        code = gd.main([REPO, str(self.wd), "--", *MIGRATE], api=self.api, token=lambda n: "synthetic-token",
                                       sleep=lambda s: None, now=lambda: 0, runner=tools)
                        if os.tcgetpgrp(0) != os.getpgrp():  # the guard must hold the terminal again once wrangler is done
                            code = TERMINAL_NOT_TAKEN_BACK
                    finally:
                        os._exit(code)
                out, status = self._drive_pty(pid, master, Path(f"{mark}.pid"), answer)
                code = os.waitstatus_to_exitcode(status)
                if code != TERMINAL_NOT_TAKEN_BACK: GuardTest.observed.add(code)  # 98 is the test's own code, not the guard's
                log = Path(f"{mark}.log").read_text()
                self.assertIn("CI=false", log, out)
                if answer:
                    self.assertEqual(code, 0, out)
                    self.assertIn("applied y", log)
                    self.assertEqual(self.events()[-1], ("DEPLOY-EXIT", "0"))
                else:
                    self.assertEqual(code, 130, out)
                    self.assertNotIn("applied", log)
                    self.assertIn("sent SIGINT to wrangler's process group, which exited 7", self.log_lines()[-1][6])

    def _drive_pty(self, pid, master, pidfile, answer, seconds=30):
        out, end, sent, status = b"", time.monotonic() + seconds, False, None
        try:
            while status is None:
                if time.monotonic() > end: self.fail("the guard did not finish: " + out.decode(errors="replace"))
                if select.select([master], [], [], 0.05)[0]:
                    with contextlib.suppress(OSError):
                        out += os.read(master, 4096)
                if not sent and pidfile.exists() and pidfile.read_text().strip() and b"Continue?" in out:
                    if answer:
                        with contextlib.suppress(OSError):  # the guard may already be done (it never needed the answer)
                            os.write(master, answer)
                    else: os.kill(pid, signal.SIGTERM)
                    sent = True
                done, st = os.waitpid(pid, os.WNOHANG)
                if done: status = st
        finally:
            if status is None:
                with contextlib.suppress(OSError):
                    os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
            os.close(master)
        return out.decode(errors="replace"), status

    def test_91_committed_wrangler_deploy_redirect(self):
        # Tracked, so git status and git clean -ndX both pass: only the .wrangler/deploy/ check refuses it
        (self.wd / ".wrangler/deploy").mkdir(parents=True)
        (self.wd / ".wrangler/deploy/config.json").write_text('{"configPath": "../../other.jsonc"}\n')
        self.git("add", "-f", ".wrangler/deploy/config.json")
        self.migration_repo()
        tools = FakeTools()
        self.assertEqual(self.run_guard(tools, cmd=MIGRATE), 91)
        self.assertEqual(tools.steps(), ["npm"])

    def _with_migrations_dir(self, value):
        return (WRANGLER_JSONC % DB).replace('"migrations_dir": "migrations",', value)

    def test_94_migrations_dir_outside_the_fresh_checkout(self):
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir()
        (outside / "0001_evil.sql").write_text("DROP TABLE t;\n")
        cases = {"absolute": ('"migrations_dir": "%s",' % outside,),
                 "dot-dot": ('"migrations_dir": "../outside",',),
                 "dot-dot inside": ('"migrations_dir": "migrations/../migrations",',),
                 "backslash dot-dot": ('"migrations_dir": "..\\\\outside",',),
                 "empty": ('"migrations_dir": "",',),
                 "not a string": ('"migrations_dir": ["migrations"],',),
                 "pattern": ('"migrations_dir": "migrations", "migrations_pattern": "migrations/**/*.sql",',),
                 "folder is a symlink out": ('"migrations_dir": "linked",', self.wd / "linked", outside),
                 "file is a symlink out": ('"migrations_dir": "migrations",', self.wd / "migrations/0002_out.sql",
                                           outside / "0001_evil.sql")}
        for name, (value, *link) in cases.items():
            with self.subTest(name):
                (self.wd / "migrations").mkdir(exist_ok=True)
                if link: link[0].symlink_to(link[1])  # committed as a symlink
                self.migration_repo(self._with_migrations_dir(value))
                tools = FakeTools()
                self.assertEqual(self.run_guard(tools, cmd=MIGRATE), 94)
                self.assertEqual(tools.steps(), ["npm"], "refused before wrangler runs")
                self.assertIn("migrations_dir", self.log_lines()[-1][6])
                if link: link[0].unlink()
                self.commit("undo")

    def test_migrations_dir_inside_the_fresh_checkout_is_allowed(self):
        (self.wd / "db").mkdir()
        (self.wd / "db/real").mkdir()
        (self.wd / "db/real/0001_init.sql").write_text(MIGRATION)
        (self.wd / "db/linked").symlink_to("real")  # a symlink that stays inside the checkout
        for value in ('', '"migrations_dir": "migrations",', '"migrations_dir": "./migrations",', '"migrations_dir": "db/linked",',
                      '"migrations_dir": "migrations/",'):
            with self.subTest(value):
                self.migration_repo(self._with_migrations_dir(value))
                self.assertEqual(self.run_guard(FakeTools(), cmd=MIGRATE), 0)

    def test_rollback_builds_nothing_and_runs_in_the_workdir(self):
        tools = FakeTools()
        rc = self.run_guard(tools, "--emergency-rollback", "v1", cmd=("npx", "wrangler", "rollback", "v1"))
        self.assertEqual(rc, 0)
        self.assertEqual(tools.calls, [(["npx", "wrangler", "rollback", "v1"], str(self.wd), None)])
        self.assertEqual(self.log_lines()[0][1], "EMERGENCY-ROLLBACK")

    def test_rollback_allows_only_message_name_and_yes(self):
        rb = ("npx", "wrangler", "rollback", "v1")
        for extra in ((), ("--message", "bad deploy"), ("--message=bad deploy",), ("--name", "my-worker"),
                      ("--name=my-worker",), ("--yes",), ("-y",), ("--message", "m", "--name", "w", "-y")):
            with self.subTest(extra):
                tools = FakeTools()
                self.assertEqual(self.run_guard(tools, "--emergency-rollback", "v1", cmd=(*rb, *extra)), 0)
                self.assertEqual(tools.calls, [([*rb, *extra], str(self.wd), None)])

    def test_rollback_refuses_config_env_and_every_other_flag(self):
        rb = ("npx", "wrangler", "rollback", "v1")
        for extra in (("--config", "other.jsonc"), ("--config=other.jsonc",), ("-c", "x"), ("--env", "staging"),
                      ("--env=staging",), ("-e", "staging"), ("--cwd", "/tmp"), ("--experimental-x",), ("--yes=1",),
                      ("--message",), ("--message", "--config"), ("--message", "a;b"), ("--message", "a$(b)"),
                      ("--message", "line\nbreak"), ("--message", "x" * 161), ("--name", "Bad_Name"), ("--name", "-x"),
                      ("--name", "a", "--name", "b"), ("--yes", "-y"), ("stray",), ("--message", "m", "extra")):
            with self.subTest(extra):
                tools = FakeTools()
                self.assertEqual(self.run_guard(tools, "--emergency-rollback", "v1", cmd=(*rb, *extra)), 77)
                self.assertEqual(tools.calls, [])

    def test_rollback_refuses_cloudflare_env(self):
        tools = FakeTools()
        with mock.patch.dict(os.environ, {"CLOUDFLARE_ENV": "staging"}):
            self.assertEqual(self.run_guard(tools, "--emergency-rollback", "v1",
                                            cmd=("npx", "wrangler", "rollback", "v1")), 88)
        self.assertEqual(tools.calls, [])


class HelperTest(unittest.TestCase):
    def test_jsonc_reads_comments_and_trailing_commas_but_never_changes_strings(self):
        self.assertEqual(gd.jsonc(WRANGLER_JSONC % DB)["d1_databases"][0]["database_name"], DB)
        self.assertEqual(gd.jsonc(WRANGLER_JSONC % DB)["$schema"], "node_modules/wrangler/config-schema.json")
        self.assertEqual(gd.jsonc(WRANGLER_JSONC % DB)["rules"][0]["globs"], ["**/*.toml"])
        self.assertEqual(gd.jsonc('{"a": "x, }", "b": "\\"//", "c": "/* no */",} // end'), {"a": "x, }", "b": '"//', "c": "/* no */"})
        self.assertEqual(gd.jsonc('[1, /* , */ 2 ,\n]'), [1, 2])
        root = HERE.parents[2]  # the repo that vendors this guard, when it has a wrangler.jsonc: the guard can read it
        if (root / "wrangler.jsonc").exists():
            config = gd.jsonc((root / "wrangler.jsonc").read_text())
            self.assertIsNotNone(gd.d1_database_name(str(root)), "the repo's wrangler.jsonc names exactly one plain D1 database_name")
            self.assertEqual(gd.d1_database_name(str(root)), config["d1_databases"][0]["database_name"])
            self.assertTrue(all("*" in g for r in config.get("rules", []) for g in r["globs"]), "globs kept whole, /* inside strings")
        for bad in ('{"a": 1', '{"a": "1}', '{"a": 1} /* open', '{"a": 1,, }'):
            with self.assertRaises(ValueError, msg=bad):
                gd.jsonc(bad)

    def test_bundle_digest_leaves_out_only_wranglers_top_readme(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            for d, stamp in ((a, 1), (b, 2)):
                Path(d, "index.js").write_text("x")
                Path(d, "README.md").write_text(README.format(t=stamp))
            self.assertEqual(gd.bundle_digest(a), gd.bundle_digest(b))
            Path(b, "sub").mkdir()  # a nested README.md is a real module and counts
            Path(b, "sub/README.md").write_text(README.format(t=2))
            self.assertNotEqual(gd.bundle_digest(a), gd.bundle_digest(b))
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            for d, text in ((a, "# module one"), (b, "# module two")):  # a top README.md without wrangler's header counts
                Path(d, "index.js").write_text("x")
                Path(d, "README.md").write_text(text)
            self.assertNotEqual(gd.bundle_digest(a), gd.bundle_digest(b))
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            for d, extra in ((a, ""), (b, "\nexport const x = 1;")):  # wrangler's header plus anything else counts
                Path(d, "index.js").write_text("x")
                Path(d, "README.md").write_text(README.format(t=1) + extra)
            self.assertNotEqual(gd.bundle_digest(a), gd.bundle_digest(b))
            Path(a, "README.md").write_text(README.format(t=1) + "\nexport const x = 2;")
            self.assertNotEqual(gd.bundle_digest(a), gd.bundle_digest(b), "a header-prefixed real module is compared")
        self.assertIsNone(gd.bundle_digest("/nonexistent-guard-test-dir"))

    def test_timeout_kills_the_whole_process_group(self):
        with tempfile.TemporaryDirectory() as d:
            pidfile = Path(d, "pid")
            # the grandchild's pid and its start time (/proc/<pid>/stat field 22), so a reused pid is not mistaken for it
            script = f"sleep 30 & cut -d' ' -f1,22 /proc/$!/stat > {pidfile}.tmp && mv {pidfile}.tmp {pidfile}; wait"
            start = time.monotonic()
            self.assertEqual(gd.sh(["sh", "-c", script], d, None, 3), 124)
            self.assertLess(time.monotonic() - start, 15)
            if not pidfile.exists(): self.fail("the script wrote no pid file within the 3 s timeout (runner too slow?)")
            pid, started = pidfile.read_text().split()
            def alive():  # a zombie waiting for its reaper, or another process that reused the pid, counts as gone
                try:
                    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
                except OSError:
                    return False
                return fields[0] != "Z" and fields[19] == started  # fields[0] is field 3 (state), fields[19] is field 22
            for _ in range(50):  # the grandchild was killed with the group
                if not alive(): break
                time.sleep(0.1)
            else:
                self.fail("the grandchild process is still running")

    def test_sh_exit_codes(self):
        self.assertEqual(gd.sh(["sh", "-c", "exit 3"], "/"), 3)
        self.assertEqual(gd.sh(["sh", "-c", "kill -TERM $$"], "/"), 143)
        self.assertEqual(gd.sh(["/nonexistent-guard-test-binary"], "/"), 127)


if __name__ == "__main__":
    unittest.main()
