#!/usr/bin/env python3
"""Give the public report.html the Notes essay's typography before it is copied to Notes.

Owner decision 2026-11-17 (published note "Building with Agentic Teams"): the note uses exactly the
essay's type: Inter body and Kalam figure labels from the same Google Fonts source, the essay's sizes,
line-height, letter-spacing and body colours. This is the same edit that was made by hand for the first
publication, made repeatable so a republish is one command:

    python3 tools/arch-doc/notes_typography.py IN_report.html OUT_report.html

Standard library only. Every replacement must match exactly once, or it exits 1 and writes nothing
(the build changed: update this tool rather than publish a half-styled page).
"""
from __future__ import annotations

import sys
from pathlib import Path

FONTS = ('<link rel="preconnect" href="https://fonts.googleapis.com">'
         '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
         '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:ital,wght@0,400;0,500;'
         '0,600;0,700;1,400&family=Kalam:wght@400;700&display=swap">')

# (old, new, expected count)
EDITS = [
    ("--ink: #1d2126; --ink-soft: #555c66;", "--ink: #26292e; --ink-head: #1d2126; --ink-soft: #555c66;", 1),
    ('--f-body: system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;\n'
     '  --f-figure: Helvetica, Arial, sans-serif;',
     '--f-body: "Inter", system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;\n'
     '  --f-sketch: "Kalam", "Segoe Print", "Comic Sans MS", cursive;\n'
     '  --f-figure: var(--f-sketch);', 1),
    ("--ink: #e8eae6; --ink-soft: #aab0b6;", "--ink: #d2cfc9; --ink-head: #e6e3dd; --ink-soft: #a19d97;", 2),
    ("font-size: 18px; line-height: 1.62; font-feature-settings",
     "font-size: 19px; line-height: 1.7; letter-spacing: .01em; font-feature-settings", 1),
    ("h1, h2, h3 { line-height: 1.2;", "h1, h2, h3 { color: var(--ink-head); line-height: 1.2;", 1),
    ("p, li { max-width: 68ch; }",
     "h3 { font-size: 20px; font-weight: 600; margin-top: 1.7em; }\np, li { max-width: 70ch; }", 1),
    ("figcaption b { color: var(--ink); font-size: 16px; font-weight: 700; }", "figcaption b { color: var(--ink); }", 1),
]


def transform(html: str) -> str:
    for old, new, n in EDITS:
        if html.count(old) != n:
            raise ValueError(f"expected {n} match(es) of {old[:50]!r}, found {html.count(old)}")
        html = html.replace(old, new)
    if html.count("<style>") < 1:
        raise ValueError("no <style> block to put the font links before")
    return html.replace("<style>", FONTS + "\n<style>", 1)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[0], file=sys.stderr)
        return 2
    try:
        out = transform(Path(argv[0]).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"notes_typography: {e}", file=sys.stderr)
        return 1
    Path(argv[1]).write_text(out, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
