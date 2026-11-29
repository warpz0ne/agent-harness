#!/usr/bin/env python3
"""Build the architecture spec into one Notes-ready article folder.

    build.py --out DIR [--profile internal|public] [--doc docs/architecture]
             [--data config/arch-doc.data.json] [--sha 7CHARS] [--date YYYY-MM-DD]

Two profiles:
- `internal` (default): the full spec, below; it names its sources and the commit it was
  checked at.
- `public`: what Notes publishes. One article from `public/post.md` (a separate source written
  for readers outside, citing the same facts), title, summary and tags from the data file's
  `public` block, a closing line "Updated <date>." and no commit id.
  The post's first line is a `# ` heading that must equal that title; it is dropped (Notes
  shows the title from meta.toml). On top of every internal check, the public lint
  (privacy.public_lint) runs over body.md, meta.toml and the visible text of every SVG, as
  written and as rendered plain text (entities decoded, escapes and emphasis markers dropped,
  NFKC, casefold): file names with extensions, paths and slugs, short hex runs, money amounts,
  and the data file's forbidden words (plus every repository and organisation name it lists,
  in any case, except the spellings in `public.allowed_words_exact`). The privacy lint also
  runs on the rendered text of body.md and meta.toml. Any hit fails.

Internal profile: writes DIR/body.md, DIR/meta.toml and DIR/<diagram>.svg:
- body.md = the README intro (everything above the line `<!-- arch-doc:end-intro -->`, title
  line dropped) followed by every chapters/*.md in file-name order, each chapter's headings one
  level deeper;
- HTML comments (fact markers included) and every other HTML tag are removed (Notes shows raw
  HTML as text); code spans and fenced code are left alone;
- links become plain text: a repo path becomes `code`, an anchor or a web link keeps only its
  text; image links become plain file names (`![alt](name.svg)`, lower-case .svg only) and the
  SVG is copied next to body.md without its source-sha256 header;
- a closing line "Verified against <repo>@<sha7> on <date>." is added;
- meta.toml gets the title, summary, tags and author from the data file, `date`,
  `status = "draft"` (never `approved_by_owner`: only the owner's own approval sets that) and
  `reading_minutes` (Notes' rule: the visible words / 230, rounded, 1 to 240; reading_minutes()).

Then the privacy lint (privacy.py) runs over every output file (the `author` line of meta.toml
is the one place the author's name may appear) and the SVGs are checked by svg_sanitize.py. Any
finding fails the build (exit 1) and the output folder is left for inspection.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import posixpath
import json
import re
import tomllib
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from _root import repo_root  # noqa: E402
ROOT = repo_root()
import privacy  # noqa: E402
import report  # noqa: E402
import svg_sanitize  # noqa: E402

DEFAULT_DOC = ROOT / "docs" / "architecture"
DEFAULT_DATA = ROOT / "config" / "arch-doc.data.json"
END_INTRO = "<!-- arch-doc:end-intro -->"
# A comment goes with the spaces, or the one line break, before it, so a marker at the end of a
# sentence or at the start of the next line leaves no gap and no lone "." line.
COMMENT = re.compile(r"[ \t]*(?:\n[ \t]*)?<!--.*?-->", re.S)
TAG = re.compile(r"</?[A-Za-z][A-Za-z0-9-]*(?:\s[^<>]*)?/?>")
FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
CODE_SPAN = re.compile(r"(`+)(.+?)\1")
# A destination may hold balanced parentheses, e.g. javascript:void(0).
_DEST = r"<?((?:[^\s()<>]|\([^\s()<>]*\))+)>?"
_TITLE = r"""(?:\s+(?:"[^"]*"|'[^']*'|\([^)]*\)))?"""
# Any line shaped like a reference definition is one: it is dropped, whatever its destination.
REF_DEF = re.compile(r"^ {0,3}\[([^\]]+)\]:\s*(.*)$")
REF_IMAGE = re.compile(r"!\[([^\]]*)\]\[([^\]]*)\]")
REF_LINK = re.compile(r"(?<!!)\[([^\]]+)\]\[([^\]]*)\]")
SHORTCUT = re.compile(r"(?<![!\]])\[([^\]]+)\](?![\[(:])")
AUTOLINK = re.compile(r"<([A-Za-z][A-Za-z0-9+.-]{1,31}:[^\s<>]*|[^\s<>@]+@[^\s<>@]+)>")


class BuildError(Exception):
    pass


def _outside_code(line: str, fn) -> str:
    """Apply fn to the parts of a line that are not inside a code span."""
    out, pos = [], 0
    for m in CODE_SPAN.finditer(line):
        out.append(fn(line[pos:m.start()]))
        out.append(m.group(0))
        pos = m.end()
    out.append(fn(line[pos:]))
    return "".join(out)


def _fixed_point(rx: re.Pattern, text: str) -> str:
    """Remove matches until nothing changes, so nested markup cannot rebuild itself."""
    while True:
        new = rx.sub("", text)
        if new == text:
            return text
        text = new


def strip_html(text: str) -> str:
    text = _fixed_point(COMMENT, text)
    if "<!--" in text:
        raise BuildError("unclosed HTML comment")
    lines, fenced = [], None
    for line in text.split("\n"):
        f = FENCE.match(line)
        if fenced:
            lines.append(line)
            if f and f.group(1)[0] == fenced[0] and len(f.group(1)) >= len(fenced):
                fenced = None
            continue
        if f:
            fenced = f.group(1)
            lines.append(line)
            continue
        lines.append(_outside_code(line, lambda s: _fixed_point(TAG, s)))
    return "\n".join(lines)


def inline_links(seg: str, on_image, on_link) -> str:
    """Rewrite every inline `[label](dest "title")` and `![alt](dest "title")` in one line
    segment. The destination may nest parentheses to any depth; an unbalanced one fails the
    build (fail closed) rather than leaving a live link behind."""
    out, i, n = [], 0, len(seg)
    while i < n:
        bang = seg.startswith("![", i)
        if not (bang or seg[i] == "["):
            out.append(seg[i])
            i += 1
            continue
        start = i + (2 if bang else 1)
        close = seg.find("]", start)
        if close == -1 or close + 1 >= n or seg[close + 1] != "(":
            out.append(seg[i])
            i += 1
            continue
        depth, j = 0, close + 1
        while j < n:
            depth += {"(": 1, ")": -1}.get(seg[j], 0)
            if depth == 0:
                break
            j += 1
        if depth != 0:
            raise BuildError(f"unbalanced parentheses in a link: {seg[i:i + 60]!r}")
        inner = seg[close + 2:j].strip()
        m = re.match(r"""<([^<>]*)>|((?:[^\s()]|\((?:[^()]|\([^()]*\))*\))+|\S+)""", inner)
        dest = (m.group(1) if m and m.group(1) is not None else (m.group(2) if m else "")) or ""
        label = seg[start:close]
        out.append(on_image(_Img(label, dest)) if bang else on_link(_Img(label, dest)))
        i = j + 1
    return "".join(out)


def ref_destination(rest: str) -> str:
    """The destination of a reference definition: `<...>`, or a run whose parentheses balance
    to any depth. Unbalanced parentheses fail the build."""
    rest = rest.strip()
    if rest.startswith("<"):
        end = rest.find(">")
        if end == -1:
            raise BuildError("reference definition with an unclosed <destination>")
        return rest[1:end]
    depth, i = 0, 0
    while i < len(rest) and not (rest[i].isspace() and depth == 0):
        depth += {"(": 1, ")": -1}.get(rest[i], 0)
        if depth < 0:
            raise BuildError("unbalanced parentheses in a reference definition")
        i += 1
    if depth != 0:
        raise BuildError("unbalanced parentheses in a reference definition")
    return rest[:i]


def rewrite_links(text: str, src_dir: str, images: set[str]) -> str:
    """src_dir: the source file's folder, relative to the repo root (posix)."""

    def image(m: re.Match) -> str:
        alt, target = m.group(1), m.group(2)
        name = posixpath.basename(target)
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*\.svg", name):
            raise BuildError(f"image {target!r}: only lower-case .svg file names are allowed")
        images.add(name)
        return f"![{alt}]({name})"

    def link(m: re.Match) -> str:
        label, target = m.group(1), m.group(2)
        if re.match(r"^[a-z][a-z0-9+.-]*:|^#|^//", target, re.I):
            return label
        path = posixpath.normpath(posixpath.join(src_dir, target.split("#", 1)[0]))
        if label.startswith("`"):
            return label
        return f"{label} (`{path}`)"

    # Reference definitions: collected, then dropped from the output.
    defs: dict[str, str] = {}
    kept, fenced = [], False
    for line in text.split("\n"):
        if FENCE.match(line):
            fenced = not fenced
        m = None if fenced else REF_DEF.match(line)
        if m:
            defs[m.group(1).strip().lower()] = ref_destination(m.group(2))
        else:
            kept.append(line)

    def ref_target(label: str, ref: str) -> str | None:
        return defs.get((ref or label).strip().lower())

    def ref_image(m: re.Match) -> str:
        target = ref_target(m.group(1), m.group(2))
        if target is None:
            raise BuildError(f"image reference [{m.group(2) or m.group(1)}] has no definition")
        return image(_Img(m.group(1), target))

    def ref_link(m: re.Match) -> str:
        target = ref_target(m.group(1), m.group(2))
        return m.group(1) if target is None else link(_Img(m.group(1), target))

    def shortcut(m: re.Match) -> str:
        target = defs.get(m.group(1).strip().lower())
        return m.group(0) if target is None else link(_Img(m.group(1), target))

    def autolink(m: re.Match) -> str:
        return f"`{m.group(1)}`"

    def fix(seg: str) -> str:
        seg = REF_IMAGE.sub(ref_image, inline_links(seg, image, link))
        seg = REF_LINK.sub(ref_link, seg)
        return AUTOLINK.sub(autolink, SHORTCUT.sub(shortcut, seg))

    lines, fenced = [], False
    for line in kept:
        if FENCE.match(line):
            fenced = not fenced
            lines.append(line)
        else:
            lines.append(line if fenced else _outside_code(line, fix))
    return "\n".join(lines)


class _Img:
    """A tiny match stand-in, so reference forms reuse the inline image() and link() rules."""

    def __init__(self, label: str, target: str):
        self._g = (None, label, target)

    def group(self, i: int) -> str:
        return self._g[i]


def demote(text: str) -> str:
    lines, fenced = [], False
    for line in text.split("\n"):
        if FENCE.match(line):
            fenced = not fenced
        if not fenced and re.match(r"^#{1,5}\s", line):
            line = "#" + line
        lines.append(line)
    return "\n".join(lines)


def intro(readme: str) -> str:
    if END_INTRO not in readme:
        raise BuildError(f"README has no {END_INTRO} line")
    head = readme.split(END_INTRO, 1)[0]
    return re.sub(r"\A\s*#\s[^\n]*\n", "", head).strip() + "\n"


def git_sha(root: Path) -> str:
    try:
        r = subprocess.run(["git", "-C", str(root), "rev-parse", "--short=7", "HEAD"], capture_output=True,
                           text=True, check=True)
        return r.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def toml_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def lint_output(out: Path, data: dict) -> list[str]:
    denylist = data["denylist"]
    author = data.get("author", "")
    found = []
    for f in sorted(out.iterdir()):
        text = f.read_text(encoding="utf-8")
        if f.suffix == ".svg":
            found += [f"{f.name}: {p}" for p in svg_sanitize.check_text(text, denylist)]
            continue
        if f.name == "meta.toml" and author:
            text = re.sub(rf'(?m)^author\s*=\s*{re.escape(toml_str(author))}\s*$', "", text)
        found += [f"{f.name}: {p}" for p in privacy.lint_text(text, denylist)]
    return found


FACTS_TABLE = "<!-- arch-doc:facts-table -->"


def facts_table(doc: Path, data: dict, sha: str, date: str, audit: dict | None) -> str:
    """The "facts verified at" table: one row per repository, from facts.toml and, for the other
    repositories, the latest audit report (audit.py --json). No report: "(unverified)"."""
    facts_path = doc / "facts.toml"
    if not facts_path.exists():
        return ""
    with open(facts_path, "rb") as fh:
        facts = tomllib.load(fh).get("fact", [])
    here = data.get("verified_repo", "harness")
    counts: dict[str, int] = {}
    for f in facts:
        counts[f["repo"]] = counts.get(f["repo"], 0) + 1
    rows = ["| Repository | Facts | Checked by | Verified at |", "|---|---|---|---|"]
    for repo in sorted(counts, key=lambda r: (r != here, r)):
        if repo == here:
            rows.append(f"| {repo} | {counts[repo]} | CI on every PR and push to main | {repo}@{sha} on {date} |")
            continue
        info = (audit or {}).get("repos", {}).get(repo)
        when = (f"{repo}@{info['sha']} ({info['date']}), audit of {audit['date']}, {info.get('drift', 0)} drift"
                if info else "not yet audited (unverified)")
        rows.append(f"| {repo} | {counts[repo]} | cross-repo audit (P1) | {when} |")
    return "\n".join(rows) + "\n"


WORDS_PER_MINUTE = 230  # Notes: `reading_minutes` is "about the visible words / 230"
READING_MAX = 240  # Notes refuses a reading_minutes outside 1..240


def reading_minutes(text: str) -> int:
    """Notes' card "N min read": the visible words / 230, rounded, at least 1, at most 240."""
    words = len(re.findall(r"[^\W_]+(?:['’.-][^\W_]+)*", text))
    return max(1, min(READING_MAX, round(words / WORDS_PER_MINUTE)))


def reading_minutes_line(minutes: object) -> str:
    """The meta.toml line, refusing what Notes refuses: anything but a whole number 1..240
    (a bool is not a number here)."""
    if type(minutes) is not int or not 1 <= minutes <= READING_MAX:
        raise BuildError(f"reading_minutes must be a whole number from 1 to {READING_MAX}, got {minutes!r}")
    return f"reading_minutes = {minutes}"


def build(doc: Path, out: Path, data: dict, sha: str, date: str, root: Path = ROOT,
          audit: dict | None = None) -> list[str]:
    out.mkdir(parents=True, exist_ok=True)
    for old in out.iterdir():
        if old.is_file():
            old.unlink()
    images: set[str] = set()
    rel = lambda p: posixpath.dirname(p.resolve().relative_to(root.resolve()).as_posix())  # noqa: E731
    readme = doc / "README.md"
    parts = [rewrite_links(strip_html(intro(readme.read_text(encoding="utf-8"))), rel(readme), images)]
    for ch in sorted((doc / "chapters").glob("*.md")):
        raw = ch.read_text(encoding="utf-8")
        if FACTS_TABLE in raw:
            raw = raw.replace(FACTS_TABLE, facts_table(doc, data, sha, date, audit))
        body = strip_html(raw)
        parts.append(demote(rewrite_links(body, rel(ch), images)).strip() + "\n")
    repo = data.get("verified_repo", "harness")
    parts.append(f"---\n\nVerified against {repo}@{sha} on {date}.\n")
    body = "\n".join(p.strip() + "\n" for p in parts)
    body = re.sub(r"\n{3,}", "\n\n", body)
    (out / "body.md").write_text(body, encoding="utf-8")
    svg_dir = doc / "diagrams" / "out"
    for name in sorted(images):
        src = svg_dir / name
        if not src.exists():
            raise BuildError(f"image {name} not found in {svg_dir}")
        _, svg = svg_sanitize.split_header(src.read_text(encoding="utf-8"))
        (out / name).write_text(svg, encoding="utf-8")
    meta = [
        f"title = {toml_str(data['title'])}",
        f"date = {date}",
        f"summary = {toml_str(data['summary'])}",
        "tags = [" + ", ".join(toml_str(t) for t in data.get("tags", [])) + "]",
        f"author = {toml_str(data['author'])}",
        'status = "draft"',
        reading_minutes_line(reading_minutes(privacy.markdown_plain(body))),
    ]
    (out / "meta.toml").write_text("\n".join(meta) + "\n", encoding="utf-8")
    return lint_output(out, data)


def public_words(data: dict) -> tuple[list[str], list[str]]:
    """(case-insensitive words, exact-case words) the public page must not contain: the data
    file's `public.forbidden_words` / `public.forbidden_words_exact`, plus every repository name
    (`repos`) and every part of every audit slug (owner and name), matched with case."""
    pub = data.get("public", {})
    exact = list(pub.get("forbidden_words_exact", []))
    exact += [name for name in data.get("repos", {}) if not name.startswith("_")]
    for repo, cfg in data.get("audit", {}).items():
        if repo.startswith("_") or not isinstance(cfg, dict):
            continue
        slug = cfg.get("api") or re.sub(r"\.git$", "", (cfg.get("url") or "").split("github.com/")[-1])
        exact += [part for part in slug.split("/") if part]
    return list(pub.get("forbidden_words", [])), sorted(set(exact))


def _lint_pieces(name: str, text: str, data: dict) -> list[str]:
    words, exact = public_words(data)
    allowed = data.get("public", {}).get("allowed_words_exact", [])
    found = [f"{name}: public lint: {p}" for p in privacy.public_lint(text, words, exact, allowed)]
    found += [f"{name}: privacy: {p}" for p in privacy.lint_text(text, data["denylist"])]
    found += [f"{name}: rendered: {p}" for p in privacy.lint_text(privacy.markdown_plain(text), data["denylist"])]
    return found


def lint_public(out: Path, data: dict) -> list[str]:
    """The public page's checks: the host's report rules, then the privacy and public lints over
    what a reader meets (visible text, joined with and without spaces so markup can't split a
    word, and every non-geometry attribute value, inline SVG text included), and over meta.toml
    without its author line."""
    author = data.get("author", "")
    found: list[str] = []
    page = (out / "report.html").read_text(encoding="utf-8")
    found += [f"report.html: {p}" for p in report.report_problems(page)]
    for joined in (report.lint_text(page, sep=" "), report.lint_text(page, sep="")):
        found += _lint_pieces("report.html", joined, data)
    # The forbidden words may not appear anywhere in the page, not even in its markup or CSS.
    source = page.casefold()
    for w in data.get("public", {}).get("forbidden_words", []):
        if w and re.search(rf"(?<![a-z0-9]){re.escape(w.casefold())}(?![a-z0-9])", source):
            found.append(f"report.html: source: forbidden word: {w}")
    meta = (out / "meta.toml").read_text(encoding="utf-8")
    if author:
        meta = re.sub(rf'(?m)^author\s*=\s*{re.escape(toml_str(author))}\s*$', "", meta)
    found += _lint_pieces("meta.toml", meta, data)
    return list(dict.fromkeys(found))


NOTES_TAG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def build_public(doc: Path, out: Path, data: dict, date: str, root: Path = ROOT) -> list[str]:
    pub = data.get("public")
    if not isinstance(pub, dict) or not all(isinstance(pub.get(k), str) and pub[k] for k in ("title", "summary")):
        raise BuildError("the data file has no `public` block with a title and a summary")
    tags = pub.get("tags", [])
    if not isinstance(tags, list) or not all(isinstance(x, str) and NOTES_TAG.fullmatch(x) for x in tags):
        raise BuildError("public tags must be lower-case words joined by hyphens (Notes refuses others)")
    src = doc / "public" / "post.md"
    if not src.exists():
        raise BuildError(f"no public source at {src.name}")
    out.mkdir(parents=True, exist_ok=True)
    for old in out.iterdir():
        if old.is_file():
            old.unlink()
    raw = src.read_text(encoding="utf-8")
    m = re.match(r"\A\s*#\s+([^\n]*)\n", raw)
    if not m or m.group(1).strip() != pub["title"]:
        raise BuildError("public/post.md must start with `# <title>`, the data file's public title")
    svg_dir = doc / "diagrams" / "out"
    figure_css: list[str] = []

    def figure(alt: str, target: str, caption: str) -> str:
        name = posixpath.basename(target)
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*\.svg", name):
            raise BuildError(f"image {target!r}: only lower-case .svg file names are allowed")
        s = svg_dir / name
        if not s.exists():
            raise BuildError(f"image {name} not found in {svg_dir}")
        text = s.read_text(encoding="utf-8")
        bad = svg_sanitize.check_text(text, data["denylist"])
        if bad:
            raise BuildError(f"image {name}: {bad[0]}")
        box = svg_sanitize._viewbox(svg_sanitize.parse(svg_sanitize.split_header(text)[1]))
        width, height = float(box[2]), float(box[3])
        size = "n" if width <= 560 else "w" if width > 700 else "m"  # by width only: labels stay large
        try:
            svg, css = report.inline_svg(text, "fig-" + name[:-4], alt.strip(), size)
            figure_css.append(css)
        except (report.ReportError, svg_sanitize.SvgError) as e:
            raise BuildError(str(e)) from None
        cap = f"<figcaption><b>{html.escape(caption)}</b></figcaption>" if caption else ""
        return f'<figure><div class="figscroll">{svg}</div>{cap}</figure>'

    try:
        body, toc = report.markdown_to_html(strip_html(raw[m.end():]), figure)
    except report.ReportError as e:
        raise BuildError(str(e)) from None
    month = dt.date.fromisoformat(date).strftime("%B %Y")
    try:
        page = report.page(title=pub["title"], summary=pub["summary"],
                           kicker=pub.get("kicker", "System design") + f" · {month}",
                           byline=pub.get("byline", ""), body=body, toc=toc,
                           footer=f"Updated {date}.",
                           figure_css="\n".join(figure_css))
    except report.ReportError as e:
        raise BuildError(str(e)) from None
    (out / "report.html").write_text(page, encoding="utf-8")
    meta = [
        f"title = {toml_str(pub['title'])}",
        f"date = {date}",
        f"summary = {toml_str(pub['summary'])}",
        "tags = [" + ", ".join(toml_str(t) for t in pub.get("tags", [])) + "]",
        f"author = {toml_str(data['author'])}",
        'status = "draft"',
        reading_minutes_line(reading_minutes(report.visible_text(page))),
    ]
    (out / "meta.toml").write_text("\n".join(meta) + "\n", encoding="utf-8")
    return lint_public(out, data)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--profile", choices=("internal", "public"), default="internal",
                    help="internal: the full spec (default); public: the Notes article from public/post.md")
    ap.add_argument("--doc", default=str(DEFAULT_DOC))
    ap.add_argument("--data", default=str(DEFAULT_DATA))
    ap.add_argument("--sha", default=None, help="default: git rev-parse --short=7 HEAD")
    ap.add_argument("--date", default=dt.date.today().isoformat())
    ap.add_argument("--audit", help="an audit report (audit.py --json) for the facts-verified-at table")
    args = ap.parse_args(argv)
    try:
        data = privacy.load_data(args.data)
    except (ValueError, OSError) as e:  # fail closed, never a traceback
        print(f"FAIL data file: {e}")
        return 2
    try:
        dt.date.fromisoformat(args.date)
        if args.profile == "public":
            if args.audit or args.sha:
                raise BuildError("--audit and --sha belong to the internal profile; the public page names no commit")
            found = build_public(Path(args.doc), Path(args.out), data, args.date)
        else:
            audit = json.loads(Path(args.audit).read_text(encoding="utf-8")) if args.audit else None
            found = build(Path(args.doc), Path(args.out), data, args.sha or git_sha(ROOT), args.date, audit=audit)
    except BuildError as e:
        print(f"FAIL {e}")
        return 1
    for f in found:
        print(f"FAIL privacy: {f}")
    if found:
        return 1
    files = sorted(p.name for p in Path(args.out).iterdir())
    print(f"built {args.out}: {', '.join(files)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
