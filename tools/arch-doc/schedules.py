#!/usr/bin/env python3
"""Keep the schedule picture's generated part and chapter 15's tables current.

Standard library only. The data file is config/arch-doc.schedules.json: `jobs` are hand-written (the
orchestrator's tasks, generic purposes only), `repo_run_jobs` are generated here from every listed repo's
GitHub Actions `schedule:` crons (`.github/workflows/*.yml` and `.yaml`). The data file's `verified_repo` is this checkout; another
repo is scanned only when its checkout is given with `--repo NAME=PATH` (or `ARCH_DOC_REPO_<NAME>`, the
audit's convention). Entries of a repo that is not given are kept as they are, so a run in the local repo's CI (no
other checkouts) still checks its own entries.

Chapter 15 (docs/architecture/chapters/15-schedules.md) gets two tables between markers:
`<!-- schedules:assistant:begin/end -->` (orchestrator-run and provider-native jobs) and
`<!-- schedules:actions:begin/end -->` (repo-run jobs).

`--check` exits 1 when the data file or the chapter is out of date; otherwise both are rewritten in place.
Exit 2 on a usage or input error.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _root import repo_root  # noqa: E402

ROOT = repo_root()
CHAPTER = ROOT / "docs/architecture/chapters/15-schedules.md"
CONFIG = ROOT / "config/arch-doc.schedules.json"


def _here() -> str:
    """This repository's name in the data file (`verified_repo`), so its own workflows are scanned from ROOT."""
    try:
        return json.loads((ROOT / "config/arch-doc.data.json").read_text(encoding="utf-8")).get("verified_repo") or "local"
    except (OSError, ValueError):
        return "local"


HERE = _here()

DAYS = ["Sundays", "Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays"]
CRON_LINE = re.compile(r"""^\s*-\s*cron:\s*["']([^"']+)["']""")


class Fail(Exception):
    pass


def env_name(repo: str) -> str:
    return "ARCH_DOC_REPO_" + re.sub(r"[^A-Za-z0-9]", "_", repo).upper()


def crons(path: Path) -> list[str]:
    """The cron strings in a workflow's `schedule:` block (line based; no YAML library)."""
    out, in_sched, indent = [], False, 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if re.match(r"^\s*schedule:\s*(#.*)?$", line):
            in_sched, indent = True, len(line) - len(line.lstrip())
            continue
        if not in_sched:
            continue
        m = CRON_LINE.match(line)
        if m:
            out.append(m.group(1).strip())
        elif line.strip() and not line.strip().startswith("#") and len(line) - len(line.lstrip()) <= indent:
            in_sched = False
    return out


def _fmt(h: int, m: int) -> str:
    return f"{(h % 12) or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


def plain_et(cron: str) -> str:
    """Plain English for a simple UTC cron (minute, hour, day of month, *, day of week), in ET.

    Actions crons run in UTC, so the Eastern time moves with daylight saving: both are given."""
    parts = cron.split()
    if len(parts) != 5:
        raise Fail(f"cron {cron!r}: expected 5 fields")
    mi, hr, dom, mon, dow = parts
    if not (mi.isdigit() and hr.isdigit()) or mon != "*":
        return f"`{cron}` (UTC)"
    m, h = int(mi), int(hr)
    edt, est = (h - 4) % 24, (h - 5) % 24
    shift = lambda off: -1 if h - off < 0 else 0  # noqa: E731  ET is behind UTC: may fall on the previous day
    if dom == "*" and dow == "*":
        when = "daily"
    elif dom == "*" and dow.isdigit():
        d = int(dow) % 7
        when = DAYS[(d + shift(5)) % 7] if shift(5) == shift(4) else f"{DAYS[(d - 1) % 7]} (UTC {DAYS[d]})"
    elif dow == "*" and dom.isdigit():
        when = f"day {dom} of each month" + (" (UTC; ET is the evening before)" if shift(5) else "")
    else:
        return f"`{cron}` (UTC)"
    return f"{when}, {_fmt(edt, m)} EDT / {_fmt(est, m)} EST"


def scan(repo: str, checkout: Path, purposes: dict) -> list[dict]:
    """Entries (kind repo-run) for every schedule cron in one repo's workflows."""
    out = []
    wf = checkout / ".github/workflows"
    if not wf.is_dir():
        return out
    for f in sorted(list(wf.glob("*.yml")) + list(wf.glob("*.yaml"))):
        rel = f".github/workflows/{f.name}"
        for n, c in enumerate(crons(f), 1):
            out.append({
                "id": f"{repo}/{f.stem}" + (f"#{n}" if n > 1 else ""),
                "kind": "repo-run", "repo": repo, "workflow": rel,
                "rule": {"cron": c, "tz": "Etc/UTC"}, "when_et": plain_et(c),
                "purpose": purposes.get(f"{repo}/{rel}", "(purpose not recorded in config/arch-doc.schedules.json)"),
            })
    return out


def block(text: str, name: str) -> tuple[int, int]:
    b, e = f"<!-- schedules:{name}:begin -->", f"<!-- schedules:{name}:end -->"
    i, j = text.find(b), text.find(e)
    if i < 0 or j < i:
        raise Fail(f"chapter: markers for '{name}' not found")
    return i + len(b), j


def table(head: list[str], rows: list[tuple]) -> str:
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n" + "\n".join(lines) + "\n"


def render(text: str, reg: dict, given: dict[str, Path]) -> tuple[str, dict]:
    """(new chapter text, new data file) with repo_run_jobs rescanned for the given repos."""
    keep = [j for j in reg.get("repo_run_jobs", []) if j["repo"] not in given]
    fresh = [e for repo in reg["repos"] if repo in given for e in scan(repo, given[repo], reg.get("purposes", {}))]
    order = {r: n for n, r in enumerate(reg["repos"])}
    reg = dict(reg, repo_run_jobs=sorted(keep + fresh, key=lambda j: (order.get(j["repo"], 99), j["id"])))
    rows = []
    for j in reg["jobs"]:
        r = j["rule"]
        rows.append((f"`{j['id']}`", j["kind"], f"`{r['cron']}`" if "cron" in r else r.get("note", ""), j["purpose"]))
    i, j = block(text, "assistant")
    text = text[:i] + table(["Job", "Kind", "Rule (America/New_York)", "Purpose"], rows) + text[j:]
    arows = [(j["repo"], j["workflow"].rsplit("/", 1)[1], f"`{j['rule']['cron']}`", j["when_et"], j["purpose"])
             for j in reg["repo_run_jobs"]]
    i, j = block(text, "actions")
    text = text[:i] + table(["Repo", "Workflow", "Cron (UTC)", "When (ET)", "Purpose"], arows) + text[j:]
    return text, reg


def dump(reg: dict) -> str:
    return json.dumps(reg, indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if the data file or chapter is out of date; write nothing")
    ap.add_argument("--repo", action="append", default=[], metavar="NAME=PATH", help="another repo's checkout")
    ap.add_argument("--chapter", default=str(CHAPTER))
    ap.add_argument("--config", default=str(CONFIG))
    a = ap.parse_args(argv)
    try:
        cpath, chapter = Path(a.config), Path(a.chapter)
        raw = cpath.read_text(encoding="utf-8")
        reg = json.loads(raw)
        given: dict[str, Path] = {HERE: ROOT}
        for repo in reg["repos"]:
            if os.environ.get(env_name(repo)):
                given[repo] = Path(os.environ[env_name(repo)])
        for item in a.repo:
            name, _, path = item.partition("=")
            if name not in reg["repos"] or not path:
                raise Fail(f"--repo {item!r}: expected NAME=PATH with NAME in the data file's repos")
            given[name] = Path(path)
        for name, path in given.items():
            if not path.is_dir():
                raise Fail(f"{name}: {path} is not a directory")
        for j in reg["jobs"]:
            if not {"id", "kind", "rule", "purpose"} <= set(j) or j["kind"] not in reg["kinds"]:
                raise Fail(f"{j.get('id')}: needs id, kind (one of the listed kinds), rule and purpose")
        old = chapter.read_text(encoding="utf-8")
        new, nreg = render(old, reg, given)
        nraw = dump(nreg)
    except (Fail, OSError, KeyError, TypeError, json.JSONDecodeError) as e:
        print(f"schedules: {e}", file=sys.stderr)
        return 2
    scanned = ", ".join(sorted(given))
    stale = new != old or nraw != raw
    if a.check:
        if stale:
            print(f"schedules: the data file or chapter 15 is out of date (scanned: {scanned}); run tools/arch-doc/schedules.py")
            return 1
        print(f"schedules: data file and chapter 15 are current (scanned: {scanned})")
        return 0
    if stale:
        chapter.write_text(new, encoding="utf-8")
        cpath.write_text(nraw, encoding="utf-8")
        print(f"schedules: updated (scanned: {scanned}) {dt.date.today().isoformat()}")
    else:
        print(f"schedules: no change (scanned: {scanned})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
