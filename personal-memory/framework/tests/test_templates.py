"""The template data set (templates/data/) is valid, generic, and covers every file of the configured data directory.

templates/data/ mirrors the layout of a data directory with one synthetic record per JSONL file and a skeleton per
Markdown file. These tests check that it passes the same validators as real data, and that every file of the
configured data directory has a template counterpart (TEMPLATE_FOR, kept explicit on purpose: adding a kind of data
file means adding its template and a line here).
Run: python3 -m unittest discover -s framework/tests
"""
import json, os, re, shutil, sys, tempfile, unittest
FRAMEWORK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, FRAMEWORK)
sys.path.insert(0, os.path.join(FRAMEWORK, "tests"))
import tools.config as config
import tools.graphlib as g
import tools.graph_summary as gs
import tools.intake as intake
import tools.memlib as memlib
import tools.stats as stats
import tools.privacy_tokens as pt
import tools.export_framework as ex
import test_framework_guard as guard

TEMPLATES = os.path.join(FRAMEWORK, "templates", "data")
# data-directory path -> template path (both relative, forward slashes)
TEMPLATE_FOR = {
    "FACTS.jsonl": "FACTS.jsonl",
    "FACTS.jsonl.sources.json": "FACTS.jsonl.sources.json",
    "DOCUMENT_INDEX.jsonl": "DOCUMENT_INDEX.jsonl",
    "DOCUMENT_INDEX.md": "DOCUMENT_INDEX.md",
    "DEADLINES.jsonl": "DEADLINES.jsonl",
    "decisions/JOURNAL.jsonl": "decisions/JOURNAL.jsonl",
    "graph/NODES.jsonl": "graph/NODES.jsonl",
    "graph/EDGES.jsonl": "graph/EDGES.jsonl",
    "graph/README.md": "graph/README.md",
    "conflicts-pending.json": "conflicts-pending.json",
    "SCAN-ACKNOWLEDGED.jsonl": "SCAN-ACKNOWLEDGED.jsonl",
    "OWNER.md": "OWNER.md",
    "PROFILE.md": "PROFILE.md",
    "PROCESSES.md": "PROCESSES.md",
    "RECURRING_TASKS.md": "RECURRING_TASKS.md",
    "FAMILY.md": "FAMILY.md",
    "HEALTH_INDEX.md": "HEALTH_INDEX.md",
    "CONFLICTS.md": "CONFLICTS.md",
    "COVERAGE.md": "COVERAGE.md",
    "STATS.md": "STATS.md",
    "reports/README.md": "reports/README.md",
    "INBOX_TRIAGE.json": "INBOX_TRIAGE.json",
    "SCHEDULES.jsonl": "SCHEDULES.jsonl",
    "SENSITIVE_POLICY.json": "SENSITIVE_POLICY.json",
}
# Owner-specific code and documents, and the dated reports themselves (their format is in reports/README.md).
IGNORED = re.compile(r"^(?:tools/|docs/|eval/|reports/(?!README\.md$)[^/]+$)")   # eval/: the owner's private questions
TEMPLATE_DATE = "2026-01-15"

def rel_files(top):
    out = []
    for d, dirs, names in os.walk(top):
        dirs[:] = [x for x in dirs if x != "__pycache__"]
        out += [os.path.relpath(os.path.join(d, n), top).replace(os.sep, "/") for n in names]
    return sorted(out)

def read(rel):
    with open(os.path.join(TEMPLATES, rel), encoding="utf-8") as f: return f.read()

class TemplateRoot:
    """A temporary repository root whose memory.config.json points at a copy of the template data set."""
    def __enter__(self):
        self.dir = tempfile.TemporaryDirectory(); self.old = os.environ.get("MEMORY_ROOT")
        shutil.copytree(TEMPLATES, os.path.join(self.dir.name, "data"))
        with open(os.path.join(self.dir.name, config.CONFIG_NAME), "w") as f: json.dump({"data_dir": "data"}, f)
        os.environ["MEMORY_ROOT"] = self.dir.name
        return config.load_config()
    def __exit__(self, *a):
        if self.old is None: os.environ.pop("MEMORY_ROOT", None)
        else: os.environ["MEMORY_ROOT"] = self.old
        self.dir.cleanup()


class Coverage(unittest.TestCase):
    def test_every_mapped_template_exists_and_nothing_else(self):
        have = set(rel_files(TEMPLATES))
        missing = sorted(set(TEMPLATE_FOR.values()) - have)
        self.assertEqual(missing, [], f"templates named in TEMPLATE_FOR but missing: {missing}")
        unmapped = sorted(have - set(TEMPLATE_FOR.values()))
        self.assertEqual(unmapped, [], f"template files not in TEMPLATE_FOR: {unmapped}")

    def test_every_data_file_has_a_template(self):
        cfg = config.load_config()
        if not config.has_data(cfg): self.skipTest("data directory is empty or absent")
        files = [r for r in rel_files(config.data_dir(cfg)) if not IGNORED.match(r)]
        where = os.path.relpath(config.data_dir(cfg), config.root()).replace(os.sep, "/")
        missing = [f"{where}/{r}: no template in templates/data/ (add one and a TEMPLATE_FOR line)"
                   for r in files if r not in TEMPLATE_FOR]
        self.assertEqual(missing, [], "\n".join(missing))


class Valid(unittest.TestCase):
    def test_graph_check_passes_on_the_templates(self):
        with TemplateRoot() as cfg:
            errs, (nodes, edges, dls, decs) = g.check_all(cfg)
        self.assertEqual(errs, [])
        self.assertTrue(nodes and edges and dls and decs, "each graph template holds one example record")

    def test_fact_line_is_what_intake_writes(self):
        lines = [json.loads(l) for l in read("FACTS.jsonl").split("\n") if l.strip()]
        self.assertEqual(len(lines), 1)
        fact = lines[0]
        cand = {"text": fact["text"], "date": fact["date"], "category": fact["category"], "subject_key": fact["subject_key"],
                "src": fact["source"], "tier": fact["tier"], "learned_by": fact["learned_by"], "entities": fact["entities"]}
        self.assertEqual(intake.validate_candidates([cand]), [])
        expected = intake.to_fact(cand); expected["provenance"] = fact["provenance"]
        self.assertEqual(fact, expected)
        self.assertEqual(fact["id"], memlib.fid(fact["text"]))
        self.assertEqual(len(fact["provenance"]), 1)

    def test_document_index_row(self):
        rows = g.load(os.path.join(TEMPLATES, "DOCUMENT_INDEX.jsonl"))
        self.assertEqual(len(rows), 1)
        import hashlib
        self.assertEqual(rows[0]["id"], "doc-" + hashlib.sha256(rows[0]["path"].encode()).hexdigest()[:12])
        self.assertEqual(g.scan_record(rows[0]), [])

    def test_conflicts_open_items_format(self):
        t = read("CONFLICTS.md")
        self.assertIn("## Resolved by source", t); self.assertNotIn("## Uncertain", t)
        sec = t.split("## Open items", 1)[1].split("\n## ", 1)[0]
        items = re.split(r"\n- (?=U\d+ )", sec)[1:]
        self.assertGreater(len(items), 0)
        for it in items:
            for label in ("Missing:", "Who is looking:", "Where:"): self.assertIn(label, it)

    def test_stats_tables_are_current(self):
        facts = g.load(os.path.join(TEMPLATES, "FACTS.jsonl"))
        t = read("STATS.md")
        out, missing = stats.rewrite_stats(t, len(facts), stats.counts(facts), TEMPLATE_DATE, "FACTS.jsonl")
        self.assertEqual((out, missing), (t, []))

    def test_graph_summary_sections_are_current(self):
        with TemplateRoot():
            _, recs = g.check_all()
        t = read("graph/README.md")
        out = gs.replace_section(t, r"^## Counts\s*$", gs.counts_section(*recs))
        out = gs.replace_section(out, r"^## Open gaps \(\d+\)\s*$", gs.gaps_section(*recs))
        self.assertEqual(out, t)

    def test_processes_points_at_the_ethos(self):
        t = read("PROCESSES.md")
        self.assertIn("Ethos: close the gap", t); self.assertNotIn("Be enterprising", t)

    def test_json_templates_parse(self):
        for rel in TEMPLATE_FOR.values():
            if rel.endswith(".json"): json.loads(read(rel))


class Adopter(unittest.TestCase):
    """README step 2: an adopter copies templates/data/ as their data directory. That directory then counts as a real
    data layer, and the guard and the export scan must still pass: the templates yield no private token."""
    NODE_LABEL_WORDS = {"example", "person", "club"}       # "Example Person", "Example Club": the only names allowed

    def test_templates_as_data_yield_no_private_token(self):
        with TemplateRoot() as cfg:
            self.assertTrue(pt.real_data(cfg))
            names, src = pt.private_tokens(cfg)
            toks = pt.build(cfg)
            guard_hits = guard.token_hits(cfg, toks)
        self.assertEqual(src["family file"], 0, "the FAMILY template yields name tokens")
        self.assertEqual(names - self.NODE_LABEL_WORDS, set())
        self.assertEqual(toks["dates"], set(), "the templates yield date tokens")
        self.assertEqual(toks["amounts"], set())
        self.assertEqual(guard_hits, [], "\n".join(guard_hits[:40]))
        scan_hits = ex.scan(FRAMEWORK, toks)
        self.assertEqual(scan_hits, [], "\n".join(scan_hits[:40]))


if __name__ == "__main__":
    unittest.main()
