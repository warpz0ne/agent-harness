"""Unit tests for tools/arch-doc on synthetic fixtures only (no real names or values).

Run: python3 -m unittest discover -s tools/arch-doc/tests -v
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import sys
import tempfile
import textwrap
import unittest
from unittest import mock
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import audit  # noqa: E402
import build  # noqa: E402
import drift  # noqa: E402
import privacy  # noqa: E402
import render  # noqa: E402
import report  # noqa: E402
import svg_sanitize as ss  # noqa: E402

DENY = ["example-private-bucket", "secretvault"]
SVG = '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 100 50">{}</svg>'


def svg(inner: str) -> str:
    return SVG.format(inner)


class PrivacyTests(unittest.TestCase):
    def test_digit_runs(self):
        self.assertTrue(privacy.digit_runs("call 555 123 4567 now"))
        self.assertTrue(privacy.digit_runs("acct 123456789"))
        self.assertFalse(privacy.digit_runs("on 2026-11-15 at 13:17 for $450"))
        self.assertFalse(privacy.digit_runs("version 11.17.1"))

    def test_kinds(self):
        found = privacy.lint_text("mail a.b@example.com, session_ABCDEF123 and Secretvault", DENY)
        kinds = " ".join(found)
        self.assertIn("email address", kinds)
        self.assertIn("session id", kinds)
        self.assertIn("denylisted term: secretvault", kinds)

    def test_invisible_and_compatibility_characters_hide_nothing(self):
        zw = "\u200b"
        for text in (f"a.b{zw}@example.com", f"secret{zw}vault", "secret\u00advault", "acct ９８７６５４３２１",
                     f"555{zw} 123{zw} 4567", "ex\u034fample-private-bucket", "ﬁ secretvault\ufe0f"):
            with self.subTest(text=text):
                self.assertTrue(privacy.lint_text(text, DENY), text)
        self.assertEqual(privacy.normalise("a\u200bb\u00adc"), "abc")

    def test_hex_run(self):
        self.assertTrue(privacy.lint_text("id " + "ab12" * 8, []))
        self.assertFalse(privacy.lint_text("sha abc1234", []))


class DenylistRequiredTests(unittest.TestCase):
    """A missing, empty or malformed denylist fails closed (it would turn the privacy lint off)."""

    BAD = {"missing": None, "empty": [], "wrong type (string)": "secretvault", "wrong type (dict)": {"a": 1},
           "non-string item": ["ok", 3], "blank item": ["ok", "  "]}

    def data_file(self, tmp: str, deny) -> Path:
        data = {"author": "A", "public": {"title": "T", "summary": "S", "tags": ["x"]}}
        if deny is not None:
            data["denylist"] = deny
        f = Path(tmp) / "data.json"
        f.write_text(json.dumps(data), encoding="utf-8")
        return f

    def test_load_data_rejects_missing_empty_and_wrong_type_denylist(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, deny in self.BAD.items():
                with self.subTest(case=name):
                    with self.assertRaisesRegex(ValueError, "denylist"):
                        privacy.load_data(self.data_file(tmp, deny))
            self.assertEqual(privacy.load_data(self.data_file(tmp, ["secretvault"]))["denylist"], ["secretvault"])

    def test_public_build_fails_closed_without_a_denylist(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "doc"
            (doc / "public").mkdir(parents=True)
            (doc / "diagrams" / "out").mkdir(parents=True)
            (doc / "public" / "post.md").write_text("# T\n\nText.\n", encoding="utf-8")
            for name, deny in self.BAD.items():
                with self.subTest(case=name):
                    out = Path(tmp) / f"out-{len(name)}-{name[:3]}"
                    buf = io.StringIO()
                    with redirect_stdout(buf):
                        code = build.main(["--profile", "public", "--out", str(out), "--doc", str(doc),
                                           "--data", str(self.data_file(tmp, deny)), "--date", "2026-01-02"])
                    self.assertNotEqual(code, 0)
                    self.assertIn("FAIL data file", buf.getvalue())
                    self.assertIn("denylist", buf.getvalue())
                    self.assertFalse(out.exists())

    def test_other_tools_fail_closed_without_a_denylist(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = str(self.data_file(tmp, []))
            for name, call in {"drift": lambda: drift.main(["--local", "--data", f]),
                               "svg_sanitize": lambda: ss.main(["--check", "--data", f, str(Path(tmp) / "x.svg")]),
                               "audit": lambda: audit.main(["--data", f])}.items():
                with self.subTest(tool=name):
                    buf = io.StringIO()
                    with redirect_stdout(buf):
                        code = call()
                    self.assertNotEqual(code, 0)
                    self.assertIn("denylist", buf.getvalue())


class SanitizerTests(unittest.TestCase):
    def clean(self, inner: str) -> str:
        return ss.clean_text(svg(inner), DENY)

    def test_strips_script_events_links_and_external_urls(self):
        out = self.clean(
            '<style>@import url(https://evil.example/x.css); .a{fill:url(#g);background:url(https://x.example/i.png)}</style>'
            '<script>alert(1)</script>'
            '<a href="https://evil.example"><text x="1" y="2" onclick="x()">Hub</text></a>'
            '<use xlink:href="https://evil.example/s.svg#a"/><use xlink:href="#local"/>'
        )
        self.assertNotIn("<script", out)
        self.assertNotIn("onclick", out)
        self.assertNotIn("evil.example", out)
        self.assertNotIn("x.example", out)
        self.assertNotIn("@import", out)
        self.assertNotIn("<a ", out)
        self.assertIn(">Hub</text>", out)  # the <a> child is kept
        self.assertIn('href="#local"', out)
        self.assertIn("url(#g)", out)
        self.assertEqual(ss.check_text(out, DENY), [])

    def test_adds_light_background(self):
        out = self.clean('<rect x="0" y="0" width="5" height="5"/>')
        self.assertIn('id="arch-doc-bg"', out)
        self.assertIn("background-color: #ffffff", out)
        self.assertEqual(out, ss.clean_text(out, DENY))  # idempotent

    def test_fails_on_foreign_object(self):
        with self.assertRaises(ss.SvgError) as e:
            self.clean('<foreignObject width="10" height="10"><div>label</div></foreignObject>')
        self.assertIn("foreignObject", str(e.exception))

    def test_fails_on_long_digit_run_email_and_denylist(self):
        for inner in ('<text x="1" y="1">ref 123456789</text>', '<text>x@example.com</text>',
                      '<text>example-private-bucket</text>', '<g aria-label="555 123 4567"/>'):
            with self.subTest(inner=inner), self.assertRaises(ss.SvgError):
                self.clean(inner)

    def test_geometry_numbers_are_not_data(self):
        out = self.clean('<path d="M 123456789 1 L 2 3"/><rect x="1.123456" y="2" width="3" height="4"/>')
        self.assertIn('x="1.12"', out)  # long decimals are rounded

    def test_rounding_leaves_compact_path_data_alone(self):
        out = self.clean('<path d="M12.26.001l.256.255.253.01" transform="translate(1.23456, 2)"/>')
        self.assertIn('d="M12.26.001l.256.255.253.01"', out)
        self.assertIn("translate(1.23, 2)", out)
        self.assertEqual(out, ss.clean_text(out, DENY))

    def test_colours_become_hex(self):
        out = self.clean('<style>.n{fill:hsl(80, 100%, 96.27%);stroke:rgba(185,185,185,1)}</style>')
        self.assertNotIn("hsl(", out)
        self.assertIn("#b9b9b9", out)

    def test_check_reports_without_writing(self):
        bad = ss.check_text(svg('<script>1</script><text>t</text>'), DENY)
        self.assertIn("element not allowed: {http://www.w3.org/2000/svg}script", bad)
        self.assertIn("no solid background (run the cleaner)", bad)

    def test_check_rejects_css_escapes_and_comments(self):
        cases = {
            "escaped url": '<style>.a{background:\\75rl(https://evil.example/a.png)}</style>',
            "escaped import": '<style>@\\69mport "https://evil.example/x.css";</style>',
            "comment hides url": '<style>.a{background:u/**/rl(https://evil.example/a.png)}</style>',
            "comment only": '<style>/* hello */ .a{fill:#fff}</style>',
            "style attribute escape": '<rect style="fill:\\75rl(https://evil.example/a)"/>',
            "style attribute comment": '<rect style="fill:#fff/* x */"/>',
            "backslash attribute": '<rect fill="u\\72l(https://evil.example/a)"/>',
        }
        for name, inner in cases.items():
            with self.subTest(name):
                cleaned_bg = '<rect id="arch-doc-bg" x="0" y="0" width="1" height="1" fill="#fff"/>'
                bad = ss.check_text(svg(cleaned_bg + inner).replace("<svg ", '<svg style="background-color: #fff" ', 1),
                                    DENY)
                self.assertTrue(any("backslash" in b or "CSS comment" in b for b in bad), (name, bad))

    def test_clean_canonicalises_css_then_strips_loads(self):
        for inner in ('<style>.a{background:\\75rl(https://evil.example/a.png)}</style>',
                      '<style>@\\69mport "https://evil.example/x.css"; .b{fill:#fff}</style>',
                      '<style>.a{background:u/**/rl(https://evil.example/a.png)}</style>',
                      '<rect style="fill:\\75rl(https://evil.example/a)"/>'):
            with self.subTest(inner=inner):
                out = self.clean(inner)
                self.assertNotIn("evil.example", out)
                self.assertNotIn("\\", out)
                self.assertNotIn("/*", out)
                self.assertEqual(ss.check_text(out, DENY), [])

    BYPASSES = {
        "xhtml iframe": '<h:iframe xmlns:h="http://www.w3.org/1999/xhtml" src="javascript:alert(1)"/>',
        "xhtml img": '<h:img xmlns:h="http://www.w3.org/1999/xhtml" src="https://evil.example/p.png"/>',
        "xhtml object": '<h:object xmlns:h="http://www.w3.org/1999/xhtml" data="https://evil.example/o"/>',
        "set href": '<set attributeName="href" to="https://evil.example/"/>',
        "animate values": '<animate attributeName="href" values="https://evil.example/"/>',
        "animateMotion": '<animateMotion dur="1s"/>',
        "animateTransform": '<animateTransform attributeName="transform" type="rotate"/>',
        "discard": '<discard/>',
        "image element": '<image href="https://evil.example/p.png"/>',
        "unknown svg element": '<blink/>',
        "unknown attribute": '<rect formaction="https://evil.example/"/>',
        "event attribute": '<rect onload="alert(1)"/>',
        "other-namespace attribute": '<rect xmlns:e="urn:x" e:src="https://evil.example/"/>',
        "image-set": '<style>.a{background:image-set("https://evil.example/a.png" 1x)}</style>',
        "image()": '<style>.a{background:image(https://evil.example/a.png)}</style>',
        "cross-fade": '<style>.a{background:cross-fade(url(#a), url(#b))}</style>',
        "element()": '<style>.a{background:element(#x)}</style>',
        "unclosed url": '<style>.a{background:url(https://evil.example/a.png}</style>',
        "font-face": '<style>@font-face{font-family:x;src:url(#f)}</style>',
        "quoted scheme": '<style>.a{content:"https://evil.example/"}</style>',
        "style attr image-set": '<rect style="fill:image-set(&quot;https://evil.example/a&quot; 1x)"/>',
        "fill url external": '<rect fill="url(https://evil.example/p#g)"/>',
        # The D2 extension (pattern, mask and their attributes) opens no new way out.
        "pattern external href": '<pattern id="p" href="https://evil.example/p"/>',
        "pattern external xlink:href": '<pattern id="p" xlink:href="https://evil.example/p"/>',
        "pattern holding an image": '<pattern id="p"><image href="https://evil.example/p.png"/></pattern>',
        "pattern holding a script": '<pattern id="p"><script>fetch("https://evil.example/")</script></pattern>',
        "mask external url": '<rect mask="url(https://evil.example/m#a)"/>',
        "mask style external url": '<rect style="mask:url(https://evil.example/m#a)"/>',
        "mask holding an image": '<mask id="m"><image href="https://evil.example/p.png"/></mask>',
        "pattern event": '<pattern id="p" onload="fetch(\'https://evil.example/\')"/>',
    }

    def test_check_rejects_every_bypass(self):
        bg = '<rect id="arch-doc-bg" x="0" y="0" width="1" height="1" fill="#fff"/>'
        for name, inner in self.BYPASSES.items():
            with self.subTest(name):
                doc = svg(bg + inner).replace("<svg ", '<svg style="background-color: #fff" ', 1)
                self.assertTrue(ss.check_text(doc, DENY), name)

    def test_clean_removes_or_refuses_every_bypass(self):
        for name, inner in self.BYPASSES.items():
            with self.subTest(name):
                try:
                    out = self.clean(inner)
                except ss.SvgError:
                    continue  # refusing is fine; surviving is not
                self.assertNotIn("evil.example", out, name)
                self.assertNotIn("javascript:", out, name)
                for gone in ("<h:", "iframe", "<set", "<animate", "<discard", "<image", "<blink", "onload",
                             "formaction"):
                    self.assertNotIn(gone, out, name)
                self.assertEqual(ss.check_text(out, DENY), [], name)

    def test_d2_elements_pass_with_local_references_only(self):
        bg = '<rect id="arch-doc-bg" x="0" y="0" width="1" height="1" fill="#fff"/>'
        ok = ('<defs><pattern id="p" x="0" y="0" width="10" height="10" patternUnits="userSpaceOnUse">'
              '<path fill="#0000001a" d="M0 0L1 1"/></pattern></defs>'
              '<mask id="m" maskUnits="userSpaceOnUse" x="0" y="0" width="1" height="1">'
              '<rect x="0" y="0" width="1" height="1" fill="white"/></mask>'
              '<rect fill="url(#p)" mask="url(#m)" width="1" height="1"/>')
        doc = svg(bg + ok).replace("<svg ", '<svg style="background-color: #fff" ', 1)
        self.assertEqual(ss.check_text(doc, DENY), [])

    def test_no_data_url_of_any_kind(self):
        """Fonts are stripped by render.py, never allowed: data: fonts, images and documents all fail."""
        bg = '<rect id="arch-doc-bg" x="0" y="0" width="1" height="1" fill="#fff"/>'
        for inner in ('<style>@font-face{font-family:x;src:url(data:font/woff2;base64,d09GMg==)}</style>',
                      '<style>@font-face{font-family:x;src:url("data:application/font-woff;base64,d09GRg==")}</style>',
                      '<style>.a{fill:url(data:image/svg+xml;base64,PHN2Zz4=)}</style>',
                      '<rect fill="url(data:image/svg+xml;base64,PHN2Zz4=)"/>',
                      '<rect mask="url(data:text/html;base64,PHNjcmlwdD4=)"/>',
                      '<pattern id="p" href="data:image/svg+xml;base64,PHN2Zz4="/>'):
            with self.subTest(inner):
                doc = svg(bg + inner).replace("<svg ", '<svg style="background-color: #fff" ', 1)
                self.assertTrue(ss.check_text(doc, DENY))
                try:
                    out = self.clean(inner)
                except ss.SvgError:
                    continue
                self.assertNotIn("data:", out)
                self.assertEqual(ss.check_text(out, DENY), [])

    def test_style_children_and_tails(self):
        evil = '<style>a{}<tspan/>rect{background:url(https://evil.example/a.png)}</style>'
        bad = ss.check_text(svg('<rect id="arch-doc-bg" x="0" y="0" width="1" height="1" fill="#fff"/>' + evil)
                            .replace("<svg ", '<svg style="background-color: #fff" ', 1), DENY)
        self.assertIn("<style> has child elements", bad)
        self.assertIn("url() that is not url(#id)", bad)
        out = self.clean(evil)
        self.assertNotIn("evil.example", out)
        self.assertNotIn("<tspan", out)
        self.assertEqual(ss.check_text(out, DENY), [])

    def test_privacy_checks_see_tails_and_joined_text(self):
        for inner in ('<text x="1" y="1"><tspan>a</tspan>mail x@example.com</text>',
                      '<text x="1" y="1"><tspan>a</tspan>ref 123456789</text>',
                      '<text x="1" y="1">ref 1234<tspan>56789</tspan></text>',
                      '<title>call 555<tspan/> 123 4567</title>',
                      '<desc>x<tspan/>example-private-bucket</desc>'):
            with self.subTest(inner=inner), self.assertRaises(ss.SvgError):
                self.clean(inner)

    def test_bare_url_scheme_anywhere_in_css(self):
        bg = '<rect id="arch-doc-bg" x="0" y="0" width="1" height="1" fill="#fff"/>'
        for css in (':root{--u: https://evil.example/x}', '.a{--x:data:text/plain,hi}', '.a{b:javascript:alert(1)}',
                    '.a{content: "x" https://evil.example}'):
            with self.subTest(css=css):
                doc = svg(bg + f"<style>{css}</style>").replace("<svg ", '<svg style="background-color: #fff" ', 1)
                self.assertIn("URL scheme in CSS", ss.check_text(doc, DENY))
                with self.assertRaises(ss.SvgError):
                    self.clean(f"<style>{css}</style>")

    def test_digits_and_emails_across_all_text(self):
        for inner in ('<text x="1" y="1">call 555</text><text x="1" y="9"> 123 4567</text>',
                      '<text x="1" y="1">ref 12345</text><g><text x="1" y="9">6789</text></g>',
                      '<text x="1" y="1">a.b</text><text x="1" y="9">@example.com</text>'):
            with self.subTest(inner=inner), self.assertRaises(ss.SvgError):
                self.clean(inner)
        # Ordinary separate labels stay fine.
        self.clean('<text x="1" y="1">Step 1</text><text x="1" y="9">Step 2</text><text>2026-11-15</text>')

    def test_check_rejects_markup_after_header(self):
        header = "<!-- arch-doc source-sha256: " + "0" * 64 + " -->\n"
        good = self.clean("<text>ok</text>")
        self.assertEqual(ss.check_text(header + good, DENY), [])
        for name, extra in {"comment": "<!-- hidden -->", "pi": '<?xml-stylesheet href="https://evil.example/x.css"?>',
                            "second header": header.strip()}.items():
            with self.subTest(name):
                bad = ss.check_text(header + good.replace("<text>", extra + "<text>", 1), DENY)
                self.assertTrue(bad, name)
        for prefix in ('<?xml version="1.0"?>\n', '<!DOCTYPE svg [<!ENTITY e "x">]>\n', "<!-- not the header -->\n"):
            with self.subTest(prefix=prefix):
                self.assertTrue(ss.check_text(prefix + good, DENY))
        with self.assertRaises(ss.SvgError):
            ss.clean_text('<!DOCTYPE svg [<!ENTITY e "x">]>' + svg("<text>&e;</text>"), DENY)

    def test_header_is_kept(self):
        header = "<!-- arch-doc source-sha256: " + "0" * 64 + " -->"
        out = ss.clean_text(header + "\n" + svg("<text>ok</text>"), DENY)
        self.assertTrue(out.startswith(header + "\n<svg"))


class DriftTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.repo = root / "repo"
        (self.repo / "tools" / "alpha").mkdir(parents=True)
        (self.repo / "tools" / "beta").mkdir()
        (self.repo / "RULES.md").write_text(
            "# Rules\n\n## One\n\nalpha rule\n\n### Sub\n\nmore\n\n## Two\n\nbeta\n| `A` | x |\n| `B` | y |\n",
            encoding="utf-8")
        self.doc = self.repo / "docs"
        (self.doc / "chapters").mkdir(parents=True)
        self.facts = self.doc / "facts.toml"
        self.data = {"verified_repo": "repo", "repos": {"other": "../other"}, "denylist": ["zz-unused-term"]}
        self.sec = drift.section_sha((self.repo / "RULES.md").read_text(), "## One")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, facts: str, cites: list[str]):
        self.facts.write_text(textwrap.dedent(facts), encoding="utf-8")
        body = " ".join(f"<!-- fact:{c} -->" for c in cites)
        (self.doc / "chapters" / "00.md").write_text(f"# Ch\n{body}\n", encoding="utf-8")

    def run_drift(self, local: bool = False) -> tuple[int, list[str]]:
        lines: list[str] = []
        code = drift.run(self.facts, self.data, local, out=lines.append, base=self.repo)
        return code, lines

    FACTS = '''
        [[fact]]
        id = "f-exists"
        claim = "c"
        repo = "repo"
        path = "RULES.md"
        check = "exists"

        [[fact]]
        id = "f-grep"
        claim = "c"
        repo = "repo"
        path = "RULES.md"
        check = "grep"
        pattern = '^alpha rule$'

        [[fact]]
        id = "f-count"
        claim = "c"
        repo = "repo"
        path = "RULES.md"
        check = "count"
        pattern = '^\\| `[A-Z]`'
        expected = 2

        [[fact]]
        id = "f-section"
        claim = "c"
        repo = "repo"
        path = "RULES.md"
        check = "section-hash"
        heading = "## One"
        sha256 = "{sec}"

        [[fact]]
        id = "f-list"
        claim = "c"
        repo = "repo"
        path = "tools"
        check = "list-equal"
        kind = "dirs"
        expected = ["alpha", "beta"]

        [[fact]]
        id = "f-other"
        claim = "c"
        repo = "other"
        path = "X.md"
        check = "exists"
        '''
    IDS = ["f-exists", "f-grep", "f-count", "f-section", "f-list", "f-other"]

    def test_all_kinds_pass_and_local_skips_other_repos(self):
        self.write(self.FACTS.replace("{sec}", self.sec), self.IDS)
        code, lines = self.run_drift(local=True)
        self.assertEqual(code, 0, lines)
        self.assertTrue(any(line.startswith("SKIP f-other") for line in lines))

    def test_each_kind_reports_drift(self):
        self.write(self.FACTS.replace("{sec}", self.sec), self.IDS)
        rules = self.repo / "RULES.md"
        rules.write_text(rules.read_text().replace("alpha rule", "alpha rules changed") + "| `C` | z |\n")
        (self.repo / "tools" / "gamma").mkdir()
        code, lines = self.run_drift(local=True)
        self.assertEqual(code, 1)
        drifted = {line.split()[1].rstrip(":") for line in lines if line.startswith("DRIFT")}
        self.assertEqual(drifted, {"f-grep", "f-count", "f-section", "f-list"})
        self.assertTrue(any("--rehash f-section" in line for line in lines))
        (self.repo / "RULES.md").unlink()
        _, lines = self.run_drift(local=True)
        self.assertTrue(any(line.startswith("DRIFT f-exists") for line in lines))

    def test_section_ends_at_same_level_heading(self):
        text = (self.repo / "RULES.md").read_text()
        self.assertIn("### Sub", drift.section(text, "## One"))
        self.assertNotIn("beta", drift.section(text, "## One"))

    def test_missing_other_repo_fails_when_not_local(self):
        self.write(self.FACTS.replace("{sec}", self.sec), self.IDS)
        code, lines = self.run_drift(local=False)
        self.assertEqual(code, 1)
        self.assertTrue(any("repo other not found" in line for line in lines))

    def test_citations_from_the_public_post_count(self):
        self.write(self.FACTS.replace("{sec}", self.sec), [i for i in self.IDS if i != "f-grep"])
        code, lines = self.run_drift(local=True)
        self.assertEqual(code, 1)
        self.assertTrue(any("f-grep" in line and "cites it" in line for line in lines), lines)
        (self.doc / "public").mkdir()
        (self.doc / "public" / "post.md").write_text("# Post\n\nA claim <!-- fact:f-grep -->\n", encoding="utf-8")
        code, lines = self.run_drift(local=True)
        self.assertEqual(code, 0, lines)

    def test_uncited_and_unknown_citations_fail(self):
        self.write(self.FACTS.replace("{sec}", self.sec), self.IDS[:-1] + ["no-such-fact"])
        code, lines = self.run_drift(local=True)
        self.assertEqual(code, 1)
        self.assertTrue(any("no-such-fact: cited" in line for line in lines))
        self.assertTrue(any("f-other: no chapter or public post cites it" in line for line in lines))

    def test_rehash_updates_section_count_and_list(self):
        self.write(self.FACTS.replace("{sec}", "0" * 64), self.IDS)
        (self.repo / "tools" / "gamma").mkdir()
        with redirect_stdout(io.StringIO()):
            code = drift.rehash(self.facts, self.data, ["f-section", "f-list", "f-count"], out=lambda *_: None,
                                base=self.repo)
        self.assertEqual(code, 0)
        code, lines = self.run_drift(local=True)
        self.assertEqual(code, 0, lines)
        self.assertIn('"gamma"', self.facts.read_text())

    def test_rehash_fails_closed_and_writes_nothing(self):
        self.write(self.FACTS.replace("{sec}", "0" * 64), self.IDS)
        before = self.facts.read_text()
        (self.repo / "tools" / "gamma").mkdir()  # a change a successful rehash would record
        cases = {
            "missing repo": ["f-other"],
            "missing file": ["f-count"],
            "missing dir": ["f-list"],
            "one bad id spoils the batch": ["f-section", "f-list"],
        }
        for name, ids in cases.items():
            with self.subTest(name):
                if name == "missing file":
                    self._fact_path("f-count", "NOPE.md")
                if name in ("missing dir", "one bad id spoils the batch"):
                    self._fact_path("f-list", "no-such-dir")
                before = self.facts.read_text()
                lines: list[str] = []
                code = drift.rehash(self.facts, self.data, ids, out=lines.append, base=self.repo)
                self.assertEqual(code, 1, lines)
                self.assertEqual(self.facts.read_text(), before, name)
                self.assertTrue(any(line.startswith("FAIL") for line in lines))

    def test_rehash_refuses_a_file_where_a_directory_is_expected(self):
        self.write(self.FACTS.replace("{sec}", self.sec), self.IDS)
        self._fact_path("f-list", "RULES.md")
        before = self.facts.read_text()
        self.assertEqual(drift.rehash(self.facts, self.data, ["f-list"], out=lambda *_: None, base=self.repo), 1)
        self.assertEqual(self.facts.read_text(), before)

    def test_missing_sources_are_drift_never_pass(self):
        self.write(self.FACTS.replace("{sec}", self.sec), self.IDS)
        for fid in ("f-grep", "f-count", "f-section"):
            self._fact_path(fid, "NOPE.md")
        self._fact_path("f-list", "no-such-dir")
        code, lines = self.run_drift(local=True)
        self.assertEqual(code, 1)
        drifted = {line.split()[1].rstrip(":") for line in lines if line.startswith("DRIFT")}
        self.assertEqual(drifted, {"f-grep", "f-count", "f-section", "f-list"})
        self.assertTrue(any(line.startswith("SKIP f-other") for line in lines))  # skipped on purpose only

    def _fact_path(self, fid: str, path: str) -> None:
        import re

        text = self.facts.read_text()
        parts = re.split(r"(?m)^(?=\[\[fact\]\])", text)
        for i, part in enumerate(parts):
            if f'id = "{fid}"' in part:
                parts[i] = re.sub(r'(?m)^path = ".*"$', f'path = "{path}"', part)
        self.facts.write_text("".join(parts))

    def test_empty_pattern_or_path_is_a_config_error(self):
        base = '[[fact]]\nid = "x"\nclaim = "c"\nrepo = "repo"\n'
        for name, body in {
            "empty pattern": 'path = "RULES.md"\ncheck = "grep"\npattern = ""\n',
            "missing pattern": 'path = "RULES.md"\ncheck = "grep"\n',
            "empty path": 'path = ""\ncheck = "exists"\n',
            "blank path": 'path = "  "\ncheck = "exists"\n',
            "empty heading": 'path = "RULES.md"\ncheck = "section-hash"\nheading = ""\nsha256 = "0"\n',
            "count without expected": 'path = "RULES.md"\ncheck = "count"\npattern = "a"\n',
            "bad regex": 'path = "RULES.md"\ncheck = "grep"\npattern = "("\n',
        }.items():
            with self.subTest(name):
                self.facts.write_text(base + body, encoding="utf-8")
                with self.assertRaises(ValueError):
                    drift.load_facts(self.facts)

    def test_paths_outside_the_repo_are_config_errors(self):
        base = '[[fact]]\nid = "x"\nclaim = "c"\nrepo = "repo"\ncheck = "exists"\n'
        for bad in (".", "..", "./", "a/../..", "../repo/RULES.md", "/etc/passwd", "~/x"):
            with self.subTest(bad):
                self.facts.write_text(base + f'path = "{bad}"\n', encoding="utf-8")
                with self.assertRaises(ValueError):
                    drift.load_facts(self.facts)
        # A symlink that leaves the root: rejected when the path is resolved.
        outside = Path(self.tmp.name) / "outside.md"
        outside.write_text("x")
        (self.repo / "link.md").symlink_to(outside)
        self.facts.write_text(base + 'path = "link.md"\n', encoding="utf-8")
        (self.doc / "chapters" / "00.md").write_text("<!-- fact:x -->", encoding="utf-8")
        with self.assertRaises(ValueError):
            drift.run(self.facts, self.data, True, out=lambda *_: None, base=self.repo)

    def test_no_git_fallback_for_missing_working_tree_file(self):
        import subprocess

        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        subprocess.run(["git", "-C", str(self.repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@t.invalid",
                        "commit", "-qm", "x"], check=True)
        self.write(self.FACTS.replace("{sec}", self.sec), self.IDS)
        (self.repo / "RULES.md").unlink()  # still at HEAD, gone from the working tree
        code, lines = self.run_drift(local=True)
        self.assertEqual(code, 1)
        drifted = {line.split()[1].rstrip(":") for line in lines if line.startswith("DRIFT")}
        self.assertTrue({"f-exists", "f-grep", "f-count", "f-section"} <= drifted, lines)

    def test_rehash_refuses_grep(self):
        self.write(self.FACTS.replace("{sec}", self.sec), self.IDS)
        self.assertEqual(drift.rehash(self.facts, self.data, ["f-grep"], out=lambda *_: None, base=self.repo), 1)

    def test_bad_fact_file(self):
        self.write('[[fact]]\nid = "x"\nclaim = "c"\nrepo = "repo"\npath = "a"\ncheck = "magic"\n', ["x"])
        with self.assertRaises(ValueError):
            drift.load_facts(self.facts)


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.doc = self.root / "docs" / "architecture"
        (self.doc / "chapters").mkdir(parents=True)
        (self.doc / "diagrams" / "out").mkdir(parents=True)
        (self.doc / "README.md").write_text(
            "# Spec\n\nIntro text about the system.\n\n<!-- arch-doc:end-intro -->\n\n## Not published\n",
            encoding="utf-8")
        clean_svg = ss.clean_text(svg('<text x="1" y="2">Hub</text>'), DENY)
        header = "<!-- arch-doc source-sha256: " + "a" * 64 + " -->\n"
        (self.doc / "diagrams" / "out" / "map.svg").write_text(header + clean_svg, encoding="utf-8")
        self.data = {"title": "Synthetic spec", "summary": "A test.", "tags": ["t"], "author": "Ada Example",
                     "verified_repo": "repo", "denylist": DENY + ["ada example"]}
        self.out = self.root / "out"

    def tearDown(self):
        self.tmp.cleanup()

    def chapter(self, text: str, name: str = "00-a.md"):
        (self.doc / "chapters" / name).write_text(textwrap.dedent(text), encoding="utf-8")

    def test_build_rewrites_and_strips(self):
        self.chapter("""\
            # 00 Start

            Lead <!-- fact:x --> text <b>bold</b> and `<kept>` in code.
            See [the rules](../../../RULES.md#one), [a web page](https://example.org) and [`tools/x`](../../../tools/x/).

            ![Map](../diagrams/out/map.svg)

            ```
            <raw> stays in fences
            ```
            """)
        found = build.build(self.doc, self.out, self.data, "abc1234", "2026-01-02", root=self.root)
        self.assertEqual(found, [])
        body = (self.out / "body.md").read_text()
        self.assertTrue(body.startswith("Intro text about the system."))
        self.assertNotIn("Not published", body)
        self.assertIn("## 00 Start", body)
        self.assertNotIn("fact:", body)
        self.assertNotIn("<b>", body)
        self.assertIn("`<kept>`", body)
        self.assertIn("<raw> stays in fences", body)
        self.assertIn("the rules (`RULES.md`)", body)
        self.assertIn("a web page", body)
        self.assertNotIn("https://", body)
        self.assertIn("`tools/x`", body)
        self.assertIn("![Map](map.svg)", body)
        self.assertIn("Verified against repo@abc1234 on 2026-01-02.", body)
        copied = (self.out / "map.svg").read_text()
        self.assertTrue(copied.startswith("<svg"))  # no source header in the published copy
        meta = (self.out / "meta.toml").read_text()
        self.assertIn('status = "draft"', meta)
        self.assertIn('author = "Ada Example"', meta)
        self.assertNotIn("approved_by_owner", meta)

    def test_every_link_form_becomes_plain_text(self):
        self.chapter("""\
            # 00 Links

            Titled image: ![Map](../diagrams/out/map.svg "A title") and ![Ref map][m].
            Ref link [the rules][r], collapsed [r][], shortcut [r] and an autolink <https://evil.example/x>.
            Inline titled [web](https://evil.example/y "t").

            [m]: ../diagrams/out/map.svg "Map title"
            [r]: https://evil.example/ref
            """)
        found = build.build(self.doc, self.out, self.data, "abc1234", "2026-01-02", root=self.root)
        self.assertEqual(found, [])
        body = (self.out / "body.md").read_text()
        self.assertIn("![Map](map.svg)", body)
        self.assertIn("![Ref map](map.svg)", body)
        self.assertNotIn("title", body.lower().replace("titled", ""))
        self.assertIn("Ref link the rules, collapsed r, shortcut r", body)
        self.assertIn("`https://evil.example/x`", body)  # autolink: plain code text, not a link
        self.assertNotIn("](http", body)
        self.assertNotIn("[r]", body)
        self.assertNotIn("evil.example/ref", body)  # the definition line is gone
        self.assertIn("Inline titled web.", body)

    def test_link_destination_with_parentheses_becomes_text(self):
        self.chapter("# 00\n\nClick [x](javascript:void(0)) or [y](https://e.example/a_(b) \"t\") now.\n")
        build.build(self.doc, self.out, self.data, "abc1234", "2026-01-02", root=self.root)
        body = (self.out / "body.md").read_text()
        self.assertIn("Click x or y now.", body)
        self.assertNotIn("javascript", body)
        self.assertNotIn("](", body)

    def test_links_with_nested_parentheses_any_depth(self):
        self.chapter("# 00\n\nA [x](javascript:void((0))) b [y](https://e.example/a_((b)) \"t\") c ![m](../diagrams/out/map.svg) d.\n")
        build.build(self.doc, self.out, self.data, "abc1234", "2026-01-02", root=self.root)
        body = (self.out / "body.md").read_text()
        self.assertIn("A x b y c ![m](map.svg) d.", body)
        self.assertNotIn("javascript", body)
        self.assertNotIn("e.example", body)

    def test_reference_definition_with_nested_parentheses(self):
        self.chapter("# 00\n\nSee [x] and [y][x] now.\n\n[x]: javascript:void((0)) \"t\"\n")
        build.build(self.doc, self.out, self.data, "abc1234", "2026-01-02", root=self.root)
        body = (self.out / "body.md").read_text()
        self.assertIn("See x and y now.", body)
        self.assertNotIn("javascript", body)
        self.assertNotIn("[x]", body)
        self.chapter("# 00\n\n[x]: javascript:void((0) never closed\n")
        with self.assertRaises(build.BuildError):
            build.build(self.doc, self.out, self.data, "abc1234", "2026-01-02", root=self.root)

    def test_unbalanced_link_parentheses_fail(self):
        self.chapter("# 00\n\nA [x](javascript:void((0)) never closed.\n")
        with self.assertRaises(build.BuildError):
            build.build(self.doc, self.out, self.data, "abc1234", "2026-01-02", root=self.root)

    def test_nested_tags_cannot_rebuild(self):
        self.chapter("# 00\n\nA <<b>b>bold<</b>/b> and <scr<script>ipt>x</script> word.\n")
        build.build(self.doc, self.out, self.data, "abc1234", "2026-01-02", root=self.root)
        body = (self.out / "body.md").read_text()
        self.assertNotIn("<", body.replace("`", ""))

    def test_fact_marker_leaves_no_lone_full_stop(self):
        self.chapter("# 00\n\nThe hub polls hourly\n<!-- fact:x -->. Next sentence.\n\n| a | b <!-- fact:y --> |\n")
        build.build(self.doc, self.out, self.data, "abc1234", "2026-01-02", root=self.root)
        body = (self.out / "body.md").read_text()
        self.assertIn("The hub polls hourly. Next sentence.", body)
        self.assertIn("| a | b |", body)
        self.assertFalse(any(line.strip() == "." for line in body.splitlines()))

    def test_unclosed_comment_fails(self):
        self.chapter("# 00\n\ntext <!-- never closed\n")
        with self.assertRaises(build.BuildError):
            build.build(self.doc, self.out, self.data, "abc1234", "2026-01-02", root=self.root)

    def test_upper_case_image_name_fails(self):
        self.chapter("![Map](../diagrams/out/Map.SVG)\n")
        with self.assertRaises(build.BuildError):
            build.build(self.doc, self.out, self.data, "abc1234", "2026-01-02", root=self.root)

    def test_privacy_lint_catches_body(self):
        self.chapter("# 00\n\nWritten by Ada Example, a.b@example.com, session_ZZZZZZ999 and 123 456 789.\n")
        found = build.build(self.doc, self.out, self.data, "abc1234", "2026-01-02", root=self.root)
        kinds = " ".join(found)
        for k in ("email address", "session id", "digit run", "denylisted term: ada example"):
            self.assertIn(k, kinds)
        self.assertFalse(any(f.startswith("meta.toml") for f in found))  # author line is exempt

    def test_missing_end_intro_marker(self):
        (self.doc / "README.md").write_text("# Spec\n\nNo marker\n", encoding="utf-8")
        with self.assertRaises(build.BuildError):
            build.build(self.doc, self.out, self.data, "abc1234", "2026-01-02", root=self.root)


class PublicProfileTests(unittest.TestCase):
    """build.py --profile public on synthetic fixtures."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.doc = self.root / "docs" / "architecture"
        (self.doc / "public").mkdir(parents=True)
        (self.doc / "diagrams" / "out").mkdir(parents=True)
        header = "<!-- arch-doc source-sha256: " + "a" * 64 + " -->\n"
        self.svg_dir = self.doc / "diagrams" / "out"
        (self.svg_dir / "pub-map.svg").write_text(
            header + ss.clean_text(svg('<text x="1" y="2">Front door</text>'), DENY), encoding="utf-8")
        self.data = {"title": "Internal title", "summary": "Internal.", "author": "Ada Example",
                     "verified_repo": "repo", "denylist": DENY + ["ada example"],
                     "repos": {"repo": ".", "sample-repo": "../sample-repo"},
                     "audit": {"sample-repo": {"url": "https://github.com/example-org/sample-repo.git"}},
                     "public": {"title": "A public title", "summary": "For readers.", "tags": ["design"],
                                "forbidden_words": ["nickbot"], "forbidden_words_exact": ["Nick"],
                                "allowed_words_exact": ["SampleRepo"]}}
        self.out = self.root / "out"

    def tearDown(self):
        self.tmp.cleanup()

    def post(self, body: str, title: str = "A public title"):
        (self.doc / "public" / "post.md").write_text(f"# {title}\n\n" + textwrap.dedent(body), encoding="utf-8")

    def build(self):
        return build.build_public(self.doc, self.out, self.data, "2026-01-02", root=self.root)

    def test_clean_post_builds_with_date_stamp_and_no_commit(self):
        self.post("""\
            ## Big picture

            ![The map](../diagrams/out/pub-map.svg "A map")

            A claim <!-- fact:f-1 --> with a **Product Name**.

            | Choice | Why |
            |---|---|
            | One | Two |
            """)
        self.assertEqual(self.build(), [])
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["meta.toml", "report.html"])
        page = (self.out / "report.html").read_text()
        self.assertTrue(page.startswith("<!doctype html>"))
        self.assertIn('<meta name="robots" content="noindex, nofollow">', page)
        self.assertIn("<h1>A public title</h1>", page)
        self.assertIn('<h2 id="big-picture">Big picture</h2>', page)
        self.assertIn('<a href="#big-picture">', page)  # table of contents
        self.assertRegex(page, r'<svg xmlns="http://www.w3.org/2000/svg"[^>]* id="fig-pub-map"')
        self.assertIn('aria-label="The map"', page)
        self.assertIn("<figcaption><b>A map</b></figcaption>", page)
        self.assertIn('<div class="tbl"><table>', page)
        self.assertIn("<strong>Product Name</strong>", page)
        self.assertNotIn("fact:", page)
        self.assertNotIn("<script", page)
        self.assertIsNone(re.search(r"\sstyle=", page))
        self.assertEqual(page.count("<style"), 1)  # one head <style>; none inside the SVGs
        self.assertIn("Updated 2026-01-02.", page)
        self.assertNotIn("checked against our code", page)
        self.assertNotIn('class="byline"', page)  # no byline in the data: none on the page
        self.assertIn("January 2026", page)
        self.assertNotIn("Verified against", page)
        self.assertEqual(report.report_problems(page), [])
        meta = (self.out / "meta.toml").read_text()
        self.assertIn('title = "A public title"', meta)
        self.assertIn('summary = "For readers."', meta)
        self.assertIn('status = "draft"', meta)

    def test_title_must_match_the_data_file(self):
        self.post("Text.\n", title="Another title")
        with self.assertRaises(build.BuildError):
            self.build()

    def test_tags_must_be_notes_slugs(self):
        self.post("Text.\n")
        for tag in ("system design", "Design", ""):
            with self.subTest(tag=tag):
                self.data["public"]["tags"] = [tag]
                with self.assertRaises(build.BuildError):
                    self.build()

    def test_missing_public_block_fails(self):
        del self.data["public"]
        self.post("Text.\n")
        with self.assertRaises(build.BuildError):
            self.build()

    def test_public_lint_fails_on_every_kind(self):
        cases = {
            "file name with an extension": "Rules live in COMMS.md today.",
            "path or slug": "See the tools/ folder.",
            "path or slug ": "It lives in example-org/sample-repo now.",
            "hex run": "Fixed in 1a2b3c4 last week.",
            "money amount": "It costs $12 a month.",
            "forbidden word: nickbot": "Ask NickBot.",
            "forbidden word: Nick": "Nick said so.",
            "forbidden word: sample-repo": "The sample-repo repository.",
            "forbidden word: example-org": "Owned by example-org.",
        }
        for kind, text in cases.items():
            with self.subTest(kind=kind):
                self.post(text + "\n")
                found = self.build()
                self.assertTrue(any(kind.strip() in f for f in found), (kind, found))

    def test_rendered_text_evasions_are_caught(self):
        cases = {
            "emphasis split": ("Ask Nick**bot** today.", "forbidden word: nickbot"),
            "underscore emphasis": ("Ask _Nick_bot today.", "forbidden word: nickbot"),
            "code span split": ("Ask Nick`bot` today.", "forbidden word: nickbot"),
            "decimal entity": ("It costs &#36;450 a month.", "money amount"),
            "named entity": ("It costs &dollar;450 a month.", "money amount"),
            "double-encoded entity": ("It costs &amp;#36;450 a month.", "money amount"),
            "backslash escape": ("It costs \\$450 a month.", "money amount"),
            "escaped slash path": ("See tools\\/ for that.", "path or slug"),
            "upper-case repo name": ("The SAMPLE-REPO repository.", "forbidden word: sample-repo"),
            "mixed-case org name": ("Owned by Example-Org.", "forbidden word: example-org"),
            "upper-case exact word": ("NICK said so.", "forbidden word: Nick"),
            "full-width letters": ("Ask ＮｉｃｋＢｏｔ.", "forbidden word: nickbot"),
            "denylist through emphasis": ("Hello secret**vault**.", "rendered: denylisted term: secretvault"),
        }
        for name, (text, kind) in cases.items():
            with self.subTest(name):
                self.post(text + "\n")
                found = self.build()
                self.assertTrue(any(kind in f for f in found), (name, found))

    def test_allowed_exact_spelling_passes_but_other_spellings_fail(self):
        self.data["repos"]["samplerepo"] = "../samplerepo"
        self.post("SampleRepo is the product.\n")
        self.assertEqual(self.build(), [])
        for text in ("samplerepo is the repo.", "SAMPLEREPO", "Samplerepo here"):
            with self.subTest(text=text):
                self.post(text + "\n")
                self.assertTrue(any("forbidden word: samplerepo" in f for f in self.build()), text)

    def test_public_lint_reads_svg_text_and_meta(self):
        (self.svg_dir / "pub-map.svg").write_text(
            ss.clean_text(svg('<text x="1" y="2">see docs/x.md</text>'), DENY), encoding="utf-8")
        self.data["public"]["summary"] = "Costs $5."
        self.post("![Map](../diagrams/out/pub-map.svg)\n")
        found = self.build()
        self.assertTrue(any(f.startswith("report.html: public lint: path or slug") for f in found), found)
        self.assertTrue(any(f.startswith("meta.toml: public lint: money") for f in found), found)

    def test_text_split_across_markup_is_still_one_word(self):
        self.post("Ask Nick<b>bot</b> and Nick**bot** today.\n")
        self.assertTrue(any("forbidden word: nickbot" in f for f in self.build()))

    def test_figure_must_stand_alone_and_name_an_svg(self):
        for text in ("Text ![m](../diagrams/out/pub-map.svg) more.", "![m](../diagrams/out/Map.SVG)"):
            with self.subTest(text=text):
                self.post(text + "\n")
                with self.assertRaises(build.BuildError):
                    self.build()

    def test_shadow_is_a_forbidden_public_word(self):
        data_file = HERE.parents[2] / "config" / "arch-doc.data.json"
        if data_file.exists():
            self.assertIn("shadow", [w.casefold() for w in privacy.load_data(data_file)["public"]["forbidden_words"]])
        self.data["public"]["forbidden_words"].append("shadow")
        for text in ("It runs in shadow mode.", "SHADOW", "Sha**dow** mode"):
            with self.subTest(text=text):
                self.post(text + "\n")
                self.assertTrue(any("forbidden word: shadow" in f for f in self.build()), text)
        (self.svg_dir / "pub-map.svg").write_text(
            ss.clean_text(svg('<text x="1" y="2">Shadow</text>'), DENY), encoding="utf-8")
        self.post("![A map](../diagrams/out/pub-map.svg)\n")
        self.assertTrue(any("forbidden word: shadow" in f for f in self.build()))
        self.post("![A shadow map](../diagrams/out/pub-map.svg)\n")  # alt text is checked too
        self.assertTrue(any("forbidden word: shadow" in f for f in self.build()))
        (self.svg_dir / "pub-map.svg").write_text(  # an id or a class counts too
            ss.clean_text(svg('<g class="shadow-box"><text x="1" y="2">Map</text></g>'), DENY), encoding="utf-8")
        self.post("![A map](../diagrams/out/pub-map.svg)\n")
        self.assertTrue(any("source: forbidden word: shadow" in f for f in self.build()))


    def test_allowed_words_pass(self):
        self.post("Nickname and NickBotany are other words; e.g. a sample project, 2026-01-02, 20% and Version 2.\n")
        found = self.build()
        self.assertEqual([f for f in found if "public lint" in f and "nick" in f.lower()], [], found)
        self.assertEqual(found, [])

    def test_main_refuses_sha_and_audit_in_public_profile(self):
        self.post("Text.\n")
        data_file = self.root / "data.json"
        data_file.write_text(json.dumps(self.data), encoding="utf-8")
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = build.main(["--profile", "public", "--out", str(self.out), "--doc", str(self.doc),
                               "--data", str(data_file), "--sha", "abc1234"])
        self.assertEqual(code, 1)
        self.assertIn("internal profile", buf.getvalue())


class ReportTests(unittest.TestCase):
    """report.py: the page shell, the inline-SVG transform and the host's report rules."""

    def test_inline_svg_has_no_style_attribute_and_uses_tokens(self):
        raw = ss.clean_text(svg(
            '<style>#d-x .zone rect{fill:#d9ecd6!important;stroke:#3d7a3a!important;}'
            '#d-x .label{fill:#1a1a1a;font-family:Arial;}</style>'
            '<g class="zone"><rect x="1" y="1" width="9" height="9" style="fill:#1d2126 !important"/></g>'
            '<text x="1" y="2" class="label" style="">Hi</text>').replace("<svg ", '<svg id="d-x" '), DENY)
        out, css = report.inline_svg(raw, "fig-x", "A label", "n")
        self.assertIsNone(re.search(r"\sstyle=", out))
        self.assertNotIn("<style", out)  # figure CSS goes to the page head (CSP hashes the raw text)
        self.assertIn('id="fig-x"', out)
        self.assertIn('class="dg n"', out)
        self.assertIn('role="img"', out)
        self.assertIn('aria-label="A label"', out)
        self.assertNotIn(ss.BG_ID, out)  # the light background goes; the paper shows through
        self.assertIn("#fig-x .zone rect{fill:var(--z-agent)", css)  # scoped and themed
        self.assertIn("var(--ink)", css)
        self.assertIn("font-family:var(--f-figure)", css)
        self.assertIn("#fig-x .k1.k1.k1{fill:var(--ink) !important}", css)
        self.assertIn("#fig-x .label", css)
        raw2 = ss.clean_text(svg('<defs><filter id="d-y-drop-shadow"><feGaussianBlur stdDeviation="1"/></filter></defs>'
                                 '<style>#d-y .n{filter:drop-shadow(1px 1px 1px #000000);}#d-y .k{fill:#1d2126;}</style>'
                                 '<rect filter="url(#d-y-drop-shadow)" x="1" y="1" width="2" height="2"/>')
                             .replace("<svg ", '<svg id="d-y" '), DENY)
        out2, css2 = report.inline_svg(raw2, "fig-y", "B", "n")
        self.assertNotIn("shadow", (out2 + css2).lower())
        self.assertIn("#fig-y .k{fill:var(--ink)}", css2)
        self.assertNotIn("#d-x", out + css)
        page = report.page(title="T", summary="S", kicker="K", byline="B", body=out, toc=[], footer="F",
                           figure_css=css)
        self.assertEqual(page.count("<style"), 1)
        self.assertEqual(report.report_problems(page), [])

    def test_figure_css_cannot_reach_the_page(self):
        def css_of(style: str):
            # Not run through the cleaner: this is a committed SVG edited by hand afterwards.
            raw = svg(f"<style>{style}</style><text x=\"1\" y=\"2\">Hi</text>").replace("<svg ", '<svg id="d-z" ')
            return report.inline_svg(raw, "fig-z", "Z", "n")[1]

        # Refused outright (the build fails).
        for style in ('.byline::after{content:"injected"}',          # the reviewer's first case
                      "#d-z .a{content:'x'}",                       # content: anywhere
                      "@import 'x.css';", "@media print{h1{display:none}}", "@font-face{font-family:x}",
                      ":root{--ink:red}", "#d-z :root{--ink:red}",
                      "body{fill:red}", "#d-z body text{fill:red}", "html{fill:red}", "*{fill:red}",
                      "#d-z h1:hover{fill:red}", "#d-z .a{fill:url(#x)}",
                      "#d-z .a{fill:red}/* x */", "#d-z .\\61{fill:red}",
                      "#d-z .a{fill:red}}h1{display:none}", "#d-z .a{.b{fill:red}}"):
            with self.subTest(style=style):
                with self.assertRaises((report.ReportError, ss.SvgError)):
                    css_of(style)
        # Scoped: every selector starts with the figure's id, so nothing reaches page elements.
        css = css_of("h1{display:none;fill:red}#d-z .a, h1, .byline{stroke:#555c66}#d-zz .b{fill:red}")
        rules = [r for r in css.split("\n") if r]
        for rule in rules:
            for sel in rule.split("{", 1)[0].split(","):
                self.assertRegex(sel, r"^#fig-z(?![\w-])", rule)
        self.assertIn("#fig-z h1{fill:red}", css)          # display: is not an allowed property
        self.assertNotIn("display", css)
        self.assertIn("#fig-z .a,#fig-z h1,#fig-z .byline{stroke:var(--ink-soft)}", css)
        self.assertIn("#fig-z #fig-zz .b{fill:red}", css)  # another id prefix is not this figure
        # Every at-rule (@keyframes included) and :root are refused; nothing is silently dropped.
        for style in ("#d-z{font-family:Arial}@keyframes dash{to{stroke-dashoffset:0;}}",
                      "#d-z :root{--x-font-family:x,y;}"):
            with self.subTest(style=style):
                with self.assertRaises((report.ReportError, ss.SvgError)):
                    css_of(style)
        self.assertIn("#fig-z .a{fill:var(--ink)}", css_of("#d-z .a{fill:#1d2126}"))

    def test_tables_stack_on_phones_with_column_labels(self):
        body, _ = report.markdown_to_html("| Role | Never does |\n|---|---|\n| Owner | operational work |\n", lambda *a: "")
        self.assertIn('<td><span class="lbl">Role</span>Owner</td>', body)
        self.assertIn('<td><span class="lbl">Never does</span>operational work</td>', body)
        self.assertIn(".tbl .lbl { display: none; }", report.CSS)
        self.assertRegex(report.CSS, r"@media \(max-width: 480px\) \{[^}]*\.tbl table, \.tbl tbody, \.tbl tr, \.tbl td \{ display: block")
        page = report.page(title="T", summary="S", kicker="K", byline="", body=body, toc=[], footer="F")
        self.assertEqual(report.report_problems(page), [])
        self.assertEqual(report.visible_text(page).count("Role"), 1)  # the header only: labels are not counted

    def test_report_problems_find_every_rule(self):
        ok = report.page(title="T", summary="S", kicker="K", byline="B", body="<p>x</p>", toc=[], footer="F")
        self.assertEqual(report.report_problems(ok), [])
        for bad, want in (('<p style="color:red">x</p>', "style="),
                          ('<p onclick="x()">x</p>', "inline handler"),
                          ("<script>x()</script>", "<script>"),
                          ('<iframe src="x"></iframe>', "<iframe>"),
                          ('<link rel="stylesheet" href="https://example.org/x.css">', "<link"),
                          ('<link rel="preconnect" href="//cdn.example.org">', "<link"),
                          ('<link rel="icon" href="favicon.ico">', "<link"),
                          ('<svg><image src="https://example.org/x.png"/></svg>', "external"),
                          ('<svg><use href="//example.org/s.svg#a"/></svg>', "external"),
                          ('<svg><use srcset="https://example.org/a.png 1x"/></svg>', "external"),
                          ('<meta http-equiv="refresh" content="0;url=https://example.org">', "http-equiv"),
                          ("<meta http-equiv=\"Content-Security-Policy\" content=\"default-src *\">", "http-equiv"),
                          ("<style>@import 'https://example.org/x.css';</style>", "@import"),
                          ("<style>@import 'local.css';</style>", "@import"),
                          ("<style>p{background:url(https://example.org/x.png)}</style>", "url("),
                          ("<style>p{background:url( '//example.org/x.png')}</style>", "url("),
                          ("<style>@font-face{font-family:x;src:local(x)}</style>", "@font-face"),
                          ('<a href="https://example.org">x</a>', "<a>"),
                          ('<svg><image href="https://example.org/x.png"/></svg>', "<image>")):
            with self.subTest(bad=bad):
                page = ok.replace("<p>x</p>", bad)
                self.assertTrue(any(want in p for p in report.report_problems(page)), report.report_problems(page))
        self.assertTrue(report.report_problems(ok.replace('<meta name="robots" content="noindex, nofollow">', "")))
        # The generated page itself loads nothing: no link, no web font, no external URL.
        self.assertNotIn("<link", ok)
        self.assertNotIn("fonts.g", ok)
        with_grad = ok.replace("<p>x</p>", '<p id="grad">x</p>')
        self.assertEqual(report.report_problems(with_grad.replace("</style>", "p{fill:url(#grad)}</style>")), [])

    def test_lint_text_reads_text_and_attributes_but_not_geometry(self):
        page = report.page(title="T", summary="S", kicker="K", byline="B", toc=[], footer="F",
                           body='<p>Nick<b>bot</b></p><svg aria-label="label text"><path d="M123456789 0"/></svg>')
        self.assertIn("Nickbot", report.lint_text(page, sep=""))
        self.assertIn("Nick bot", report.lint_text(page, sep=" "))
        self.assertIn("label text", report.lint_text(page))
        self.assertNotIn("123456789", report.lint_text(page))

    def test_markdown_subset(self):
        seen = []
        out, toc = report.markdown_to_html(
            "## A & B\n\nText with `<code>` and *em* and [link](https://x.example).\n\n---\n\n"
            '![alt](f.svg "cap")', lambda a, s, c: seen.append((a, s, c)) or "<figure></figure>")
        self.assertEqual(toc, [("a-b", "A &amp; B")] if False else [("a-b", "A & B")])
        self.assertIn('<h2 id="a-b">A &amp; B</h2>', out)
        self.assertIn("<code>&lt;code&gt;</code>", out)
        self.assertIn("<em>em</em>", out)
        self.assertIn("and link.", out)
        self.assertNotIn("https://", out)
        self.assertIn("<hr>", out)
        self.assertEqual(seen, [("alt", "f.svg", "cap")])

class PublicLintTests(unittest.TestCase):
    def test_kinds(self):
        lint = privacy.public_lint
        self.assertEqual(lint("HummingBay and Wingspan, deployed on demand."), [])
        self.assertTrue(lint("a.json file"))
        self.assertTrue(lint("/etc/x"))
        self.assertTrue(lint("deadbeef1"))
        self.assertEqual(lint("defaced"), [])  # hex letters only: an ordinary word
        self.assertTrue(lint("$ 40"))
        self.assertTrue(lint("ｔｏｏｌｓ/"))  # full-width characters are normalised first
        self.assertTrue(lint("repo", words_exact=["repo"]))
        self.assertTrue(lint("REPO", words_exact=["repo"]))  # casefolded pass
        self.assertEqual(lint("MyRepo", words_exact=["myrepo"], allowed_exact=["MyRepo"]), [])
        self.assertTrue(lint("myrepo", words_exact=["myrepo"], allowed_exact=["MyRepo"]))
        # A multi-word allowed term that contains the exact name passes both passes; the name alone
        # and other spellings still fail.
        self.assertEqual(lint("the agent harness", words_exact=["harness"], allowed_exact=["agent harness"]), [])
        self.assertTrue(lint("the harness", words_exact=["harness"], allowed_exact=["agent harness"]))
        self.assertTrue(lint("Agent Harness", words_exact=["harness"], allowed_exact=["agent harness"]))

    def test_amounts_without_a_dollar_sign(self):
        lint = privacy.public_lint
        for text in ("450 USD", "€450", "USD 450", "£12", "450 EUR", "costs 5 dollars", "2 euros"):
            with self.subTest(text=text):
                self.assertTrue(any("money amount" in f for f in lint(text)), text)
        for text in ("20% above each cap", "version 2 of the rules", "3 cards"):
            with self.subTest(text=text):
                self.assertEqual(lint(text), [], text)

    def test_link_split_words(self):
        for text in ("Nick[bot]()", "Ni[ck](x)bot", "Nick[bot][ref]", "![Nick](x)bot"):
            with self.subTest(text=text):
                self.assertIn("forbidden word: nickbot", privacy.public_lint(text, ["nickbot"]))

    def test_markdown_plain(self):
        plain = privacy.markdown_plain
        self.assertEqual(plain("Ni**ck**bot"), "Nickbot")
        self.assertEqual(plain("&#36;450 and &amp;#36;9"), "$450 and $9")
        self.assertEqual(plain("\\$450 \\*x\\*"), "$450 x")
        self.assertEqual(plain("ＡＢ"), "AB")


SECRET = "TOPSECRET-CONTENT"
SECRET_NAME = "hidden-ledger.md"


def _git(*args):
    import subprocess

    subprocess.run(["git", *args], check=True, capture_output=True)


class AuditTests(unittest.TestCase):
    """audit.py with no network: a local file:// remote for the clone mode, a fake API for the
    path-limited mode, and bad inputs."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.remote = base / "remote"
        (self.remote / "framework" / "tools").mkdir(parents=True)
        (self.remote / "framework" / "RULES.md").write_text("## One\n\nalpha rule\n", encoding="utf-8")
        (self.remote / "data").mkdir()
        (self.remote / "data" / SECRET_NAME).write_text(SECRET + "\n", encoding="utf-8")
        (self.remote / "ROOT.md").write_text("root file\n", encoding="utf-8")
        _git("-C", str(self.remote), "init", "-q")
        _git("-C", str(self.remote), "config", "uploadpack.allowFilter", "true")
        _git("-C", str(self.remote), "add", "-A")
        _git("-C", str(self.remote), "-c", "user.name=t", "-c", "user.email=t@t.invalid", "commit", "-qm", "x")
        self.here = base / "here"
        (self.here / "docs" / "chapters").mkdir(parents=True)
        self.facts = self.here / "docs" / "facts.toml"
        self.write_fact("framework/RULES.md")
        (self.here / "docs" / "chapters" / "00.md").write_text("<!-- fact:r-grep -->", encoding="utf-8")

    def write_fact(self, path: str):
        self.facts.write_text(textwrap.dedent(f"""\
            [[fact]]
            id = "r-grep"
            claim = "c"
            repo = "other"
            path = "{path}"
            check = "grep"
            pattern = '^alpha rule$'
            """), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def work(self, name: str) -> Path:
        w = Path(self.tmp.name) / name
        w.mkdir()
        return w

    def clone_data(self):
        return {"verified_repo": "here", "denylist": ["zz-unused-term"],
                "audit": {"other": {"url": "https://github.com/example/other"}}}

    def local_clone(self):
        """Serve the valid github url from self.remote: the test swaps only the url and the allowed
        protocol in the real git call, so the sparse checkout itself still runs for real."""
        real = audit.git
        url = self.clone_data()["audit"]["other"]["url"]

        def git(*args, **kw):
            if "clone" in args:
                args = tuple(f"file://{self.remote}" if a == url else
                             "protocol.file.allow=always" if a == "protocol.https.allow=always" else a for a in args)
            return real(*args, **kw)

        return mock.patch.object(audit, "git", git)

    def test_clone_mode_checks_out_only_the_fact_paths(self):
        work = self.work("w1")
        lines: list[str] = []
        with self.local_clone():
            code, report = audit.audit(self.facts, self.clone_data(), {}, work, out=lines.append)
        self.assertEqual(code, 0, lines)
        self.assertTrue((work / "other" / "framework" / "RULES.md").exists())
        self.assertFalse((work / "other" / "data").exists())
        self.assertFalse((work / "other" / "ROOT.md").exists())
        self.assertTrue(lines[-1].startswith("STATUS arch-doc audit"))

    def test_clone_mode_reports_drift(self):
        (self.remote / "framework" / "RULES.md").write_text("## One\n\nchanged\n", encoding="utf-8")
        _git("-C", str(self.remote), "-c", "user.name=t", "-c", "user.email=t@t.invalid", "commit", "-qam", "y")
        lines: list[str] = []
        with self.local_clone():
            code, _ = audit.audit(self.facts, self.clone_data(), {}, self.work("w2"), out=lines.append)
        self.assertEqual(code, 1)
        self.assertTrue(any(line.startswith("DRIFT r-grep") for line in lines))

    BAD_CLONE_URLS = ["--upload-pack=x", "ext::sh -c x", "file:///etc", "http://github.com/a/b",
                      "git@github.com:a/b", "https://evil.com/a/b", "https://github.com/a/b/c",
                      "https://github.com/a/..", "https://github.com/a/b x", "https://github.com/a/b\n",
                      "https://github.com.evil.com/a/b", "https://github.com/-a/b", "", None, 7]

    def test_clone_url_must_be_https_github_owner_repo(self):
        for bad in self.BAD_CLONE_URLS:
            with self.subTest(url=bad):
                with self.assertRaises(audit.AuditError):
                    audit.check_clone_url(bad)
        for good in ["https://github.com/owner/repo", "https://github.com/o-w/re.po_1.git"]:
            self.assertEqual(audit.check_clone_url(good), good)

    def test_rejected_clone_url_clones_nothing(self):
        for bad in self.BAD_CLONE_URLS:
            with self.subTest(url=bad):
                data = self.clone_data()
                data["audit"]["other"]["url"] = bad
                with mock.patch.object(audit.subprocess, "run") as run:
                    with self.assertRaises(audit.AuditError):
                        audit.audit(self.facts, data, {}, self.work(f"bad-{abs(hash(repr(bad)))}"), out=lambda *_: None)
                    with self.assertRaises(audit.AuditError):
                        audit.clone(bad, Path(self.tmp.name) / "never", ["framework/RULES.md"])
                run.assert_not_called()

    def test_rejected_clone_url_in_main_is_exit_2(self):
        data = self.clone_data()
        data["audit"]["other"]["url"] = "--upload-pack=touch x"
        data_file = Path(self.tmp.name) / "bad-url.json"
        data_file.write_text(json.dumps(data), encoding="utf-8")
        buf = io.StringIO()
        with mock.patch.object(audit.subprocess, "run") as run, redirect_stdout(buf):
            code = audit.main(["--facts", str(self.facts), "--data", str(data_file)])
        self.assertEqual(code, 2)
        self.assertIn("AUDIT ERROR: clone url", buf.getvalue())
        run.assert_not_called()

    def test_valid_clone_url_runs_git_with_protocol_limits_and_double_dash(self):
        url = "https://github.com/owner/repo"
        dest = Path(self.tmp.name) / "dest"
        ok = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(audit.subprocess, "run", return_value=ok) as run:
            audit.clone(url, dest, ["framework/RULES.md"])
        argv = run.call_args_list[0].args[0]
        self.assertEqual(argv[:6], ["git", "-c", "protocol.allow=never", "-c", "protocol.https.allow=always", "clone"])
        for opt in ("--quiet", "--depth", "--filter=blob:none", "--no-checkout"):
            self.assertIn(opt, argv)
        self.assertEqual(argv[-3:], ["--", url, str(dest)])

    def fake_api(self, requested: list[str], tamper=None):
        """A stub of the GitHub git commits/trees/blobs API over self.remote's working files
        (git modes: a symlink is 120000; `tamper(kind, obj)` may alter a response). Like a strict
        GitHub, trees are served by tree SHA only: a `<commit>:<path>` revspec gets a 404."""
        import base64
        import hashlib

        root = self.remote
        slug = "example/other"
        base = f"https://api.github.com/repos/{slug}"
        commit = "a" * 40

        def tree_sha(rel: str) -> str:
            return hashlib.sha1(f"tree:{rel}".encode()).hexdigest()

        self.tree_sha = tree_sha
        shas = {tree_sha(d.relative_to(root).as_posix() if d != root else ""): d
                for d in [root, *root.rglob("*")] if d.is_dir() and not d.is_symlink() and ".git" not in d.parts}

        def blob_sha(path: Path) -> str:
            if path.is_symlink() or path.is_dir():
                return hashlib.sha1(path.name.encode()).hexdigest()
            return audit.git_blob_sha(path.read_bytes())

        def api(endpoint: str):
            requested.append(endpoint)
            if endpoint == f"repos/{slug}/commits/HEAD":
                obj = {"sha": commit, "url": f"{base}/commits/{commit}",
                       "commit": {"committer": {"date": "2026-01-02T00:00:00Z"}}}
                kind = "commit"
            elif endpoint == f"repos/{slug}/git/commits/{commit}":
                obj = {"sha": commit, "url": f"{base}/git/commits/{commit}", "tree": {"sha": tree_sha("")}}
                kind = "gitcommit"
            elif "/git/trees/" in endpoint:
                ref = endpoint.split("/git/trees/", 1)[1]
                target = shas.get(ref)  # tree SHAs only; anything else (a revspec) is a 404
                if target is None:
                    return None
                entries = []
                for c in sorted(target.iterdir()):
                    if c.name == ".git":
                        continue
                    mode = "120000" if c.is_symlink() else "040000" if c.is_dir() else "100644"
                    if c.name == "sub-module":
                        mode = "160000"
                    entries.append({"path": c.name, "mode": mode,
                                    "type": "tree" if mode == "040000" else "commit" if mode == "160000" else "blob",
                                    "sha": blob_sha(c) if mode != "040000"
                                    else tree_sha(c.relative_to(root).as_posix())})
                obj = {"sha": ref, "url": f"{base}/git/trees/{ref}", "tree": entries}
                kind = "tree"
            elif "/git/blobs/" in endpoint:
                want = endpoint.rsplit("/", 1)[1]
                for f in root.rglob("*"):
                    if f.is_file() and not f.is_symlink() and blob_sha(f) == want:
                        obj = {"sha": want, "url": f"{base}/git/blobs/{want}", "encoding": "base64",
                               "content": base64.b64encode(f.read_bytes()).decode()}
                        break
                else:
                    return None
                kind = "blob"
            else:
                raise AssertionError(f"unexpected endpoint {endpoint}")
            if tamper:
                obj = tamper(kind, obj)
            return json.dumps(obj).encode()

        return api

    def api_data(self):
        return {"verified_repo": "here", "denylist": ["zz-unused-term"], "allowed_paths": {"other": "framework"},
                "audit": {"other": {"api": "example/other"}}}

    def test_path_limited_repo_uses_the_api_and_requests_only_allowed_paths(self):
        requested: list[str] = []
        work = self.work("w3")
        lines: list[str] = []
        code, report = audit.audit(self.facts, self.api_data(), {}, work, out=lines.append,
                                   api=self.fake_api(requested))
        self.assertEqual(code, 0, lines)
        trees = [r for r in requested if "/git/trees/" in r]
        self.assertTrue(trees)
        # Tree SHAs only; one root listing (the allowed folder's own entry); the rest inside it.
        self.assertFalse(any(":" in r for r in requested), requested)
        inside = {self.tree_sha(p) for p in ("framework", "framework/tools")}
        self.assertEqual(trees.count(f"repos/example/other/git/trees/{self.tree_sha('')}"), 1, requested)
        self.assertTrue(all(r.rsplit("/", 1)[1] in inside for r in trees[1:]), requested)
        blobs = [r for r in requested if "/git/blobs/" in r]
        self.assertEqual(len(blobs), 1)  # only the fact file's content
        self.assertFalse(any("/contents/" in r for r in requested))
        self.assertFalse((work / "other" / "data").exists())
        self.assertEqual(report["repos"]["other"]["sha"], "aaaaaaa")

    def fails_closed(self, fact_path: str, tamper=None, check: str = "grep", kind: str = ""):
        self.write_fact(fact_path)
        if check != "grep":
            self.facts.write_text(self.facts.read_text().replace('check = "grep"', f'check = "{check}"')
                                  .replace("pattern = '^alpha rule$'", kind))
        self.n = getattr(self, "n", 0) + 1
        work = self.work(f"wf-{self.n}")
        requested: list[str] = []
        with self.assertRaises(audit.AuditError) as e:
            audit.audit(self.facts, self.api_data(), {}, work, out=lambda *_: None,
                        api=self.fake_api(requested, tamper))
        self.assertFalse(any(work.rglob("*")), "nothing may be written")
        self.assertNotIn(SECRET, str(e.exception))
        self.assertFalse(any("/contents/" in r for r in requested))
        return requested

    def test_symlink_to_a_data_file_is_refused_before_any_content_request(self):
        (self.remote / "framework" / "x.md").symlink_to(Path("..") / "data" / SECRET_NAME)
        requested = self.fails_closed("framework/x.md")
        self.assertFalse(any("/git/blobs/" in r for r in requested))

    def test_symlinked_directory_is_refused(self):
        (self.remote / "framework" / "leak").symlink_to(Path("..") / "data")
        self.fails_closed("framework/leak/" + SECRET_NAME)
        self.fails_closed("framework/leak", check="list-equal", kind='kind = "files"\nexpected = []')

    def test_submodule_is_refused(self):
        (self.remote / "framework" / "sub-module").mkdir()
        self.fails_closed("framework/sub-module/x")

    def test_nested_subdirectory_is_walked_by_tree_sha(self):
        deep = self.remote / "framework" / "docs" / "deep"
        deep.mkdir(parents=True)
        (deep / "NOTE.md").write_text("alpha rule\n", encoding="utf-8")
        self.write_fact("framework/docs/deep/NOTE.md")
        requested: list[str] = []
        code, _ = audit.audit(self.facts, self.api_data(), {}, self.work("w-deep"), out=lambda *_: None,
                              api=self.fake_api(requested))
        self.assertEqual(code, 0, requested)
        for rel in ("", "framework", "framework/docs", "framework/docs/deep"):
            self.assertIn(f"repos/example/other/git/trees/{self.tree_sha(rel)}", requested)
        self.assertFalse(any(":" in r for r in requested))

    def test_tree_response_sha_must_match_the_request(self):
        def other_tree(kind, obj):
            if kind == "tree" and not any(x["path"] == "data" for x in obj["tree"]):  # below the root
                obj["sha"] = "f" * 40
            return obj

        self.fails_closed("framework/RULES.md", tamper=other_tree)

        def commit_tree(kind, obj):
            if kind == "gitcommit":
                obj["sha"] = "e" * 40
            return obj

        self.fails_closed("framework/RULES.md", tamper=commit_tree)

    def test_empty_or_missing_mirror_never_passes(self):
        def empty_folder(kind, obj):
            if kind == "tree" and not any(x["path"] == "data" for x in obj["tree"]):
                obj["tree"] = []
            return obj

        for name, tamper in (("empty allowed folder", empty_folder),):
            with self.subTest(name):
                work = self.work("w-empty")
                lines: list[str] = []
                code, report = audit.audit(self.facts, self.api_data(), {}, work, out=lines.append,
                                           api=self.fake_api([], tamper))
                self.assertEqual(code, 1, lines)
                self.assertTrue(any("DRIFT r-grep" in line for line in lines), lines)
        # The fact file missing from the mirror (gone at the pinned commit): drift, never OK.
        (self.remote / "framework" / "RULES.md").unlink()
        lines = []
        code, _ = audit.audit(self.facts, self.api_data(), {}, self.work("w-gone"), out=lines.append,
                              api=self.fake_api([]))
        self.assertEqual(code, 1, lines)
        self.assertTrue(any("DRIFT r-grep" in line for line in lines), lines)

    def test_blob_ids_are_validated_before_any_blob_request(self):
        def odd_blob_id(kind, obj):
            if kind == "tree":
                for e in obj["tree"]:
                    if e["path"] == "RULES.md":
                        e["sha"] = "../../contents/x?ref=main"
            return obj

        requested = self.fails_closed("framework/RULES.md", tamper=odd_blob_id)
        self.assertFalse(any("/git/blobs/" in r for r in requested), requested)

    def test_blob_content_must_hash_to_its_sha(self):
        import base64

        def swapped_content(kind, obj):
            if kind == "blob":  # sha and url untouched, content changed
                obj["content"] = base64.b64encode(b"alpha rule\nplus something else\n").decode()
            return obj

        self.fails_closed("framework/RULES.md", tamper=swapped_content)

    def test_allowed_folder_itself_must_be_a_plain_directory(self):
        def root_entry(mode, kind):
            def tamper(k, obj):
                if k == "tree":
                    for e in obj["tree"]:
                        if e["path"] == "framework" and e["mode"] == "040000" and \
                                any(x["path"] == "data" for x in obj["tree"]):  # the root listing
                            e["mode"], e["type"] = mode, kind
                return obj
            return tamper

        for mode, kind in (("120000", "blob"), ("160000", "commit"), ("100644", "blob"), ("040000", "blob")):
            with self.subTest(mode=mode, kind=kind):
                requested = self.fails_closed("framework/RULES.md", tamper=root_entry(mode, kind))
                self.assertNotIn(f"repos/example/other/git/trees/{self.tree_sha('framework')}", requested,
                                 "nothing below it is listed")

        def no_folder(k, obj):
            if k == "tree" and any(x["path"] == "data" for x in obj["tree"]):
                obj["tree"] = [e for e in obj["tree"] if e["path"] != "framework"]
            return obj

        self.fails_closed("framework/RULES.md", tamper=no_folder)

    def test_malformed_entries_and_responses_are_refused(self):
        def bad_name(name):
            def tamper(kind, obj):
                if kind == "tree":
                    obj["tree"].append({"path": name, "mode": "100644", "type": "blob", "sha": "d" * 40})
                return obj
            return tamper

        for name in ("a/b", "..", ".", "", "a\0b", "\0"):
            with self.subTest(name=name):
                self.fails_closed("framework/RULES.md", tamper=bad_name(name))

        def other_repo(kind, obj):
            obj["url"] = obj["url"].replace("example/other", "example/elsewhere")
            return obj

        def wrong_blob(kind, obj):
            if kind == "blob":
                obj["sha"] = "e" * 40
            return obj

        def bad_shape(kind, obj):
            if kind == "tree":
                obj["tree"] = "not a list"
            return obj

        def missing_key(kind, obj):
            if kind == "tree":
                obj["tree"] = [{"path": "x"}]
            return obj

        for name, tamper in (("redirected to another repo", other_repo), ("blob sha mismatch", wrong_blob),
                             ("tree not a list", bad_shape), ("entry missing keys", missing_key)):
            with self.subTest(name):
                self.fails_closed("framework/RULES.md", tamper=tamper)

    def test_bad_slug_is_refused(self):
        data = self.api_data()
        for slug in ("example/other/extra", "../x", "example", "ex ample/x"):
            with self.subTest(slug=slug):
                data["audit"]["other"]["api"] = slug
                with self.assertRaises(audit.AuditError):
                    audit.audit(self.facts, data, {}, self.work(f"ws-{len(slug)}-{slug.count('/')}-{slug[:2].strip('./ ')}x"), out=lambda *_: None,
                                api=self.fake_api([]))

    def test_unexpected_json_in_main_is_exit_2_without_traceback(self):
        from unittest import mock

        data_file = Path(self.tmp.name) / "data-json.json"
        data_file.write_text(json.dumps(self.api_data()), encoding="utf-8")
        with mock.patch.object(audit, "gh_api", lambda endpoint: b'["not", "an", "object"]'):
            code, text = self.run_main(["--facts", str(self.facts), "--data", str(data_file)])
        self.assertEqual(code, 2, text)
        self.assertIn("AUDIT ERROR", text)
        self.assertNotIn("Traceback", text)

    def test_path_limited_repo_never_clones(self):
        data = self.api_data()
        data["audit"]["other"] = {"url": f"file://{self.remote}"}
        with self.assertRaises(audit.AuditError):
            audit.audit(self.facts, data, {}, self.work("w4"), out=lambda *_: None)

    def test_paths_outside_the_limit_are_refused_before_any_request(self):
        for bad in ("data/" + SECRET_NAME, "framework/../data/" + SECRET_NAME, "framework/./../data/x",
                    "Framework/RULES.md", "framework//RULES.md", "framework\\..\\data"):
            with self.subTest(bad):
                self.write_fact(bad)
                requested: list[str] = []
                with self.assertRaises((ValueError, audit.AuditError)):
                    audit.audit(self.facts, self.api_data(), {}, self.work(f"w-{abs(hash(bad))}"),
                                out=lambda *_: None, api=self.fake_api(requested))
                self.assertEqual(requested, [])

    def run_main(self, argv: list[str]) -> tuple[int, str]:
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = audit.main(argv)
        return code, buf.getvalue()

    def test_bad_inputs_are_one_error_line_and_exit_2(self):
        data_file = Path(self.tmp.name) / "data.json"
        data_file.write_text(json.dumps(self.api_data()), encoding="utf-8")
        cases = [
            ["--facts", str(self.facts), "--data", str(data_file), "--repo", "other=/no/such/folder"],
            ["--facts", str(self.facts), "--data", str(data_file), "--repo", "nonsense"],
            ["--facts", str(Path(self.tmp.name) / "missing.toml"), "--data", str(data_file)],
            ["--facts", str(self.facts), "--data", str(Path(self.tmp.name) / "missing.json")],
        ]
        for argv in cases:
            with self.subTest(argv=argv[-1]):
                code, text = self.run_main(argv)
                self.assertEqual(code, 2, text)
                self.assertIn("AUDIT ERROR:", text)
                self.assertNotIn("Traceback", text)


class PathSafetyTests(unittest.TestCase):
    """drift.py on a full local checkout with a path limit: never reads or names anything outside."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.repo = base / "mem"
        (self.repo / "framework" / "docs").mkdir(parents=True)
        (self.repo / "framework" / "README.md").write_text("framework readme\n", encoding="utf-8")
        (self.repo / "data" / "sub").mkdir(parents=True)
        (self.repo / "data" / SECRET_NAME).write_text(SECRET + "\n", encoding="utf-8")
        (self.repo / "data" / "sub" / ("inner-" + SECRET_NAME)).write_text(SECRET)
        (self.repo / "framework" / "leak.md").symlink_to(self.repo / "data" / SECRET_NAME)
        (self.repo / "framework" / "leakdir").symlink_to(self.repo / "data")
        self.doc = base / "doc"
        (self.doc / "chapters").mkdir(parents=True)
        self.data = {"verified_repo": "here", "denylist": ["zz-unused-term"], "allowed_paths": {"mem": "framework"},
                     "repos": {"mem": str(self.repo)}}

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, path: str, check: str = "grep", extra: str = "pattern = 'TOPSECRET'\n") -> tuple[int, str]:
        facts = self.doc / "facts.toml"
        facts.write_text(f'[[fact]]\nid = "x"\nclaim = "c"\nrepo = "mem"\npath = "{path}"\ncheck = "{check}"\n'
                         + extra, encoding="utf-8")
        (self.doc / "chapters" / "00.md").write_text("<!-- fact:x -->", encoding="utf-8")
        data_file = Path(self.tmp.name) / "data.json"
        data_file.write_text(json.dumps(self.data), encoding="utf-8")
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = drift.main(["--facts", str(facts), "--data", str(data_file)])
        return code, buf.getvalue()

    def test_every_escape_fails_closed_without_leaking(self):
        cases = [
            ("framework/../data/" + SECRET_NAME, "grep", "pattern = 'TOPSECRET'\n"),
            ("framework/./../data/" + SECRET_NAME, "grep", "pattern = 'TOPSECRET'\n"),
            ("framework/leak.md", "grep", "pattern = 'TOPSECRET'\n"),
            ("framework/leakdir", "list-equal", 'kind = "files"\nexpected = []\n'),
            ("framework/leakdir/" + SECRET_NAME, "exists", ""),
            ("Framework/README.md", "exists", ""),
            ("data/" + SECRET_NAME, "exists", ""),
            ("data", "list-equal", 'kind = "files"\nexpected = []\n'),
            ("framework/", "exists", ""),
            ("/etc/hostname", "exists", ""),
        ]
        for path, check, extra in cases:
            with self.subTest(path=path):
                code, text = self.check(path, check, extra)
                self.assertEqual(code, 2, text)
                self.assertIn("CONFIG ERROR", text)
                self.assertNotIn(SECRET, text)
                self.assertNotIn("inner-", text)
                self.assertNotIn("Traceback", text)

    def test_listing_skips_links_inside_the_allowed_area(self):
        code, text = self.check("framework", "list-equal", 'kind = "dirs"\nexpected = ["docs"]\n')
        self.assertEqual(code, 0, text)  # the linked directory is not listed, let alone followed

    def test_allowed_paths_still_work(self):
        code, text = self.check("framework/README.md", "grep", "pattern = 'framework readme'\n")
        self.assertEqual(code, 0, text)

    def test_rehash_refuses_an_escape_and_writes_nothing(self):
        self.check("framework/leakdir", "list-equal", 'kind = "files"\nexpected = []\n')
        facts = self.doc / "facts.toml"
        before = facts.read_text()
        data_file = Path(self.tmp.name) / "data.json"
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = drift.main(["--facts", str(facts), "--data", str(data_file), "--rehash", "x"])
        self.assertEqual(code, 2)
        self.assertEqual(facts.read_text(), before)
        self.assertNotIn(SECRET_NAME, buf.getvalue())


class RenderTests(unittest.TestCase):
    def test_check_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)
            out = src / "out"
            out.mkdir()
            d2 = src / "a.d2"
            d2.write_text("a -> b\n", encoding="utf-8")
            theme = src / "_theme.d2"
            theme.write_text("classes: {x: {style.fill: red}}\n", encoding="utf-8")
            sha = render.source_sha(d2, render.shared_files(src))
            body = "<svg/>\n"
            (out / "a.svg").write_text(render.HEADER.format(sha, render.body_sha(body)) + "\n" + body,
                                       encoding="utf-8")
            self.assertEqual(render.check_stale(src, out), [])
            # A hand edit of the body is caught even though the source is unchanged.
            (out / "a.svg").write_text(render.HEADER.format(sha, render.body_sha(body)) + "\n<svg><g/></svg>\n",
                                       encoding="utf-8")
            self.assertTrue(render.check_stale(src, out)[0].startswith("EDITED a"))
            # An old header without the body hash is stale.
            (out / "a.svg").write_text(f"<!-- arch-doc source-sha256: {sha} -->\n" + body, encoding="utf-8")
            self.assertIn("no source-sha256 and body-sha256 header", render.check_stale(src, out)[0])
            (out / "a.svg").write_text(render.HEADER.format(sha, render.body_sha(body)) + "\n" + body,
                                       encoding="utf-8")
            # The shared theme is part of every diagram's source hash.
            theme.write_text("classes: {x: {style.fill: blue}}\n", encoding="utf-8")
            self.assertTrue(render.check_stale(src, out)[0].startswith("STALE a"))
            theme.write_text("classes: {x: {style.fill: red}}\n", encoding="utf-8")
            self.assertEqual(render.check_stale(src, out), [])
            d2.write_text("a -> c\n", encoding="utf-8")
            self.assertTrue(render.check_stale(src, out)[0].startswith("STALE a"))
            (src / "b.d2").write_text("x\n", encoding="utf-8")
            (out / "orphan.svg").write_text("<svg/>", encoding="utf-8")
            (out / "_theme.svg").write_text("<svg/>", encoding="utf-8")
            joined = " ".join(render.check_stale(src, out))
            self.assertIn("STALE b", joined)
            self.assertIn("ORPHAN orphan.svg", joined)
            self.assertIn("ORPHAN _theme.svg", joined)  # shared files are never diagrams
            # A leftover Mermaid source is not a diagram any more: its SVG is an orphan.
            (src / "old.mmd").write_text("flowchart LR\n", encoding="utf-8")
            (out / "old.svg").write_text("<svg/>", encoding="utf-8")
            self.assertIn("ORPHAN old.svg", " ".join(render.check_stale(src, out)))

    def test_render_settings_are_part_of_the_source_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            d2 = Path(tmp) / "a.d2"
            d2.write_text("a -> b\n", encoding="utf-8")
            before = render.source_sha(d2, [])
            with mock.patch.dict(render.RENDER_OPTIONS, {"sketch": False}):
                self.assertNotEqual(render.source_sha(d2, []), before)
            self.assertEqual(render.source_sha(d2, []), before)
        self.assertIs(render.RENDER_OPTIONS["sketch"], True)
        self.assertEqual(render.RENDER_OPTIONS["layout"], "elk")

    # A trimmed D2 sketch render: embedded fonts, a hashed id and marker ids, base64 class names,
    # an overlay filled through a CSS url(), D2's own background and a version attribute.
    D2_RAW = (
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        'data-d2-version="v0.7.0-HEAD" preserveAspectRatio="xMinYMin meet" viewBox="0 0 200 100">'
        '<svg class="d2-123456789 d2-svg" width="200" height="100" viewBox="-5 -5 200 100">'
        '<rect x="-5" y="-5" width="200" height="100" rx="0" fill="#FFFFFF" class=" fill-N7" stroke-width="0" />'
        '<style type="text/css"><![CDATA[\n.d2-123456789 .text {\n\tfont-family: "d2-123456789-font-regular";\n}\n'
        '@font-face {\n\tfont-family: d2-123456789-font-regular;\n\tsrc: url("data:application/font-woff;base64,d09GRg==");\n}\n'
        '.sketch-overlay-bright {\n\tfill: url(#streaks-bright-d2-123456789);\n\tmix-blend-mode: darken;\n}]]></style>'
        '<style type="text/css"><![CDATA[.shape {\n  shape-rendering: geometricPrecision;\n  stroke-linejoin: round;\n}\n'
        '.d2-123456789 .fill-N1{fill:#1D2126;}\n.d2-123456789 .fill-B9{fill:#000000;}\n'
        '@media screen and (prefers-color-scheme:dark){.d2-123456789 .fill-N1{fill:#eeeeee;}}]]></style>'
        '<defs><pattern id="streaks-bright-d2-123456789" x="0" y="0" width="100" height="100" patternUnits="userSpaceOnUse">'
        '<path fill="rgba(0, 0, 0, 0.1)" d="M0 0L10 10" /></pattern>'
        '<marker id="mk-d2-123456789-3488378134" markerWidth="10" markerHeight="12" refX="7" refY="6" '
        'viewBox="0 0 10 12" orient="auto" markerUnits="userSpaceOnUse"><polygon points="0,0 10,6 0,12" fill="#555C66" /></marker></defs>'
        '<g class="YQ== owner"><g class="shape"><path d="M1 1L50 1L50 40Z" fill="#F6E3BF" class="shape" />'
        '<rect width="49" height="39" class=" sketch-overlay-bright" /></g>'
        '<text x="25" y="20" fill="#1D2126" class="text fill-N1" style="text-anchor:middle;font-size:20px">Owner</text></g>'
        '<path d="M50 20L150 20" marker-end="url(#mk-d2-123456789-3488378134)" mask="url(#d2-123456789)" />'
        '<mask id="d2-123456789" maskUnits="userSpaceOnUse" x="-5" y="-5" width="200" height="100">'
        '<rect x="-5" y="-5" width="200" height="100" fill="white"></rect></mask></svg></svg>'
    )

    def test_postprocess_makes_d2_output_plain_and_repeatable(self):
        out = render.postprocess(self.D2_RAW, "pub-x")
        self.assertEqual(out, render.postprocess(self.D2_RAW, "pub-x"))
        self.assertNotIn("d2-123456789", out)
        self.assertNotIn("3488378134", out)              # marker ids are numbered, not hashed
        self.assertIn('id="mk-d-pub-x-1"', out)
        self.assertIn('marker-end="url(#mk-d-pub-x-1)"', out)
        self.assertIn('mask="url(#mask-d-pub-x)"', out)   # never the outer <svg>'s own id
        self.assertIn('<mask id="mask-d-pub-x"', out)
        self.assertEqual(len(re.findall(r'id="d-pub-x"', out)), 1)
        self.assertRegex(out, r'^<svg id="d-pub-x" ')
        self.assertNotIn("data-d2-version", out)
        self.assertNotIn("@font-face", out)              # embedded fonts go
        self.assertNotIn("data:", out)
        self.assertNotIn("@media", out)
        self.assertNotIn("font-regular", out)
        self.assertIn("font-family:" + render.FONT_STACK, out)
        self.assertNotIn("fill-B9", out)                  # a rule no element uses
        self.assertNotIn("YQ==", out)                     # D2's base64 class names
        self.assertIn('fill="url(#streaks-bright-d-pub-x)"', out)  # overlay fill moved to an attribute
        self.assertNotIn("url(#streaks", out.split("<style>")[1].split("</style>")[0])
        self.assertNotIn('class=" fill-N7"', out)         # D2's background; the sanitiser adds its own
        self.assertNotIn("#F6E3BF", out)
        self.assertIn('fill="#f6e3bf"', out)
        self.assertEqual(out.count("<style>"), 1)
        cleaned = ss.clean_text(out, DENY)
        self.assertEqual(ss.check_text(cleaned, DENY), [])
        # The raw D2 output itself never passes: embedded fonts and the data: URL are refused.
        raw_problems = " ".join(ss.check_text(self.D2_RAW, DENY))
        self.assertIn("@font-face", raw_problems)
        self.assertIn("url() that is not url(#id)", raw_problems)

    def test_postprocessed_d2_inlines_into_the_report(self):
        cleaned = ss.clean_text(render.postprocess(self.D2_RAW, "pub-x"), DENY)
        markup, css = report.inline_svg(cleaned, "fig-pub-x", "A figure")
        self.assertIn('fill="url(#streaks-bright-d-pub-x)"', markup)
        for rule in (r for r in css.split("\n") if r):
            self.assertTrue(rule.startswith("#fig-pub-x"), rule)
        self.assertIn("var(--ink)", css)
        self.assertNotIn("url(", css)

    def test_theme_file_uses_only_report_palette_colours(self):
        theme = HERE.parents[2] / "docs" / "architecture" / "diagrams" / render.THEME
        if not theme.exists():
            self.skipTest("no theme in this checkout")
        colours = {c.lower() for c in re.findall(r"#[0-9A-Fa-f]{6}\b", theme.read_text(encoding="utf-8"))}
        self.assertTrue(colours)
        self.assertEqual(colours - set(report.PALETTE), set())


class ReadingMinutesTests(unittest.TestCase):
    """build.reading_minutes: Notes' rule, "about the visible words / 230", whole minutes 1..240."""

    def test_mirrors_the_notes_rule(self):
        self.assertEqual(build.WORDS_PER_MINUTE, 230)
        self.assertEqual(build.READING_MAX, 240)
        for words, minutes in ((230, 1), (460, 2), (2530, 11), (2300, 10), (10_200, 44)):
            with self.subTest(words=words):
                self.assertEqual(build.reading_minutes("word " * words), minutes)
                self.assertEqual(minutes, max(1, min(240, round(words / 230))))
        # Rounded to the nearest minute, not truncated: 300 words is 1.3, 400 words is 1.7.
        self.assertEqual(build.reading_minutes("w " * 300), 1)
        self.assertEqual(build.reading_minutes("w " * 400), 2)
        # Words are runs of letters or digits (an apostrophe or a decimal point joins them);
        # punctuation alone is not a word: "don't", "stop", "1.5", "times" are 4 words.
        self.assertEqual(build.reading_minutes("don't stop -- 1.5 times! " * 230), 4)

    def test_one_minute_floor(self):
        for text in ("", "   \n", "one", "a few words only", "# heading"):
            with self.subTest(text=text):
                self.assertEqual(build.reading_minutes(text), 1)

    def test_240_minute_cap(self):
        self.assertEqual(build.reading_minutes("word " * (230 * 300)), 240)
        self.assertEqual(build.reading_minutes("word " * (230 * 240)), 240)

    def test_meta_line_refuses_what_notes_refuses(self):
        self.assertEqual(build.reading_minutes_line(1), "reading_minutes = 1")
        self.assertEqual(build.reading_minutes_line(240), "reading_minutes = 240")
        for bad in (0, -1, 241, 11.0, "11", True, None):
            with self.subTest(bad=bad):
                with self.assertRaises(build.BuildError):
                    build.reading_minutes_line(bad)

    def test_a_forced_bad_value_fails_the_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "doc"
            (doc / "public").mkdir(parents=True)
            (doc / "diagrams" / "out").mkdir(parents=True)
            (doc / "public" / "post.md").write_text("# T\n\nText.\n", encoding="utf-8")
            data = {"author": "A", "denylist": ["zz-unused-term"], "public": {"title": "T", "summary": "S", "tags": ["x"]}}
            with mock.patch.object(build, "reading_minutes", return_value=0):
                with self.assertRaises(build.BuildError):
                    build.build_public(doc, Path(tmp) / "out", data, "2026-01-02")
            with mock.patch.object(build, "reading_minutes", return_value=241):
                with self.assertRaises(build.BuildError):
                    build.build_public(doc, Path(tmp) / "out", data, "2026-01-02")


    def test_a_forced_bad_value_fails_the_internal_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "doc"
            (doc / "chapters").mkdir(parents=True)
            (doc / "diagrams" / "out").mkdir(parents=True)
            (doc / "README.md").write_text("# T\n\nIntro.\n\n<!-- arch-doc:end-intro -->\n", encoding="utf-8")
            (doc / "chapters" / "00-a.md").write_text("# A\n\nText.\n", encoding="utf-8")
            data = {"title": "T", "summary": "S", "tags": ["x"], "author": "A", "denylist": []}
            for bad in (0, 241, True, 1.5):
                with self.subTest(bad=bad), mock.patch.object(build, "reading_minutes", return_value=bad):
                    with self.assertRaises(build.BuildError):
                        build.build(doc, Path(tmp) / "out", data, "abc1234", "2026-01-02", root=Path(tmp))
            # The same fixture builds when the value is good (so the failures above are the value).
            self.assertEqual(build.build(doc, Path(tmp) / "out", data, "abc1234", "2026-01-02", root=Path(tmp)), [])


class PageHardeningTests(unittest.TestCase):
    """Ids, #references, SVG <style> content and url() attributes on the finished page."""

    def page(self, body: str) -> str:
        return report.page(title="T", summary="S", kicker="K", byline="B", body=body,
                           toc=[("intro", "Intro")], footer="F")

    FIG_A = ('<svg id="fig-a"><defs><marker id="fig-a-m"><path d="M0 0"/></marker>'
             '<mask id="fig-a-k"><rect/></mask></defs>'
             '<path marker-end="url(#fig-a-m)" mask="url(#fig-a-k)"/><use href="#fig-a-m"/></svg>')
    FIG_B = '<svg id="fig-b"><defs><marker id="fig-b-m"><path d="M0 0"/></marker></defs><path marker-end="url(#fig-b-m)"/></svg>'

    def test_unique_ids_and_local_references_pass(self):
        page = self.page('<h2 id="intro">Intro</h2>' + self.FIG_A + self.FIG_B)
        self.assertEqual(report.report_problems(page), [])

    def test_duplicated_id_fails(self):
        dup = self.FIG_B.replace('id="fig-b-m"', 'id="fig-a-m"').replace("url(#fig-b-m)", "url(#fig-a-m)")
        found = report.report_problems(self.page('<h2 id="intro">Intro</h2>' + self.FIG_A + dup))
        self.assertIn("duplicate id: fig-a-m", found)
        found = report.report_problems(self.page('<h2 id="intro">Intro</h2><p id="intro">x</p>'))
        self.assertIn("duplicate id: intro", found)

    def test_cross_figure_reference_fails(self):
        cross = self.FIG_B.replace('marker-end="url(#fig-b-m)"', 'marker-end="url(#fig-a-m)"')
        found = report.report_problems(self.page('<h2 id="intro">Intro</h2>' + self.FIG_A + cross))
        self.assertIn("reference outside its own figure: url(#fig-a-m)", found)
        href = self.FIG_B.replace("</svg>", '<use href="#fig-a-k"/></svg>')
        found = report.report_problems(self.page('<h2 id="intro">Intro</h2>' + self.FIG_A + href))
        self.assertIn("reference outside its own figure: href=#fig-a-k", found)
        # From the article into a figure, and to an id that does not exist.
        found = report.report_problems(self.page('<h2 id="intro">Intro</h2><p><a href="#fig-a-m">x</a></p>' + self.FIG_A))
        self.assertIn("reference outside its own figure: href=#fig-a-m", found)
        self.assertIn("reference to a missing id: href=#intro", report.report_problems(self.page("<p>x</p>")))

    def test_style_url_references_resolve_inside_their_own_figure(self):
        def styled(css):
            return self.FIG_B.replace("<defs>", f"<style>path{{marker-end:{css}}}</style><defs>")
        ok = report.report_problems(self.page('<h2 id="intro">Intro</h2>' + self.FIG_A + styled("url(#fig-b-m)")))
        self.assertEqual(ok, [])
        found = report.report_problems(self.page('<h2 id="intro">Intro</h2>' + self.FIG_A + styled("url(#fig-a-m)")))
        self.assertIn("reference outside its own figure: url(#fig-a-m) in <style>", found)
        found = report.report_problems(self.page('<h2 id="intro">Intro</h2>' + self.FIG_A + styled("url('#nope')")))
        self.assertIn("reference to a missing id: url(#nope) in <style>", found)

    def test_svg_style_escapes_and_character_references_fail(self):
        for css, want in (("p{fill:\\75 rl(x)}", "CSS escape"), ("p{fill:&#117;rl(x)}", "character reference"),
                          ("p{fill:&lpar;x}", "character reference"), ("p{fill:&amp}", "character reference")):
            with self.subTest(css=css):
                page = self.page(f'<h2 id="intro">I</h2><svg id="fig-s"><style>{css}</style></svg>')
                self.assertTrue(any(want in p for p in report.report_problems(page)), report.report_problems(page))
        # The page's own head <style> is not an SVG <style>: still clean.
        self.assertEqual(report.svg_problems(self.page("<p>x</p>")), [])

    def test_background_and_url_attributes(self):
        for bad, want in (('<svg id="fig-s" background="x"></svg>', "background="),
                          ('<p background="x">y</p>', "background="),
                          ('<svg id="fig-s"><path fill="url(x.svg#a)"/></svg>', "fill="),
                          ('<svg id="fig-s"><path stroke="url(#a) red"/></svg>', "stroke="),
                          ('<svg id="fig-s"><g filter="url( data:x)"/></svg>', "filter="),
                          ('<svg id="fig-s"><g mask="url(&#35;a)"/></svg>', None),
                          ('<svg id="fig-s"><g clip-path="URL(other#a)"/></svg>', "clip-path=")):
            with self.subTest(bad=bad):
                found = report.svg_problems(self.page(bad))
                if want:
                    self.assertTrue(any(want in p for p in found), found)
        ok = '<svg id="fig-s"><g fill="url(#g)" stroke="url(\'#g\')" clip-path="url( #g )"/></svg>'
        self.assertEqual(report.svg_problems(self.page(ok)), [])

    def test_page_style_url_refs_must_stay_page_level(self):
        css = "<style>p{fill:url(#%s)}</style>"
        fig = '<svg id="fig-s"><rect id="fig-s-r"/></svg>'
        pl = '<p id="intro">x</p><p id="grad">x</p>'
        self.assertEqual(report.id_problems(self.page(pl + css % "grad")), [])
        for tgt, body in (("fig-s-r", fig), ("nope", pl)):
            with self.subTest(target=tgt):
                found = report.id_problems(self.page(body + css % tgt))
                self.assertTrue(found, found)

    def test_css_escaped_url_in_presentation_attributes_fails(self):
        # Presentation attributes are parsed as CSS: u\72l( and \75rl( decode to url(.
        for bad, want in (('<svg id="fig-s"><path fill="u\\72l(https://evil.example/a#b)"/></svg>', "fill="),
                          ('<svg id="fig-s"><path stroke="\\75rl(https://evil.example/a#b)"/></svg>', "stroke="),
                          ('<svg id="fig-s"><g filter="\\55 RL(//evil.example/f#x)"/></svg>', "filter="),
                          ('<svg id="fig-s"><g mask="u\\rl(#a)"/></svg>', "mask="),
                          ('<svg id="fig-s"><g marker-mid="url(\\23 a)"/></svg>', "marker-mid="),
                          ('<svg id="fig-s"><g font-family="a\\62 c"/></svg>', "font-family="),
                          ('<svg id="fig-s"><path fill="URL(https://evil.example/a#b)"/></svg>', "fill="),
                          ('<svg id="fig-s"><g cursor="url(https://evil.example/c.cur), auto"/></svg>', "cursor="),
                          ('<svg id="fig-s"><g cursor="u\\72l(https://evil.example/c.cur)"/></svg>', "cursor="),
                          ('<svg id="fig-s"><g data-x="URL(https://evil.example/c)"/></svg>', "data-x=")):
            with self.subTest(bad=bad):
                found = report.svg_problems(self.page(bad))
                self.assertTrue(any(want in p for p in found), found)
        self.assertTrue(any("CSS escape" in p for p in report.svg_problems(
            self.page('<svg id="fig-s"><path fill="u\\72l(#a)"/></svg>'))))
        # Fullwidth \uff55rl( is not decoded by CSS (inert, never a url() function), yet still refused.
        found = report.svg_problems(self.page('<svg id="fig-s"><path fill="\uff55rl(https://evil.example/a#b)"/></svg>'))
        self.assertEqual(found, [])  # no ASCII url(: nothing loads; CSS drops the invalid value
        self.assertEqual(report.css_unescape("\uff55rl(x)"), "\uff55rl(x)")
        found = report.svg_problems(self.page('<svg id="fig-s"><path fill="\uff55rl(https://evil.example/a#b) url(x)"/></svg>'))
        self.assertTrue(any("fill=" in p for p in found), found)
        ok = '<svg id="fig-s"><path fill="url(#g)" cursor="url(#g)" marker-end="URL(#g)"/></svg>'
        self.assertEqual(report.svg_problems(self.page(ok)), [])

    def test_head_style_url_references_must_exist_on_the_page(self):
        head = lambda pg, css: pg.replace("</style>", css + "</style>", 1)
        page = self.page('<h2 id="intro">Intro</h2>' + self.FIG_A)
        self.assertIn("reference to a missing id: url(#missing) in <style>",
                      report.report_problems(head(page, "p{fill:url(#missing)}")))
        self.assertIn("reference to a missing id: url(#missing) in <style>",
                      report.report_problems(head(page, "p{fill:url(\\23 missing)}")))
        self.assertEqual(report.report_problems(head(page, "p{fill:url(#intro)}")), [])
        self.assertIn("reference outside its own figure: url(#fig-a-m) in <style>",
                      report.report_problems(head(page, "p{fill:url('#fig-a-m')}")))


class FigureCssCombinatorTests(unittest.TestCase):
    def test_sibling_combinators_are_refused(self):
        for css in ("p + q{fill:red}", "p~q{fill:red}", "#fig-x ~ p{fill:red}", "#fig-x+p{fill:red}",
                    '[class~="a"]{fill:red}'):
            with self.subTest(css=css):
                with self.assertRaises(report.ReportError):
                    report.scope_css(css, "fig-x")
        self.assertEqual(report.scope_css("p > q{fill:red}", "fig-x"), "#fig-x p > q{fill:red}")


class JoinedNameLintTests(unittest.TestCase):
    def test_joined_forms_of_forbidden_names_are_refused(self):
        lint = privacy.public_lint
        kw = {"words_exact": ["harness"], "allowed_exact": ["agent harness"]}
        for text in ("harness-repo", "harness_repo", "x.harness", "my_harness", "agent-harness",
                     "agent harness_x", "agent harness-repo", "x.agent harness", "agent harness.x"):
            with self.subTest(text=text):
                self.assertIn("forbidden word: harness", lint(text, **kw))
        for text in ("the agent harness", "the agent harness.", "an agent harness, then", "(agent harness)"):
            with self.subTest(text=text):
                self.assertEqual(lint(text, **kw), [])
        self.assertIn("forbidden word: nickbot", lint("the nickbot_x job", ["nickbot"]))
        self.assertEqual(lint("MyRepo", words_exact=["myrepo"], allowed_exact=["MyRepo"]), [])
        self.assertTrue(lint("MyRepo-app", words_exact=["myrepo"], allowed_exact=["MyRepo"]))


class FrameworkIsGenericTests(unittest.TestCase):
    """Framework first: no denylisted (owner-specific) term may appear in the tool's own files."""

    def test_no_data_in_framework_files(self):
        data_file = HERE.parents[2] / "config" / "arch-doc.data.json"
        if not data_file.exists():
            self.skipTest("no data file in this checkout")
        data = privacy.load_data(data_file)
        terms = [t.lower() for t in data["denylist"]]
        for f in HERE.parent.rglob("*"):
            if f.is_file() and "node_modules" not in f.parts and f.suffix in {".py", ".md", ".json"} \
                    and f.name != "package-lock.json":
                text = f.read_text(encoding="utf-8").lower()
                hits = [t for t in terms if t in text]
                self.assertEqual(hits, [], f"{f.name} names data-side terms")


if __name__ == "__main__":
    unittest.main()
