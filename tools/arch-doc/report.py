"""Turn the public article (Markdown subset plus sanitised sketch SVGs) into one self-contained
`report.html` for a Notes-style host: a readable essay column on plain paper, figures inlined on
squared-paper panels, colour tokens on :root with a dark-mode override, and no JavaScript.

Generic framework (no names or values from the data file live here):
- markdown_to_html(): the subset the article uses: `## ` headings (with ids, collected for the
  table of contents), paragraphs, pipe tables, `---`, `**bold**`, `*em*`, `` `code` ``, and an
  image alone on its line, `![alt](file.svg "Caption")`, which becomes a <figure>; link syntax
  keeps only its text. Everything else is escaped text.
- inline_svg(): makes a sanitised D2 sketch SVG (render.py output) safe and themeable inside the
  page: no `style=` attribute (each distinct declaration list becomes a class with a rule in the
  page's head <style>), no background rect, hex colours from PALETTE turned into CSS variables
  and the figure font from the page.
- page(): the HTML document; report_problems(): the host's report rules, checked on the result;
  lint_text(): the page's visible text and non-geometry attribute values, for the privacy and
  public lints.

Python standard library only.
"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

import svg_sanitize

# The sketch palette: the colours of docs/architecture/diagrams/_theme.d2 (and any older render),
# mapped to the page's colour tokens (so the figures follow light and dark mode).
PALETTE = {
    "#1d2126": "--ink", "#1a1a1a": "--ink", "#333333": "--ink", "#000000": "--ink",
    "#555c66": "--ink-soft", "#8a9099": "--ink-faint",
    "#f2f4f2": "--sheet", "#ffffff": "--sheet", "#fafaf8": "--paper",
    "#fbf3d5": "--note",
    "#b9b9b9": "--ink-faint", "#dadada": "--rule", "#e6e6e6": "--sheet", "#eaeaea": "--sheet",
    "#f6e3bf": "--z-owner", "#d6e3f7": "--z-hub", "#d9ecd6": "--z-agent", "#e6daf2": "--z-vendor",
    "#e3e6e9": "--z-infra", "#d3ebe8": "--z-edge", "#f6d9d5": "--z-secret",
    "#9a6207": "--amber", "#2a5db0": "--blue", "#3d7a3a": "--green", "#6f4a9a": "--violet",
    "#1f7a70": "--teal", "#bb3a2f": "--red",
}

CSS = """
:root {
  --paper: #fafaf8; --sheet: #f2f4f2; --grid: #dee4e9; --ink: #1d2126; --ink-soft: #555c66;
  --ink-faint: #8a9099; --rule: #dadcd6; --note: #fbf3d5;
  --blue: #2a5db0; --red: #bb3a2f; --amber: #9a6207; --green: #3d7a3a; --violet: #6f4a9a; --teal: #1f7a70;
  --z-owner: #f6e3bf; --z-hub: #d6e3f7; --z-agent: #d9ecd6; --z-vendor: #e6daf2; --z-infra: #e3e6e9;
  --z-edge: #d3ebe8; --z-secret: #f6d9d5;
  --f-body: system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  --f-figure: Helvetica, Arial, sans-serif;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="shore"]) {
    --paper: #181b1e; --sheet: #20252a; --grid: #2b3238; --ink: #e8eae6; --ink-soft: #aab0b6;
    --ink-faint: #7d848b; --rule: #343a40; --note: #3a3320;
    --blue: #8fb6f4; --red: #f0938b; --amber: #e9b766; --green: #93cf8c; --violet: #c3a6ea; --teal: #7fd0c5;
    --z-owner: #4a3a1c; --z-hub: #233654; --z-agent: #24402a; --z-vendor: #3b2d52; --z-infra: #30363c;
    --z-edge: #1f4440; --z-secret: #4f2824; color-scheme: dark;
  }
}
:root[data-theme="dusk"] {
  --paper: #181b1e; --sheet: #20252a; --grid: #2b3238; --ink: #e8eae6; --ink-soft: #aab0b6;
  --ink-faint: #7d848b; --rule: #343a40; --note: #3a3320;
  --blue: #8fb6f4; --red: #f0938b; --amber: #e9b766; --green: #93cf8c; --violet: #c3a6ea; --teal: #7fd0c5;
  --z-owner: #4a3a1c; --z-hub: #233654; --z-agent: #24402a; --z-vendor: #3b2d52; --z-infra: #30363c;
  --z-edge: #1f4440; --z-secret: #4f2824; color-scheme: dark;
}
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body { margin: 0; background: var(--paper); color: var(--ink); font-family: var(--f-body); font-size: 18px; line-height: 1.62; font-feature-settings: "cv11", "ss01"; }
.wrap { max-width: 740px; margin: 0 auto; padding-left: max(16px, env(safe-area-inset-left, 0px)); padding-right: max(16px, env(safe-area-inset-right, 0px)); padding-block: 40px 72px; }
article > * + * { margin-top: 1.05em; }
h1, h2, h3 { line-height: 1.2; text-wrap: balance; margin-bottom: 0; letter-spacing: -0.01em; }
h1 { font-size: clamp(32px, 5.6vw, 46px); font-weight: 700; letter-spacing: -0.02em; margin-top: 0; }
h2 { font-size: clamp(23px, 3.4vw, 28px); font-weight: 700; margin-top: 2.4em; padding-top: .9em; border-top: 1px solid var(--rule); }
p, li { max-width: 68ch; }
p { margin-bottom: 0; }
a { color: var(--blue); text-underline-offset: 3px; }
a:focus-visible { outline: 2px solid var(--blue); outline-offset: 3px; }
code { font-size: .88em; background: var(--sheet); padding: 1px 5px; border-radius: 4px; }
header > * + * { margin-top: .6em; }
.kicker { font-size: 13px; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: var(--ink-soft); margin: 0; }
.dek { font-size: 21px; line-height: 1.5; color: var(--ink-soft); }
.byline { font-size: 14px; color: var(--ink-soft); }
.toc { font-size: 15px; line-height: 1.5; columns: 2 220px; column-gap: 28px; padding-left: 1.3em; margin-top: 1.2em; }
.toc li { break-inside: avoid; }
.toc li + li { margin-top: .35em; }
.toc a { color: var(--ink); text-decoration: none; }
.toc a:hover { color: var(--blue); text-decoration: underline; }
.tbl { overflow-x: auto; margin-top: 1.2em; }
.tbl .lbl { display: none; }
@media (max-width: 480px) {
  .tbl table, .tbl tbody, .tbl tr, .tbl td { display: block; width: 100%; }
  .tbl thead { display: none; }
  .tbl tr { padding: 10px 0; border-bottom: 1px solid var(--rule); }
  .tbl td { border-bottom: 0; padding: 3px 0; overflow-wrap: anywhere; }
  .tbl .lbl { display: block; font-size: 12px; font-weight: 600; letter-spacing: .04em; text-transform: uppercase; color: var(--ink-soft); }
}
table { border-collapse: collapse; width: 100%; font-size: 15px; line-height: 1.45; }
th, td { text-align: left; vertical-align: top; padding: 9px 10px; border-bottom: 1px solid var(--rule); }
th { font-weight: 600; color: var(--ink-soft); font-size: 12.5px; letter-spacing: .04em; text-transform: uppercase; }
hr { border: 0; border-top: 1px solid var(--rule); margin-top: 2em; }
figure { margin: 2em -8px 0; padding: 18px 14px 14px; background-color: var(--sheet);
  background-image: linear-gradient(var(--grid) 1px, transparent 1px), linear-gradient(90deg, var(--grid) 1px, transparent 1px);
  background-size: 22px 22px; border-radius: 6px; border: 1.5px solid var(--rule); }
@media (min-width: 820px) { figure { margin-left: -40px; margin-right: -40px; padding: 22px 28px 16px; } }
@media (max-width: 620px) { .figscroll { overflow-x: auto; -webkit-overflow-scrolling: touch; } .dg.m, .dg.w { min-width: 540px; } }
.dg { display: block; width: 100%; height: auto; margin: 0 auto; overflow: hidden; color: var(--ink); font-family: var(--f-figure); }
.dg.n { max-width: 560px; } .dg.m { max-width: 680px; } .dg.w { max-width: 100%; }
.dg text, .dg tspan { font-family: var(--f-figure); }
figcaption { font-size: 15px; line-height: 1.5; color: var(--ink-soft); max-width: 62ch; margin: 12px auto 0; text-align: center; }
figcaption b { color: var(--ink); font-size: 16px; font-weight: 700; }
footer { margin-top: 3em; padding-top: 1em; border-top: 1px solid var(--rule); font-size: 14px; color: var(--ink-soft); }
"""

GEOMETRY = {"d", "points", "viewbox", "transform", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r",
            "rx", "ry", "width", "height", "dx", "dy", "refx", "refy", "markerwidth", "markerheight",
            "stroke-width", "stroke-dasharray", "stroke-dashoffset", "offset", "stddeviation",
            "font-size", "opacity", "fill-opacity", "stroke-opacity", "flood-opacity"}
NAME_ATTRS = {"class", "id", "xmlns", "xmlns:xlink", "data-look", "data-id", "data-node", "data-et",
              "data-edge", "data-points", "marker-end", "marker-start", "filter", "clip-path",
              "font-style", "font-weight", "text-anchor", "dominant-baseline", "alignment-baseline",
              "role", "aria-roledescription", "aria-hidden", "fill", "stroke", "stroke-linecap",
              "stroke-linejoin", "orient", "markerunits", "viewbox", "preserveaspectratio",
              "lang", "charset", "name", "content", "rel", "href", "crossorigin"}
HEX = re.compile(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b")
FONT_DECL = re.compile(r"font-family\s*:\s*[^;{}]*")
# <filter> definitions are dropped: the sketch never uses them.


class ReportError(Exception):
    pass


# ---- Figure CSS: parsed, checked and scoped (fail closed) ----------------------------------

# Properties a figure's own CSS may set; anything else is dropped. None of them can add text,
# load anything or move content outside the figure.
FIGURE_PROPS = {
    "fill", "stroke", "stroke-width", "stroke-dasharray", "stroke-dashoffset", "stroke-linecap",
    "stroke-linejoin", "stroke-opacity", "fill-opacity", "opacity", "font-family", "font-size",
    "font-weight", "font-style", "text-anchor", "dominant-baseline", "color", "background-color",
}
REFUSED_PROPS = {"content", "behavior", "-moz-binding", "-webkit-binding"}
# No sibling combinators (`+`, `~`, `~=` included): the scoping prefix `#fig_id ` holds only for
# descendants, and a sibling selector could be made to reach outside the figure.
SELECTOR_OK = re.compile(r'[\w\s.#>="\[\]$^|-]+')
BAD_SELECTOR = re.compile(r"(?<![\w-])(?:html|body)(?![\w-])|^\*$|:", re.I)
BAD_VALUE = re.compile(r"url\(|expression\(|image\(|image-set\(|element\(|@|[{}<>\\]|/\*", re.I)


def scope_css(css: str, fig_id: str) -> str:
    """A figure's CSS as rules that can only reach that figure. Anything that is not a plain
    `selector{declarations}` rule fails: comments, escapes, any at-rule (@font-face, @keyframes,
    @media, ...), nesting, pseudo classes and elements (`:root`, `::after`, ...), `html`, `body`,
    a lone `*`, sibling combinators (`+`, `~`), `content:` and any `url(`. Each selector is rewritten to start with `#fig_id`;
    only FIGURE_PROPS are kept."""
    if "/*" in css or "\\" in css or "<" in css:
        raise ReportError(f"{fig_id}: comment, escape or '<' in figure CSS")
    out: list[str] = []
    pos = 0
    for m in re.finditer(r"([^{}]*)\{([^{}]*)\}", css):
        if css[pos:m.start()].strip():
            raise ReportError(f"{fig_id}: CSS that is not a plain rule: {css[pos:m.start()].strip()[:40]!r}")
        pos = m.end()
        sel_text, body = m.group(1).strip(), m.group(2)
        if "@" in sel_text or not sel_text:
            raise ReportError(f"{fig_id}: at-rule or empty selector in figure CSS")
        selectors = []
        for sel in (s.strip() for s in sel_text.split(",")):
            if not sel or not SELECTOR_OK.fullmatch(sel) or BAD_SELECTOR.search(sel):
                raise ReportError(f"{fig_id}: selector not allowed in figure CSS: {sel[:40]!r}")
            own = re.match(rf"#{re.escape(fig_id)}(?![\w-])", sel)
            selectors.append(sel if own else f"#{fig_id} {sel}")
        decls = []
        for d in body.split(";"):
            if not d.strip():
                continue
            prop, sep, value = d.partition(":")
            prop = prop.strip().lower()
            if not sep or prop in REFUSED_PROPS or BAD_VALUE.search(value):
                raise ReportError(f"{fig_id}: declaration not allowed in figure CSS: {d.strip()[:40]!r}")
            if prop in FIGURE_PROPS:
                decls.append(f"{prop}:{value.strip()}")
        if decls:
            out.append(",".join(selectors) + "{" + ";".join(decls) + "}")
    if css[pos:].strip():
        raise ReportError(f"{fig_id}: CSS that is not a plain rule: {css[pos:].strip()[:40]!r}")
    return "\n".join(out)


def _expand(hexval: str) -> str:
    h = hexval.lower()
    return "#" + "".join(c * 2 for c in h[1:]) if len(h) == 4 else h


def themed_css(css: str) -> str:
    """Palette colours to variables, fonts to the sketch font."""
    css = FONT_DECL.sub("font-family:var(--f-figure)", css)
    return HEX.sub(lambda m: f"var({PALETTE[_expand(m.group(0))]})" if _expand(m.group(0)) in PALETTE else m.group(0), css)


def inline_svg(svg_text: str, fig_id: str, label: str, size: str = "m") -> tuple[str, str]:
    """One sanitised SVG (render.py output, header allowed) made ready to sit inline in the page.
    Returns (svg markup, its CSS). The CSS goes in the page's one <style> in the head: inside
    inline SVG a <style>'s text is parsed as markup (entities decoded), so its hash would not
    match the source text a host's CSP hashes."""
    _, body = svg_sanitize.split_header(svg_text)
    root = svg_sanitize.parse(body)
    problems = svg_sanitize.problems(root, [], strict=False)
    if problems:
        raise ReportError(f"{fig_id}: {problems[0]}")
    old_id = root.get("id", "")
    for el in list(root):
        if el.get("id") == svg_sanitize.BG_ID:
            root.remove(el)
    parents = {c: p for p in root.iter() for c in p}
    for el in [e for e in root.iter() if svg_sanitize.local(e.tag) == "filter"]:
        parents[el].remove(el)
    for el in root.iter():
        if "filter" in el.attrib:
            del el.attrib["filter"]
    classes: dict[str, str] = {}
    for el in root.iter():
        style = el.attrib.pop("style", None)
        if el is root or not style or not style.strip():
            continue
        decls = ";".join(d.strip() for d in style.split(";") if d.strip())
        if not decls:
            continue
        name = classes.setdefault(decls, f"k{len(classes) + 1}")
        el.set("class", (el.get("class", "") + " " + name).strip())
    for k in ("width", "height", "aria-roledescription"):
        root.attrib.pop(k, None)
    root.set("id", fig_id)
    root.set("class", f"dg {size}")
    root.set("role", "img")
    root.set("aria-label", label)
    rules = "".join(f"#{fig_id} .{n}.{n}.{n}{{{d}}}" for d, n in classes.items())
    css_parts = []
    parents = {c: p for p in root.iter() for c in p}
    for st in [e for e in root.iter() if svg_sanitize.local(e.tag) == "style"]:
        css = st.text or ""
        if old_id:
            css = css.replace(f"#{old_id}", f"#{fig_id}")
        css_parts.append(themed_css(css))
        parents[st].remove(st)
    css_parts.append(themed_css(rules))
    css = "\n".join(c for c in css_parts if c)
    # Ids inside the figure (markers, filters) are renamed with the figure id, so two figures never clash.
    out = svg_sanitize.serialize(root)
    if old_id and old_id != fig_id:
        out = out.replace(f"{old_id}-", f"{fig_id}-").replace(f"{old_id}_", f"{fig_id}_")
        css = css.replace(f"{old_id}-", f"{fig_id}-").replace(f"{old_id}_", f"{fig_id}_")
    css = scope_css(css, fig_id)
    out = re.sub(r"\s(?:xmlns:)?ns\d+=\"[^\"]*\"", "", out).replace("<ns0:", "<").replace("</ns0:", "</")
    return out, css


def palette_css() -> str:
    """Presentation attributes in palette colours follow the tokens too (CSS beats attributes)."""
    out = []
    for hexval, var in PALETTE.items():
        out.append(f'.dg [fill="{hexval}"]{{fill:var({var})}}.dg [stroke="{hexval}"]{{stroke:var({var})}}')
    return "\n".join(out)


# ---- Markdown subset -------------------------------------------------------------------------

IMAGE_LINE = re.compile(r'^!\[([^\]]*)\]\(([^)\s"]+)(?:\s+"([^"]*)")?\)\s*$')


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s or "section"


def inline(text: str) -> str:
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)  # link syntax: the text only
    parts = re.split(r"(`[^`]+`)", text)
    out = []
    for p in parts:
        if p.startswith("`") and p.endswith("`") and len(p) > 1:
            out.append(f"<code>{html.escape(p[1:-1])}</code>")
            continue
        p = html.escape(p, quote=False)
        p = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", p)
        p = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", p)
        out.append(p)
    return "".join(out)


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def markdown_to_html(md: str, figure) -> tuple[str, list[tuple[str, str]]]:
    """(html, [(id, heading)]); `figure(alt, src, caption)` returns a figure's HTML."""
    blocks = re.split(r"\n\s*\n", md.strip())
    out, toc, used = [], [], set()
    for block in blocks:
        lines = [ln for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        first = lines[0]
        m = re.match(r"^(#{2,3})\s+(.*)$", first)
        if m and len(lines) == 1:
            text = m.group(2).strip()
            hid = slug(text)
            while hid in used:
                hid += "-x"
            used.add(hid)
            level = len(m.group(1))
            if level == 2:
                toc.append((hid, text))
            out.append(f'<h{level} id="{hid}">{inline(text)}</h{level}>')
        elif len(lines) == 1 and re.fullmatch(r"-{3,}", first.strip()):
            out.append("<hr>")
        elif len(lines) == 1 and IMAGE_LINE.match(first):
            im = IMAGE_LINE.match(first)
            out.append(figure(im.group(1), im.group(2), im.group(3) or ""))
        elif all(ln.lstrip().startswith("|") for ln in lines) and len(lines) >= 2 and \
                re.fullmatch(r"\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?", lines[1].strip()):
            heads = _cells(lines[0])
            head = "".join(f"<th>{inline(c)}</th>" for c in heads)
            # Each cell repeats its column name in a label span: hidden on wide screens, shown when
            # the table stacks into one card per row on a phone (see .tbl in CSS). No data-*
            # attribute or generated content is needed, so the CSP and the lints see plain text.
            rows = "".join("<tr>" + "".join(
                (f'<td><span class="lbl">{inline(heads[i])}</span>{inline(c)}</td>' if i < len(heads)
                 else f"<td>{inline(c)}</td>")
                for i, c in enumerate(_cells(r))) + "</tr>" for r in lines[2:])
            out.append(f'<div class="tbl"><table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table></div>')
        else:
            if any(IMAGE_LINE.match(ln) or re.search(r"!\[[^\]]*\]\(", ln) for ln in lines):
                raise ReportError("an image must stand alone in its own paragraph")
            out.append(f"<p>{inline(' '.join(ln.strip() for ln in lines))}</p>")
    return "\n".join(out), toc


def page(*, title: str, summary: str, kicker: str, byline: str, body: str, toc: list[tuple[str, str]],
         footer: str, figure_css: str = "", lang: str = "en") -> str:
    if "</" in figure_css:
        raise ReportError("figure CSS may not contain '</'")
    toc_html = "".join(f'<li><a href="#{i}">{html.escape(t)}</a></li>' for i, t in toc)
    return f"""<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<meta name="robots" content="noindex, nofollow">
<meta name="description" content="{html.escape(summary)}">
<style>{CSS}{palette_css()}
{figure_css}
</style>
</head>
<body>
<div class="wrap">
<article>
<header>
  <p class="kicker">{html.escape(kicker)}</p>
  <h1>{html.escape(title)}</h1>
  <p class="dek">{html.escape(summary)}</p>
{f'  <p class="byline">{html.escape(byline)}</p>{chr(10)}' if byline else ""}</header>
<ol class="toc" aria-label="Contents">{toc_html}</ol>
{body}
<footer><p>{html.escape(footer)}</p></footer>
</article>
</div>
</body>
</html>
"""


# ---- Checks on the finished page ------------------------------------------------------------

BANNED = {"script", "iframe", "frame", "frameset", "object", "embed", "base", "form", "applet",
          "portal", "foreignobject", "image", "img", "audio", "video", "source", "track", "a"}
# The page loads nothing from anywhere: no web font, stylesheet, preconnect, image or script.
EXTERNAL = re.compile(r"^\s*(?:[a-z][a-z0-9+.-]*:|//|\\\\)", re.I)
CSS_EXTERNAL = re.compile(r"@import|url\(\s*['\"]?\s*(?:[a-z][a-z0-9+.-]*:|//)|image-set\(|@font-face", re.I)


class _Scan(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.problems: list[str] = []
        self.text: list[str] = []
        self.attrs: list[str] = []
        self.code = 0
        self.body = False
        self.css: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in BANNED and not (tag == "a" and all(k == "href" and (v or "").startswith("#") for k, v in attrs)):
            self.problems.append(f"<{tag}> is not allowed")
        if tag == "body":
            self.body = True
        if tag in ("style", "script"):
            self.code += 1
        for k, v in attrs:
            if k.startswith("on"):
                self.problems.append(f"inline handler {k}= on <{tag}>")
            if k == "style":
                self.problems.append(f"style= attribute on <{tag}>")
            if tag == "link":
                self.problems.append(f"<link {k}={v}> is not allowed (the page loads nothing)")
            if k in ("href", "xlink:href", "src", "srcset", "poster", "data", "action", "formaction") \
                    and v and not v.startswith("#"):
                kind = "external" if EXTERNAL.match(v) else "outside or relative"
                self.problems.append(f"<{tag} {k}={v}>: {kind} resources are not allowed")
            if tag == "meta" and k == "http-equiv":
                self.problems.append(f"<meta http-equiv={v}> is not allowed (no refresh, no page-set CSP)")
            if v and (self.body or tag in ("title",)) and k not in GEOMETRY and k not in NAME_ATTRS:
                self.attrs.append(v)
            if v and tag == "meta" and k == "content" and dict(attrs).get("name") == "description":
                self.attrs.append(v)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag in ("style", "script"):
            self.code -= 1

    def handle_endtag(self, tag):
        if tag in ("style", "script") and self.code:
            self.code -= 1
        if tag in BLOCK_ENDS:
            self.text.append("\n")

    def handle_data(self, data):
        if self.code:
            self.css.append(data)
        else:
            self.text.append(data)


def scan(page_html: str) -> _Scan:
    s = _Scan()
    s.feed(page_html)
    s.close()
    return s


SVG_BLOCK = re.compile(r"<svg\b.*?</svg\s*>", re.I | re.S)
SVG_STYLE = re.compile(r"<style\b[^>]*>(.*?)(?:</style\s*>|\Z)", re.I | re.S)
CHAR_REF = re.compile(r"&(?:#\d+|#x[0-9a-f]+|[a-z][a-z0-9]*);?", re.I)
LOCAL_URL = re.compile(r"""\s*url\(\s*(['"]?)#[\w.:-]+\1\s*\)\s*""", re.I)
URL_ATTRS = {"fill", "stroke", "filter", "mask", "clip-path", "marker-start", "marker-mid", "marker-end"}
# SVG presentation attributes: their values are parsed as CSS, so CSS escapes (u\72l( is url()
# decode in them. Fail closed: no backslash in any of them, and url() checked after decoding.
CSS_ATTRS = URL_ATTRS | {
    "alignment-baseline", "baseline-shift", "clip", "clip-rule", "color", "color-interpolation",
    "color-interpolation-filters", "color-profile", "color-rendering", "cursor", "cx", "cy", "d",
    "direction", "display", "dominant-baseline", "enable-background", "fill-opacity", "fill-rule",
    "flood-color", "flood-opacity", "font", "font-family", "font-size", "font-size-adjust",
    "font-stretch", "font-style", "font-variant", "font-weight", "glyph-orientation-horizontal",
    "glyph-orientation-vertical", "height", "image-rendering", "kerning", "letter-spacing",
    "lighting-color", "line-height", "marker", "mask-type", "opacity", "overflow", "paint-order",
    "pointer-events", "r", "rx", "ry", "shape-inside", "shape-rendering", "stop-color",
    "stop-opacity", "stroke-dasharray", "stroke-dashoffset", "stroke-linecap", "stroke-linejoin",
    "stroke-miterlimit", "stroke-opacity", "stroke-width", "text-anchor", "text-decoration",
    "text-overflow", "text-rendering", "transform", "transform-box", "transform-origin",
    "unicode-bidi", "vector-effect", "visibility", "white-space", "width", "word-spacing",
    "writing-mode", "x", "y"}
CSS_ESCAPE = re.compile(r"\\(?:([0-9a-fA-F]{1,6})[ \t\n\r\f]?|\r\n|([\s\S]))")


def css_unescape(value: str) -> str:
    """CSS escape decoding (CSS Syntax 4.3.7): \\hex (1-6 digits, one optional whitespace) is that
    code point, a backslash before a newline vanishes, and before anything else gives that char."""
    def one(m):
        if m.group(1):
            n = int(m.group(1), 16)
            return chr(n) if 0 < n <= 0x10FFFF and not 0xD800 <= n <= 0xDFFF else "\ufffd"
        return m.group(2) if m.group(2) and m.group(2) not in "\r\n\f" else ""
    return CSS_ESCAPE.sub(one, value)
URL_REF = re.compile(r"""url\(\s*(['"]?)#([\w.:-]+)\1\s*\)""", re.I)


class _Ids(HTMLParser):
    """Ids and #references, each with the figure (top-level <svg>) it sits in (None: outside)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids: list[tuple[str, int | None]] = []
        self.refs: list[tuple[str, int | None, str]] = []
        self.figure: int | None = None
        self.depth = 0
        self.count = 0
        self.in_style = False

    def handle_starttag(self, tag, attrs):
        if tag == "style":
            self.in_style = True
        if tag == "svg":
            if self.depth == 0:
                self.count += 1
                self.figure = self.count
            self.depth += 1
        for k, v in attrs:
            if v is None:
                continue
            if k == "id":
                self.ids.append((v, self.figure))
            if k in ("href", "xlink:href") and v.startswith("#"):
                self.refs.append((v[1:], self.figure, f"{k}=#{v[1:]}"))
            for m in URL_REF.finditer(v):
                self.refs.append((m.group(2), self.figure, f"url(#{m.group(2)})"))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag == "svg":
            self.handle_endtag(tag)

    def handle_data(self, data):
        # url(#id) in any <style>: in a figure's own, it resolves like an attribute's (inside that
        # figure); outside every figure (fig None, e.g. the head), the id must exist on the page.
        if self.in_style:
            for m in URL_REF.finditer(css_unescape(data)):
                self.refs.append((m.group(2), self.figure, f"url(#{m.group(2)}) in <style>"))

    def handle_endtag(self, tag):
        if tag == "style":
            self.in_style = False
        if tag == "svg" and self.depth:
            self.depth -= 1
            if self.depth == 0:
                self.figure = None


def id_problems(page_html: str) -> list[str]:
    """Every id is unique across the page, and every #reference (href="#id", url(#id)) resolves:
    inside a figure, to an id in that same figure; outside the figures (a page-level <style> included), to an id outside them."""
    p = _Ids()
    p.feed(page_html)
    p.close()
    out, where = [], {}
    for i, fig in p.ids:
        if i in where:
            out.append(f"duplicate id: {i}")
        where.setdefault(i, fig)
    for target, fig, what in p.refs:
        if target not in where:
            out.append(f"reference to a missing id: {what}")
        elif where[target] != fig:
            out.append(f"reference outside its own figure: {what}")
    return list(dict.fromkeys(out))


def svg_problems(page_html: str) -> list[str]:
    """Defence in depth over the inlined figures, on the raw page text: in HTML, an inline SVG
    <style> is parsed as markup (character references decoded) and then as CSS (escapes decoded),
    so neither may appear there; no background= attribute; no backslash in any presentation
    attribute (CSS_ATTRS: parsed as CSS, so escapes decode); and any attribute that uses url()
    (presentation attributes checked after CSS escape decoding) may only be one url(#id)."""
    out: list[str] = []
    for block in SVG_BLOCK.findall(page_html):
        for css in SVG_STYLE.findall(block):
            if "\\" in css:
                out.append("CSS escape (backslash) in an SVG <style>")
            if CHAR_REF.search(css):
                out.append("character reference in an SVG <style>")
    s = _Attrs()
    s.feed(page_html)
    s.close()
    return list(dict.fromkeys(out + s.problems))


class _Attrs(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.problems: list[str] = []

    def handle_starttag(self, tag, attrs):
        for k, v in attrs:
            if k == "background":
                self.problems.append(f"background= attribute on <{tag}>")
            if not v:
                continue
            if k in CSS_ATTRS and "\\" in v:
                self.problems.append(f"{k}= with a CSS escape (backslash) on <{tag}>")
            if k in CSS_ATTRS:
                decoded = css_unescape(v)
                if "url" in decoded.lower() and not LOCAL_URL.fullmatch(decoded):
                    self.problems.append(f"{k}= with a url() that is not url(#id) on <{tag}>")
            elif "url(" in v.lower() and not LOCAL_URL.fullmatch(v):
                self.problems.append(f"{k}= with a url() that is not url(#id) on <{tag}>")


def report_problems(page_html: str) -> list[str]:
    """The host's report.html rules, plus self-containment: a robots noindex meta; no script, no
    style= attribute, no inline handler, no frame, form, object, base or embed; and no external
    resource of any kind: no <link> at all, no src/srcset/href that is not a #fragment, no
    <meta http-equiv> (refresh or CSP), and no @import, @font-face, image-set( or url( with a
    scheme or // in any <style>. The host's CSP then needs nothing but 'self' and hashes.
    Also svg_problems() (no escapes or character references in an SVG <style>, no background=,
    url() attributes only as url(#id)) and id_problems() (unique ids; #references resolve inside
    their own figure)."""
    s = scan(page_html)
    out = list(dict.fromkeys(s.problems))
    for m in CSS_EXTERNAL.finditer("".join(s.css)):
        out.append(f"external resource in CSS: {m.group(0)}")
    if not re.search(r'<meta\s+name="robots"\s+content="noindex, nofollow">', page_html):
        out.append('missing <meta name="robots" content="noindex, nofollow">')
    out += svg_problems(page_html)
    out += id_problems(page_html)
    return out


BLOCK_ENDS = {"p", "h1", "h2", "h3", "li", "td", "th", "tr", "figcaption", "title", "div", "header",
              "footer", "text", "ol", "ul", "table", "figure", "style"}


def visible_text(page_html: str) -> str:
    """The text a reader sees (title, headings, prose, tables, figure labels), for word counts."""
    page_html = re.sub(r'<span class="lbl">.*?</span>', "", page_html)  # phone-only column labels
    return " ".join(" ".join(scan(page_html).text).split())


def lint_text(page_html: str, sep: str = " ") -> str:
    """The page as a reader meets it: visible text (title included; pieces inside one block joined
    with `sep`, so with "" markup can't split a word in two) and the attribute values that are not
    geometry or internal names, one per line."""
    s = scan(page_html)
    blocks = sep.join(s.text).split("\n")
    lines = [" ".join(b.split()) for b in blocks]
    return "\n".join([ln for ln in lines if ln] + s.attrs)
