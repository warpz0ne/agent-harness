#!/usr/bin/env python3
"""Fail when code or config names a retired or deprecated Claude model ID.

model_guard.py [PATH ...]: scan (default "."), exit 1 on a match, printing only path:line: model-id.
model_guard.py --check-source: compare the list with Anthropic's public page, exit 2 if stale.
Standard library only; no API key.
"""
import argparse
import os
import re
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIST = HERE / "retired-claude-models.txt"
SOURCE = "https://platform.claude.com/docs/en/about-claude/model-deprecations.md"
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "site-packages"}
# File names never read (for example local secret stores): none by default; add a comma-separated list in
# MODEL_GUARD_SKIP_FILES.
SKIP_FILES = {n.strip() for n in os.environ.get("MODEL_GUARD_SKIP_FILES", "").split(",") if n.strip()}
ALLOW = "model-guard: allow"
MAX_BYTES = 2_000_000


def load(path=LIST):
    entries = []
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            status, model, date, repl = line.split()
            if status not in ("retired", "deprecated"):
                raise ValueError(f"bad status in list: {status}")
            entries.append((status, model, date, repl))
    return entries


def pattern(model):
    # A whole ID: not preceded by a letter, digit or '-'. It may carry a date suffix (-YYYYMMDD) and a
    # cloud version tag (-v1:0); after that, no more ID text (letters, digits, or '.'/'-' + a letter or
    # digit). So an ID ending -4-1 never matches one ending -4-10, and a trailing full stop is fine.
    return re.compile(r"(?<![A-Za-z0-9-])" + re.escape(model)
                      + r"(?:-\d{8})?(?:-v\d+(?::\d+)?)?(?![A-Za-z0-9]|[.-][A-Za-z0-9])")


def scan_text(text, entries):
    rules = [(pattern(m), s, m, d, r) for s, m, d, r in entries]
    for n, line in enumerate(text.splitlines(), 1):
        if ALLOW in line:
            continue
        for rx, status, model, date, repl in rules:
            if rx.search(line):
                yield n, status, model, date, repl
                break


def files(paths, skip):
    for p in paths:
        p = Path(p)
        if p.is_file():
            yield p
            continue
        for root, dirs, names in os.walk(p):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and (Path(root) / d).resolve() not in skip]
            for name in names:
                f = Path(root) / name
                if name not in SKIP_FILES and f.resolve() not in skip:
                    yield f


def scan(paths, entries, skip=()):
    skip = {Path(s).resolve() for s in skip}
    hits = []
    for f in files(paths, skip):
        try:
            if f.stat().st_size > MAX_BYTES:
                continue
            data = f.read_bytes()
        except OSError:
            continue
        if b"\0" in data[:4096]:
            continue
        for n, status, model, date, repl in scan_text(data.decode("utf-8", "replace"), entries):
            hits.append((str(f), n, status, model, date, repl))
    return hits


def page_ids(md):
    """IDs the page marks Retired or Deprecated, and IDs it marks Active."""
    bad, active = set(), set()
    for line in md.splitlines():
        cells = [c.strip().strip("`") for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and cells[0].startswith("claude-"):
            (active if cells[1] == "Active" else bad).add(cells[0])
        elif len(cells) == 3 and cells[1].startswith("claude-"):
            bad.add(cells[1])
    return bad, active


def check_source(entries, md):
    bad, active = page_ids(md)
    rules = [pattern(m) for _, m, _, _ in entries]
    missing = sorted(m for m in bad if not any(rx.search(m) for rx in rules))
    wrong = sorted(m for m in active if any(rx.search(m) for rx in rules))
    return bad, missing, wrong


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="*", default=["."])
    ap.add_argument("--list", default=str(LIST))
    ap.add_argument("--check-source", action="store_true")
    a = ap.parse_args(argv)
    entries = load(a.list)
    if a.check_source:
        req = urllib.request.Request(SOURCE, headers={"User-Agent": "model-guard/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                md = r.read().decode("utf-8", "replace")
        except OSError as e:
            print(f"model-guard: could not fetch {SOURCE}: {e}")
            return 2
        bad, missing, wrong = check_source(entries, md)
        if not bad:
            print("model-guard: could not read the page's tables; check it by hand")
            return 2
        for m in missing:
            print(f"model-guard: the page lists {m} as retired or deprecated; add it to the list")
        for m in wrong:
            print(f"model-guard: the page lists {m} as Active; remove it from the list")
        if missing or wrong:
            return 2
        print(f"model-guard: list matches the page ({len(bad)} retired or deprecated IDs)")
        return 0
    hits = scan(a.paths, entries, skip=[a.list, HERE / "tests"])
    for f, n, _status, model, _date, _repl in hits:
        print(f"{f}:{n}: {model}")
    if hits:
        return 1
    print("model-guard: no retired or deprecated Claude model IDs found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
