#!/usr/bin/env python3
"""guarded-deploy: deploy only if main's ci-ok check is green at the exact commit, and only the bundle the guard
built and scanned itself in a fresh checkout of that commit; traffic moves only after the uploaded version matches it.
Production D1 migrations go through the same checks 1-3 and are applied from a fresh checkout of that commit. See README.md here."""
import contextlib, datetime, hashlib, json, os, re, shutil, signal, subprocess, sys, tempfile, termios, time, types, urllib.error, urllib.request

API = "https://api.github.com"
ACTIONS_APP_ID = 15368     # GitHub Actions; a ci-ok check made by any other app is ignored
POLL_SECONDS = 60          # how often --wait checks again
TIMEOUT = 15               # seconds per GitHub request
RETRY = (73, 74, 75)       # the only refusals --wait waits out
PERMS = "contents=read,checks=read,metadata=read"
BUILD_TIMEOUT = 1800       # seconds for each of npm ci, the dry-run build and the bundle scan
# Project setting: the bundle scan test that CI runs on the built bundle (vitest, reading the bundle path from BUNDLE_SCAN).
# The guard runs it again on its own build; a commit without this file is refused (81). Change it only by a reviewed PR.
SCAN_TEST = "tests/bundle.test.ts"
BUILD_OUT = "dist"          # --outdir of the scanned dry-run build, relative to the fresh checkout
# wrangler versions upload --outdir: the same name as the scanned build's, because wrangler writes the --outdir name into
# index.js.map ("sourceRoot"); the scanned build is first moved out of the checkout to SCANNED (in the guard's temp folder)
DEPLOY_OUT = BUILD_OUT
SCANNED = BUILD_OUT + "-scanned"
BUILD_IGNORED = {"node_modules/", BUILD_OUT + "/", ".wrangler/"}  # the only ignored paths a build may leave in the fresh checkout
CONFIG = ["--config", "wrangler.jsonc"]  # explicit, so wrangler never follows a .wrangler/deploy/config.json redirect
WRANGLER = (["wrangler"], ["npx", "wrangler"], ["npx", "--yes", "wrangler"])  # the only ways the operator may name wrangler
DEPLOY_FORMS = tuple(p + ["deploy"] for p in WRANGLER)
DB_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")  # a plain D1 database_name, never a flag
DEPLOY_TIMEOUT = 900        # seconds for each of wrangler versions upload, versions deploy and triggers deploy
GRACE = 10                  # seconds an interrupted migration gets after SIGINT, and again after SIGTERM, before SIGKILL
# The whole README.md that wrangler writes into --outdir (wrangler 4.156.0, buildWorker): only this exact text is left out of the digest
WRANGLER_README = re.compile(rb'This folder contains the built output assets for the worker "[^"\n]*" '
                             rb"generated at \d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z\.")
VERSION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")

class Refuse(Exception):
    def __init__(self, code, reason, sha="-", run="-"):
        self.code, self.reason, self.sha, self.run = code, reason, sha, run
class NoRedirect(urllib.request.HTTPRedirectHandler):
    redirect_request = lambda self, *a: None  # never send the token on to another address
def http_get(path, tok):  # the only kind of request ever made: GET
    req = urllib.request.Request(API + path, headers={"Authorization": "Bearer " + tok, "User-Agent": "guarded-deploy"})
    with urllib.request.build_opener(NoRedirect).open(req, timeout=TIMEOUT) as r:
        return json.loads(r.read())
def gh_token(name):  # read-only token for this one repo; its text is never printed or logged
    r = subprocess.run(["gh-app-token", "print", "--repos", name, "--permissions", PERMS], capture_output=True, text=True, timeout=60)
    if r.returncode or not r.stdout.strip(): raise Refuse(75, "cannot get a read-only GitHub token (gh-app-token failed)")
    return r.stdout.strip()
# On every git call: settings in a repo's own .git/config (or an included file) that would run a command or reach another
# address are overridden here; command-line -c wins over every config file. Filter drivers cannot be switched off this way,
# so check 1 refuses a workdir whose config defines any (filter.*).
GIT_SAFE = ("-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
            "-c", "protocol.allow=never", "-c", "protocol.file.allow=always")  # the only transport used: the local clone
# The operator's GIT_* settings are dropped (GIT_DIR, GIT_WORK_TREE, GIT_CONFIG_*, ...): git looks only at wd. Then neither the
# system (/etc/gitconfig, /etc/gitattributes) nor the user's config (~/.gitconfig, ~/.config/git/config) is read.
# GIT_NO_REPLACE_OBJECTS=1: `git replace` cannot make HEAD report the checked commit while the files come from another one.
GIT_ENV = {"GIT_NO_REPLACE_OBJECTS": "1", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
           "GIT_ATTR_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}
GIT_MIN = (2, 32)  # older git ignores GIT_CONFIG_GLOBAL and would still read the user's config: refused (96)
def git_env():  # LC_ALL=C: git's messages are matched in English ("dubious ownership")
    return {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, **GIT_ENV, "LC_ALL": "C"}
def git_run(wd, *args):
    return subprocess.run(["git", *GIT_SAFE, "-C", wd, "--no-optional-locks", *args], capture_output=True, text=True, timeout=60, env=git_env())
def git(wd, *args):
    r = git_run(wd, *args)
    return r.stdout.strip() if r.returncode == 0 else None
def check_git_version():
    r = subprocess.run(["git", "--version"], capture_output=True, text=True, timeout=60, env=git_env())
    m = re.match(r"git version (\d+)\.(\d+)", r.stdout)
    if r.returncode or not m or (int(m[1]), int(m[2])) < GIT_MIN:
        raise Refuse(96, f"git {GIT_MIN[0]}.{GIT_MIN[1]} or newer is needed (older git reads the user's git config); "
                         f"found: {r.stdout.strip()[:60] or 'no version'}")
def check_workdir(o):  # check 1, on every file of the whole checkout. origin's fetch and push URLs are compared, never printed
    check_git_version()
    first = git_run(o.wd, "rev-parse", "HEAD")
    if first.returncode and "dubious ownership" in first.stderr:  # safe.directory lives in user/system config, which is not read
        raise Refuse(70, "git refuses the workdir because another user owns it (git's 'dubious ownership' check; the guard "
                         "does not read safe.directory from user or system git config): run the guard as the checkout's owner")
    head, top = git(o.wd, "rev-parse", "HEAD"), git(o.wd, "rev-parse", "--show-toplevel")
    if not top or not head or os.path.commonpath([top, os.path.realpath(o.wd)]) != top: raise Refuse(70, "workdir is not a git checkout (with at least one commit)")
    keys = git(top, "config", "--list", "--name-only")  # as git status sees it (includes followed); runs nothing; only key names are read
    if keys is None or any(k.lower().startswith("filter.") for k in keys.splitlines()):
        raise Refuse(70, "the workdir's git config defines a filter driver (filter.*), which git status could run; remove it")
    stage = git(top, "ls-files", "-s")  # mode 160000 = a submodule entry; submodule contents are not checked, so refuse (by design)
    if stage is None or any(s.split()[:1] == ["160000"] for s in stage.splitlines()) or os.path.exists(os.path.join(top, ".gitmodules")):
        raise Refuse(70, "repos with submodules are refused")
    tags = git(top, "ls-files", "-v")  # from the top, so files outside a workdir subfolder count too; only each line's first 2 characters matter
    if git(o.wd, "status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none") != "" or tags is None or any(t[:2] != "H " for t in tags.splitlines()):
        raise Refuse(70, "workdir is not clean (modified, staged, untracked, or files marked to be hidden from git status)")  # ls-files tag other than H
    urls, name = [git(o.wd, "remote", "get-url", *p, "--all", "origin") for p in ((), ("--push",))], rf"(?i:{re.escape(o.repo)})(\.git)?"
    if not all(urls) or not all(re.fullmatch(rf"https://github\.com/{name}/?|(ssh://git@github\.com/|git@github\.com:){name}", u) for u in "\n".join(urls).split("\n")):
        raise Refuse(70, f"the workdir's origin remote (fetch and push) must be plain github.com/{o.repo}, with no login details")
    return head
def check_ci(repo, sha, get):  # check 3
    runs, page = [], 1
    while page == 1 or len(got) == 100:  # follow pages until a short one
        got = get(f"/repos/{repo}/commits/{sha}/check-runs?check_name=ci-ok&filter=all&per_page=100" + (f"&page={page}" if page > 1 else ""))["check_runs"]
        runs, page = runs + got, page + 1
    runs = [r for r in runs if r["name"] == "ci-ok" and (r.get("app") or {}).get("id") == ACTIONS_APP_ID]
    if not runs: raise Refuse(74, "no ci-ok result for this commit (ci-ok only appears once all other CI jobs finish, so CI may just not be done)", sha)
    last = max((r for r in runs if r["status"] == "completed"), key=lambda r: r["id"], default=None)
    if not last or any(r["id"] > last["id"] for r in runs if r["status"] != "completed"):
        raise Refuse(73, "ci-ok is queued or still running for this commit", sha, last["id"] if last else "-")
    if last["conclusion"] != "success": raise Refuse(72, f"the latest ci-ok result is {last['conclusion']}, not success", sha, last["id"])
    return last["id"]
def check_all(o, api, token):  # checks 1-3; the token is fetched only once the workdir passes
    head = check_workdir(o)
    tok = token(o.repo.split("/")[1])
    get = lambda path: api(path, tok)
    if o.sha is None:
        tip = get(f"/repos/{o.repo}/branches/main")["commit"]["sha"]
        if head != tip: raise Refuse(71, f"workdir HEAD {head[:12]} is not main's tip {tip[:12]}", head)
    elif head != o.sha:
        raise Refuse(71, f"workdir HEAD {head[:12]} is not the --sha {o.sha[:12]}", head)
    elif get(f"/repos/{o.repo}/compare/{o.sha}...main")["status"] not in ("identical", "ahead"):
        raise Refuse(71, f"--sha {o.sha[:12]} is not part of main", head)
    return head, check_ci(o.repo, head, get)
def verify(fn, *a):  # fail closed: any error while checking is a refusal, never an allow
    try:
        return fn(*a)
    except Exception as e:
        if isinstance(e, Refuse): raise
        raise Refuse(75, "cannot verify: " + (f"GitHub answered HTTP {e.code}" if isinstance(e, urllib.error.HTTPError) else type(e).__name__))
def wait_green(o, api, token, sleep, now):  # with --wait, 73/74/75 are checked again every POLL_SECONDS
    end = now() + o.wait * 60
    while True:
        try:
            return verify(check_all, o, api, token)
        except Refuse as e:
            if not o.wait or e.code not in RETRY: raise
            if now() >= end: raise Refuse(76, f"still not green after {o.wait} minutes (last: {e.reason})", e.sha, e.run)
            print(f"guarded-deploy: waiting ({e.code}): {e.reason}", file=sys.stderr)
            sleep(POLL_SECONDS)
def wrangler_at(cmd):  # how many words name wrangler at the start of cmd ([npx [--yes]] wrangler), or 0
    return next((len(p) for p in WRANGLER if cmd[:len(p)] == p), 0)
# The only flags an emergency rollback may carry, each at most once. Anything else (--config, --env, --cwd, ...) could
# point wrangler at another config or environment than the checked one and is refused (77).
ROLLBACK_VALUE_FLAGS = {"--message": re.compile(r"[ -~]{1,160}"),            # printable ASCII, one line
                        "--name": re.compile(r"[a-z0-9][a-z0-9-]{0,62}")}    # a plain Worker name, never a flag
ROLLBACK_BARE_FLAGS = {"--yes": "--yes", "-y": "--yes"}
def rollback_flags_ok(words):
    seen, k = set(), 0
    while k < len(words):
        w = words[k]
        name, eq, val = w.partition("=")
        if name in ROLLBACK_BARE_FLAGS and not eq:
            key = ROLLBACK_BARE_FLAGS[name]
        elif name in ROLLBACK_VALUE_FLAGS:
            if not eq:
                k += 1
                if k == len(words): return False
                val = words[k]
            if val.startswith("-") or re.search(r"[;&|<>`$\\]", val) or not ROLLBACK_VALUE_FLAGS[name].fullmatch(val): return False
            key = name
        else:
            return False
        if key in seen: return False
        seen.add(key); k += 1
    return True
def check_rollback(o):  # only [npx [--yes]] wrangler rollback <version> [--message TEXT] [--name WORKER] [--yes|-y]
    i = wrangler_at(o.cmd)
    if not (i and o.cmd[i:i + 2] == ["rollback", o.rollback] and rollback_flags_ok(o.cmd[i + 2:])):
        raise Refuse(77, "emergency rollback only allows: [npx [--yes]] wrangler rollback <the same version> "
                         "[--message TEXT] [--name WORKER] [--yes|-y]")
    if "CLOUDFLARE_ENV" in os.environ:  # wrangler reads it like --env
        raise Refuse(88, "CLOUDFLARE_ENV is set; unset it (the guard uses the top-level config only)")
    if not os.path.isdir(o.wd): raise Refuse(70, "workdir does not exist")
    return verify(git, o.wd, "rev-parse", "HEAD") or "-", "-"  # any existing folder will do; its commit is logged when known
def check_cmd(o):  # the guard runs wrangler itself, from its own fresh checkout, so only two plain forms are accepted
    i = wrangler_at(o.cmd)
    if i and o.cmd[i:i + 1] == ["d1"]:  # one d1 form only: no execute, export, delete, migrations list/create, --local, --preview, ...
        if o.cmd[i:i + 3] != ["d1", "migrations", "apply"] or o.cmd[i + 4:] != ["--remote"] \
                or len(o.cmd) != i + 5 or not DB_NAME.fullmatch(o.cmd[i + 3]):
            raise Refuse(89, "the only d1 command allowed is: [npx [--yes]] wrangler d1 migrations apply <database_name> --remote")
        kind = "migrate"
    elif o.cmd in DEPLOY_FORMS:
        kind = "deploy"
    else:
        raise Refuse(83, "the command must be exactly: [npx [--yes]] wrangler deploy (the guard deploys the bundle it built "
                         "and scanned), or [npx [--yes]] wrangler d1 migrations apply <database_name> --remote")
    if "CLOUDFLARE_ENV" in os.environ:  # wrangler reads it like --env: the wrangler steps would use another config than the checked one
        raise Refuse(88, "CLOUDFLARE_ENV is set; unset it (the guard uses the top-level config only)")
    if o.noninteractive and kind != "migrate":
        raise Refuse(64, "--yes-noninteractive is only for a migration")
    if kind == "migrate" and not o.noninteractive and not foreground_tty():  # wrangler would apply without asking
        raise Refuse(95, "a migration needs the operator at a terminal (stdin and stdout a terminal, the guard in its foreground) "
                         "to answer wrangler's question; to apply without a question, add --yes-noninteractive")
    return kind
def foreground_tty():  # the operator can answer wrangler: stdin and stdout are terminals and the guard holds the terminal
    try:
        return os.isatty(0) and os.isatty(1) and os.tcgetpgrp(0) == os.getpgrp()
    except OSError:
        return False
def stop_group(p, grace):  # SIGINT to p's process group, then SIGTERM, then SIGKILL, `grace` seconds apart; waits for p
    held = {}
    try:  # while stopping, further SIGINT/SIGTERM/SIGHUP to the guard are ignored, so the wait is not cut short
        held = {s: signal.signal(s, signal.SIG_IGN) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    except ValueError:  # not the main thread (only in tests)
        pass
    sent = []
    try:
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGKILL):
            with contextlib.suppress(OSError):
                os.killpg(p.pid, sig)
            if sig != signal.SIGKILL:  # a stopped group (SIGSTOP, SIGTTIN, ...) would only hold the signal pending
                with contextlib.suppress(OSError):
                    os.killpg(p.pid, signal.SIGCONT)
            sent.append(sig.name)
            try:
                return p.wait(timeout=grace), sent
            except subprocess.TimeoutExpired:
                continue
        return p.wait(), sent
    finally:
        for s, h in held.items(): signal.signal(s, h)
def run_migration(argv, cwd, env, interactive, grace=None):
    """wrangler in its own process group; with interactive, that group holds the terminal while it runs, so the operator's
    answer and Ctrl-C go to wrangler. Returns (exit code, signals sent to stop it, or None). When the guard is interrupted
    (SIGTERM, SIGHUP, or SIGINT sent to the guard), wrangler's group is stopped (stop_group) and waited for. Without
    interactive, wrangler's stdin is /dev/null: it never reads the operator's terminal and runs without a question (its
    stdout and stderr still go to the terminal; only a terminal set to `stty tostop` would stop it, with SIGTTOU, when it
    writes from its background group)."""
    grace = GRACE if grace is None else grace
    try:
        p = subprocess.Popen(argv, cwd=cwd, env=env, preexec_fn=os.setpgrp, stdin=None if interactive else subprocess.DEVNULL)
    except OSError:
        return 127, None
    with contextlib.suppress(OSError):
        os.setpgid(p.pid, p.pid)  # also from here, so the group exists before it is given the terminal
    mode = ttou = None
    if interactive:
        with contextlib.suppress(termios.error, OSError):
            mode = termios.tcgetattr(0)  # restored afterwards: a stopped prompt can leave the terminal in raw mode
        with contextlib.suppress(ValueError):
            ttou = signal.signal(signal.SIGTTOU, signal.SIG_IGN)  # so the guard can take the terminal back from the background
        with contextlib.suppress(OSError):
            os.tcsetpgrp(0, p.pid)
        with contextlib.suppress(OSError):  # wrangler may have touched the terminal before the hand-off and been
            os.killpg(p.pid, signal.SIGCONT)  # stopped by SIGTTIN/SIGTTOU (read, or tcsetattr/raw mode)
    try:
        try:
            rc, sent = p.wait(), None
        except BaseException as e:
            rc, sent = stop_group(p, grace)
            if not isinstance(e, KeyboardInterrupt): raise
    finally:
        if interactive:
            with contextlib.suppress(OSError):
                os.tcsetpgrp(0, os.getpgrp())
            if mode is not None:
                with contextlib.suppress(termios.error, OSError):
                    termios.tcsetattr(0, termios.TCSADRAIN, mode)
            if ttou is not None: signal.signal(signal.SIGTTOU, ttou)
    return (rc if rc >= 0 else 128 - rc), sent
def sh(argv, cwd, env=None, timeout=None):  # argv list, no shell; output goes to the operator's terminal
    try:  # a timed step runs in its own process group, so a timeout also stops whatever npm or vitest started
        p = subprocess.Popen(argv, cwd=cwd, env=env, start_new_session=timeout is not None)
    except OSError:
        return 127
    try:
        rc = p.wait(timeout=timeout)
    except BaseException as e:  # timeout, or Ctrl-C while the step runs in its own group
        if timeout is not None:
            with contextlib.suppress(OSError):
                os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        if isinstance(e, subprocess.TimeoutExpired): return 124
        raise
    return rc if rc >= 0 else 128 - rc  # killed by a signal: report it like a shell does
def build_env(**extra):  # install, build and scan never see Cloudflare credentials or git overrides; only the deploy does
    keep = {k: v for k, v in os.environ.items() if not k.startswith(("CLOUDFLARE_", "CF_", "GIT_"))}
    return {**keep, "WRANGLER_SEND_METRICS": "false", **extra}
def bundle_digest(d):  # sha256 over every output file's path and bytes, except the top README.md wrangler writes (a timestamp)
    def generated(r, f):
        if (r, f) != (d, "README.md"): return False
        with open(os.path.join(r, f), "rb") as fh:
            return WRANGLER_README.fullmatch(fh.read()) is not None
    paths = sorted(os.path.relpath(os.path.join(r, f), d) for r, _, fs in os.walk(d) for f in fs if not generated(r, f))
    if not paths: return None
    h = hashlib.sha256()
    for p in paths:
        with open(os.path.join(d, p), "rb") as f:
            h.update(p.encode() + b"\0" + hashlib.sha256(f.read()).digest())
    return h.hexdigest()
def digest_or_error(d):  # a folder that cannot be read gives a text that never equals a digest
    try:
        return bundle_digest(d)
    except Exception as e:
        return f"unreadable ({type(e).__name__})"
def uploaded_version(path):  # the version id from wrangler's own output file (WRANGLER_OUTPUT_FILE_PATH), never from its screen text
    with open(path, encoding="utf-8") as f:
        ids = [e.get("version_id") for e in map(json.loads, filter(str.strip, f)) if e.get("type") == "version-upload"]
    return ids[-1] if len(ids) == 1 and isinstance(ids[-1], str) and VERSION_ID.fullmatch(ids[-1]) else None
def fresh_checkout(o, sha, run, src):  # check 4: never the workdir's own files, node_modules or dist
    top = git(o.wd, "rev-parse", "--show-toplevel")  # hooks are off on every git call (GIT_SAFE)
    if not top or git(os.path.dirname(src), "clone", "--quiet", "--no-local", "--no-checkout", top, src) is None \
            or git(src, "checkout", "--quiet", "--detach", sha) is None or git(src, "rev-parse", "HEAD") != sha \
            or git(src, "status", "--porcelain", "--untracked-files=all") != "":
        raise Refuse(78, f"cannot make a fresh, clean checkout of {sha[:12]}", sha, run)
def install(src, sha, run, runner, tools):  # check 5: the locked, integrity-checked packages, no install script
    if runner(["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], src, build_env(), BUILD_TIMEOUT) \
            or not all(os.path.isfile(os.path.join(src, "node_modules", ".bin", t)) for t in tools):
        raise Refuse(79, "npm ci --ignore-scripts from the committed lockfile failed", sha, run)
def left_only(src, allowed):  # the checkout has no changed or untracked file, only the allowed ignored paths, no .wrangler/deploy/
    ignored = git(src, "clean", "-ndX")
    return git(src, "status", "--porcelain", "--untracked-files=all") == "" and ignored is not None \
        and not os.path.lexists(os.path.join(src, ".wrangler", "deploy")) \
        and not {re.sub(r"^Would remove ", "", line) for line in ignored.splitlines()} - allowed
def build_artifact(o, sha, run, src, runner):  # checks 4-8
    fresh_checkout(o, sha, run, src)
    install(src, sha, run, runner, ("wrangler", "vitest"))
    bin_ = lambda name: os.path.join(src, "node_modules", ".bin", name)
    if runner([bin_("wrangler"), "deploy", "--dry-run", *CONFIG, "--outdir", BUILD_OUT], src, build_env(), BUILD_TIMEOUT) \
            or not os.path.isfile(os.path.join(src, BUILD_OUT, "index.js")):
        raise Refuse(80, f"the dry-run build (wrangler deploy --dry-run --outdir {BUILD_OUT}) failed or wrote no {BUILD_OUT}/index.js", sha, run)
    if not os.path.isfile(os.path.join(src, SCAN_TEST)) \
            or runner([bin_("vitest"), "run", SCAN_TEST], src, build_env(BUNDLE_SCAN=f"{BUILD_OUT}/index.js"), BUILD_TIMEOUT):
        raise Refuse(81, f"the bundle scan ({SCAN_TEST} on {BUILD_OUT}/index.js) failed or is missing", sha, run)
    if not left_only(src, BUILD_IGNORED):
        raise Refuse(82, "the build left changed, untracked or unexpected ignored files (or a .wrangler/deploy/ config redirect) "
                         "in the fresh checkout", sha, run)
    return bundle_digest(os.path.join(src, BUILD_OUT))
def jsonc(text):  # JSON with // and /* */ comments and trailing commas, as wrangler reads it; never changes a string's contents
    parts, i = [], 0  # (is_string, text)
    while i < len(text):
        if text[i] == '"':
            j = i + 1
            while j < len(text) and text[j] != '"': j += 2 if text[j] == "\\" else 1
            if j >= len(text): raise ValueError("unterminated string")
            parts.append((True, text[i:j + 1]))
            i = j + 1
        elif text.startswith("//", i):
            j = text.find("\n", i)  # the newline itself stays
            i = j if j >= 0 else len(text)
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            if j < 0: raise ValueError("unterminated comment")
            parts.append((False, " "))
            i = j + 2
        else:
            parts.append((False, text[i]))
            i += 1
    out, plain = [], ""  # trailing commas are dropped only outside strings
    for is_string, t in parts + [(True, "")]:
        if not is_string:
            plain += t
            continue
        out += [re.sub(r",(\s*[}\]])", r"\1", plain), t]
        plain = ""
    return json.loads("".join(out))
def d1_database(src):  # the one D1 database entry in the commit's wrangler.jsonc, if its database_name is plain; else None
    with open(os.path.join(src, CONFIG[1]), encoding="utf-8") as f:
        dbs = jsonc(f.read()).get("d1_databases")
    db = dbs[0] if isinstance(dbs, list) and len(dbs) == 1 and isinstance(dbs[0], dict) else {}
    return db if isinstance(db.get("database_name"), str) and DB_NAME.fullmatch(db["database_name"]) else None
def d1_database_name(src):
    return (d1_database(src) or {}).get("database_name")
def migrations_inside(src, db):  # wrangler 4.156.0 reads <migrations_dir>/*.sql (default ./migrations), relative to the config's folder
    raw = db.get("migrations_dir", "./migrations")
    if "migrations_pattern" in db or not isinstance(raw, str) or not raw.strip() or os.path.isabs(raw) \
            or ".." in re.split(r"[\\/]", raw):  # a glob could reach anywhere; absolute and ../ paths leave the checkout
        return False
    root, d = os.path.realpath(src), os.path.realpath(os.path.join(src, raw))  # realpath follows every symlink on the way
    inside = lambda p: os.path.commonpath([root, os.path.realpath(p)]) == root
    if not inside(d) or not os.path.isdir(d) or not all(inside(os.path.join(d, n)) for n in os.listdir(d)):
        return False
    rel = lambda p: os.path.relpath(os.path.realpath(p), root)  # as git names it: the real path, symlinks resolved
    sql = [os.path.join(d, n) for n in os.listdir(d) if n.lower().endswith(".sql")]
    if rel(d) == "." or any(not os.path.isfile(f) for f in sql):  # never the checkout's root; every .sql is a regular file
        return False
    # tracked and committed at HEAD: the folder, every .sql in it, and nothing in the folder differs from HEAD.
    # Literal pathspecs, so a name with glob characters (000[1].sql) never matches a different, tracked file.
    return all(git(src, "--literal-pathspecs", "ls-files", "--error-unmatch", "--", rel(p)) is not None for p in [d, *sql]) \
        and git(src, "--literal-pathspecs", "diff", "--quiet", "HEAD", "--", rel(d)) is not None
def prepare_migration(o, sha, run, src, runner):  # checks M0-M4 (README.md): the migration files applied are exactly the commit's
    fresh_checkout(o, sha, run, src)
    try:
        name = d1_database_name(src)
    except Exception as e:  # an unreadable config is a refusal, never a pass
        name = f"unreadable ({type(e).__name__})"
    if name != o.cmd[-2]:
        raise Refuse(90, f"the database must be the one D1 database_name in the commit's {CONFIG[1]} (found: {name})", sha, run)
    install(src, sha, run, runner, ("wrangler",))
    if not left_only(src, {"node_modules/"}):
        raise Refuse(91, "the install left changed, untracked or unexpected ignored files in the fresh checkout", sha, run)
    try:  # checked last, on the folder exactly as wrangler will read it
        ok = migrations_inside(src, d1_database(src))
    except Exception:  # unreadable: a refusal, never a pass
        ok = False
    if not ok:
        raise Refuse(94, "migrations_dir must be a relative folder inside the fresh checkout, with no ../, no symlink leading out "
                         "and no migrations_pattern, and the folder and every .sql file in it must be tracked and committed at HEAD",
                     sha, run)
def interrupt(signum, frame):
    raise KeyboardInterrupt(f"signal {signum}")
def on_hangup_or_term(handler):  # so cleanup, the process-group kill and the closing log line run on SIGTERM/SIGHUP too
    try:
        old = {s: signal.signal(s, handler) for s in (signal.SIGTERM, signal.SIGHUP)}
    except ValueError:  # not the main thread (only in tests): leave the handlers alone
        return lambda: None
    return lambda: [signal.signal(s, h) for s, h in old.items()]
def parse(argv):
    head, cmd = (argv[:argv.index("--")], argv[argv.index("--") + 1:]) if "--" in argv else (argv, [])
    yes = head[2:].count("--yes-noninteractive")  # the one option without a value; after the repo and the workdir
    head = head[:2] + [h for h in head[2:] if h != "--yes-noninteractive"]
    opts = dict(zip(head[2::2], head[3::2]))
    sha, wait, rb = (opts.get(k) for k in ("--sha", "--wait", "--emergency-rollback"))
    for bad, why in ((not cmd, "missing -- and the deploy command after it"),
                     (yes > 1 or (yes and rb is not None), "--yes-noninteractive is given once, and not with --emergency-rollback"),
                     (len(head) < 2 or not re.fullmatch(r"[A-Za-z0-9-]+/(?!\.\.?$)[A-Za-z0-9._-]+", head[0]), "first give the repo as owner/name, then the workdir"),
                     (len(head) % 2 or 2 * len(opts) + 2 != len(head) or set(opts) - {"--sha", "--wait", "--emergency-rollback"},
                      "unknown or repeated option, or option without a value"),
                     (sha is not None and not re.fullmatch(r"[0-9a-f]{40}", sha), "--sha must be a full 40-character lowercase commit id"),
                     (wait is not None and not re.fullmatch(r"[1-9][0-9]*", wait), "--wait must be a positive whole number of minutes"),
                     (rb is not None and (sha or wait or not re.fullmatch(r"[A-Za-z0-9][\w.-]*", rb)), "--emergency-rollback takes one version id, without --sha or --wait")):
        if bad: raise Refuse(64, why)
    return types.SimpleNamespace(repo=head[0], wd=head[1], sha=sha, wait=int(wait or 0), rollback=rb, cmd=cmd, noninteractive=bool(yes))
def main(argv=None, api=http_get, token=gh_token, sleep=time.sleep, now=time.monotonic, runner=sh, attach=run_migration):
    try:
        o = parse(sys.argv[1:] if argv is None else argv)
        o.attach = attach  # how the migration step runs wrangler (run_migration; a stub in tests)
        logf = open(os.environ.get("GUARD_LOG", "/workspace/deploy-guard.log"), "a", encoding="utf-8")
    except (Refuse, OSError) as e:
        usage = isinstance(e, Refuse)
        print("guarded-deploy: " + (f"usage error: {e.reason} (see tools/deploy/README.md)" if usage else "REFUSED (75): cannot open the guard log"), file=sys.stderr)
        return 64 if usage else 75
    def log(*fields):  # event, sha, run id, code, detail as one TSV line with local time and offset; never a token
        t = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        logf.write("\t".join(re.sub(r"\s", " ", str(x)) for x in (t, fields[0], o.repo, *fields[1:])) + "\n")
        logf.flush()
    tmp = src = digest = None
    kind = "rollback" if o.rollback else None
    restore = on_hangup_or_term(interrupt)  # SIGTERM/SIGHUP unwind like Ctrl-C
    with logf:
        try:
            try:
                if not o.rollback: kind = check_cmd(o)  # "deploy" or "migrate", before the token is fetched
                sha, run = check_rollback(o) if o.rollback else wait_green(o, api, token, sleep, now)  # then check 1 again, just before running
                if not o.rollback and verify(check_workdir, o) != sha: raise Refuse(71, "workdir HEAD changed while GitHub was being asked", sha, run)
                if not o.rollback:  # a fresh checkout of sha: deploy builds and scans there (checks 4-8); migrate installs wrangler there
                    tmp = verify(tempfile.mkdtemp, "", "guarded-deploy-")
                    src = os.path.join(tmp, "src")
                    if kind == "deploy": digest = verify(build_artifact, o, sha, run, src, runner)
                    else: verify(prepare_migration, o, sha, run, src, runner)
                verify(log, *{"rollback": lambda: ("EMERGENCY-ROLLBACK", sha, run, "-", f"version {o.rollback}"),
                              "deploy": lambda: ("ALLOW", sha, run, "-", f"ci-ok success at this commit; scanned bundle sha256 {digest}"),
                              "migrate": lambda: ("ALLOW", sha, run, "-", f"ci-ok success at this commit; d1 migrations apply {o.cmd[-2]} "
                                                  "--remote from a fresh checkout")}[kind]())  # no unlogged deploys or migrations
            except Refuse as e:
                with contextlib.suppress(OSError):
                    log("REFUSE", e.sha, e.run, e.code, e.reason)
                print(f"guarded-deploy: REFUSED ({e.code}): {e.reason}", file=sys.stderr)
                return e.code
            def finish(code, detail, say=None):  # the last log line of every deploy; wrangler's own exit code is in detail
                with contextlib.suppress(OSError):
                    log("DEPLOY-EXIT", sha, run, code, detail)
                if say: print(f"guarded-deploy: {say} ({code}): {detail}", file=sys.stderr)
                return code
            step = ["start"]  # where an interruption happened, for the closing log line
            try:
                steps = {"rollback": rollback_steps, "deploy": deploy_steps, "migrate": migrate_steps}[kind]
                return steps(o, sha, run, tmp, src, digest, runner, log, finish, step)
            except BaseException as e:  # Ctrl-C, SIGTERM/SIGHUP (raised as KeyboardInterrupt below) or any error: still no unlogged deploy
                look = f"wrangler d1 migrations list {o.cmd[-2]} --remote" if kind == "migrate" else "wrangler deployments list"
                finish(130 if isinstance(e, KeyboardInterrupt) else 1, f"interrupted at {step[0]} ({type(e).__name__}); "
                       f"check `{look}`", "INTERRUPTED")
                raise
        finally:
            if tmp: shutil.rmtree(tmp, ignore_errors=True)
            restore()
def rollback_steps(o, sha, run, tmp, src, digest, runner, log, finish, step):
    print(f"guarded-deploy: emergency rollback to {o.rollback}; running the command", file=sys.stderr)
    step[0] = "wrangler rollback"
    return finish(runner(o.cmd, o.wd), "command finished")
def migrate_steps(o, sha, run, tmp, src, digest, runner, log, finish, step):
    # After ALLOW: the fresh checkout's own wrangler applies the commit's migrations. No build, scan, upload, promote or triggers.
    # No timeout: wrangler asks the operator to confirm. It runs in its own process group, which holds the terminal meanwhile.
    db, wrangler = o.cmd[-2], os.path.join(src, "node_modules", ".bin", "wrangler")
    look = f"check `wrangler d1 migrations list {db} --remote`"
    # Interactive: wrangler skips its question when CI (or Cloudflare's own build markers) is set, so those are cleared for it
    env = None if o.noninteractive else {**{k: v for k, v in os.environ.items() if k not in ("CF_PAGES", "WORKERS_CI")}, "CI": "false"}
    print(f"guarded-deploy: allowed {sha} (ci-ok run {run}); applying its D1 migrations to {db}", file=sys.stderr)
    step[0] = "wrangler d1 migrations apply"
    rc, sent = o.attach([wrangler, "d1", "migrations", "apply", db, "--remote", *CONFIG], src, env, not o.noninteractive)
    if sent:  # the guard was interrupted; wrangler was stopped and has exited: its real exit code is logged
        return finish(130, f"interrupted at wrangler d1 migrations apply; sent {', '.join(sent)} to wrangler's process group, "
                           f"which exited {rc} (a migration may still have been applied); {look}", "INTERRUPTED")
    if rc: return finish(92, f"wrangler d1 migrations apply exit {rc}; {look}", "MIGRATION FAILED")
    return finish(0, f"wrangler d1 migrations apply {db} --remote exit 0; {look}")
def deploy_steps(o, sha, run, tmp, src, digest, runner, log, finish, step):
    # Checks 9-11. What `wrangler deploy` does in one step (upload, move traffic, apply triggers) runs as three,
    # so the uploaded bundle is compared with the scanned one before any traffic moves.
    wrangler, out = os.path.join(src, "node_modules", ".bin", "wrangler"), os.path.join(tmp, "wrangler-output.ndjson")
    print(f"guarded-deploy: allowed {sha} (ci-ok run {run}); uploading the scanned bundle {digest}", file=sys.stderr)
    # The upload writes to the same --outdir name as the scanned build, so the scanned build moves aside first,
    # out of the checkout, and is compared afterwards. Nothing is normalized: every byte counts.
    step[0] = "moving the scanned bundle aside"
    built, scanned = os.path.join(src, DEPLOY_OUT), os.path.join(tmp, SCANNED)
    not_uploaded = lambda why: finish(93, f"{why}; nothing uploaded, no traffic moved", "NOT UPLOADED")  # code 93: nothing uploaded yet
    try:
        if os.path.lexists(scanned): raise FileExistsError(scanned)
        os.rename(os.path.join(src, BUILD_OUT), scanned)
    except OSError as e:
        return not_uploaded(f"the scanned bundle could not be moved aside to {SCANNED}/ ({type(e).__name__})")
    kept = digest_or_error(scanned)
    if kept != digest:
        return not_uploaded(f"the moved copy of the scanned bundle does not match it (moved copy {kept}, scanned {digest})")
    if os.path.lexists(built):
        return not_uploaded(f"the upload's --outdir {DEPLOY_OUT}/ still exists after the scanned bundle was moved aside")
    step[0] = "wrangler versions upload"
    rc = runner([wrangler, "versions", "upload", *CONFIG, "--outdir", DEPLOY_OUT], src, {**os.environ, "WRANGLER_OUTPUT_FILE_PATH": out}, DEPLOY_TIMEOUT)
    if rc: return finish(85, f"wrangler versions upload exit {rc}; no traffic moved", "UPLOAD FAILED")
    step[0] = "the bundle comparison"
    sent, kept = digest_or_error(built), digest_or_error(scanned)  # each failure is named for what failed
    try:
        version, why = uploaded_version(out), ""
    except Exception as e:  # an unreadable output is a mismatch, never a pass
        version, why = None, f" (wrangler's output unreadable: {type(e).__name__})"
    if sent != digest or kept != digest or version is None:  # check 9: against the scanned digest and the moved copy
        with contextlib.suppress(OSError):
            log("BUNDLE-MISMATCH", sha, run, 84, f"uploaded {sent}, scanned {digest}, moved copy {kept}, version {version}{why}")
        return finish(84, f"version {version}{why} uploaded but not promoted: uploaded bundle {sent}, scanned {digest}, "
                      f"moved copy {kept}; no traffic moved", "NOT PROMOTED")
    step[0] = f"wrangler versions deploy {version}@100%"
    rc = runner([wrangler, "versions", "deploy", f"{version}@100%", "--yes", *CONFIG], src, None, DEPLOY_TIMEOUT)  # check 10
    if rc: return finish(86, f"wrangler versions deploy {version}@100% exit {rc}; check `wrangler deployments list`", "PROMOTE FAILED")
    step[0] = "wrangler triggers deploy"
    rc = runner([wrangler, "triggers", "deploy", *CONFIG], src, None, DEPLOY_TIMEOUT)  # check 11: crons, routes, workers_dev are not part of a version
    if rc: return finish(87, f"version {version} serves 100% but wrangler triggers deploy exit {rc}; run the guard again", "TRIGGERS FAILED")
    return finish(0, f"version {version} at 100%, triggers applied; uploaded bundle sha256 {sent}")

if __name__ == "__main__":
    sys.exit(main())
