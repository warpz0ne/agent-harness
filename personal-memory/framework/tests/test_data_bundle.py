"""Checks on whatever data directory is configured (memory.config.json, through tools/config.py).

These tests name no data path and hold no data value. With an empty or absent data directory (a standalone
framework checkout) the data checks skip; the checks on the framework's own rule files always run.
Run: python3 -m unittest discover -s framework/tests
"""
import json, os, re, sys, unittest
FRAMEWORK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, FRAMEWORK)
import tools.config as config
import tools.factcheck as factcheck
import tools.graphlib as graphlib

CFG = config.load_config()
ROOT = config.root()
MEMORY_TYPES = {"profile", "journal", "shared_profile", "shared_journal"}
KINDS = {"reported-fact", "authority-claim-historical", "excerpt-nonauthoritative", "superseding-rule"}
STATUSES = {"as-recorded", "excerpt-nonauthoritative", "superseded", "conflict-pending", "tombstoned", "revoked"}

def read(path):
    with open(path, encoding="utf-8") as f: return f.read()

def facts():
    p = config.path("facts", CFG)
    if not os.path.isfile(p): return []
    return [(i, json.loads(l)) for i, l in enumerate(read(p).split("\n"), 1) if l.strip()]


class Rules(unittest.TestCase):
    """The framework's own rule files. Always run."""
    def test_close_the_gap_single_source(self):
        """The ethos lives once, in AGENTS-BASE.md; the numbered rules are all there."""
        base = read(os.path.join(FRAMEWORK, "AGENTS-BASE.md"))
        self.assertIn("## Ethos: close the gap", base)
        self.assertIn("9. **Close the gap.**", base)
        self.assertIn("7. **Read-only default.**", base)
        self.assertIn("10. **Framework and data stay separate.**", base)
        self.assertEqual(base.count("## Ethos: close the gap"), 1)
        for n in range(1, 11): self.assertRegex(base, r"(?m)^%d\. \*\*" % n)
        self.assertIn("`grants_authority` values are `false`", base)
    def test_framework_adapters_point_to_the_ethos(self):
        d = os.path.join(FRAMEWORK, "adapters")
        for name in sorted(os.listdir(d)):
            t = read(os.path.join(d, name))
            self.assertIn("Ethos: close the gap", t, f"adapters/{name} must point to the ethos")
            self.assertNotIn("Be enterprising", t, f"adapters/{name} must not copy the ethos text")


class Pointers(unittest.TestCase):
    """Files outside the framework that the config says must point at the ethos (root adapters, the process file)."""
    def test_pointer_files_point_and_do_not_copy(self):
        files = CFG.get("pointer_files") or []
        if not files: self.skipTest("no pointer_files configured")
        for rel in files:
            p = os.path.join(ROOT, rel)
            self.assertTrue(os.path.isfile(p), f"{rel} is listed in pointer_files but missing")
            t = read(p)
            self.assertIn("Ethos: close the gap", t, f"{rel} must point to the ethos")
            self.assertNotIn("Be enterprising", t, f"{rel} must not copy the ethos text")
    def test_conflicts_pending_not_gitignored(self):
        """The pending-conflicts file must NOT be ignored by version control (conflict evidence must be trackable)."""
        gitignore = os.path.join(ROOT, ".gitignore")
        if not os.path.exists(gitignore): self.skipTest(".gitignore not present")
        name = os.path.basename(CFG["files"]["conflicts_pending"])
        self.assertNotIn(name, read(gitignore), f"{name} must not be gitignored — conflict evidence must be durable")
    def test_root_entry_points_state_the_invariant(self):
        """When the framework sits inside a memory repository, the root entry points still tell any agent the rules."""
        agents = os.path.join(ROOT, "AGENTS.md")
        if ROOT == FRAMEWORK or not os.path.isfile(agents): self.skipTest("standalone framework: no root AGENTS.md")
        t = read(agents)
        self.assertIn("AGENTS-BASE.md", t); self.assertIn("grants_authority", t); self.assertIn("Load order", t)
        self.assertIn(CFG["files"]["owner_rules"], t)
        for n in range(1, 11): self.assertRegex(t, r"(?m)^%d\. \*\*" % n)


@unittest.skipUnless(config.has_data(CFG), "data directory is empty or absent")
class Bundle(unittest.TestCase):
    """The configured fact store and conflicts file."""
    def test_bundle_has_no_raw_emails(self):
        p = config.path("facts", CFG)
        if not os.path.isfile(p): self.skipTest("no fact store")
        content = read(p)
        for allowed in CFG.get("allowed_email_literals") or []: content = content.replace(allowed, "")
        self.assertFalse(re.search(r"[\w.+-]+@[\w-]+\.(com|net|org)", content), "Raw email address found in the fact store")

    def test_bundle_fact_store_identifier_scan(self):
        """Every identifier rule (email of any domain, phone, SSN, Luhn-checked card, addresses, long numbers, ids,
        secrets) on every stored record, less the reviewed shape-only acknowledgements (hashes, never values)."""
        p = config.path("facts", CFG)
        if not os.path.isfile(p): self.skipTest("no fact store")
        errs = graphlib.scan_facts([d for _, d in facts()], graphlib.load(config.path("scan_acknowledged", CFG)))
        self.assertFalse(errs, "\n".join(errs[:20]))

    def test_bundle_memory_type_values(self):
        """memory_type must be a store type, not a semantic kind."""
        bad = [f"L{i}: memory_type={d.get('memory_type')!r}" for i, d in facts() if d.get("memory_type") not in MEMORY_TYPES]
        self.assertFalse(bad, f"unexpected memory_type values: {bad[:5]}")

    def test_bundle_kind_values(self):
        """kind must be a known semantic classification."""
        bad = [f"L{i}: kind={d.get('kind')!r}" for i, d in facts() if d.get("kind") not in KINDS]
        self.assertFalse(bad, f"unexpected kind values: {bad[:5]}")

    def test_bundle_status_values(self):
        """status must be a known lifecycle value."""
        bad = [f"L{i}: status={d.get('status')!r}" for i, d in facts() if d.get("status") not in STATUSES]
        self.assertFalse(bad, f"unexpected status values: {bad[:5]}")

    def test_bundle_grants_authority_always_false(self):
        """grants_authority must be False on every record in the bundle."""
        bad = [f"L{i}: id={d.get('id')}" for i, d in facts() if d.get("grants_authority")]
        self.assertFalse(bad, f"grants_authority=True found: {bad}")

    def test_bundle_records_pass_the_shared_fact_checks(self):
        """Every stored record passes tools/factcheck.py, the checks memlib merge and intake apply run.
        The forbidden-identifier scan of stored text is a separate check."""
        bad = [e.replace("record", f"L{i} {d.get('id')}", 1) for i, d in facts()
               for e in factcheck.validate_fact(d, scan=False)]
        self.assertFalse(bad, f"records failing the fact checks: {bad[:5]}")

    def test_bundle_ids_unique(self):
        ids = [d.get("id") for _, d in facts()]
        self.assertEqual(len(ids), len(set(ids)), "duplicate ids in the fact store")

    def test_bundle_authority_kind_preserved(self):
        """authority-claim-historical records must retain their kind and never grant authority."""
        auth = [d for _, d in facts() if d.get("kind") == "authority-claim-historical"]
        if CFG.get("expect_authority_claim_records"):
            self.assertGreater(len(auth), 0, "expected authority-claim-historical records in bundle")
        for r in auth:
            self.assertEqual(r.get("grants_authority"), False,
                             f"authority record {r['id']} must have grants_authority=False")

    def test_open_items_name_missing_who_where(self):
        """Every open item in the conflicts file names what is missing, who is looking and where."""
        p = config.path("conflicts", CFG)
        if not os.path.isfile(p): self.skipTest("no conflicts file")
        t = read(p)
        self.assertNotIn("## Uncertain", t)
        if "## Open items" not in t: self.skipTest("no open-items section")
        sec = t.split("## Open items", 1)[1].split("\n## ", 1)[0]
        items = re.split(r"\n- (?=U\d+ )", sec)[1:]
        if CFG.get("expect_open_items"): self.assertGreater(len(items), 0)
        for it in items:
            for label in ("Missing:", "Who is looking:", "Where:"):
                self.assertIn(label, it, f"open item {it[:3]} lacks '{label}'")

    def test_owner_rules_file_present(self):
        """The data layer carries the owner-specific half of the rules."""
        self.assertTrue(os.path.isfile(config.path("owner_rules", CFG)), f"{config.rel('owner_rules', CFG)} is missing")


if __name__ == "__main__":
    unittest.main()
