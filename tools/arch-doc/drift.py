#!/usr/bin/env python3
"""Check that the facts an architecture spec states still hold in their source repositories.

    drift.py [--facts docs/architecture/facts.toml] [--local]   # check (exit 1 on drift)
    drift.py --rehash ID [ID ...]                               # accept the source as it is now

facts.toml holds [[fact]] tables. Every fact has `id`, `claim`, `repo`, `path` and `check`:

| check          | extra keys                     | passes when                                          |
|----------------|--------------------------------|------------------------------------------------------|
| `exists`       | (none)                         | the file or directory exists                         |
| `grep`         | `pattern` (Python regex)       | the pattern is found in the file (re.MULTILINE)       |
| `section-hash` | `heading`, `sha256`            | the section under that exact heading line is unchanged|
| `count`        | `pattern`, `expected`          | the pattern matches exactly `expected` times          |
| `list-equal`   | `expected` (list), `kind`      | the names in the directory (`dirs` or `files`) equal  |

A section runs from its heading line to the next heading of the same or a higher level.

Chapters and the public post (`public/post.md`) cite facts with HTML comments
`<!-- fact:ID -->`. drift.py also fails on a cited id that is not in facts.toml and on a fact that
nothing cites; citations are collected from every *.md under the facts file's folder, so the
chapters, the README and the public post all count.

Repositories: the data file's `verified_repo` is this checkout (the consuming repo root). Others are found through the data file's `repos` map
(paths relative to this checkout), overridable with ARCH_DOC_REPO_<NAME> (upper case, "-" as
"_"). There is no git fallback: a file missing from the working tree is DRIFT.
`--local` checks only facts whose repo is this one and prints SKIP for the others.

Python standard library only (tomllib).
"""

from __future__ import annotations

import argparse
import hashlib
import os
import posixpath
import re
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from _root import repo_root  # noqa: E402
ROOT = repo_root()
import privacy  # noqa: E402

DEFAULT_FACTS = ROOT / "docs" / "architecture" / "facts.toml"
DEFAULT_DATA = ROOT / "config" / "arch-doc.data.json"
CHECKS = {"exists", "grep", "section-hash", "count", "list-equal"}
CITE = re.compile(r"<!--\s*fact:([A-Za-z0-9_.-]+)\s*-->")
HEADING = re.compile(r"^(#{1,6})\s")


class PathRefused(ValueError):
    """A fact path that is not allowed: a config error. Messages name only the configured fact
    path, never what a link points to or anything read outside the allowed area."""


def lexical_parts(path: str) -> list[str]:
    """Split a fact path, refusing anything but plain relative segments (every repo)."""
    if not isinstance(path, str) or not path or "\\" in path or path.startswith(("/", "~")) \
            or re.match(r"^[A-Za-z]:", path):
        raise PathRefused(f"path {path!r} must be a plain relative path (no backslash, drive or leading / or ~)")
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise PathRefused(f"path {path!r} has an empty, '.' or '..' segment")
    return parts


class Repo:
    """Read-only view of a working tree, fail closed:
    - no git fallback: a file missing from the working tree is missing (DRIFT);
    - an optional allowed prefix (data file, `allowed_paths`): a path outside it is refused;
    - no symbolic link is followed anywhere in a fact path, and the resolved path must stay
      inside the allowed area (Path.is_relative_to, not a string prefix)."""

    def __init__(self, root: Path, allowed: str = ""):
        self.root = root
        self.allowed = lexical_parts(allowed.strip("/")) if allowed.strip("/") else []

    def _p(self, path: str) -> Path | None:
        parts = lexical_parts(path)
        if self.allowed and parts[:len(self.allowed)] != self.allowed:
            raise PathRefused(f"path {path!r} is outside the allowed area {'/'.join(self.allowed)!r}")
        root = self.root.resolve(strict=True)
        base = root.joinpath(*self.allowed)
        cur = root
        for part in parts:  # walk without following any link
            cur = cur / part
            if cur.is_symlink():
                raise PathRefused(f"path {path!r} goes through a symbolic link; links are never followed")
            if not cur.exists():
                return None
        res = cur.resolve(strict=True)
        if not res.is_relative_to(base) or res == root:
            raise PathRefused(f"path {path!r} resolves outside the allowed area")
        return res

    def available(self) -> bool:
        return self.root.is_dir()

    def exists(self, path: str) -> bool:
        return self._p(path) is not None

    def read(self, path: str) -> str | None:
        p = self._p(path)
        return p.read_text(encoding="utf-8") if p is not None and p.is_file() else None

    def names(self, path: str, kind: str) -> list[str] | None:
        p = self._p(path)
        if p is None or not p.is_dir():
            return None
        want_dir = kind == "dirs"
        # Entries that are links are skipped, never followed.
        return sorted(c.name for c in p.iterdir() if not c.name.startswith(".") and not c.is_symlink()
                      and c.is_dir() == want_dir and c.name not in ("__pycache__", "node_modules"))


def section(text: str, heading: str) -> str | None:
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.rstrip() == heading.rstrip():
            m = HEADING.match(line)
            level = len(m.group(1)) if m else 7
            body = [line]
            for nxt in lines[i + 1:]:
                h = HEADING.match(nxt)
                if h and len(h.group(1)) <= level:
                    break
                body.append(nxt)
            return "\n".join(body).strip() + "\n"
    return None


def section_sha(text: str, heading: str) -> str | None:
    s = section(text, heading)
    return hashlib.sha256(s.encode("utf-8")).hexdigest() if s is not None else None


def check_path(fid: str, path: str) -> None:
    """Config-time check for every repo: a plain relative path with no '.', '..' or empty segment."""
    try:
        lexical_parts(path)
    except PathRefused as e:
        raise PathRefused(f"fact {fid}: {e}") from None


def load_facts(path: Path) -> list[dict]:
    with open(path, "rb") as fh:
        facts = tomllib.load(fh).get("fact", [])
    seen: set[str] = set()
    for f in facts:
        for key in ("id", "claim", "repo", "path", "check"):
            if key not in f:
                raise ValueError(f"fact {f.get('id', '?')}: missing `{key}`")
        if f["check"] not in CHECKS:
            raise ValueError(f"fact {f['id']}: unknown check {f['check']!r}")
        for key in ("id", "repo", "path", "claim"):
            if not isinstance(f[key], str) or not f[key].strip():
                raise ValueError(f"fact {f.get('id', '?')}: `{key}` must be a non-empty string")
        check_path(f["id"], f["path"])
        need = {"grep": ("pattern",), "count": ("pattern", "expected"), "section-hash": ("heading", "sha256"),
                "list-equal": ("expected",), "exists": ()}[f["check"]]
        for key in need:
            if key not in f:
                raise ValueError(f"fact {f['id']}: `{f['check']}` needs `{key}`")
        for key in ("pattern", "heading"):
            if key in need and (not isinstance(f[key], str) or not f[key].strip()):
                raise ValueError(f"fact {f['id']}: `{key}` must not be empty")
        if "pattern" in need:
            try:
                re.compile(f["pattern"])
            except re.error as e:
                raise ValueError(f"fact {f['id']}: bad pattern: {e}") from e
        if f["id"] in seen:
            raise ValueError(f"fact {f['id']}: duplicate id")
        seen.add(f["id"])
    return facts


def evaluate(fact: dict, repo: Repo) -> str | None:
    """None when the fact holds; otherwise a one-line reason with how to fix it."""
    fid, path, check = fact["id"], fact["path"], fact["check"]
    if check == "exists":
        return None if repo.exists(path) else f"{path} no longer exists; update the chapter and the fact"
    if check == "list-equal":
        got = repo.names(path, fact.get("kind", "dirs"))
        if got is None:
            return f"{path} is not a directory; update the chapter and the fact"
        want = sorted(fact["expected"])
        if got == want:
            return None
        added, gone = sorted(set(got) - set(want)), sorted(set(want) - set(got))
        return (f"{path}: added {added or '-'}, removed {gone or '-'}; update the chapter, then "
                f"`drift.py --rehash {fid}`")
    text = repo.read(path)
    if text is None:
        return f"{path} not readable; update the chapter and the fact"
    if check == "grep":
        if re.search(fact["pattern"], text, re.MULTILINE):
            return None
        return f"pattern no longer found in {path}; re-read the source, fix the chapter and the pattern"
    if check == "count":
        n = len(re.findall(fact["pattern"], text, re.MULTILINE))
        if n == int(fact["expected"]):
            return None
        return (f"{path}: {n} matches, expected {fact['expected']}; update the chapter, then "
                f"`drift.py --rehash {fid}`")
    if check == "section-hash":
        got = section_sha(text, fact["heading"])
        if got is None:
            return f"heading {fact['heading']!r} not found in {path}; fix the chapter and the fact"
        if got == fact.get("sha256"):
            return None
        return (f"section {fact['heading']!r} in {path} changed; update the chapter, then "
                f"`drift.py --rehash {fid}`")
    return f"unknown check {check}"


def allowed_for(name: str, data: dict) -> str:
    value = "" if name.startswith("_") else data.get("allowed_paths", {}).get(name, "")
    if not isinstance(value, str):
        raise ValueError(f"allowed_paths.{name} must be a string")
    return value


def repo_for(name: str, data: dict, base: Path = ROOT) -> Repo:
    if name == data.get("verified_repo", "local"):
        return Repo(base, allowed_for(name, data))
    env = os.environ.get("ARCH_DOC_REPO_" + name.upper().replace("-", "_"))
    rel = data.get("repos", {}).get(name)
    root = Path(env) if env else (base / rel).resolve() if rel else base.parent / name
    return Repo(root, allowed_for(name, data))


def citations(doc_root: Path) -> dict[str, list[str]]:
    cited: dict[str, list[str]] = {}
    for md in sorted(doc_root.rglob("*.md")):
        for m in CITE.finditer(md.read_text(encoding="utf-8")):
            cited.setdefault(m.group(1), []).append(str(md.relative_to(doc_root)))
    return cited


def run(facts_path: Path, data: dict, local: bool, out=print, base: Path = ROOT) -> int:
    facts = load_facts(facts_path)
    here = data.get("verified_repo", "local")
    for fact in facts:  # every path is checked against its repo's allowed area before any read
        allowed = allowed_for(fact["repo"], data).strip("/")
        if allowed:
            want = lexical_parts(allowed)
            if lexical_parts(fact["path"])[:len(want)] != want:
                raise PathRefused(f"fact {fact['id']}: path {fact['path']!r} is outside the allowed area "
                                  f"{allowed!r} of {fact['repo']}")
    drifted = 0
    counts = {"OK": 0, "SKIP": 0, "DRIFT": 0}
    for fact in facts:
        if local and fact["repo"] != here:
            out(f"SKIP {fact['id']} ({fact['repo']}: other repo, left out by --local)")
            counts["SKIP"] += 1
            continue
        repo = repo_for(fact["repo"], data, base)
        if not repo.available():
            out(f"DRIFT {fact['id']}: repo {fact['repo']} not found at {repo.root}; set ARCH_DOC_REPO_"
                f"{fact['repo'].upper().replace('-', '_')}")
            drifted += 1
            counts["DRIFT"] += 1
            continue
        why = evaluate(fact, repo)
        if why:
            out(f"DRIFT {fact['id']}: {why}")
            drifted += 1
            counts["DRIFT"] += 1
        else:
            counts["OK"] += 1
    ids = {f["id"] for f in facts}
    cited = citations(facts_path.parent)
    for cid, where in sorted(cited.items()):
        if cid not in ids:
            out(f"DRIFT {cid}: cited in {', '.join(sorted(set(where)))} but not in {facts_path.name}")
            drifted += 1
    for fid in sorted(ids - set(cited)):
        out(f"DRIFT {fid}: no chapter or public post cites it; cite it with <!-- fact:{fid} --> or remove it")
        drifted += 1
    out(f"summary: {counts['OK']} ok, {counts['SKIP']} skipped, {drifted} problem(s), {len(facts)} facts")
    return 1 if drifted else 0


def _set_key(block: str, key: str, value: str) -> str:
    pat = re.compile(rf"(?m)^{re.escape(key)}\s*=.*$")
    line = f"{key} = {value}"
    if pat.search(block):
        return pat.sub(lambda _m: line, block, count=1)
    return block.rstrip("\n") + "\n" + line + "\n"


def _toml_list(items: list[str]) -> str:
    return "[" + ", ".join('"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"' for s in items) + "]"


def rehash(facts_path: Path, data: dict, ids: list[str], out=print, base: Path = ROOT) -> int:
    """Fail closed: a missing repo, an unreadable file or a missing directory is an error, and
    if any id fails nothing is written."""
    text = facts_path.read_text(encoding="utf-8")
    facts = {f["id"]: f for f in load_facts(facts_path)}
    parts = re.split(r"(?m)^(?=\[\[fact\]\]\s*$)", text)
    failed = 0
    done = []
    for fid in ids:
        fact = facts.get(fid)
        if fact is None:
            out(f"FAIL {fid}: no such fact")
            failed += 1
            continue
        repo = repo_for(fact["repo"], data, base)
        if not repo.available():
            out(f"FAIL {fid}: repo {fact['repo']} not found at {repo.root}")
            failed += 1
            continue
        idx = next(i for i, p in enumerate(parts) if re.search(rf'(?m)^id\s*=\s*"{re.escape(fid)}"\s*$', p))
        block = parts[idx]
        check = fact["check"]
        if check in ("section-hash", "count"):
            source = repo.read(fact["path"])
            if source is None:
                out(f"FAIL {fid}: {fact['path']} not readable in {fact['repo']}")
                failed += 1
                continue
            if check == "section-hash":
                sha = section_sha(source, fact["heading"])
                if sha is None:
                    out(f"FAIL {fid}: heading not found")
                    failed += 1
                    continue
                block = _set_key(block, "sha256", f'"{sha}"')
            else:
                block = _set_key(block, "expected", str(len(re.findall(fact["pattern"], source, re.MULTILINE))))
        elif check == "list-equal":
            names = repo.names(fact["path"], fact.get("kind", "dirs"))
            if names is None:
                out(f"FAIL {fid}: {fact['path']} is not a directory in {fact['repo']}")
                failed += 1
                continue
            block = _set_key(block, "expected", _toml_list(names))
        else:
            out(f"FAIL {fid}: `{check}` facts have nothing to rehash; edit the pattern or path")
            failed += 1
            continue
        parts[idx] = block
        done.append(fid)
    if failed:
        out(f"nothing written: {failed} id(s) failed")
        return 1
    facts_path.write_text("".join(parts), encoding="utf-8")
    for fid in done:
        out(f"rehashed {fid}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--facts", default=str(DEFAULT_FACTS))
    ap.add_argument("--data", default=str(DEFAULT_DATA))
    ap.add_argument("--local", action="store_true", help="only this repo's facts; SKIP the rest")
    ap.add_argument("--rehash", nargs="+", metavar="ID")
    args = ap.parse_args(argv)
    try:
        data = privacy.load_data(args.data)
        if args.rehash:
            return rehash(Path(args.facts), data, args.rehash)
        return run(Path(args.facts), data, args.local)
    except (ValueError, tomllib.TOMLDecodeError, OSError, re.error) as e:  # never a traceback
        print(f"CONFIG ERROR: {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
