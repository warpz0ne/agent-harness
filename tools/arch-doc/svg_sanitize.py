#!/usr/bin/env python3
"""Clean and check SVG diagrams before they are committed or published.

Clean (default; rewrites each file in place):
- removes <script> elements, every on* event attribute and <a> wrappers (their children stay);
- removes every href / xlink:href that does not start with "#";
- removes @import rules and any url(...) that does not point inside the file (url(#...));
- rounds long decimals in attributes and styles to 2 places (smaller files, no long digit runs);
- adds a solid light background (a rect behind everything plus a background-color), so the
  diagram stays readable on a dark page.

It FAILS, and writes nothing, when the file holds:
- a <foreignObject> (HTML labels: they would be lost or unsafe; render with htmlLabels off);
- a digit run of 9+ digits in text or in a non-geometry attribute;
- a backslash in any attribute, a DOCTYPE/ENTITY declaration in the input, or a CSS escape or
  comment left in style content after canonicalisation (comments are dropped and escapes
  decoded on this path before the url/@import checks);
- an e-mail address, a session id, a long hex run or a denylisted term (from the data file).

--check validates without writing: it also fails on anything the cleaner would have removed,
on a missing background, on any CSS escape (backslash) or CSS comment in style content, and,
scanning the raw text, on any XML comment, processing instruction (XML declaration included) or
<! declaration other than the exact first-line header.

A first-line comment `<!-- arch-doc source-sha256: ... -->` is kept as is and not linted.

Usage: svg_sanitize.py [--data config/arch-doc.data.json] [--check] FILE.svg ...
Python standard library only.
"""

from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import privacy  # noqa: E402

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)

HEADER = re.compile(r"\A(<!-- arch-doc source-sha256: [0-9a-f]{64}(?: body-sha256: [0-9a-f]{64})? -->)\n")
BG_ID = "arch-doc-bg"
BG_COLOUR = "#ffffff"
# Attributes whose values are pure geometry: numbers in them are coordinates, not data.
GEOMETRY = {
    "d", "points", "viewBox", "transform", "x", "y", "x1", "x2", "y1", "y2", "cx", "cy", "r",
    "rx", "ry", "width", "height", "dx", "dy", "refX", "refY", "markerWidth", "markerHeight",
    "stroke-width", "stroke-dasharray", "stroke-dashoffset", "font-size", "offset",
    "data-et", "data-id", "data-look", "data-points",
}
# Fail-closed allowlists. Anything else is removed by clean() and rejected by --check.
# Only SVG-namespace elements; no animation (set, animate*, discard), no image, a, script,
# foreignObject, iframe, use of other namespaces.
ALLOWED_ELEMENTS = {
    "svg", "g", "defs", "symbol", "use", "title", "desc", "style", "path", "rect", "circle", "ellipse",
    "line", "polyline", "polygon", "text", "tspan", "marker", "linearGradient", "radialGradient", "stop",
    "clipPath", "filter", "feDropShadow", "feGaussianBlur", "feOffset", "feFlood", "feComposite",
    "feMerge", "feMergeNode", "feBlend", "feColorMatrix",
    # D2's sketch mode: a hatching <pattern> (paths only) and a <mask> that hides lines behind
    # labels. Both only paint; anything they contain is checked against this same list, and a
    # reference to them is a local url(#id) only.
    "pattern", "mask",
}
# One global list of presentation, geometry and inert metadata attributes (unqualified names).
# href / xlink:href are allowed only as "#fragment"; no on* attribute is ever allowed.
ALLOWED_ATTRS = GEOMETRY | {
    "id", "class", "style", "role", "name", "version", "preserveAspectRatio", "fill", "fill-opacity",
    "fill-rule", "clip-rule", "clip-path", "stroke", "stroke-opacity", "stroke-linecap", "stroke-linejoin",
    "stroke-miterlimit", "opacity", "filter", "marker-start", "marker-mid", "marker-end", "markerUnits",
    "orient", "gradientUnits", "gradientTransform", "fx", "fy", "stop-color", "stop-opacity", "flood-color",
    "flood-opacity", "stdDeviation", "in", "in2", "result", "mode", "operator", "values", "type",
    "font-family", "font-weight", "font-style", "text-anchor", "dominant-baseline", "alignment-baseline",
    "letter-spacing", "textLength", "lengthAdjust", "visibility", "display", "href",
    "aria-roledescription", "aria-label", "aria-labelledby", "aria-describedby", "aria-hidden",
    "data-edge", "data-from", "data-to", "data-type",
    "patternUnits", "patternContentUnits", "maskUnits", "maskContentUnits", "mask",
}
ALLOWED_NS_ATTRS = {f"{{{XLINK_NS}}}href"}
# CSS functions that load or reference outside content (url() is checked separately: #id only).
CSS_BANNED_FN = re.compile(r"(?<![\w-])(-webkit-image-set|image-set|image|cross-fade|element)\s*\(", re.I)
CSS_FN = re.compile(r"(?<![\w-])[A-Za-z-][\w-]*\s*\(")
CSS_URL_ANY = re.compile(r"(?<![\w-])url\s*\(", re.I)
CSS_URL_LOCAL = re.compile(r"""url\(\s*(['"]?)#[\w.:-]+\1\s*\)""", re.I)
CSS_QUOTED = re.compile(r"""(["'])(.*?)\1""", re.S)
# A URL scheme anywhere in CSS (quoted or not, custom properties included) is never needed.
CSS_BARE_SCHEME = re.compile(r"(?i)(?<![\w-])(?:https?|data|javascript|vbscript|file|ftp|blob|wss?):")
SCHEME = re.compile(r"(?i)(?:^|[^\w])(?:[a-z][a-z0-9+.-]*:|//)")


# Not inside compact path data such as "12.26.001" (two numbers): no digit or dot on either side.
LONG_DECIMAL = re.compile(r"(?<![\d.])(-?\d+\.\d{3,})(?![\d.])")
# Path and polygon data keep one decimal: a tenth of a unit is invisible at any size the article
# uses, and the hand-drawn figures carry thousands of coordinates. Idempotent.
PATH_DECIMAL = re.compile(r"(?<![\d.])(-?\d+\.\d{2,})(?![\d.])")
PATH_ATTRS = {"d", "points"}


def _round_path(value: str) -> str:
    def rep(m: re.Match) -> str:
        s = f"{float(m.group(1)):.1f}".rstrip("0").rstrip(".")
        return "0" if s in ("-0", "") else s

    return PATH_DECIMAL.sub(rep, value)
IMPORT = re.compile(r"@import[^;]*;?", re.I)
URL = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.I)


class SvgError(Exception):
    pass


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _round(value: str) -> str:
    def rep(m: re.Match) -> str:
        s = f"{float(m.group(1)):.2f}".rstrip("0").rstrip(".")
        return "0" if s in ("-0", "") else s

    return LONG_DECIMAL.sub(rep, value)


COLOUR_FN = re.compile(r"\b(rgba?|hsla?)\(\s*([^)]*)\)", re.I)


def _num(tok: str, scale: float) -> float:
    tok = tok.strip()
    return float(tok[:-1]) / 100 * scale if tok.endswith("%") else float(tok)


def _hex_colour(m: re.Match) -> str:
    """rgb()/rgba()/hsl()/hsla() -> #rrggbb[aa]. Mermaid themes emit these; written as hex they
    carry no comma-separated number lists that a digit-run guard could misread."""
    import colorsys

    fn = m.group(1).lower()
    parts = [p for p in re.split(r"[\s,/]+", m.group(2).strip()) if p]
    try:
        if fn.startswith("rgb"):
            r, g, b = (max(0, min(255, round(_num(p, 255)))) for p in parts[:3])
        else:
            h = float(parts[0].rstrip("deg")) % 360 / 360
            s, lum = (_num(p, 1) for p in parts[1:3])
            r, g, b = (round(c * 255) for c in colorsys.hls_to_rgb(h, lum, s))
        alpha = _num(parts[3], 1) if len(parts) > 3 else 1.0
    except (ValueError, IndexError):
        return m.group(0)
    out = f"#{r:02x}{g:02x}{b:02x}"
    return out if alpha >= 1 else out + f"{max(0, min(255, round(alpha * 255))):02x}"


def _colours(value: str) -> str:
    return COLOUR_FN.sub(_hex_colour, value)


def _strip_external_urls(css: str) -> str:
    css = IMPORT.sub("", css)
    return URL.sub(lambda m: m.group(0) if m.group(2).startswith("#") else "none", css)


def _has_external_url(css: str) -> bool:
    return bool(IMPORT.search(css)) or any(not m.group(2).startswith("#") for m in URL.finditer(css))


CSS_COMMENT = re.compile(r"/\*.*?(\*/|\Z)", re.S)
CSS_ESCAPE = re.compile(r"\\(?:([0-9A-Fa-f]{1,6})[ \t\r\n\f]?|(.))", re.S)
# Markup that may not appear anywhere after the allowed header: comments, processing
# instructions (the XML declaration included), DOCTYPE/ENTITY/CDATA and any other <! construct.
RAW_MARKUP = [("XML comment", re.compile(r"<!--")), ("processing instruction", re.compile(r"<\?")),
              ("DOCTYPE, ENTITY or other <! declaration", re.compile(r"<!(?!--)"))]


def canonical_css(css: str) -> str:
    """Cleaning path only: drop CSS comments and decode CSS escapes, so what the checks see is
    what a browser would read."""
    css = CSS_COMMENT.sub("", css)

    def dec(m: re.Match) -> str:
        if m.group(1):
            cp = int(m.group(1), 16)
            return chr(cp) if 0 < cp <= 0x10FFFF and not 0xD800 <= cp <= 0xDFFF else "\ufffd"
        return m.group(2) if m.group(2) not in "\r\n\f" else ""

    return CSS_ESCAPE.sub(dec, css)


def css_obfuscation(css: str) -> list[str]:
    """Anything that could hide a load from the url/@import checks. Never allowed in output."""
    out = []
    if "\\" in css:
        out.append("backslash (CSS escape) in style content")
    if "/*" in css or "*/" in css:
        out.append("CSS comment in style content")
    return out


def raw_markup(body: str) -> list[str]:
    """Scan the raw text (ElementTree silently drops comments and processing instructions)."""
    return [f"{what} after the header" for what, rx in RAW_MARKUP if rx.search(body)]


def split_header(text: str) -> tuple[str, str]:
    m = HEADER.match(text)
    return (m.group(1), text[m.end():]) if m else ("", text)


def parse(text: str) -> ET.Element:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        raise SvgError(f"not well-formed XML: {e}") from e
    if local(root.tag) != "svg":
        raise SvgError("root element is not <svg>")
    return root


def _viewbox(root: ET.Element) -> tuple[str, str, str, str]:
    parts = (root.get("viewBox") or "").replace(",", " ").split()
    if len(parts) == 4:
        return tuple(parts)  # type: ignore[return-value]
    return ("0", "0", root.get("width", "100%"), root.get("height", "100%"))


def css_problems(css: str) -> list[str]:
    """Fail-closed CSS rules for <style> text and attribute values that hold CSS or functions."""
    out = css_obfuscation(css)  # first: escapes or comments could hide anything below
    if re.search(r"@import", css, re.I):
        out.append("@import in CSS")
    if re.search(r"@font-face", css, re.I):
        out.append("@font-face in CSS")
    for m in CSS_URL_ANY.finditer(css):
        if not CSS_URL_LOCAL.match(css, m.start()):
            out.append("url() that is not url(#id)")
            break
    if CSS_BARE_SCHEME.search(css):
        out.append("URL scheme in CSS")
    if CSS_BANNED_FN.search(css):
        out.append("CSS function that loads content (image-set, image, cross-fade, element)")
    for m in CSS_QUOTED.finditer(css):
        if SCHEME.search(m.group(2)):
            out.append("quoted string holding a URL scheme")
            break
    for m in CSS_FN.finditer(css):
        depth, i = 0, m.end() - 1
        while i < len(css):
            depth += {"(": 1, ")": -1}.get(css[i], 0)
            if depth == 0:
                break
            i += 1
        if depth != 0:
            out.append("unbalanced parenthesis after a CSS function")
            break
    return out


def attr_allowed(name: str, value: str) -> bool:
    lname = local(name)
    if lname.lower().startswith("on"):
        return False
    if "{" in name:
        if name not in ALLOWED_NS_ATTRS:
            return False
    elif lname not in ALLOWED_ATTRS:
        return False
    if lname == "href" and not value.startswith("#"):
        return False
    return True


def element_allowed(el: ET.Element) -> bool:
    return isinstance(el.tag, str) and el.tag.startswith(f"{{{SVG_NS}}}") and local(el.tag) in ALLOWED_ELEMENTS


def clean(root: ET.Element) -> None:
    if any(local(e.tag) == "foreignObject" for e in root.iter()):
        raise SvgError("foreignObject found: HTML labels would be lost; render with htmlLabels: false")
    if not element_allowed(root):
        raise SvgError("root element is not an SVG-namespace <svg>")
    parents = {c: p for p in root.iter() for c in p}
    # Unwrap SVG <a>: move the children into the parent at the same place (they are then checked).
    for a in [e for e in root.iter() if e.tag == f"{{{SVG_NS}}}a"]:
        parent = parents[a]
        idx = list(parent).index(a)
        parent.remove(a)
        for i, child in enumerate(list(a)):
            parent.insert(idx + i, child)
            parents[child] = parent
    # Remove every element (with its subtree) that is not on the allowlist.
    for el in list(root.iter()):
        if el is not root and el in parents and not element_allowed(el):
            parents[el].remove(el)
    for el in root.iter():
        for name in list(el.attrib):
            value = el.attrib[name]
            if not attr_allowed(name, value):
                del el.attrib[name]
                continue
            if local(name) == "style" or "(" in value or "\\" in value:
                value = _strip_external_urls(canonical_css(value))
            value = _round(_colours(value))
            el.attrib[name] = _round_path(value) if local(name) in PATH_ATTRS else value
        if local(el.tag) == "style":
            # A browser reads ALL of a <style>'s text as CSS, child tails included: flatten it to
            # one text node (children removed) and clean that whole text.
            css = "".join(el.itertext())
            for child in list(el):
                el.remove(child)
            el.text = _round(_colours(_strip_external_urls(canonical_css(css)))) if css else None
    # Solid light background.
    style = root.get("style", "")
    style = re.sub(r"background(-color)?\s*:[^;]*;?", "", style).strip().rstrip(";").strip()
    root.set("style", (f"{style}; " if style else "") + f"background-color: {BG_COLOUR};")
    if not any(e.get("id") == BG_ID for e in root):
        x, y, w, h = _viewbox(root)
        bg = ET.Element(f"{{{SVG_NS}}}rect", {"id": BG_ID, "x": x, "y": y, "width": w, "height": h,
                                              "fill": BG_COLOUR})
        first_graphic = next((i for i, c in enumerate(root) if local(c.tag) not in ("title", "desc", "style", "defs")), len(root))
        root.insert(first_graphic, bg)


TEXT_CONTAINERS = {"text", "tspan", "title", "desc"}


def _ancestors(el: ET.Element, parents: dict) -> list[ET.Element]:
    out = []
    while el in parents:
        el = parents[el]
        out.append(el)
    return out


def visible_text(el: ET.Element) -> list[str]:
    """Document-order text pieces outside <style> (a style's own tail is outside it)."""
    pieces: list[str] = []
    if local(el.tag) != "style":
        if el.text:
            pieces.append(el.text)
        for child in el:
            pieces += visible_text(child)
            if child.tail:
                pieces.append(child.tail)
    return pieces


def problems(root: ET.Element, denylist: list[str], *, strict: bool) -> list[str]:
    """Everything wrong with an SVG, checked against the allowlists. `strict` (--check) also
    requires the background the cleaner adds."""
    out: list[str] = []
    parents = {c: p for p in root.iter() for c in p}
    for el in root.iter():
        tag = local(el.tag)
        if tag == "foreignObject":
            out.append("foreignObject (HTML label) present")
        elif not element_allowed(el):
            out.append(f"element not allowed: {el.tag}")
        texts = [t for t in (el.text, el.tail) if t]
        if tag == "style":
            if len(el):
                out.append("<style> has child elements")
            css = "".join(el.itertext())  # the whole CSS, never in pieces
            out += css_problems(css)
            out += privacy.lint_text(css, denylist, digits=True)
            texts = [el.tail] if el.tail else []
        elif tag in TEXT_CONTAINERS:
            # Also the text as a reader sees it: every piece, child tails included, joined.
            texts.append("".join(el.itertext()))
        if any(local(a.tag) == "style" for a in _ancestors(el, parents)):
            texts = []  # inside <style>: its text and tail were checked as CSS above
        for t in texts:
            out += privacy.lint_text(t, denylist)
        for name, value in el.attrib.items():
            lname = local(name)
            if not attr_allowed(name, value):
                out.append(f"attribute not allowed: {lname}={value[:40]!r}")
            if "\\" in value:
                out.append(f"backslash in attribute {lname}")
            if lname == "style" or "(" in value:
                out += [f"{p} (in {lname})" for p in css_problems(value)]
            out += privacy.lint_text(value, denylist, digits=lname not in GEOMETRY)
    # Every piece of visible text joined, across elements, so a number or an address split over
    # several labels is still one run.
    # Joined with nothing for e-mails, ids and names; joined with one space for digit runs, so a
    # separate label next to a date cannot glue digits together, while a number split over
    # labels still forms one run (the run rule allows up to three separators).
    pieces = visible_text(root)
    out += [f"{p} (across all text)" for p in privacy.lint_text("".join(pieces), denylist, digits=False)]
    out += [f"{p} (across all text)" for p in privacy.lint_text(" ".join(pieces), [], digits=True)
            if p.startswith("digit run")]
    if strict:
        bg = [e for e in root if e.get("id") == BG_ID]
        if not bg or "background-color" not in root.get("style", ""):
            out.append("no solid background (run the cleaner)")
    return out


def serialize(root: ET.Element) -> str:
    return ET.tostring(root, encoding="unicode")


def clean_text(text: str, denylist: list[str]) -> str:
    header, body = split_header(text)
    if RAW_MARKUP[2][1].search(body):  # entities could smuggle content past the parser's view
        raise SvgError("DOCTYPE, ENTITY or other <! declaration in the input")
    root = parse(body)  # comments and processing instructions are dropped by the parser
    clean(root)
    bad = problems(root, denylist, strict=True)
    if bad:
        raise SvgError("; ".join(sorted(set(bad))))
    out = serialize(root) + "\n"
    return (header + "\n" + out) if header else out


def check_text(text: str, denylist: list[str]) -> list[str]:
    _, body = split_header(text)
    raw = raw_markup(body)
    try:
        root = parse(body)
    except SvgError as e:
        return sorted(set(raw + [str(e)]))
    return sorted(set(raw + problems(root, denylist, strict=True)))


def default_data() -> Path:
    from _root import repo_root
    return repo_root() / "config" / "arch-doc.data.json"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("files", nargs="+")
    ap.add_argument("--check", action="store_true", help="validate only; never write")
    ap.add_argument("--data", default=str(default_data()), help="data-side config (denylist)")
    args = ap.parse_args(argv)
    try:
        denylist = privacy.load_data(args.data)["denylist"]
    except (ValueError, OSError) as e:
        print(f"FAIL data file: {e}")
        return 2
    failed = 0
    for f in args.files:
        path = Path(f)
        text = path.read_text(encoding="utf-8")
        if args.check:
            bad = check_text(text, denylist)
            for b in bad:
                print(f"FAIL {path}: {b}")
            failed += bool(bad)
        else:
            try:
                path.write_text(clean_text(text, denylist), encoding="utf-8")
                print(f"clean {path}")
            except SvgError as e:
                print(f"FAIL {path}: {e}")
                failed += 1
    if not failed and args.check:
        print(f"ok: {len(args.files)} SVG file(s) pass")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
