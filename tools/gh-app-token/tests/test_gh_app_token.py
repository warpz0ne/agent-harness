"""Offline tests for gh-app-token. All HTTP is mocked; nothing contacts GitHub."""
import base64, contextlib, datetime, importlib.machinery, importlib.util, io, json, os, shutil
import stat, subprocess, sys, tempfile, unittest, urllib.error
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

SCRIPT = Path(__file__).resolve().parent.parent / "gh-app-token"
sys.dont_write_bytecode = True  # no __pycache__ next to the script
_loader = importlib.machinery.SourceFileLoader("gh_app_token", str(SCRIPT))
_spec = importlib.util.spec_from_loader("gh_app_token", _loader)
gat = importlib.util.module_from_spec(_spec)
_loader.exec_module(gat)

# Test key: generated at runtime for these tests only, never written to the repo.
TEST_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PEM_PKCS1 = TEST_KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                   serialization.NoEncryption()).decode()
PEM_PKCS8 = TEST_KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                   serialization.NoEncryption()).decode()


def body_of(pem):
    return "".join(l for l in pem.splitlines() if not l.startswith("-----"))


BODIES = [body_of(PEM_PKCS1), body_of(PEM_PKCS8)]
NOW = 1_800_000_000
BASE = "https://api.test.invalid"
OWNER, REPO_A, REPO_B, REPO_C = "example-org", "repo-a", "repo-b", "repo-c"
INSTALLATION = {"id": 4242, "account": {"login": OWNER}, "repository_selection": "selected"}


def iso(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeGitHub:
    """Stands in for gat._request; records every call."""

    def __init__(self, ttl=3600, repo_404=False):
        self.calls, self.ttl, self.repo_404, self.n = [], ttl, repo_404, 0
        self.tokens, self.jwts = [], []

    def __call__(self, method, url, headers, body=None):
        self.calls.append((method, url, headers, body))
        assert url.startswith(BASE)
        path = url[len(BASE):]
        auth = headers["Authorization"].split(" ", 1)[1]
        if path == "/app":
            self.jwts.append(auth)
            return {"slug": "example-bot"}
        if path.startswith("/repos/"):
            self.jwts.append(auth)
            if self.repo_404:
                raise gat.Fail(f"GitHub API {method} {path}: HTTP 404 Not Found", code=2)
            return INSTALLATION
        if path.startswith("/users/"):
            self.jwts.append(auth)
            return INSTALLATION
        if path.endswith("/access_tokens"):
            self.jwts.append(auth)
            self.n += 1
            tok = f"ghs_testtoken{self.n:04d}abcdefghijklmnopqrstuvwxyz"
            self.tokens.append(tok)
            r = {"token": tok, "expires_at": iso(gat.time.time() + self.ttl),
                 "permissions": (body or {}).get("permissions") or {"contents": "write", "metadata": "read"},
                 "repository_selection": "selected"}
            if body and "repositories" in body:
                r["repositories"] = [{"full_name": f"{OWNER}/{x}"} for x in body["repositories"]]
            return r
        if path.startswith("/installation/repositories"):
            assert auth in self.tokens
            return {"total_count": 2, "repositories": [{"full_name": f"{OWNER}/{REPO_A}"},
                                                       {"full_name": f"{OWNER}/{REPO_B}"}]}
        raise AssertionError(f"unexpected {method} {path}")

    def posts(self):
        return [c for c in self.calls if c[0] == "POST"]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cache = os.path.join(self.tmp, "cache")
        # A config with the owner and repo, as a consuming setup would have it (they have no built-in default).
        self.cfg_path = os.path.join(self.tmp, "base.json")
        Path(self.cfg_path).write_text(json.dumps({"owner": OWNER, "repo": REPO_A}))
        env = {"GH_APP_PRIVATE_KEY": PEM_PKCS1, "GH_APP_ID": "Iv23testclientid", "GH_APP_TOKEN_CACHE_DIR": self.cache}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        for name, val in (("API", BASE), ("CONFIG", self.cfg_path)):
            p = mock.patch.object(gat, name, val)
            p.start()
            self.addCleanup(p.stop)
        gat._SECRETS.clear()
        self.fake = FakeGitHub()

    def run_main(self, *argv, fake=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(gat, "_request", fake or self.fake), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = gat.main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def assert_no_key(self, text):
        for body in BODIES:
            for i in range(len(body) - 20):
                if body[i:i + 20] in text:
                    self.fail("key material leaked into output")
        self.assertNotIn("Traceback", text)

    def assert_no_secrets(self, text, fake=None):
        fake = fake or self.fake
        self.assert_no_key(text)
        for s in fake.jwts:
            self.assertNotIn(s, text)
            self.assertNotIn(s.split(".")[2][:20], text)
        for t in fake.tokens:
            self.assertNotIn(t, text)


class TestNormalise(Base):
    def check_same(self, raw):
        pem = gat.normalize_key(raw)
        key = serialization.load_pem_private_key(pem, password=None)
        self.assertEqual(key.private_numbers(), TEST_KEY.private_numbers())
        return pem

    def test_variants_both_labels(self):
        for pem in (PEM_PKCS1, PEM_PKCS8):
            body = body_of(pem)
            label = "RSA PRIVATE KEY" if "RSA" in pem else "PRIVATE KEY"
            variants = {
                "spaces": pem.replace("\n", " "),
                "no_newlines": pem.replace("\n", ""),
                "all_whitespace_removed": "".join(pem.split()),
                "crlf": pem.replace("\n", "\r\n"),
                "junk_around": "  \t\n" + pem + "\n\n  ",
                "literal_backslash_n": pem.replace("\n", "\\n"),
            }
            for name, raw in variants.items():
                with self.subTest(label=label, variant=name):
                    out = self.check_same(raw).decode()
                    self.assertTrue(out.startswith(f"-----BEGIN {label}-----\n"))
                    self.assertTrue(out.endswith(f"-----END {label}-----\n"))
                    lines = out.splitlines()[1:-1]
                    self.assertTrue(all(len(l) == 64 for l in lines[:-1]))
                    self.assertEqual("".join(lines), body)

    def test_bad_inputs_fail_without_leaking(self):
        body = BODIES[0]
        bad = {
            "no_markers": body,
            "mismatched": f"-----BEGIN RSA PRIVATE KEY-----\n{body}\n-----END PRIVATE KEY-----\n",
            "bad_base64": PEM_PKCS1.replace(body[100:104], "!@#$"),
            "not_a_key": f"-----BEGIN RSA PRIVATE KEY-----\n{body[:400]}\n-----END RSA PRIVATE KEY-----\n",
        }
        for name, raw in bad.items():
            with self.subTest(name):
                with self.assertRaises(gat.Fail) as cm:
                    gat.load_key(gat.normalize_key(raw))
                self.assertIn("GH_APP_PRIVATE_KEY", str(cm.exception))
                self.assert_no_key(str(cm.exception))
                os.environ["GH_APP_PRIVATE_KEY"] = raw
                rc, out, err = self.run_main("print")
                self.assertNotEqual(rc, 0)
                self.assertEqual(out, "")
                self.assertIn("GH_APP_PRIVATE_KEY", err)
                self.assert_no_key(err)
        self.assertEqual(self.fake.calls, [])

    def test_missing_markers_message(self):
        with self.assertRaisesRegex(gat.Fail, "no BEGIN/END PRIVATE KEY markers found"):
            gat.normalize_key("hello")


class TestJWT(Base):
    def test_claims_and_signature(self):
        key = gat.load_key(gat.normalize_key(PEM_PKCS8))
        with mock.patch.object(gat.time, "time", return_value=NOW):
            jwt = gat.make_jwt(key, 123456)
        h, p, s = jwt.split(".")
        dec = lambda x: base64.urlsafe_b64decode(x + "=" * (-len(x) % 4))
        self.assertEqual(json.loads(dec(h)), {"alg": "RS256", "typ": "JWT"})
        self.assertEqual(json.loads(dec(p)), {"iat": NOW - 60, "exp": NOW + 540, "iss": "123456"})
        TEST_KEY.public_key().verify(dec(s), f"{h}.{p}".encode(), padding.PKCS1v15(), hashes.SHA256())


    @unittest.skipUnless(shutil.which("openssl"), "openssl not installed")
    def test_openssl_fallback(self):
        made = []
        real_mkstemp = tempfile.mkstemp
        def spy():
            fd, path = real_mkstemp()
            made.append((path, stat.S_IMODE(os.fstat(fd).st_mode)))
            return fd, path
        with mock.patch.object(gat, "serialization", None), mock.patch.object(gat.tempfile, "mkstemp", spy):
            key = gat.load_key(gat.normalize_key(PEM_PKCS8.replace("\n", " ")))
            h, p, s = gat.make_jwt(key, "1").split(".")
        sig = base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
        TEST_KEY.public_key().verify(sig, f"{h}.{p}".encode(), padding.PKCS1v15(), hashes.SHA256())
        self.assertEqual([m for _, m in made], [0o600])
        self.assertFalse(os.path.exists(made[0][0]))


class TestAPIFlow(Base):
    def test_repo_lookup_and_token_post(self):
        rc, out, err = self.run_main("print")
        self.assertEqual(rc, 0, err)
        (m1, u1, h1, b1), (m2, u2, h2, b2) = self.fake.calls
        self.assertEqual((m1, u1, b1), ("GET", f"{BASE}/repos/{OWNER}/{REPO_A}/installation", None))
        self.assertEqual((m2, u2, b2), ("POST", BASE + "/app/installations/4242/access_tokens", None))
        for h in (h1, h2):
            self.assertTrue(h["Authorization"].startswith("Bearer "))
            self.assertEqual(h["Accept"], "application/vnd.github+json")
            self.assertEqual(h["X-GitHub-Api-Version"], "2022-11-28")
            self.assertTrue(h["User-Agent"])

    def test_repo_flag_user_flag_and_404_fallback(self):
        self.run_main("print", "--repo", REPO_B)
        self.assertEqual(self.fake.calls[0][1], f"{BASE}/repos/{OWNER}/{REPO_B}/installation")
        fake = FakeGitHub()
        self.run_main("print", "--user", fake=fake)
        self.assertEqual(fake.calls[0][1], f"{BASE}/users/{OWNER}/installation")
        fake = FakeGitHub(repo_404=True)
        rc, out, err = self.run_main("print", "--repo", REPO_C, fake=fake)
        self.assertEqual(rc, 0, err)
        self.assertEqual([c[1] for c in fake.calls[:2]],
                         [f"{BASE}/repos/{OWNER}/{REPO_C}/installation", f"{BASE}/users/{OWNER}/installation"])

    def test_repos_and_permissions_body(self):
        rc, out, err = self.run_main("print", "--repos", f"{REPO_A},{REPO_B}",
                                     "--permissions", "contents=write,pull_requests=write")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.fake.posts()[0][3], {"repositories": [REPO_A, REPO_B],
                                                   "permissions": {"contents": "write", "pull_requests": "write"}})

    def test_config_file(self):
        del os.environ["GH_APP_ID"]
        cfg = os.path.join(self.tmp, "app.json")
        Path(cfg).write_text(json.dumps({"app_id": 99, "owner": "example-other", "repo": "proj"}))
        with mock.patch.object(gat, "CONFIG", cfg), mock.patch.object(gat.time, "time", return_value=NOW):
            rc, out, err = self.run_main("print")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.fake.calls[0][1], BASE + "/repos/example-other/proj/installation")
        payload = self.fake.jwts[0].split(".")[1]
        self.assertEqual(json.loads(base64.urlsafe_b64decode(payload + "==="))["iss"], "99")

    def test_owner_and_repo_flags_override_config(self):
        rc, out, err = self.run_main("print", "--owner", "example-other", "--repo", "proj")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.fake.calls[0][1], BASE + "/repos/example-other/proj/installation")

    def test_owner_and_repo_have_no_default(self):
        # No config file at all and no flags: a clear error, and no request is made.
        missing = os.path.join(self.tmp, "nope.json")
        with mock.patch.object(gat, "CONFIG", missing):
            rc, out, err = self.run_main("print")
            self.assertNotEqual(rc, 0)
            self.assertIn("owner is not set", err)
            self.assertEqual((out, self.fake.calls), ("", []))
            rc, out, err = self.run_main("print", "--owner", OWNER)
            self.assertNotEqual(rc, 0)
            self.assertIn("repo is not set", err)
            self.assertEqual(self.fake.calls, [])
            # With --user only the owner is needed.
            rc, out, err = self.run_main("print", "--owner", OWNER, "--user")
            self.assertEqual(rc, 0, err)
            self.assertEqual(self.fake.calls[0][1], f"{BASE}/users/{OWNER}/installation")
        Path(self.tmp, "norepo.json").write_text(json.dumps({"owner": OWNER}))
        with mock.patch.object(gat, "CONFIG", os.path.join(self.tmp, "norepo.json")):
            rc, out, err = self.run_main("print")
            self.assertNotEqual(rc, 0)
            self.assertIn("repo is not set", err)

    def test_default_config_path(self):
        with mock.patch.dict(os.environ, {"HOME": "/home/example-user"}):
            os.environ.pop("GH_APP_CONFIG", None)
            self.assertEqual(gat.default_config(), "/home/example-user/.config/gh-app/app.json")
            os.environ["GH_APP_CONFIG"] = "/elsewhere/app.json"
            self.assertEqual(gat.default_config(), "/elsewhere/app.json")

    def test_missing_app_id(self):
        del os.environ["GH_APP_ID"]
        rc, out, err = self.run_main("print")
        self.assertNotEqual(rc, 0)
        self.assertIn("GH_APP_ID", err)

    def test_http_error_message(self):
        hdrs = {"Authorization": "Bearer SECRETJWTVALUE.abc.def", "User-Agent": "x"}
        e = urllib.error.HTTPError("https://x/app", 401, "Unauthorized", {},
                                   io.BytesIO(b'{"message": "Bad credentials"}'))
        with mock.patch.object(gat.urllib.request, "urlopen", side_effect=e):
            with self.assertRaises(gat.Fail) as cm:
                gat._request("POST", BASE + "/app", hdrs, {"permissions": {"contents": "write"}})
        msg = str(cm.exception)
        self.assertIn("401", msg)
        self.assertIn("Bad credentials", msg)
        self.assertNotIn("SECRETJWTVALUE", msg)
        self.assertNotIn("contents", msg)


class TestCache(Base):
    def cache_files(self):
        return [f for f in os.listdir(self.cache) if f.endswith(".json")]

    def test_reuse_modes_and_refresh(self):
        rc, out1, _ = self.run_main("print")
        rc, out2, _ = self.run_main("print")
        self.assertEqual(out1, out2)
        self.assertEqual(len(self.fake.posts()), 1)
        self.assertEqual(stat.S_IMODE(os.stat(self.cache).st_mode), 0o700)
        (f,) = self.cache_files()
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.cache, f)).st_mode), 0o600)
        data = json.loads(Path(self.cache, f).read_text())
        self.assertEqual(data["installation_id"], 4242)
        self.assertIn("expires_at", data)

    def test_near_expiry_is_refreshed(self):
        for ttl in (299, 300):
            with self.subTest(ttl=ttl):
                fake = FakeGitHub(ttl=ttl)
                shutil.rmtree(self.cache, True)
                _, out1, _ = self.run_main("print", fake=fake)
                _, out2, _ = self.run_main("print", fake=fake)
                self.assertEqual(len(fake.posts()), 2)
                self.assertNotEqual(out1, out2)
        fake = FakeGitHub(ttl=3600)
        self.run_main("print", fake=fake)
        with mock.patch.object(gat.time, "time", return_value=gat.time.time() + 3600 - 299):
            self.run_main("print", fake=fake)
        self.assertEqual(len(fake.posts()), 2)

    def test_scopes_use_separate_entries(self):
        args = [(), ("--repos", REPO_A), ("--repos", f"{REPO_A},{REPO_B}"),
                ("--permissions", "contents=read"), ("--user",), ("--repo", REPO_B)]
        outs = {self.run_main("print", *a)[1] for a in args}
        self.assertEqual(len(outs), len(args))
        self.assertEqual(len(self.fake.posts()), len(args))
        self.assertEqual(len(self.cache_files()), len(args))
        self.run_main("print", "--repos", REPO_A)
        self.assertEqual(len(self.fake.posts()), len(args))
        os.environ["GH_APP_ID"] = "Iv23otherapp"
        self.run_main("print")
        self.assertEqual(len(self.fake.posts()), len(args) + 1)

    def test_insecure_cache_ignored(self):
        _, out1, _ = self.run_main("print")
        (f,) = self.cache_files()
        os.chmod(os.path.join(self.cache, f), 0o644)
        rc, out2, err = self.run_main("print")
        self.assertEqual(rc, 0)
        self.assertIn("insecure", err)
        self.assertEqual(len(self.fake.posts()), 2)
        self.assertNotEqual(out1, out2)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.cache, f)).st_mode), 0o600)

    def test_loose_dir_is_tightened(self):
        os.makedirs(self.cache, mode=0o755)
        os.chmod(self.cache, 0o755)
        self.run_main("print")
        self.assertEqual(stat.S_IMODE(os.stat(self.cache).st_mode), 0o700)


class TestNoSecretsInOutput(Base):
    def test_print_outputs_exactly_token(self):
        rc, out, err = self.run_main("print")
        self.assertEqual(rc, 0)
        self.assertEqual(out, self.fake.tokens[0] + "\n")
        self.assert_no_key(out + err)
        for j in self.fake.jwts:
            self.assertNotIn(j, out + err)

    def test_check(self):
        rc, out, err = self.run_main("check", "--permissions", "contents=write")
        self.assertEqual(rc, 0, err)
        for s in ("example-bot", "4242", OWNER, "selected", f"{OWNER}/{REPO_B}",
                  "contents=write", "expires_at"):
            self.assertIn(s, out)
        self.assert_no_secrets(out + err)
        rc, out, err = self.run_main("check", "--permissions", "contents=write")  # cached-token path
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(self.fake.posts()), 1)
        self.assertIn("contents=write", out)
        self.assert_no_secrets(out + err)

    def test_error_paths(self):
        def boom(method, url, headers, body=None):
            raise gat.Fail(f"GitHub API {method} x: HTTP 403 Forbidden", code=2)
        rc, out, err = self.run_main("check", fake=boom)
        self.assertEqual(rc, 2)
        self.assertIn("403", err)
        self.assertEqual(out, "")
        self.assert_no_key(out + err)

    def test_http_error_echo_is_redacted(self):
        # Goes through the real _request: urlopen raises HTTPError whose JSON body echoes key material.
        frag = BODIES[0][200:260]
        cases = {"glued": "Bad credentials abc" + frag + "xyz",
                 "escaped_pem": "Bad credentials " + PEM_PKCS1.replace("\n", "\\n"),
                 "repr_pem": "Bad credentials " + repr(PEM_PKCS1),
                 "real_newlines": "Bad credentials " + PEM_PKCS1,
                 "json_in_message": "Bad credentials " + json.dumps({"key": PEM_PKCS1})}
        for name, message in cases.items():
            body = json.dumps({"message": message}).encode()

            def urlopen(req, timeout=None):
                raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, io.BytesIO(body))
            gat._SECRETS.clear()
            out, err = io.StringIO(), io.StringIO()
            with self.subTest(name), mock.patch.object(gat.urllib.request, "urlopen", urlopen), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = gat.main(["print"])
            out, err = out.getvalue(), err.getvalue()
            self.assertEqual(rc, 2)
            self.assertEqual(out, "")
            self.assertIn("HTTP 403 Bad credentials", err)
            self.assertIn(f"/repos/{OWNER}/{REPO_A}/installation", err)
            self.assert_no_key(out + err)
            for i in range(len(PEM_PKCS1) - 16):  # also no 16-char slice of the PEM, in any form
                self.assertNotIn(PEM_PKCS1[i:i + 16], err)

    def test_scrub_keeps_normal_text(self):
        gat._SECRETS[:] = ["ghs_abcdefghijklmnopqrstuvwxyz0123456789"]
        msg = "GitHub API GET https://api.github.com/app: HTTP 401 A JSON web token could not be decoded"
        self.assertEqual(gat.scrub(msg), msg)
        self.assertEqual(gat.scrub("x" + "abcdefghijklmnopqrstuvwxyz" + "!"), "x[REDACTED]!")

    def test_unexpected_errors_print_only_type(self):
        cases = {"RuntimeError": RuntimeError("abc" + BODIES[0][200:260] + "xyz"),  # fragment glued to letters
                 "KeyError": KeyError(PEM_PKCS1)}  # repr escapes newlines as \\n
        for name, exc in cases.items():
            with self.subTest(name), mock.patch.object(gat, "load_config", side_effect=exc):
                rc, out, err = self.run_main("print")
            self.assertEqual(rc, 1)
            self.assertEqual((out, err), ("", f"gh-app-token: unexpected {name}\n"))
            self.assert_no_key(out + err)

    def test_jwt_scrubbed_from_unexpected_error(self):
        def leaky(method, url, headers, body=None):
            r = self.fake(method, url, headers, body)  # records the JWT first
            if url.endswith("/app"):
                raise KeyError(headers["Authorization"])
            return r
        rc, out, err = self.run_main("check", fake=leaky)
        self.assertEqual(rc, 1)
        self.assertEqual(len(self.fake.jwts), 1)
        self.assertEqual(err, "gh-app-token: unexpected KeyError\n")
        self.assert_no_secrets(out + err)

    def test_token_scrubbed_from_unexpected_error(self):
        def leaky(method, url, headers, body=None):
            r = self.fake(method, url, headers, body)  # checks the token was issued
            if "/installation/repositories" in url:
                raise ValueError("oops " + headers["Authorization"])
            return r
        rc, out, err = self.run_main("check", fake=leaky)
        self.assertEqual(rc, 1)
        self.assertEqual(len(self.fake.tokens), 1)
        self.assertTrue(self.fake.jwts)
        self.assertEqual(err, "gh-app-token: unexpected ValueError\n")
        self.assert_no_secrets(out + err)

    def test_missing_key(self):
        del os.environ["GH_APP_PRIVATE_KEY"]
        rc, out, err = self.run_main("print")
        self.assertNotEqual(rc, 0)
        self.assertIn("GH_APP_PRIVATE_KEY is not set", err)


CHILD = r"""
import json, os, shutil, subprocess, sys
info = {k: os.environ.get(k) for k in ("GH_TOKEN", "GITHUB_TOKEN", "GH_APP_PRIVATE_KEY")}
n = int(os.environ["GIT_CONFIG_COUNT"])
info["git_cfg"] = [(os.environ[f"GIT_CONFIG_KEY_{i}"], os.environ[f"GIT_CONFIG_VALUE_{i}"]) for i in range(n)]
if shutil.which("git"):
    r = subprocess.run(["git", "credential", "fill"], input="protocol=https\nhost=github.com\n\n",
                       capture_output=True, text=True)
    info["fill"] = r.stdout
json.dump(info, open(sys.argv[1], "w"))
sys.exit(int(sys.argv[2]))
"""


class TestExec(Base):
    def test_exec(self):
        child = os.path.join(self.tmp, "child.py")
        Path(child).write_text(CHILD)
        result = os.path.join(self.tmp, "result.json")
        home = os.path.join(self.tmp, "home")
        os.mkdir(home)
        env = {"HOME": home, "XDG_CONFIG_HOME": home, "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
               "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "user.name", "GIT_CONFIG_VALUE_0": "Tester"}
        with mock.patch.dict(os.environ, env):
            rc, out, err = self.run_main("exec", "--", sys.executable, child, result, "7")
        self.assertEqual(rc, 7, err)
        info = json.loads(Path(result).read_text())
        tok = self.fake.tokens[0]
        self.assertEqual(info["GH_TOKEN"], tok)
        self.assertEqual(info["GITHUB_TOKEN"], tok)
        self.assertIsNone(info["GH_APP_PRIVATE_KEY"])
        self.assertEqual(info["git_cfg"][0], ["user.name", "Tester"])
        self.assertEqual(info["git_cfg"][1], ["credential.https://github.com.helper", ""])
        self.assertEqual(info["git_cfg"][2][0], "credential.https://github.com.helper")
        self.assertNotIn(tok, info["git_cfg"][2][1])
        if shutil.which("git"):
            self.assertIn("username=x-access-token\n", info["fill"])
            self.assertIn(f"password={tok}\n", info["fill"])
        self.assertEqual(out, "")
        self.assert_no_secrets(out + err)

    def test_exec_exit_codes(self):
        rc, _, _ = self.run_main("exec", "--", sys.executable, "-c", "import sys; sys.exit(3)")
        self.assertEqual(rc, 3)
        rc, _, _ = self.run_main("exec", "--", sys.executable, "-c", "pass")
        self.assertEqual(rc, 0)
        rc, _, err = self.run_main("exec", "--", "/nonexistent/cmd-xyz")
        self.assertEqual(rc, 127)
        rc, _, err = self.run_main("exec")
        self.assertNotEqual(rc, 0)


class TestScript(unittest.TestCase):
    def test_executable_and_shebang(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK))
        self.assertEqual(SCRIPT.read_text().splitlines()[0], "#!/usr/bin/env python3")

    def test_bad_key_via_subprocess(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GH_")}
        env.update(GH_APP_PRIVATE_KEY=PEM_PKCS1.replace(BODIES[0][50:54], "****"), GH_APP_ID="1",
                   GH_API_URL=BASE, GH_APP_TOKEN_CACHE_DIR=tempfile.mkdtemp())
        r = subprocess.run([sys.executable, str(SCRIPT), "print"], env=env, capture_output=True, text=True)
        shutil.rmtree(env["GH_APP_TOKEN_CACHE_DIR"])
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")
        self.assertIn("not valid base64", r.stderr)
        self.assertNotIn("Traceback", r.stderr)


if __name__ == "__main__":
    unittest.main()
