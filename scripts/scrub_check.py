#!/usr/bin/env python3
"""Scrub check: block private strings and hidden characters before anything is published (stdlib only).

  python3 scripts/scrub_check.py [--terms PRIVATE_TERMS_FILE] [ROOT]

Scans every file git tracks under ROOT (default: the repo root). Exit 1 with file:line for every hit, 0 when clean.
  - Hidden Unicode: bidirectional controls and zero-width characters (prompt-injection and review-evasion risk).
  - Identifier shapes: email addresses outside example domains and noreply; phone numbers (fictional 555 numbers are allowed).
  - --terms FILE: one case-insensitive regex per line (# comments allowed). The private publisher passes its own
    list; the list itself is never committed to this repository, and its terms are never printed (hits show the
    line number of the term in FILE only).
"""
import argparse, os, re, subprocess, sys

HIDDEN = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")
EMAIL = re.compile(r"[\w.+-]+@([\w-]+\.)+[a-z]{2,}", re.I)
EMAIL_OK = re.compile(r"@(example(\.[a-z]{2,})+|users\.noreply\.github\.com|t)$", re.I)
PHONE = re.compile(r"(?<![\w.])(\+?1[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?![\w.])")
SKIP = {"LICENSE"}

def tracked(root):
    out = subprocess.run(["git", "-C", root, "ls-files", "-z"], capture_output=True, check=True).stdout
    return [p for p in out.decode().split("\0") if p]

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--terms"); ap.add_argument("root", nargs="?", default=".")
    a = ap.parse_args()
    terms = []
    if a.terms:
        for n, line in enumerate(open(a.terms, encoding="utf-8"), 1):
            line = line.strip()
            if line and not line.startswith("#"): terms.append((n, re.compile(line, re.I)))
    hits = 0
    for rel in tracked(a.root):
        if rel in SKIP: continue
        path = os.path.join(a.root, rel)
        try: text = open(path, encoding="utf-8").read()
        except (UnicodeDecodeError, IsADirectoryError, FileNotFoundError):
            print(f"{rel}: not UTF-8 text; review by hand"); hits += 1; continue
        for n, t in terms:
            if t.search(rel): print(f"{rel}: path matches private term #{n}"); hits += 1
        for i, line in enumerate(text.splitlines(), 1):
            if HIDDEN.search(line): print(f"{rel}:{i}: hidden Unicode character"); hits += 1
            for m in EMAIL.finditer(line):
                if not EMAIL_OK.search(m.group(0)): print(f"{rel}:{i}: email address"); hits += 1
            if any("555" not in m.group(0) for m in PHONE.finditer(line)): print(f"{rel}:{i}: phone-number shape"); hits += 1
            for n, t in terms:
                if t.search(line): print(f"{rel}:{i}: private term #{n}"); hits += 1
    print(f"scrub_check: {hits} hit(s)" if hits else "scrub_check: clean")
    return 1 if hits else 0

if __name__ == "__main__":
    sys.exit(main())
