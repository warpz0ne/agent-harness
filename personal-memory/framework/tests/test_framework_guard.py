"""Guard: no framework file may contain a name or value from the data layer (rule 10 of AGENTS-BASE.md).

The private tokens are built at test time from the configured data directory by tools/privacy_tokens.py (shared
with tools/export_framework.py) and are never stored in the framework: names (node labels and aliases, the
family file's capitalised words, the config's "private_tokens_extra"), full dates (family file, person nodes'
attrs) and amounts (fact-store texts). See that module for the exact rules and the tiny amount allow-list.
Root files listed in the config's "generic_root_files" (thin pointer files) get the same token scan.
Every text file under the framework directory is scanned, and (outside tests/, whose job is to hold
identifier-shaped synthetic fixtures) also with graphlib.scan_forbidden. A failure names file:line and the token.

With an empty or absent data directory (a standalone framework checkout), or with the framework's own template
data set configured as the data directory, the token part skips.
Run: python3 -m unittest discover -s framework/tests
"""
import json, os, re, sys, unittest
FRAMEWORK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, FRAMEWORK)
import tools.config as config
import tools.graphlib as g
import tools.privacy_tokens as pt
from tools.privacy_tokens import STOP, private_tokens

TEXT_EXT = {".py", ".md", ".json", ".jsonl", ".txt", ".toml", ".cfg", ".ini", ".yml", ".yaml", ".sh", ""}

def framework_files():
    for d, dirs, names in os.walk(FRAMEWORK):
        dirs[:] = sorted(x for x in dirs if x != "__pycache__" and not x.startswith("."))
        for n in sorted(names):
            if os.path.splitext(n)[1].lower() in TEXT_EXT and not n.startswith("."):
                yield os.path.join(d, n)

def lines_of(path):
    try:
        with open(path, encoding="utf-8") as f: return f.read().split("\n")
    except UnicodeDecodeError:
        return []

def token_hits(cfg, toks):
    """[file:line hit] for every private token in a framework file or a generic root file. Shared with test_templates."""
    sc, hits = pt.Scanner(toks), []
    for p in framework_files():
        rel = os.path.relpath(p, FRAMEWORK)
        hits += [f"{rel}:{i}: private {k} {m!r}" for i, k, m in sc.scan_text("\n".join(lines_of(p)))]
    for rel in cfg.get("generic_root_files") or []:              # root pointer files the config says must stay generic too
        p = os.path.join(config.root(), rel)
        if not os.path.isfile(p): hits.append(f"{rel}: listed in generic_root_files but missing"); continue
        hits += [f"{rel}:{i}: private {k} {m!r}" for i, k, m in sc.scan_text("\n".join(lines_of(p)))]
    return hits

class Guard(unittest.TestCase):
    def test_no_private_token_in_framework(self):
        cfg = config.load_config()
        if not pt.real_data(cfg): self.skipTest("no private data directory configured: no private tokens to check")
        toks = pt.build(cfg)
        # A data directory copied from templates/data rightly yields no names, so the sanity check is that the
        # token sources the config names were found at all (a wrong "files" mapping would read nothing).
        self.assertTrue(any(os.path.isfile(config.path(k, cfg)) for k in ("nodes", "family", "facts")),
                        "data directory has files but none of the token sources (nodes, family, facts); check the config")
        hits = token_hits(cfg, toks)
        counts = {k: len(v) for k, v in toks.items()}
        self.assertEqual(hits, [], "\n".join(hits[:40]) + f"\n({len(hits)} hits; tokens {counts})")

    def test_no_forbidden_identifier_in_framework(self):
        """Same identifier scan the graph files get. tests/ is exempt: synthetic identifier-shaped fixtures live there."""
        hits = []
        for p in framework_files():
            rel = os.path.relpath(p, FRAMEWORK)
            if rel.split(os.sep)[0] == "tests": continue
            for i, line in enumerate(lines_of(p), 1):
                for label, m in g.scan_forbidden(pt.mask_action_pins(rel, line)):  # workflow templates' action pins only
                    if (label, m) not in ALLOWED_SHAPES: hits.append(f"{rel}:{i}: forbidden identifier ({label}): {m[:40]!r}")
        self.assertEqual(hits, [], "\n".join(hits[:40]))

    def test_only_workflow_template_action_pins_are_masked(self):
        sha = "11bd71901bbe5b1630ceea73d27597364c9af683"
        wf = os.path.join("templates", "workflows", "x.yml")
        for line in (f"      - uses: actions/checkout@{sha} # v4.2.2", f"    uses: some-org/some.action@{sha}"):
            self.assertEqual(g.scan_forbidden(pt.mask_action_pins(wf, line)), [], line)
        for rel, line in ((wf, f"      run: echo {sha}"),                        # not a uses: line
                          (wf, f"      - uses: actions/checkout@{sha} {sha}"),  # more than the pin on the line
                          (wf, f"      - uses: actions/checkout@{sha}9"),       # not exactly 40 hex
                          (wf, f"      - uses: actions/checkout@{sha}  key: {sha}"),
                          (os.path.join("templates", "workflows", "x.md"), f"- uses: actions/checkout@{sha}"),
                          (os.path.join("docs", "x.yml"), f"- uses: actions/checkout@{sha}"),
                          (os.path.join("tools", "templates", "workflows", "x.yml"), f"- uses: a/b@{sha}")):
            self.assertNotEqual(g.scan_forbidden(pt.mask_action_pins(rel, line)), [], (rel, line))

    def test_stop_list_is_generic(self):
        """The stop-list may only hold lowercase dictionary-style words; a private name can never be added to it unnoticed
        because the config's extra tokens always win over it."""
        self.assertTrue(all(re.fullmatch(r"[a-z]+", w) for w in STOP))
        cfg = config.load_config()
        extra = {str(x).lower() for x in (cfg.get("private_tokens_extra") or [])}
        self.assertEqual(sorted(extra & STOP), [], "a configured private token is in the generic stop-list")

    def test_token_builder_on_synthetic_data(self):
        """The builder itself, on an invented data directory: names are found, generic words are not."""
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(os.path.join(t, "store", "graph"))
            with open(os.path.join(t, "store", "graph", "NODES.jsonl"), "w") as f:
                f.write(json.dumps({"id": "per-test-person", "type": "person", "label": "Zebulon Quince", "aliases": ["Zeb Q"],
                                    "attrs": {"born": "1961-04-09", "note": "moved on Mar 2, 1999"}}) + "\n")
                f.write(json.dumps({"id": "org-test-insurer", "type": "organisation", "label": "Quillfeather Life Insurance Company"}) + "\n")
                f.write(json.dumps({"id": "skl-test", "type": "skill", "label": "Xylophone diploma"}) + "\n")
                f.write(json.dumps({"id": "ast-test", "type": "asset", "label": "Two flats being bought in Ravenmoor"}) + "\n")
                f.write(json.dumps({"id": "prj-test", "type": "project", "label": "glimmerdash"}) + "\n")
                f.write(json.dumps({"id": "prj-test-two", "type": "project", "label": "zWendrix listing"}) + "\n")
            with open(os.path.join(t, "store", "FAMILY.md"), "w") as f: f.write("- Spouse Marigold (born 14 February 1963); child Thaddeus lives at home.\n")
            with open(os.path.join(t, "store", "FACTS.jsonl"), "w") as f:
                f.write(json.dumps({"id": "pm-000000000000", "text": "Premium $12,345 a year; 3,875 shares; EUR 10,000 cover; "
                                    "fee $950; 4,321 USD refund; in 2024 about 77777 steps."}) + "\n")
            cfg = json.loads(json.dumps(config.DEFAULTS)); cfg["data_dir"] = "store"; cfg["private_tokens_extra"] = ["Hub Name"]
            old = os.environ.get("MEMORY_ROOT"); os.environ["MEMORY_ROOT"] = t
            try: toks, src = private_tokens(cfg); dates, amounts = pt.date_tokens(cfg), pt.amount_tokens(cfg)
            finally:
                if old is None: os.environ.pop("MEMORY_ROOT", None)
                else: os.environ["MEMORY_ROOT"] = old
        self.assertEqual(toks, {"zebulon", "quince", "quillfeather", "ravenmoor", "glimmerdash", "zwendrix",
                                "marigold", "thaddeus", "hub name"})
        self.assertEqual(sum(src.values()), len(toks))
        self.assertEqual(dates, {"1961-04-09", "1999-03-02", "1963-02-14"})
        self.assertEqual(amounts, {"12345", "3875", "4321"})        # 10,000 is allow-listed; $950 has 3 digits; 77777 is bare
        sc = pt.Scanner({"names": toks, "dates": dates, "amounts": amounts})
        found = sc.scan_text("Zebulon paid 12345 on April 9, 1961.\nA year 3875 is not written; 3,875 is. 9 Apr 1961 again.\n"
                             "Nothing here: 2026-01-15, $7,250,000, 10,000.")
        self.assertEqual(found, [(1, "name", "Zebulon"), (1, "date", "April 9, 1961"), (1, "amount", "12345"),
                                 (2, "date", "9 Apr 1961"), (2, "amount", "3,875")])

    def test_numeric_date_forms(self):
        """Each known date is found in every numeric form; other dates and non-dates are not (invented dates)."""
        sc = pt.Scanner({"dates": {"1961-04-09", "1963-02-14"}})
        text = ("04/09/1961\n09/04/1961\n1961/04/09\n09.04.1961\n19610409\n02/14/1963\n14/02/1963\n14.02.1963\n"
                "1963/2/14\n4/9/1961\n05/09/1961 19610410 1.2.1961 v19610409x 12/31/1961 196104090")
        self.assertEqual(sc.scan_text(text), [(1, "date", "04/09/1961"), (2, "date", "09/04/1961"), (3, "date", "1961/04/09"),
                                              (4, "date", "09.04.1961"), (5, "date", "19610409"), (6, "date", "02/14/1963"),
                                              (7, "date", "14/02/1963"), (8, "date", "14.02.1963"), (9, "date", "1963/2/14"),
                                              (10, "date", "4/9/1961"), (11, "date", "19610409")])   # glued to letters too
        self.assertEqual(pt.dates_in("on 02/14/1963"), [])      # token building reads written-out and ISO forms only
        self.assertEqual(pt.dates_in("on 02/14/1963", numeric=True), [("1963-02-14", "02/14/1963")])

    def test_glued_names(self):
        """camelCase / PascalCase runs are split and attached digits stripped before names are compared (invented name)."""
        sc = pt.Scanner({"names": {"zebulon", "quince", "quillfeather"}})
        found = sc.scan_text("ZebulonQuince\nzebulon42 and 7Quince\nmyQuillfeatherClient2\nXMLZebulonParser\n"
                             "Zebulon\nzebulonquince quinces Quincey")
        self.assertEqual(found, [(1, "name", "Zebulon"), (1, "name", "Quince"), (2, "name", "zebulon"),
                                 (2, "name", "Quince"), (3, "name", "Quillfeather"), (4, "name", "Zebulon"),
                                 (5, "name", "Zebulon")])

# Identifier-shaped strings that are part of the framework's own vocabulary, not anyone's identifiers.
ALLOWED_SHAPES = set()

if __name__ == "__main__":
    unittest.main()
