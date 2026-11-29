#!/usr/bin/env python3
"""Kit check: fail hard when a kit submodule is missing, so an agent never runs without its rules (stdlib only).

  python3 .kit/harness/scripts/kit_check.py [--root DIR] [--paths PATH ...]

Checks that each path (relative to --root, default the current directory) is a non-empty file. Defaults:
  .kit/harness/AGENTS.base.md
  .kit/template/standards/INDEX.md
Prints the version each kit is on (git describe --tags --always) when git can tell. Exit 1 with a plain message
when anything is missing or empty, 0 otherwise.
"""
import argparse, os, subprocess, sys

DEFAULT_PATHS = [".kit/harness/AGENTS.base.md", ".kit/template/standards/INDEX.md"]


def kit_dir(rel):
    """The submodule folder for a checked path: the first two components when under .kit/, else its folder."""
    parts = rel.replace("\\", "/").split("/")
    return "/".join(parts[:2]) if len(parts) > 2 and parts[0] == ".kit" else os.path.dirname(rel)


def version(root, rel):
    d = os.path.join(root, kit_dir(rel))
    try:
        r = subprocess.run(["git", "-C", d, "describe", "--tags", "--always"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() or None if r.returncode == 0 else None


def check(root, paths):
    """Return (problems, report lines)."""
    problems, report = [], []
    for rel in paths:
        p = os.path.join(root, rel)
        if not os.path.isfile(p):
            problems.append(f"missing: {rel}")
        elif os.path.getsize(p) == 0:
            problems.append(f"empty: {rel}")
        else:
            report.append(f"ok: {rel} (version {version(root, rel) or 'unknown'})")
    return problems, report


def main(argv=None):
    ap = argparse.ArgumentParser(description="Fail if a kit submodule is missing or empty.")
    ap.add_argument("--root", default=os.getcwd())
    ap.add_argument("--paths", nargs="+", default=DEFAULT_PATHS)
    a = ap.parse_args(argv)
    problems, report = check(a.root, a.paths)
    for line in report:
        print(line)
    if problems:
        for line in problems:
            print(line, file=sys.stderr)
        print("kit_check: FAILED. Run `git submodule update --init --recursive` and try again. "
              "Agents must not run without the kit rules.", file=sys.stderr)
        return 1
    print("kit_check: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
