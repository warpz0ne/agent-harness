#!/usr/bin/env python3
"""Shared core for consuming personal-agent-harness by tag (stdlib only; Copier only for Copier repos).

Used by manifest.py (in this repo), and by update.sh and drift_check.py (copied into a consumer repo's overlay
path tools/upstream/, which an update never replaces).

Terms
  kind        which part a consumer takes: personal-memory, project-template or harness (vendored), or copier.
  manifest    UPSTREAM-MANIFEST.json at the root of every release: for each vendored kind, consumer path -> sha256.
  pin         .upstream.json in the consumer: repo, tag, commit, manifest_sha256, paths, exceptions (+ kind, mechanism).
  exception   a scoped, expiring local edit of one upstream-owned file: {path, sha256, expires (UTC), reason}.
  overlay     optional pin list of release paths the consumer owns instead (its own AGENTS.md, README.md, ...): an
              update never writes or removes them, the drift check skips them, and they need no exception.
"""
import datetime as _dt, errno, fnmatch, hashlib, json, os, re, shutil, stat, subprocess, sys, tempfile

MANIFEST_NAME = "UPSTREAM-MANIFEST.json"
PIN_NAME = ".upstream.json"
PIN_MANIFEST_COPY = ".upstream-manifest.json"     # the pinned release's manifest, byte for byte (offline drift check)
DEFAULT_REPO = "warpz0ne/personal-agent-harness"
DEFAULT_ANSWERS = ".copier-answers.pah.yml"
STABLE_TAG = re.compile(r"^v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
SKIP_PARTS = {"__pycache__", ".pytest_cache", ".git"}
SKIP_SUFFIXES = (".pyc", ".pyo")

# Upstream-owned files per kind: (source directory in this repo, include globs relative to it). The consumer path of
# a file is its path relative to the source directory, so generic files keep their paths in the consumer.
KINDS = {
    "personal-memory": ("personal-memory", ["framework/**"]),
    "project-template": ("project-template", ["template/**", "tools/**"]),
    "harness": ("harness", ["**"]),
}


class UpstreamError(Exception):
    """A check or precondition failed; message says what and where."""


class Conflict(UpstreamError):
    """An update collides with local content (overlay file on a new upstream path, or a local exception)."""


# ---------- small helpers ----------

def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha256_file(path, root=None):
    """SHA-256 of the regular file at path; a symbolic link or any other kind of file is an error, never followed.
    With root, path is relative to root and every folder from root down is opened without following a link; without
    root, path is made absolute and every folder from '/' down is (a link anywhere on the path is an error)."""
    if root is None:
        root, path = os.sep, os.path.abspath(path).lstrip(os.sep)
    return sha256_bytes(read_regular(root, str(path).replace(os.sep, "/"))[0])


def run(cmd, cwd=None, check=True, env=None, input=None):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, env=env, input=input)
    if check and r.returncode:
        raise UpstreamError(f"{' '.join(cmd[:4])} failed ({r.returncode}): "
                            + r.stderr.decode(errors='replace').strip()[-2000:])
    return r


def git(repo, *args, check=True):
    return run(["git", "-C", repo, *args], check=check).stdout.decode(errors="replace")


def glob_match(rel, pattern):
    """'dir/**' matches everything under dir; '**' matches everything; else fnmatch on the full path."""
    if pattern == "**":
        return True
    if pattern.endswith("/**"):
        return rel.startswith(pattern[:-2])
    return fnmatch.fnmatchcase(rel, pattern)


def walk_files(root):
    """Sorted relative paths (forward slashes) of regular files under root, skipping caches and VCS metadata.
    A symbolic link anywhere is an error: a release never ships links."""
    out = []
    for d, dirs, names in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x not in SKIP_PARTS)
        for n in names:
            p = os.path.join(d, n)
            rel = os.path.relpath(p, root).replace(os.sep, "/")
            if n.endswith(SKIP_SUFFIXES):
                continue
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode):
                raise UpstreamError(f"symbolic link in release tree: {rel}")
            if not stat.S_ISREG(st.st_mode):
                raise UpstreamError(f"not a regular file in release tree: {rel}")
            out.append(rel)
    for d, dirs, _ in os.walk(root):
        for x in dirs:
            if os.path.islink(os.path.join(d, x)):
                raise UpstreamError("symbolic link in release tree: " + os.path.relpath(os.path.join(d, x), root))
    return sorted(out)


# ---------- manifest ----------

def is_local_overlay(rel):
    """A file named *.local.* belongs to a consumer's overlay (AGENTS.local.md, README.local.md, ...)."""
    return ".local." in rel.rsplit("/", 1)[-1]


def build_manifest(root):
    """The manifest dict for a release tree at root (the personal-agent-harness checkout).
    A release never ships a *.local.* file: that name is reserved for consumer overlays."""
    kinds = {}
    for kind, (src, include) in sorted(KINDS.items()):
        base = os.path.join(root, src)
        files = {}
        if os.path.isdir(base):
            for rel in walk_files(base):
                if is_local_overlay(rel):
                    raise UpstreamError(f"{src}/{rel}: *.local.* names are reserved for consumer overlays")
                if any(glob_match(rel, g) for g in include):
                    files[rel] = sha256_bytes(read_regular(base, rel)[0])
        kinds[kind] = {"source": src, "include": include, "files": files}
    return {"schema": 1, "repo": DEFAULT_REPO, "kinds": kinds}


def dump_manifest(m):
    return (json.dumps(m, indent=2, sort_keys=True) + "\n").encode("utf-8")


def load_json_bytes(b, what):
    try:
        return json.loads(b.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise UpstreamError(f"{what} is not valid JSON: {e}")


# ---------- pin file ----------

def parse_utc(s):
    """'2026-12-04T00:00:00Z' (UTC, Z suffix or +00:00) -> aware datetime. Anything else is an error."""
    if not isinstance(s, str):
        raise UpstreamError(f"expires must be a UTC timestamp string, got {s!r}")
    t = s.strip()
    if t.endswith("Z"):
        t = t[:-1] + "+00:00"
    try:
        d = _dt.datetime.fromisoformat(t)
    except ValueError:
        raise UpstreamError(f"expires is not an ISO 8601 timestamp: {s!r}")
    if d.tzinfo is None or d.utcoffset() != _dt.timedelta(0):
        raise UpstreamError(f"expires must be in UTC (Z): {s!r}")
    return d


def now_utc():
    fake = os.environ.get("UPSTREAM_NOW")              # tests only: fixed clock
    return parse_utc(fake) if fake else _dt.datetime.now(_dt.timezone.utc)


def load_pin(repo):
    """The validated pin, or None when there is none. A pin that is a symbolic link or not a regular file is an error."""
    got = read_regular(repo, PIN_NAME, missing_ok=True)
    if got is None:
        return None
    pin = load_json_bytes(got[0], PIN_NAME)
    if not isinstance(pin, dict):
        raise UpstreamError(f"{PIN_NAME} is not a JSON object")
    validate_pin(pin)
    return pin


def validate_pin(pin):
    need = {"repo": str, "tag": str, "commit": str, "manifest_sha256": str, "paths": list, "exceptions": list,
            "kind": str, "mechanism": str}
    for k, t in need.items():
        if not isinstance(pin.get(k), t):
            raise UpstreamError(f"{PIN_NAME}: '{k}' missing or not a {t.__name__}")
    if not STABLE_TAG.match(pin["tag"]):
        raise UpstreamError(f"{PIN_NAME}: tag {pin['tag']!r} is not a stable vX.Y.Z tag")
    if not re.fullmatch(r"[0-9a-f]{40}", pin["commit"]):
        raise UpstreamError(f"{PIN_NAME}: commit must be a full 40-character SHA")
    if not re.fullmatch(r"[0-9a-f]{64}", pin["manifest_sha256"]):
        raise UpstreamError(f"{PIN_NAME}: manifest_sha256 must be a SHA-256 hex digest")
    if pin["mechanism"] not in ("vendor", "copier"):
        raise UpstreamError(f"{PIN_NAME}: mechanism must be 'vendor' or 'copier'")
    overlay = pin.get("overlay", [])
    if not isinstance(overlay, list) or not all(isinstance(x, str) for x in overlay):
        raise UpstreamError(f"{PIN_NAME}: 'overlay' must be a list of paths")
    if len(set(overlay)) != len(overlay):
        raise UpstreamError(f"{PIN_NAME}: 'overlay' lists a path twice")
    for x in overlay:
        check_rel(x)
        if x == PIN_NAME or x == PIN_MANIFEST_COPY:
            raise UpstreamError(f"{PIN_NAME}: {x} cannot be overlay")
        if x in pin["paths"]:
            raise UpstreamError(f"{PIN_NAME}: {x} is both upstream-owned (paths) and overlay; remove it from paths")
    seen = set()
    for i, e in enumerate(pin["exceptions"]):
        if not isinstance(e, dict):
            raise UpstreamError(f"{PIN_NAME}: exceptions[{i}] is not an object")
        for k in ("path", "sha256", "expires", "reason"):
            if not isinstance(e.get(k), str) or not e[k].strip():
                raise UpstreamError(f"{PIN_NAME}: exceptions[{i}].{k} missing")
        if e["path"] in seen:
            raise UpstreamError(f"{PIN_NAME}: two exceptions for {e['path']}")
        seen.add(e["path"])
        if e["path"] not in pin["paths"]:
            raise UpstreamError(f"{PIN_NAME}: exception for {e['path']}, which is not an upstream-owned path")
        parse_utc(e["expires"])


def write_pin(repo, pin):
    validate_pin(pin)
    write_regular(repo, PIN_NAME, (json.dumps(pin, indent=2, sort_keys=False) + "\n").encode("utf-8"))


# ---------- fetching a release ----------

def repo_url(repo_slug):
    """UPSTREAM_URL overrides (a local path or mirror); otherwise GitHub."""
    return os.environ.get("UPSTREAM_URL") or f"https://github.com/{repo_slug}.git"


def fetch_release(url, tag, workdir):
    """Fetch one tag into a scratch repo (workdir/git, kept as the verified snapshot Copier renders from).
    Returns (commit_sha, extracted_tree_dir, manifest_bytes)."""
    if not STABLE_TAG.match(tag):
        raise UpstreamError(f"{tag!r} is not a stable vX.Y.Z tag")
    scratch = os.path.join(workdir, "git")
    run(["git", "init", "-q", scratch])
    run(["git", "-C", scratch, "fetch", "-q", url, f"+refs/tags/{tag}:refs/tags/{tag}"])
    commit = git(scratch, "rev-parse", f"refs/tags/{tag}^{{commit}}").strip()
    tree = os.path.join(workdir, "tree")
    os.makedirs(tree)
    arch = run(["git", "-C", scratch, "archive", "--format=tar", commit]).stdout
    p = subprocess.run(["tar", "-x", "-C", tree], input=arch, capture_output=True)
    if p.returncode:
        raise UpstreamError("could not unpack the release: " + p.stderr.decode(errors="replace"))
    got = read_regular(tree, MANIFEST_NAME, missing_ok=True)
    if got is None:
        raise UpstreamError(f"{tag} has no {MANIFEST_NAME}; it cannot be pinned (first pinnable release is v0.2.0)")
    return commit, tree, got[0]


def verify_release(tree, mbytes, tag):
    """The manifest must describe the tagged tree exactly: regenerate it from the tree and compare."""
    m = load_json_bytes(mbytes, f"{tag} {MANIFEST_NAME}")
    fresh = build_manifest(tree)
    for kind in KINDS:
        got = (m.get("kinds") or {}).get(kind, {}).get("files")
        if got != fresh["kinds"][kind]["files"]:
            raise UpstreamError(f"{tag}: {MANIFEST_NAME} does not match the tagged files for kind {kind}")
    return m


# ---------- checks shared by update and drift ----------

CONFLICT_RE = re.compile(rb"^(<<<<<<<|>>>>>>>)( |$)", re.M)


def conflict_hits(repo, paths):
    hits = []
    for rel in tracked_files(repo):
        if rel.endswith(".rej") or rel.endswith(".orig"):
            hits.append(f"{rel}: leftover {rel.rsplit('.', 1)[1]} file from a merge or Copier update")
    for rel in paths:
        try:
            got = read_regular(repo, rel, missing_ok=True)
        except UpstreamError as e:
            hits.append(str(e))
            continue
        if got is not None and CONFLICT_RE.search(got[0]):
            hits.append(f"{rel}: unresolved conflict markers")
    return hits


def tracked_files(repo):
    out = git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    return sorted({x for x in out.split("\0") if x})


def exception_status(pin, repo):
    """(errors, active_paths). Expired or stale exceptions are errors."""
    errs, active = [], set()
    now = now_utc()
    for e in pin["exceptions"]:
        exp = parse_utc(e["expires"])
        if exp <= now:
            errs.append(f"{e['path']}: exception expired {e['expires']} ({e['reason']}); upstream the fix or reclassify it")
            continue
        try:
            got = read_regular(repo, e["path"], missing_ok=True)
        except UpstreamError as x:
            errs.append(str(x))
            continue
        if got is None:
            errs.append(f"{e['path']}: exception listed but the file is missing")
            continue
        if sha256_bytes(got[0]) != e["sha256"]:
            errs.append(f"{e['path']}: file differs from the sha256 its exception covers")
            continue
        active.add(e["path"])
    return errs, active


def kind_files(manifest, kind):
    k = (manifest.get("kinds") or {}).get(kind)
    if not k or not isinstance(k.get("files"), dict):
        raise UpstreamError(f"manifest has no kind {kind!r}")
    return k["files"], k["source"]


# ---------- path safety ----------

def overlay_of(pin):
    return set(pin.get("overlay", [])) if pin else set()


def check_rel(rel):
    """rel is a relative, normalised path without '..' that does not enter .git; returns its parts."""
    if not isinstance(rel, str) or not rel or rel.startswith("/") or "\\" in rel or "\0" in rel:
        raise UpstreamError(f"unsafe path {rel!r}")
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts) or parts[0] == ".git":
        raise UpstreamError(f"unsafe path {rel!r}")
    return parts


def safe_path(repo, rel):
    """Absolute path for rel inside repo, or UpstreamError. rel must be relative, normalised, without '..', and no
    existing ancestor may be a symbolic link or a non-directory, nor the file itself a link: nothing an update writes,
    deletes or reads can leave the repository. Writers also open with O_NOFOLLOW (update.py), so a link that appears
    after this check is refused too."""
    parts = check_rel(rel)
    cur = os.path.abspath(repo)
    for p in parts[:-1]:
        cur = os.path.join(cur, p)
        if os.path.islink(cur):
            raise UpstreamError(f"{rel}: '{os.path.relpath(cur, repo)}' is a symbolic link; refusing to follow it")
        if os.path.lexists(cur) and not os.path.isdir(cur):
            raise UpstreamError(f"{rel}: '{os.path.relpath(cur, repo)}' is not a directory")
    full = os.path.join(cur, parts[-1])
    if os.path.islink(full):
        raise UpstreamError(f"{rel}: is a symbolic link; refusing to follow it")
    return full


NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
DIRFLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
_LINK_ERRNOS = (errno.ELOOP, errno.ENOTDIR, getattr(errno, "EMLINK", errno.ELOOP))


def open_parent(root, rel, mkdirs=False, made=None):
    """(fd of rel's parent directory, leaf name), reached one directory at a time from root with O_NOFOLLOW
    (openat-style), so a symbolic link anywhere on the path fails instead of being followed, even one that appears
    after a safe_path check. mkdirs creates missing folders (each one's relative path appended to made). Caller
    closes the fd."""
    parts = check_rel(rel)
    fd = os.open(root, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0))   # the anchor
    try:
        for i, p in enumerate(parts[:-1]):
            try:
                nfd = os.open(p, DIRFLAGS, dir_fd=fd)
            except FileNotFoundError:
                if not mkdirs:
                    raise
                os.mkdir(p, 0o777, dir_fd=fd)
                if made is not None:
                    made.append("/".join(parts[:i + 1]))
                nfd = os.open(p, DIRFLAGS, dir_fd=fd)
            os.close(fd)
            fd = nfd
    except BaseException:
        os.close(fd)
        raise
    return fd, parts[-1]


def _kind(st):
    m = st.st_mode
    return ("a symbolic link" if stat.S_ISLNK(m) else "a directory" if stat.S_ISDIR(m) else "not a regular file")


def read_regular(root, rel, missing_ok=False):
    """(bytes, mode & 0o777) of the regular file rel under root, never following a link at the file or on its path.
    The file is lstat-ed, opened O_NOFOLLOW|O_NONBLOCK and fstat-ed; it must be the same regular file both times (no
    check-then-use gap). Missing: None when missing_ok, else UpstreamError. A link, directory, FIFO, device or socket
    at rel, or a link or file on its path, is an UpstreamError."""
    try:
        fd, leaf = open_parent(os.path.abspath(root), rel)
    except FileNotFoundError:
        if missing_ok:
            return None
        raise UpstreamError(f"{rel}: missing")
    except OSError as e:
        if e.errno in _LINK_ERRNOS:
            raise UpstreamError(f"{rel}: a folder on its path is a symbolic link or not a directory; refusing to follow it")
        raise
    try:
        try:
            st = os.stat(leaf, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            if missing_ok:
                return None
            raise UpstreamError(f"{rel}: missing")
        if not stat.S_ISREG(st.st_mode):
            raise UpstreamError(f"{rel}: is {_kind(st)}; refusing to use it" if stat.S_ISLNK(st.st_mode)
                                else f"{rel}: is {_kind(st)}, not a regular file")
        try:
            f = os.open(leaf, os.O_RDONLY | NOFOLLOW | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0),
                        dir_fd=fd)
        except OSError as e:
            if e.errno in _LINK_ERRNOS:
                raise UpstreamError(f"{rel}: became a symbolic link while being read; refusing to follow it")
            raise
    finally:
        os.close(fd)
    with os.fdopen(f, "rb") as fh:
        st2 = os.fstat(fh.fileno())
        if not stat.S_ISREG(st2.st_mode) or (st2.st_dev, st2.st_ino) != (st.st_dev, st.st_ino):
            raise UpstreamError(f"{rel}: changed while being read; refusing to use it")
        return fh.read(), st2.st_mode & 0o777


def lexists_nofollow(root, rel, strict=False):
    """True when something (any kind, a link included) sits at rel under root, found without following a link on
    the path; a link or non-directory on the path counts as not there (nothing beyond it is ever looked at). With
    strict, a link or non-directory on the path is an UpstreamError instead (only a missing folder means absent)."""
    try:
        fd, leaf = open_parent(os.path.abspath(root), rel)
    except FileNotFoundError:
        return False
    except OSError as e:
        if strict and e.errno in _LINK_ERRNOS:
            raise UpstreamError(f"{rel}: a folder on its path is a symbolic link or not a directory; refusing to follow it")
        if strict:
            raise
        return False
    try:
        os.stat(leaf, dir_fd=fd, follow_symlinks=False)
        return True
    except FileNotFoundError:
        return False
    finally:
        os.close(fd)


def rmdir_if_empty(root, rel):
    """Remove the folder rel under root if it is a real, empty directory, reached and inspected only through
    descriptors opened with O_NOFOLLOW (a link at rel or on its path is never followed: nothing outside root is
    listed or removed). True when it was removed."""
    try:
        fd, leaf = open_parent(os.path.abspath(root), rel)
    except OSError:
        return False
    try:
        try:
            dfd = os.open(leaf, DIRFLAGS, dir_fd=fd)                 # fails on a link or a non-directory
        except OSError:
            return False
        try:
            if os.listdir(dfd):
                return False
        finally:
            os.close(dfd)
        try:
            os.rmdir(leaf, dir_fd=fd)                                # never removes through a link (ENOTDIR)
        except OSError:
            return False
        return True
    finally:
        os.close(fd)


def write_regular(root, rel, data, mode=None, mkdirs=False, made=None):
    """Write data to rel under root without following a link at the file or on its path (O_NOFOLLOW at every step);
    whatever is opened must be a regular file (a FIFO or device is refused before anything is written). An existing
    file with other hard links is replaced by a new file instead of being written through, so no other name for the
    same bytes (inside or outside the repository) ever changes."""
    flags = os.O_WRONLY | NOFOLLOW | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
    fd, leaf = open_parent(os.path.abspath(root), rel, mkdirs=mkdirs, made=made)
    try:
        f = os.open(leaf, flags | os.O_CREAT, 0o666, dir_fd=fd)
        st = os.fstat(f)
        if stat.S_ISREG(st.st_mode) and st.st_nlink > 1:
            os.close(f)
            os.unlink(leaf, dir_fd=fd)
            f = os.open(leaf, flags | os.O_CREAT | os.O_EXCL, 0o666, dir_fd=fd)
    finally:
        os.close(fd)
    with os.fdopen(f, "wb") as fh:
        if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
            raise UpstreamError(f"{rel}: not a regular file; refusing to write it")
        fh.truncate(0)
        fh.write(data)
        if mode is not None:
            os.fchmod(fh.fileno(), mode)


# ---------- Copier ----------

def copier_cmd():
    return [sys.executable, "-m", "copier"]


def src_matches(src, slug):
    """The answers file's _src_path must name the pinned upstream (or the UPSTREAM_URL override)."""
    if not isinstance(src, str):
        return False
    if os.environ.get("UPSTREAM_URL") and src == os.environ["UPSTREAM_URL"]:
        return True
    s = src.strip().rstrip("/")
    s = s[:-4] if s.endswith(".git") else s
    return s in (f"gh:{slug}", f"https://github.com/{slug}", f"git+https://github.com/{slug}")


def parse_answers(raw, name):
    """The Copier answers mapping from the file's bytes (read once, with read_regular, by the caller)."""
    import yaml                                         # ships with Copier
    try:
        data = yaml.safe_load(raw.decode("utf-8")) or {}
    except (UnicodeDecodeError, yaml.YAMLError) as e:
        raise UpstreamError(f"{name} is not valid YAML: {e}")
    if not isinstance(data, dict):
        raise UpstreamError(f"{name} is not a mapping")
    return data


def read_answers(root, rel):
    """The answers mapping of root/rel, read without following links (missing, a link or not a regular file: error)."""
    return parse_answers(read_regular(root, rel)[0], rel)


def copier_render(snapshot, tag, answers, answers_name, workdir):
    """Render the release from the verified local snapshot (never the answers file's own source): a throwaway repo
    holding only the answers (the mapping the caller read once), _src_path pointed at the snapshot, then
    `copier recopy --vcs-ref tag`. Returns (render_dir, rendered relative paths without the answers file)."""
    import yaml
    data = dict(answers)
    data["_src_path"] = snapshot
    dst = os.path.join(workdir, "render")
    os.makedirs(dst)
    write_regular(dst, answers_name, ("# Changes here will be overwritten by Copier; do not edit by hand.\n"
                                      + yaml.safe_dump(data, sort_keys=True)).encode("utf-8"), mkdirs=True)
    run(["git", "init", "-q", dst])
    run(["git", "-C", dst, "add", "-A"])
    run(["git", "-C", dst, "-c", "user.name=u", "-c", "user.email=u@example.com", "commit", "-qm", "answers"])
    run(copier_cmd() + ["recopy", "--vcs-ref", tag, "--defaults", "--overwrite", "--skip-tasks", "--quiet",
                        "--answers-file", answers_name, "."], cwd=dst)
    paths = [p for p in walk_files(dst) if p != answers_name]
    return dst, paths


def answers_for_repo(render, answers_name, src_path):
    """The rendered answers file with _src_path restored to the repo's own source (the value read, and checked, from
    the repo's answers file at the start; the snapshot path is temporary)."""
    import yaml
    data = read_answers(render, answers_name)
    data["_src_path"] = src_path
    return ("# Changes here will be overwritten by Copier; do not edit by hand.\n"
            + yaml.safe_dump(data, sort_keys=True)).encode("utf-8")
