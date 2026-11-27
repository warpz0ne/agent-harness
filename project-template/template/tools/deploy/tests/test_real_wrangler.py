"""The deploy guard's own build / move-aside / upload / compare sequence against REAL wrangler output.

It runs the guard's build_artifact and deploy_steps on a fresh clone of this checkout's HEAD: the guard's
own dry-run build (`wrangler deploy --dry-run --outdir dist`, relative, in the clone), its bundle scan and
check 82, then its move of the scanned build to dist-scanned/ and its `wrangler versions upload --outdir dist`,
here with --dry-run added. Nothing is uploaded and nothing needs credentials: every wrangler step runs with the
guard's build environment (no CLOUDFLARE_* / CF_* / GIT_*, WRANGLER_SEND_METRICS=false). `versions deploy` and
`triggers deploy` are never run. The guard must reach code 0, so a wrangler change that breaks digest equality
fails CI instead of a production deploy (for example: wrangler writes the --outdir name into index.js.map's
"sourceRoot", so building and uploading with different --outdir names breaks digest equality).

Only `npm ci` is replaced: the clone gets a hard-linked copy of this checkout's node_modules (the guard runs
`npm ci --ignore-scripts`, which needs the registry). Needs `npm ci` first. Skipped when wrangler is not
installed, unless GUARD_REAL_WRANGLER=1 (as in CI), where that is a failure."""
import importlib.util
import json
import os
import shutil
import tempfile
import types
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
spec = importlib.util.spec_from_file_location("guarded_deploy", HERE.parent / "guarded_deploy.py")
gd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gd)
VERSION = "0b1e2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"  # synthetic: a dry run reports no real version id
CACHES = shutil.ignore_patterns(".cache", ".vite", ".vitest")  # never hard-link a cache file a run may rewrite in place


def link_or_copy(a, b):
    try:
        os.link(a, b)
    except OSError:
        shutil.copy2(a, b)


class RealWranglerSequenceTest(unittest.TestCase):
    def setUp(self):
        if not (ROOT / "node_modules/.bin/wrangler").exists():
            if os.environ.get("GUARD_REAL_WRANGLER") == "1": self.fail("wrangler is not installed (run npm ci first)")
            self.skipTest("wrangler is not installed (run npm ci); set GUARD_REAL_WRANGLER=1 to make this a failure")
        had = (ROOT / ".wrangler").exists()
        self.addCleanup(lambda: had or shutil.rmtree(ROOT / ".wrangler", ignore_errors=True))  # the developer's checkout
        tmp = tempfile.mkdtemp(prefix="guard-real-wrangler-")
        self.addCleanup(shutil.rmtree, tmp, True)  # the clone, its .wrangler/, dist/ and dist-scanned/
        self.tmp, self.src, self.calls = tmp, os.path.join(tmp, "src"), []

    def runner(self, argv, cwd, env=None, timeout=None):
        self.calls.append(list(argv))
        self.assertEqual(cwd, self.src, "every step runs in the fresh clone")
        if argv[:2] == ["npm", "ci"]:
            shutil.copytree(ROOT / "node_modules", Path(cwd, "node_modules"), symlinks=True, ignore=CACHES,
                            copy_function=link_or_copy)
            return 0
        tool, args = Path(argv[0]).name, list(argv[1:])
        if tool == "vitest":  # the guard's bundle scan, with the guard's own build environment
            return gd.sh(argv, cwd, env, timeout)
        self.assertEqual(tool, "wrangler", argv)
        if args[:2] == ["deploy", "--dry-run"]:  # the guard's scanned build
            self.assertEqual(args, ["deploy", "--dry-run", *gd.CONFIG, "--outdir", gd.BUILD_OUT])
            self.assertEqual([k for k in env if k.startswith(("CLOUDFLARE_", "CF_"))], [])
            return gd.sh(argv, cwd, env, timeout)
        if args[:2] == ["versions", "upload"]:  # the guard's upload, as a dry run without credentials
            self.assertEqual(args, ["versions", "upload", *gd.CONFIG, "--outdir", gd.DEPLOY_OUT])
            self.assertFalse(os.path.lexists(os.path.join(cwd, gd.BUILD_OUT)), "the scanned build was moved aside")
            self.assertTrue(os.path.isfile(os.path.join(self.tmp, gd.SCANNED, "index.js")))
            dry = gd.build_env(WRANGLER_OUTPUT_FILE_PATH=os.path.join(self.tmp, "dry-run-output.ndjson"))
            rc = gd.sh([*argv, "--dry-run"], cwd, dry, timeout)
            with open(env["WRANGLER_OUTPUT_FILE_PATH"], "a") as f:  # the guard's output file: one synthetic version
                f.write(json.dumps({"type": "version-upload", "version_id": VERSION}) + "\n")
            return rc
        if args[:2] in (["versions", "deploy"], ["triggers", "deploy"]):
            return 0  # never run: they would move traffic
        raise AssertionError(f"unexpected step {argv}")

    def test_guard_sequence_with_real_wrangler_reaches_promote(self):
        o = types.SimpleNamespace(wd=str(ROOT))
        sha = gd.git(str(ROOT), "rev-parse", "HEAD")
        digest = gd.build_artifact(o, sha, "-", self.src, self.runner)  # clone, build, scan, check 82; raises Refuse
        self.assertRegex(digest or "", r"^[0-9a-f]{64}$")
        logged = []
        code, detail = gd.deploy_steps(o, sha, "-", self.tmp, self.src, digest, self.runner,
                                       lambda *f: logged.append(f), lambda code, detail, say=None: (code, detail), ["start"])
        self.assertEqual(logged, [], f"no BUNDLE-MISMATCH: {logged}")
        self.assertEqual(code, 0, detail)
        steps = [" ".join(Path(c[0]).name.split() + c[1:3]) for c in self.calls]
        self.assertEqual(steps, ["npm ci --ignore-scripts", "wrangler deploy --dry-run", "vitest run " + gd.SCAN_TEST,
                                 "wrangler versions upload", "wrangler versions deploy", "wrangler triggers deploy"])

        def files(d):
            return {os.path.relpath(os.path.join(r, f), d): Path(r, f).read_bytes() for r, _, fs in os.walk(d) for f in fs}
        a, b = files(os.path.join(self.tmp, gd.SCANNED)), files(os.path.join(self.src, gd.DEPLOY_OUT))
        self.assertIn("index.js.map", a, "the source map (with its sourceRoot) is part of the comparison")
        differ = sorted(p for p in a.keys() | b.keys() if a.get(p) != b.get(p))
        self.assertLessEqual(set(differ), {"README.md"}, "only wrangler's generated README (a timestamp) may differ")


if __name__ == "__main__":
    unittest.main()
