#!/usr/bin/env python3
"""Cross-repo audit (run on demand; a weekly schedule is planned): fetch only what the facts need, then run drift over every fact.

    audit.py [--facts docs/architecture/facts.toml] [--data config/arch-doc.data.json]
             [--json REPORT.json] [--repo NAME=PATH ...] [--keep]

Two ways to fetch, per repository (other than this one), from the data file:

- **Path-limited** (`allowed_paths`, e.g. a personal-memory repository limited to `framework`):
  fetched through the GitHub git trees and blobs APIs (`gh api --hostname github.com`) at one
  pinned commit, walking trees by tree SHA only (root tree from the commit object, then each
  subtree's SHA from its parent listing; never a `<commit>:<path>` revspec). The trees above the allowed folder (for a one-level folder, the root tree) are
  listed once, for one purpose: the allowed folder's own entry must be a plain directory (not a
  link, a submodule or a file); those listings stay in memory and only names and modes are read.
  Below it, only the trees on each fact path, the listed directories and the fact files are
  downloaded; no file content outside the allowed folder is ever requested. A link or submodule
  on a fact path, an entry name with a NUL, `/`, `\\`, `.` or `..`, or a blob whose content does
  not hash to its sha stops the audit (the contents API is not used, because it follows links). A clone is refused for such a repository, because git downloads every tree name.
  Config: `"audit": {"<repo>": {"api": "<owner>/<name>"}}`.
- **Clone** (every other repository): `git clone --depth 1 --filter=blob:none --no-checkout`,
  a non-cone sparse checkout of exactly the fact paths, then checkout. Only those file contents
  are fetched, but git downloads the tree objects (all file names) of that commit; there is no
  way around that with a clone (`--filter=tree:0` still fetches the trees a checkout walks), so
  this mode is used only for repositories without a path limit. Config: `{"url": "<clone url>"}`;
  the url must be `https://github.com/<owner>/<repo>` (anything else is an error and nothing is
  cloned), and git runs with `-c protocol.allow=never -c protocol.https.allow=always` and `--`.

Everything goes into a private temporary directory (mode 0700) that is deleted at the end
unless `--keep`. `--repo NAME=PATH` uses an existing checkout instead (tests, offline runs);
drift.py still enforces the path limit and refuses links there.

Exit 0: no drift. 1: drift (the report says what and how to fix). 2: any config, input, fetch or
git error, as one `AUDIT ERROR: ...` line, never a traceback. Read-only: it never pushes,
comments or opens anything; what to do on drift is the caller's job (tools/arch-doc/README.md).
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from _root import repo_root  # noqa: E402
ROOT = repo_root()
import drift  # noqa: E402
import privacy  # noqa: E402

DEFAULT_FACTS = ROOT / "docs" / "architecture" / "facts.toml"
DEFAULT_DATA = ROOT / "config" / "arch-doc.data.json"


class AuditError(Exception):
    pass


# A clone url from the data file: https://github.com/<owner>/<repo> only (optionally `.git`), so no
# option (`--upload-pack=...`), transport helper (`ext::`), local (`file://`), ssh or other host
# can reach `git clone`.
CLONE_URL = re.compile(r"https://github\.com/[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}")


def check_clone_url(url: object) -> str:
    """The url if it is a plain https://github.com/owner/repo url; else AuditError."""
    if (not isinstance(url, str) or not CLONE_URL.fullmatch(url) or ".." in url
            or url.rsplit("/", 1)[1] in {".", ".git"}):
        raise AuditError(f"clone url {url!r} is not https://github.com/<owner>/<repo>; nothing was cloned")
    return url


def env_name(repo: str) -> str:
    return "ARCH_DOC_REPO_" + repo.upper().replace("-", "_")


def repo_facts(facts: list[dict], repo: str, allowed: str) -> list[dict]:
    """This repo's facts, every path checked lexically and against the allowed area first."""
    want = drift.lexical_parts(allowed.strip("/")) if allowed.strip("/") else []
    out = []
    for f in facts:
        if f["repo"] != repo:
            continue
        parts = drift.lexical_parts(f["path"])
        if want and parts[:len(want)] != want:
            raise AuditError(f"fact {f['id']}: path {f['path']!r} is outside the allowed area {allowed!r} of {repo}")
        out.append(f)
    return out


def patterns_for(facts: list[dict]) -> list[str]:
    return sorted({f"/{f['path']}/" if f["check"] == "list-equal" else f"/{f['path']}" for f in facts})


def git(*args: str, cwd: Path | None = None, stdin: str | None = None) -> str:
    try:
        r = subprocess.run(["git", *args], cwd=cwd, input=stdin, capture_output=True, text=True, check=False,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except OSError as e:
        raise AuditError(f"git could not run: {e}") from None
    if r.returncode != 0:
        last = r.stderr.strip().splitlines()[-1] if r.stderr.strip() else f"exit {r.returncode}"
        raise AuditError(f"git {args[0]} failed: {last}")
    return r.stdout


def clone(url: str, dest: Path, patterns: list[str]) -> None:
    url = check_clone_url(url)  # again here, so no caller can skip it
    git("-c", "protocol.allow=never", "-c", "protocol.https.allow=always", "clone", "--quiet", "--depth", "1",
        "--filter=blob:none", "--no-checkout", "--", url, str(dest))
    git("sparse-checkout", "set", "--no-cone", "--stdin", cwd=dest, stdin="\n".join(patterns))
    git("checkout", "--quiet", cwd=dest)


def head(dest: Path) -> tuple[str, str]:
    sha = git("rev-parse", "--short=7", "HEAD", cwd=dest).strip()
    date = git("log", "-1", "--format=%cs", cwd=dest).strip()
    return sha, date


API_HOST = "github.com"
API_BASE = "https://api.github.com/repos/"
SLUG = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
BAD_MODES = {"120000": "symbolic link", "160000": "submodule"}
FILE_MODES = {"100644", "100755"}
TREE_MODE = "040000"


def git_blob_sha(content: bytes) -> str:
    """The git object id of a blob with this content."""
    return hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()


def gh_api(endpoint: str) -> bytes | None:
    """GET one GitHub API endpoint with the gh CLI, pinned to github.com (GH_HOST and similar
    overrides are dropped for the child). None on 404; AuditError on anything else. gh follows
    HTTP redirects; every response's own `url` is checked against the expected repo, so a
    redirect to another repo or host fails."""
    env = {k: v for k, v in os.environ.items() if k not in ("GH_HOST", "GH_REPO", "GH_ENTERPRISE_TOKEN",
                                                              "GITHUB_ENTERPRISE_TOKEN")}
    try:
        r = subprocess.run(["gh", "api", "--hostname", API_HOST, endpoint], capture_output=True, check=False, env=env)
    except OSError as e:
        raise AuditError(f"gh could not run: {e}") from None
    if r.returncode != 0:
        err = r.stderr.decode("utf-8", "replace")
        if "HTTP 404" in err:
            return None
        raise AuditError(f"gh api failed ({err.strip().splitlines()[-1] if err.strip() else r.returncode})")
    return r.stdout


def _obj(body: bytes, slug: str, kind: str) -> dict:
    """Parse a response and check it describes `kind` in exactly this repo (no redirect elsewhere)."""
    try:
        obj = json.loads(body)
    except (ValueError, TypeError) as e:
        raise AuditError(f"unexpected API response ({type(e).__name__})") from None
    if not isinstance(obj, dict):
        raise AuditError("unexpected API response shape")
    url = obj.get("url")
    if not isinstance(url, str) or not url.lower().startswith(f"{API_BASE}{slug.lower()}/{kind}/"):
        raise AuditError(f"API response is not a {kind} of {slug} (redirected or unexpected)")
    return obj


def fetch_api(slug: str, facts: list[dict], dest: Path, api=gh_api, allowed: str = "") -> tuple[str, str]:
    """Mirror exactly the fact paths of one pinned commit into dest, using only the git trees and
    blobs APIs (never the contents API, which follows symbolic links):
    - the allowed folder's own entry is checked in the trees above it (the root tree for a
      one-level folder): a plain directory (040000, type tree), else AUDIT ERROR;
    - trees are fetched by tree SHA only (`git/trees/<tree sha>`): the root tree's SHA from
      `git/commits/<commit sha>`, every other one from its parent listing; each response's
      `sha` must equal the requested one, and a truncated listing stops the audit;
    - any entry on or above a fact path with mode 120000 (link) or 160000 (submodule), or a
      malformed entry name, stops the audit: AUDIT ERROR and nothing is written;
    - file content comes from the blob the tree names; the response's sha must match and the
      decoded content must hash to it (sha1 of `blob <len>\\0<content>`);
    - an entry name with a NUL is malformed;
    - directory listings become empty placeholders (names only); links in them are skipped."""
    if not SLUG.match(slug or "") or any(part in (".", "..") for part in slug.split("/")):
        raise AuditError(f"bad repository slug {slug!r}")
    prefix = drift.lexical_parts(allowed.strip("/")) if allowed.strip("/") else []
    if not prefix:
        raise AuditError("the API mode needs an allowed folder")
    try:
        return _fetch_api(slug, facts, dest, api, prefix)
    except (KeyError, TypeError, AttributeError, ValueError) as e:
        if isinstance(e, AuditError):
            raise
        raise AuditError(f"unexpected API response ({type(e).__name__})") from None


def _fetch_api(slug: str, facts: list[dict], dest: Path, api, prefix: list[str]) -> tuple[str, str]:
    body = api(f"repos/{slug}/commits/HEAD")
    if body is None:
        raise AuditError(f"repository {slug} not found")
    commit = _obj(body, slug, "commits")
    sha = commit["sha"]
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise AuditError("unexpected commit id in the API response")
    # Trees are fetched by tree SHA only, never by a `<commit>:<path>` revspec: the root tree's SHA
    # comes from the commit object, every other one from its parent listing.
    raw = api(f"repos/{slug}/git/commits/{sha}")
    if raw is None:
        raise AuditError("commit object missing")
    cobj = _obj(raw, slug, "git/commits")
    root_tree = cobj["tree"]["sha"]
    if cobj["sha"] != sha or not isinstance(root_tree, str) or not re.fullmatch(r"[0-9a-f]{40}", root_tree):
        raise AuditError("the commit object does not match the pinned commit")
    trees: dict[str, dict | None] = {}

    def tree(path: str) -> dict | None:
        """The listing of the tree at `path` ("" is the root), or None when it is not there."""
        if path not in trees:
            if path:
                parent, _, name = path.rpartition("/")
                listing = tree(parent)
                entry = listing.get(name) if listing is not None else None
                if entry is None:
                    trees[path] = None
                    return None
                if entry["mode"] in BAD_MODES:
                    raise AuditError(f"a {BAD_MODES[entry['mode']]} at {path!r}; never followed")
                if entry["mode"] != TREE_MODE or entry["type"] != "tree":
                    trees[path] = None
                    return None
                tsha = entry["sha"]
            else:
                tsha = root_tree
            if not re.fullmatch(r"[0-9a-f]{40}", tsha):
                raise AuditError(f"unexpected tree id under {path!r}")
            raw = api(f"repos/{slug}/git/trees/{tsha}")
            if raw is None:
                raise AuditError(f"tree missing under {path!r}")
            obj = _obj(raw, slug, "git/trees")
            if obj["sha"] != tsha:
                raise AuditError(f"tree response for {path!r} does not match the requested tree")
            if obj.get("truncated"):
                raise AuditError(f"tree listing truncated under {path!r}")
            entries = {}
            for e in obj["tree"]:
                name, mode, kind, esha = e["path"], e["mode"], e["type"], e["sha"]
                if not all(isinstance(x, str) for x in (name, mode, kind, esha)):
                    raise AuditError("unexpected tree entry")
                if not name or "/" in name or "\\" in name or "\0" in name or name in (".", ".."):
                    raise AuditError(f"malformed entry name under {path!r}")
                entries[name] = {"mode": mode, "type": kind, "sha": esha}
            trees[path] = entries
        return trees[path]

    # The allowed folder itself: its own entry in each tree above it (the root tree, listed once,
    # names and modes only, kept in memory) must be a plain directory, never a link or a submodule.
    for i in range(len(prefix)):
        listing = tree("/".join(prefix[:i]))
        entry = listing.get(prefix[i]) if listing is not None else None
        if entry is None:
            raise AuditError("the allowed folder is missing at the pinned commit")
        if entry["mode"] in BAD_MODES or entry["mode"] != TREE_MODE or entry["type"] != "tree":
            raise AuditError(f"the allowed folder is not a plain directory "
                             f"({BAD_MODES.get(entry['mode'], 'mode ' + entry['mode'])}); never followed")

    plan: dict[str, object] = {}  # path -> "dir" | ("list", names) | bytes; written only at the end
    for f in sorted(facts, key=lambda x: x["check"] != "list-equal"):
        parts = drift.lexical_parts(f["path"])
        if parts[:len(prefix)] != prefix:
            raise AuditError(f"fact {f['id']}: outside the allowed folder")
        kind, entry = "tree", None
        for i in range(len(prefix), len(parts)):
            listing = tree("/".join(parts[:i]))
            if listing is None:
                kind = None
                break
            entry = listing.get(parts[i])
            if entry is None:
                kind = None
                break
            if entry["mode"] in BAD_MODES:
                raise AuditError(f"fact {f['id']}: a {BAD_MODES[entry['mode']]} on its path; never followed")
            kind = entry["type"]
            if i < len(parts) - 1 and kind != "tree":
                kind = None
                break
        if kind is None:
            continue  # missing: drift reports it
        path = "/".join(parts)
        if kind == "tree":
            listing = tree(path)
            if listing is None:
                continue
            names = [(n, e["type"]) for n, e in listing.items() if e["mode"] not in BAD_MODES]
            plan.setdefault(path, ("list", names))
        elif kind == "blob" and entry is not None and entry["mode"] in FILE_MODES:
            if not re.fullmatch(r"[0-9a-f]{40}", entry["sha"]):
                raise AuditError(f"fact {f['id']}: unexpected blob id in the tree listing")
            raw = api(f"repos/{slug}/git/blobs/{entry['sha']}")
            if raw is None:
                raise AuditError(f"fact {f['id']}: blob missing")
            blob = _obj(raw, slug, "git/blobs")
            if blob["sha"] != entry["sha"] or blob.get("encoding") != "base64":
                raise AuditError(f"fact {f['id']}: blob does not match its tree entry")
            content = base64.b64decode(blob["content"], validate=False)
            if git_blob_sha(content) != entry["sha"]:
                raise AuditError(f"fact {f['id']}: blob content does not match its sha")
            plan[path] = content
        else:
            raise AuditError(f"fact {f['id']}: unexpected entry type")
    # Everything checked: now write.
    dest.mkdir(parents=True, exist_ok=True)
    for path, item in sorted(plan.items(), key=lambda kv: not isinstance(kv[1], tuple)):
        target = dest.joinpath(*path.split("/"))
        if isinstance(item, tuple):
            target.mkdir(parents=True, exist_ok=True)
            for name, t in item[1]:
                if t == "tree":
                    (target / name).mkdir(exist_ok=True)
                elif not (target / name).exists():
                    (target / name).touch()
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(item)
    date = commit.get("commit", {}).get("committer", {}).get("date", "")
    return sha[:7], date[:10] if isinstance(date, str) else ""


def audit(facts_path: Path, data: dict, given: dict[str, Path], workdir: Path, out=print,
          api=gh_api) -> tuple[int, dict]:
    saved = {k: v for k, v in os.environ.items() if k.startswith("ARCH_DOC_REPO_")}
    try:
        return _audit(facts_path, data, given, workdir, out, api)
    finally:
        for k in [k for k in os.environ if k.startswith("ARCH_DOC_REPO_")]:
            del os.environ[k]
        os.environ.update(saved)


def _audit(facts_path: Path, data: dict, given: dict[str, Path], workdir: Path, out, api) -> tuple[int, dict]:
    facts = drift.load_facts(facts_path)
    here = data.get("verified_repo", "harness")
    cfg = data.get("audit", {})
    repos = sorted({f["repo"] for f in facts} - {here})
    report: dict = {"date": dt.date.today().isoformat(), "repos": {}}
    plans = {}
    for repo in repos:  # validate everything before any fetch
        allowed = drift.allowed_for(repo, data)
        plans[repo] = repo_facts(facts, repo, allowed)
        if repo in given:
            if not given[repo].is_dir():
                raise AuditError(f"--repo {repo}: not a directory")
        elif allowed.strip("/"):
            if not cfg.get(repo, {}).get("api"):
                raise AuditError(f"{repo} is path-limited; the audit map needs an `api` slug (a clone would fetch "
                                 "every file name)")
        elif not cfg.get(repo, {}).get("url"):
            raise AuditError(f"no clone url for {repo} in the data file's audit map")
        else:
            check_clone_url(cfg[repo]["url"])
    for repo in repos:
        sha, date = "unknown", ""
        if repo in given:
            path = given[repo]
            try:
                sha, date = head(path)
            except AuditError:
                pass
        elif drift.allowed_for(repo, data).strip("/"):
            path = workdir / repo
            sha, date = fetch_api(cfg[repo]["api"], plans[repo], path, api, drift.allowed_for(repo, data))
        else:
            path = workdir / repo
            clone(cfg[repo]["url"], path, patterns_for(plans[repo]))
            sha, date = head(path)
        os.environ[env_name(repo)] = str(path)
        report["repos"][repo] = {"sha": sha, "date": date, "facts": len(plans[repo])}
    lines: list[str] = []
    code = drift.run(facts_path, data, False, out=lines.append)
    try:
        sha, date = head(ROOT)
    except AuditError:
        sha, date = "unknown", ""
    report["repos"][here] = {"sha": sha, "date": date, "facts": sum(f["repo"] == here for f in facts)}
    drifted = [line for line in lines if line.startswith("DRIFT")]
    for repo, info in report["repos"].items():
        ids = {f["id"] for f in facts if f["repo"] == repo}
        info["drift"] = sum(line.split()[1].rstrip(":") in ids for line in drifted)
    report["drift"] = drifted
    out(f"arch-doc audit {report['date']}: {len(facts)} facts, {len(drifted)} problem(s)")
    for repo, info in sorted(report["repos"].items()):
        out(f"  {repo}@{info['sha']} ({info['date']}): {info['facts']} facts, {info['drift']} drift")
    for line in drifted:
        out(line)
    out(f"STATUS arch-doc audit {report['date']}: {'clean' if code == 0 else f'{len(drifted)} drift'}")
    return code, report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--facts", default=str(DEFAULT_FACTS))
    ap.add_argument("--data", default=str(DEFAULT_DATA))
    ap.add_argument("--json", help="write the report (shas, dates, counts, drift lines) here")
    ap.add_argument("--repo", action="append", default=[], metavar="NAME=PATH", help="use this checkout, no fetch")
    ap.add_argument("--keep", action="store_true", help="keep the fetched copies")
    args = ap.parse_args(argv)
    workdir = None
    try:
        data = privacy.load_data(args.data)
        given = {}
        for item in args.repo:
            name, _, path = item.partition("=")
            if not name or not path:
                raise AuditError(f"--repo {item!r} is not NAME=PATH")
            given[name] = Path(path)
        workdir = Path(tempfile.mkdtemp(prefix="arch-doc-audit-"))  # mode 0700
        os.chmod(workdir, 0o700)
        code, report = audit(Path(args.facts), data, given, workdir)
        if args.json:
            Path(args.json).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        return code
    except (AuditError, ValueError, OSError, tomllib.TOMLDecodeError, KeyError, TypeError, AttributeError) as e:  # never a traceback
        print(f"AUDIT ERROR: {e}")
        return 2
    finally:
        if workdir is not None:
            if args.keep:
                print(f"fetched copies kept in {workdir}")
            else:
                shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
