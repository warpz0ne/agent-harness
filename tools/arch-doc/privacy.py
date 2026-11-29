"""Shared privacy lint for arch-doc (generic: every name it looks for comes from the data file).

Finds, in a piece of text:
- e-mail addresses;
- session ids (`session_` followed by an id);
- long digit runs: digits joined by at most three non-word characters on one line, 9 or more
  digits in all (the same idea as the Notes personal-data guard's number rule). ISO dates
  (YYYY-MM-DD) and clock times (HH:MM) are ordinary numbers and break a run;
- long hex runs (32 or more hex characters, e.g. account ids);
- any denylisted term (case-insensitive substring), such as private infrastructure names.

public_lint() adds the stricter checks for a page meant for the open web (the public profile of
build.py): file names with a code or data extension, slash-joined tokens (repository slugs, file
paths, `folder/`), hex runs of 7 or more characters that contain a digit (commit ids), `$`
followed by digits and amounts written with another currency sign or code (`€450`, `450 USD`, `USD 450`), and whole words from the data file's forbidden lists
(repository and organisation names, internal nicknames). It reads the text as written, normalised
and as rendered plain text (markdown_plain: entities decoded, backslash escapes and emphasis
markers dropped), and matches words after casefolding, so `Ni**ck**bot`, `&#36;450`, `\\$450` or
`HARNESS` hide nothing.

Python standard library only.
"""

from __future__ import annotations

import html
import json
import re
import unicodedata
from pathlib import Path

EMAIL = re.compile(r"[\w.%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
SESSION_ID = re.compile(r"session_[A-Za-z0-9]{6,}")
HEX_RUN = re.compile(r"(?<![0-9A-Za-z])[0-9a-fA-F]{32,}(?![0-9A-Za-z])")
DATE = re.compile(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)")
TIME = re.compile(r"(?<!\d)\d{1,2}:\d{2}(?!\d)")
RUN = re.compile(r"\d+(?:[^\w\n]{1,3}\d+)*")
DIGIT_LIMIT = 9


def digit_runs(text: str, limit: int = DIGIT_LIMIT) -> list[str]:
    """Runs of `limit` or more digits (joined by up to 3 non-word characters on one line)."""
    masked = DATE.sub("D", text)
    masked = TIME.sub("T", masked)
    out = []
    for m in RUN.finditer(masked):
        if sum(c.isdigit() for c in m.group(0)) >= limit:
            out.append(m.group(0))
    return out


def denylist_hits(text: str, denylist: list[str]) -> list[str]:
    low = text.lower()
    return [term for term in denylist if term and term.lower() in low]


INVISIBLE_EXTRA = {"\u034f"} | {chr(c) for c in range(0xFE00, 0xFE10)} | {chr(c) for c in range(0xE0100, 0xE01F0)}


def normalise(text: str) -> str:
    """What a reader sees: format (Cf) characters such as zero-width spaces and soft hyphens,
    U+034F and variation selectors dropped, then NFKC (full-width digits, ligatures, ...)."""
    text = "".join(c for c in text if c not in INVISIBLE_EXTRA and unicodedata.category(c) != "Cf")
    return unicodedata.normalize("NFKC", text)


def lint_text(text: str, denylist: list[str], *, digits: bool = True) -> list[str]:
    """One finding per problem, never the surrounding text (the finding names only the kind and
    the matched token, which is already in the file being checked). The text is checked as
    written and as normalised (see normalise()), so invisible or look-alike characters hide nothing."""
    norm = normalise(text)
    found = _lint(text, denylist, digits=digits)
    if norm != text:
        found += [f for f in _lint(norm, denylist, digits=digits) if f not in found]
    return found


def _lint(text: str, denylist: list[str], *, digits: bool = True) -> list[str]:
    found = [f"email address: {m.group(0)}" for m in EMAIL.finditer(text)]
    found += [f"session id: {m.group(0)[:12]}..." for m in SESSION_ID.finditer(text)]
    found += [f"long hex run ({len(m.group(0))} chars)" for m in HEX_RUN.finditer(text)]
    if digits:
        found += [f"digit run of 9+ digits: {r}" for r in digit_runs(text)]
    found += [f"denylisted term: {t}" for t in denylist_hits(text, denylist)]
    return found


EXTENSIONS = ("md", "py", "json", "jsonl", "toml", "yml", "yaml", "js", "cjs", "mjs", "ts", "sh", "mmd", "d2",
              "html", "jinja", "txt", "lock", "cfg", "ini", "csv", "svg", "png", "env")
FILE_EXT = re.compile(r"\w\.(?:" + "|".join(EXTENSIONS) + r")(?![\w])", re.I)
SLASHED = re.compile(r"[\w.~-]*\w/[\w.-]*|(?<![\w:])/\w[\w.-]*")
SHORT_HEX = re.compile(r"(?<![0-9A-Za-z])(?=[0-9a-fA-F]*\d)[0-9a-fA-F]{7,}(?![0-9A-Za-z])")
MONEY = re.compile(r"[$€£¥]\s*\d|\b(?:USD|EUR|GBP|INR)\s*\d|\d\s*(?:USD|EUR|GBP|INR|dollars?|euros?|pounds?)\b", re.I)


ESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")
MD_MARKERS = re.compile(r"[*_`~]+")
LINK = re.compile(r"!?\[([^\]]*)\](?:\([^)]*\)|\[[^\]]*\])")


def markdown_plain(text: str) -> str:
    """Roughly what a reader sees once Markdown is rendered (the Notes guard checks rendered
    text the same way): HTML entities decoded until stable, backslash escapes dropped, emphasis,
    strike and code markers removed (so `Ni**ck**bot` reads as one word), then normalise()."""
    for _ in range(5):
        new = html.unescape(text)
        if new == text:
            break
        text = new
    text = ESCAPE.sub(r"\1", text)
    text = LINK.sub(r"\1", text)  # `Li[fe]()` and `Li[fe][x]` read as one word
    text = MD_MARKERS.sub("", text)
    return normalise(text)


# A forbidden word matches wherever no letter or digit touches it, so joining it to other words
# with a hyphen, underscore or dot (`harness-repo`, `harness_repo`, `x.harness`) hides nothing.
WORD_EDGE = (r"(?<![^\W_])", r"(?![^\W_])")
# An allowed spelling is taken out only where it stands alone: not joined by a hyphen, underscore
# or dot to another word (a sentence-ending dot is fine), so `agent-harness` or `agent harness_x`
# are still refused.
ALLOWED_EDGE = (r"(?<![\w.-])", r"(?![\w-]|\.\w)")


def public_lint(text: str, words: list[str] = (), words_exact: list[str] = (),
                allowed_exact: list[str] = ()) -> list[str]:
    """Findings for text meant for the open web (see the module docstring), checked on the text
    as written, normalised, and as rendered plain text (markdown_plain).

    `words` match as whole words after casefolding. `words_exact` (repository and organisation
    names) match twice: with case, and after casefolding with every `allowed_exact` spelling
    (e.g. a product name that contains a repository slug) removed first, so a case variant of a
    slug is caught while the allowed spelling passes. A word joined to others by a hyphen,
    underscore or dot is still that word (WORD_EDGE); an allowed spelling must stand alone."""
    out: list[str] = []

    def mask(t: str) -> str:
        for a in allowed_exact:
            if a:
                t = re.sub(ALLOWED_EDGE[0] + re.escape(a) + ALLOWED_EDGE[1], " ", t)
        return t

    for t in dict.fromkeys((text, normalise(text), markdown_plain(text))):
        folded = t.casefold()
        unmasked = mask(t)
        masked = unmasked.casefold()
        for w in list(words) + list(words_exact):
            if w and re.search(WORD_EDGE[0] + re.escape(w.casefold()) + WORD_EDGE[1],
                               folded if w in words else masked):
                out.append(f"forbidden word: {w}")
        out += [f"file name with an extension: {m.group(0)}" for m in FILE_EXT.finditer(t)]
        out += [f"path or slug: {m.group(0)}" for m in SLASHED.finditer(t)]
        out += [f"hex run of 7+ characters ({len(m.group(0))} chars)" for m in SHORT_HEX.finditer(t)]
        out += [f"money amount: {m.group(0)}" for m in MONEY.finditer(t)]
        for w in words_exact:  # the case-sensitive pass (allowed spellings removed as above)
            if w and re.search(WORD_EDGE[0] + re.escape(w) + WORD_EDGE[1], unmasked):
                out.append(f"forbidden word: {w}")
    return list(dict.fromkeys(out))


def load_data(path: str | Path) -> dict:
    """The data-side config file (owner- or project-specific values live only there)."""
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a JSON object")
    deny = data.get("denylist")
    # Fail closed: a missing, empty or malformed denylist would silently turn the lint off.
    if not isinstance(deny, list) or not deny or not all(isinstance(t, str) and t.strip() for t in deny):
        raise ValueError(f"{path}: `denylist` must be a non-empty list of non-empty strings "
                         "(without it the privacy lint would check nothing)")
    return data
