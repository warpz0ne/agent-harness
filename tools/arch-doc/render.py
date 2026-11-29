#!/usr/bin/env python3
"""Render D2 diagrams (*.d2) to sanitised static SVG with the pinned D2 (WASM, @terrastruct/d2).

    render.py [--src DIR] [--out DIR] [--only NAME ...]   # render (needs `npm ci` here; Node only)
    render.py --check-stale [--src DIR] [--out DIR]       # CI: no Node

The standard (design decision 2026-11-16): every diagram is a D2 text file rendered in D2's
sketch mode (`sketch: true`) with the ELK layout. Sequence diagrams are D2
`shape: sequence_diagram`, sketched like everything else; there are no exceptions.

Sources: every DIR/*.d2 except the shared files whose names start with `_`. DIR/_theme.d2 (the
palette, classes, type sizes and edge style) is put in front of every diagram before it is
compiled: D2 applies an imported file's globs only inside that file, so the theme is prepended,
not imported. Other `_*.d2` files can be imported (`...@_name`). render_d2.mjs compiles and
renders them in Node (no browser, no network). The SVG is then made plain and repeatable by
`postprocess()` (no embedded fonts, a fixed id, no unused CSS or class names) and cleaned by
svg_sanitize.py (a failure stops that diagram and writes nothing). It is saved as OUT/<name>.svg
with a first line
`<!-- arch-doc source-sha256: <source_sha()> body-sha256: <sha256 of the rest of the file> -->`.
source_sha() covers the .d2 file, every shared `_*.d2` file and the render settings, so a change
to any of them makes the render stale.

--check-stale exits 1 when an SVG is missing, has no full header, its source hash does not match
(re-render it), its body no longer matches the recorded body hash (a hand edit), or when an SVG
has no .d2.

Fonts: D2 measures labels with the font it is given and embeds it as a data: URL. The page that
shows a figure may not load data: fonts (the Notes report CSP is `font-src 'self'`), and the
sanitiser refuses @font-face, so postprocess() removes the embedded fonts and labels use one system
stack (FONT_STACK). To keep measured and drawn widths equal, labels are measured with Liberation
Sans, which has Arial's metrics ($ARCH_DOC_FONT_DIR, default /usr/share/fonts/truetype/liberation).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from _root import repo_root  # noqa: E402
ROOT = repo_root()
import privacy  # noqa: E402
import svg_sanitize  # noqa: E402

DEFAULT_SRC = ROOT / "docs" / "architecture" / "diagrams"
DEFAULT_DATA = ROOT / "config" / "arch-doc.data.json"
DEFAULT_FONT_DIR = "/usr/share/fonts/truetype/liberation"
RENDER_TIMEOUT = 180  # seconds per diagram
HEADER = "<!-- arch-doc source-sha256: {} body-sha256: {} -->"

FONT_STACK = "Helvetica, Arial, sans-serif"
FONT_FILES = {"regular": "LiberationSans-Regular.ttf", "bold": "LiberationSans-Bold.ttf",
              "italic": "LiberationSans-Italic.ttf"}
# Compile and render options for every diagram. Part of the source hash.
RENDER_OPTIONS = {"sketch": True, "layout": "elk", "themeID": 0, "pad": 12, "scale": 1, "center": False}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


THEME = "_theme.d2"


def shared_files(src: Path) -> list[Path]:
    return sorted(p for p in src.glob("_*.d2") if p.is_file())


def diagrams(src: Path) -> list[Path]:
    return sorted(p for p in src.glob("*.d2") if p.is_file() and not p.name.startswith("_"))


def source_sha(d2: Path, shared: list[Path]) -> str:
    """sha256 over the render settings, every shared `_*.d2` file and the diagram itself."""
    h = hashlib.sha256()
    settings = {"options": RENDER_OPTIONS, "fonts": FONT_FILES, "font_stack": FONT_STACK, "post": POST_VERSION}
    h.update(json.dumps(settings, sort_keys=True).encode() + b"\0")
    for p in [*shared, d2]:
        h.update(p.name.encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


HEADER_RX = re.compile(r"<!-- arch-doc source-sha256: ([0-9a-f]{64}) body-sha256: ([0-9a-f]{64}) -->")


def body_sha(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def header_of(svg: Path) -> tuple[str, str, str] | None:
    """(source sha, recorded body sha, actual body sha), or None without a full header."""
    first, _, body = svg.read_text(encoding="utf-8").partition("\n")
    m = HEADER_RX.fullmatch(first)
    return (m.group(1), m.group(2), body_sha(body)) if m else None


def check_stale(src: Path, out: Path) -> list[str]:
    bad = []
    shared = shared_files(src)
    sources = {p.stem: p for p in diagrams(src)}
    for name, d2 in sources.items():
        svg = out / f"{name}.svg"
        if not svg.exists():
            bad.append(f"STALE {name}: no rendered SVG; run tools/arch-doc/render.py --only {name}")
            continue
        got = header_of(svg)
        if got is None:
            bad.append(f"STALE {name}: SVG has no source-sha256 and body-sha256 header; re-render it")
        elif got[0] != source_sha(d2, shared):
            bad.append(f"STALE {name}: SVG was rendered from an older .d2, theme or render setting; "
                       f"run render.py --only {name}")
        elif got[1] != got[2]:
            bad.append(f"EDITED {name}: the SVG body no longer matches the body-sha256 render.py recorded "
                       f"(edited by hand?); re-render it with render.py --only {name}")
    for svg in sorted(out.glob("*.svg")):
        if svg.stem not in sources:
            bad.append(f"ORPHAN {svg.name}: no matching .d2; delete it or add the source")
    return bad


# ---- Post-processing: D2's SVG made plain, repeatable and small ------------------------------

POST_VERSION = 2  # bump when postprocess() changes, so every render goes stale
D2_ID = re.compile(r"\bd2-\d+\b")
STYLE_BLOCK = re.compile(r"(<style[^>]*>)(.*?)(</style>)", re.S)
AT_BLOCK = re.compile(r"@(?:font-face|media|keyframes|supports)[^{]*\{(?:[^{}]*|\{[^{}]*\})*\}", re.S)
RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
OVERLAY = re.compile(r"\.(sketch-overlay-[\w-]+)\s*\{[^{}]*?fill\s*:\s*url\(#([\w-]+)\)[^{}]*\}")
CLASS_ATTR = re.compile(r'\sclass="([^"]*)"')
HEX = re.compile(r"#[0-9A-Fa-f]{3,8}\b")


def _prune_css(css: str, used: set[str]) -> str:
    css = css.replace("<![CDATA[", "").replace("]]>", "")
    css = AT_BLOCK.sub("", css)
    out = []
    for m in RULE.finditer(css):
        sels = [s.strip() for s in m.group(1).split(",") if s.strip()]
        keep = [s for s in sels if set(re.findall(r"\.([\w-]+)", s)) <= used]
        decls = []
        for d in m.group(2).split(";"):
            prop, sep, value = d.partition(":")
            prop, value = prop.strip().lower(), value.strip()
            if not sep or prop in ("mix-blend-mode", "shape-rendering") or "url(" in value:
                continue  # url(): the overlay fill, moved onto the elements above
            if prop == "font-family":
                value = FONT_STACK
            decls.append(f"{prop}:{value}")
        if keep and decls:
            out.append(",".join(keep) + "{" + ";".join(decls) + "}")
    return "\n".join(out)


def postprocess(svg: str, name: str) -> str:
    """D2's raw SVG -> what the sanitiser cleans. Deterministic: same input, same output.
    - D2's generated id (`d2-<digits>`) becomes `d-<name>`, marker ids are numbered, the outer <svg> gets that id, and
      the `data-d2-version` attribute and D2's own background rect go (the sanitiser adds one);
    - embedded fonts (@font-face with data: URLs) and every other at-rule are removed and each
      font-family becomes FONT_STACK; bold and italic text keep their weight and style;
    - the sketch overlay's `fill: url(#streaks-...)` moves from a CSS rule onto the overlay
      elements as a `fill` attribute (a local reference; the page CSS scoper refuses url());
    - CSS rules whose classes no element uses, and class names no rule uses (D2's base64 ids),
      are dropped; hex colours are lower-cased (the report maps them to colour tokens)."""
    fid = f"d-{name}"
    # D2 gives its label mask the diagram's own id; the outer <svg> takes `d-<name>`, so the mask
    # gets `mask-d-<name>` (a duplicate id would make url(#...) miss the mask).
    svg = re.sub(r'(id="|url\(#)(d2-\d+)\b', lambda m: f"{m.group(1)}mask-{fid}", svg)
    svg = D2_ID.sub(fid, svg)
    # Marker ids carry a hash (`mk-<id>-<digits>`): number them in order of first use instead.
    marks: dict[str, str] = {}
    svg = re.sub(rf"mk-{re.escape(fid)}-\d+", lambda m: marks.setdefault(m.group(0), f"mk-{fid}-{len(marks) + 1}"), svg)
    svg = re.sub(r'\sdata-d2-version="[^"]*"', "", svg, count=1)
    svg = re.sub(r"<svg\b", f'<svg id="{fid}"', svg, count=1)
    svg = re.sub(r'(<svg class="[^"]*"[^>]*>)<rect [^>]*class=" fill-N7"[^>]*/>', r"\1", svg, count=1)
    css_all = "".join(m.group(2) for m in STYLE_BLOCK.finditer(svg))
    overlays = {cls: target for cls, target in OVERLAY.findall(css_all)}

    def overlay_fill(m: re.Match) -> str:
        tag = m.group(0)
        for cls, target in overlays.items():
            if re.search(rf'class="[^"]*\b{re.escape(cls)}\b', tag) and " fill=" not in tag:
                return tag.replace("<path ", f'<path fill="url(#{target})" ', 1).replace(
                    "<rect ", f'<rect fill="url(#{target})" ', 1).replace(
                    "<ellipse ", f'<ellipse fill="url(#{target})" ', 1)
        return tag

    svg = re.sub(r"<(?:path|rect|ellipse)\b[^>]*>", overlay_fill, svg)
    body_only = STYLE_BLOCK.sub("", svg)
    used = {c for m in CLASS_ATTR.finditer(body_only) for c in m.group(1).split()}
    used.add(fid)
    texts = []

    def style(m: re.Match) -> str:
        texts.append(_prune_css(m.group(2), used))
        return ""

    svg = STYLE_BLOCK.sub(style, svg)
    css = "\n".join(t for t in texts if t)
    css += f"\n.{fid} .text-bold{{font-weight:bold}}\n.{fid} .text-italic{{font-style:italic}}"
    css_classes = set(re.findall(r"\.([\w-]+)", css))

    def keep_classes(m: re.Match) -> str:
        kept = [c for c in m.group(1).split() if c in css_classes]
        return f' class="{" ".join(dict.fromkeys(kept))}"' if kept else ""

    svg = CLASS_ATTR.sub(keep_classes, svg)
    # One <style> as the first child of the outer <svg>.
    svg = re.sub(r"(<svg id=\"[^\"]*\"[^>]*>)", lambda m: m.group(1) + f"<style>{css}</style>", svg, count=1)
    svg = HEX.sub(lambda m: m.group(0).lower(), svg)
    return svg


def load_fonts() -> dict[str, str]:
    font_dir = Path(os.environ.get("ARCH_DOC_FONT_DIR", DEFAULT_FONT_DIR))
    fonts = {k: str(font_dir / f) for k, f in FONT_FILES.items()}
    missing = [f for f in fonts.values() if not Path(f).is_file()]
    if missing:
        raise SystemExit(f"fonts for measuring labels not found: {', '.join(missing)} "
                         "(install Liberation Sans or set ARCH_DOC_FONT_DIR)")
    return fonts


def run_d2(src: Path, names: list[str]) -> dict[str, dict]:
    script = HERE / "render_d2.mjs"
    if not (HERE / "node_modules" / "@terrastruct" / "d2").is_dir():
        raise SystemExit("@terrastruct/d2 not found: run `npm ci --ignore-scripts` in tools/arch-doc first")
    files = {p.name: p.read_text(encoding="utf-8") for p in shared_files(src)}
    theme = files.get(THEME, "")
    for p in diagrams(src):
        files[p.name] = theme + "\n" + p.read_text(encoding="utf-8")
    payload = {"files": files, "options": RENDER_OPTIONS,
               "fonts": load_fonts()}
    def one(name: str) -> dict[str, dict]:
        # One Node process per diagram: a long batch in one D2 worker was seen to stall.
        try:
            r = subprocess.run(["node", str(script)], input=json.dumps({**payload, "diagrams": [f"{name}.d2"]}),
                               capture_output=True, text=True, cwd=HERE, check=False, timeout=RENDER_TIMEOUT)
        except subprocess.TimeoutExpired:
            return {f"{name}.d2": {"error": f"timed out after {RENDER_TIMEOUT}s"}}
        if r.returncode != 0:
            return {f"{name}.d2": {"error": f"render_d2.mjs failed: {r.stderr.strip()[-2000:]}"}}
        return json.loads(r.stdout)

    results: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=max(1, min(4, os.cpu_count() or 1))) as pool:
        for res in pool.map(one, names):
            results.update(res)
    return results


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--src", default=str(DEFAULT_SRC))
    ap.add_argument("--out", default=None, help="default: <src>/out")
    ap.add_argument("--data", default=str(DEFAULT_DATA))
    ap.add_argument("--only", nargs="*", default=None, help="diagram names (without .d2)")
    ap.add_argument("--check-stale", action="store_true")
    args = ap.parse_args(argv)
    src = Path(args.src)
    out = Path(args.out) if args.out else src / "out"
    if args.check_stale:
        bad = check_stale(src, out)
        for b in bad:
            print(b)
        if not bad:
            print(f"ok: {len(diagrams(src))} diagram(s) up to date")
        return 1 if bad else 0
    try:
        data = privacy.load_data(args.data)
    except (ValueError, OSError) as e:
        print(f"FAIL data file: {e}")
        return 2
    out.mkdir(parents=True, exist_ok=True)
    srcs = diagrams(src)
    if args.only is not None:
        if not args.only:
            print("FAIL --only needs at least one diagram name")
            return 2
        srcs = [d for d in srcs if d.stem in set(args.only)]
    shared = shared_files(src)
    results = run_d2(src, [d.stem for d in srcs]) if srcs else {}
    failed = 0
    for d2 in srcs:
        res = results.get(d2.name, {"error": "no result"})
        try:
            if "error" in res:
                raise svg_sanitize.SvgError(f"d2: {res['error']}")
            cleaned = svg_sanitize.clean_text(postprocess(res["svg"], d2.stem), data["denylist"])
        except svg_sanitize.SvgError as e:
            print(f"FAIL {d2.name}: {e}")
            failed += 1
            continue
        (out / f"{d2.stem}.svg").write_text(HEADER.format(source_sha(d2, shared), body_sha(cleaned)) + "\n" + cleaned,
                                            encoding="utf-8")
        print(f"rendered {d2.stem}.svg")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
