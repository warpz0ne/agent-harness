#!/usr/bin/env python3
"""Flag a change to the internal spec that did not reach the public article.

The Notes page publishes only docs/architecture/public/post.md (build.py --profile public). A pull request that
changes an internal chapter or a decision record but not the public article would leave the page silently behind
(it happened on 2026-11-26 with the Frontier Scanner and the Jev takeover plan). This check fails such a pull
request unless its description carries one line saying why the article needs no change:

    Public-article: no change needed (<reason>)

Standard library only. Input: the changed file names (one per line on stdin) and the PR description in the
environment variable PR_BODY. Exit 0 when fine, 1 when flagged, 2 on a usage error.
"""
from __future__ import annotations

import os
import re
import sys

PUBLIC = "docs/architecture/public/post.md"
WATCHED = ("docs/architecture/chapters/", "docs/decisions/")
OPT_OUT = re.compile(r"^Public-article: no change needed \(\S.*\)\s*$", re.M)


def check(files: list[str], body: str) -> tuple[bool, str]:
    files = [f.strip() for f in files if f.strip()]
    watched = sorted(f for f in files if f.startswith(WATCHED))
    if not watched:
        return True, "public-sync: no internal chapter or decision record changed"
    if PUBLIC in files:
        return True, "public-sync: the public article changed with the internal spec"
    if OPT_OUT.search(body or ""):
        return True, "public-sync: the description says the public article needs no change"
    return False, ("public-sync: these changed but docs/architecture/public/post.md did not, so the Notes page would "
                   "fall behind: " + ", ".join(watched) + ". Update the public article, or add the line "
                   "'Public-article: no change needed (<reason>)' to the PR description.")


def main() -> int:
    ok, msg = check(sys.stdin.read().splitlines(), os.environ.get("PR_BODY", ""))
    print(msg)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
