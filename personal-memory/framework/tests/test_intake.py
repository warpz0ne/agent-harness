"""Tests for tools/intake.py (synthetic fixtures only). Run: python3 -m unittest discover -s framework/tests"""
import json, os, sys, tempfile, unittest
FRAMEWORK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, FRAMEWORK)
import tools.intake as it
import tools.memlib as m

def cand(**kw):
    c = {"text": "The example club membership renews every June, per the renewal notice.", "date": "2026-06-01",
         "category": "other", "subject_key": "membership.example-club.renewal", "src": "source:mail:abc123XYZ",
         "tier": 1, "learned_by": "test-session"}
    c.update(kw); return c

class Validate(unittest.TestCase):
    def test_valid(self): self.assertEqual(it.validate_candidates([cand()]), [])
    def test_required_fields(self):
        for k in ("text", "date", "category", "subject_key", "src", "tier", "learned_by"):
            c = cand(); del c[k]; self.assertTrue(it.validate_candidates([c]), k)
    def test_never_grants_authority(self):
        self.assertTrue(it.validate_candidates([cand(grants_authority=True)]))
        self.assertFalse(it.to_fact(cand())["grants_authority"])
    def test_forbidden_identifiers(self):
        for bad in ("Write to someone@example.com about the renewal notice.", "The account 123456789 renews in June each year.",
                    "The office at 12 Oak Hollow Way sends the renewal notice."):
            self.assertTrue(it.validate_candidates([cand(text=bad)]), bad)
    def test_estate_not_taken_from_intake(self):
        self.assertTrue(it.validate_candidates([cand(category="estate")]))
    def test_tier3_contents_rejected_kind_allowed(self):
        self.assertTrue(it.validate_candidates([cand(tier=3, text="The lab results were abnormal according to the report.")]))
        self.assertEqual(it.validate_candidates([cand(tier=3, text="A school immunization form for 2026 is on file in the folder.")]), [])
    def test_not_an_object(self): self.assertTrue(it.validate_candidates(["x", None]))
    def test_same_key_different_text_in_one_batch(self):
        a = cand(); b = cand(text="The example club membership renews every July instead, per a later notice.")
        self.assertTrue(it.validate_candidates([a, b]))
        self.assertEqual(it.validate_candidates([a, dict(a)]), [])
    def test_estate_by_words_or_key(self):
        self.assertTrue(it.validate_candidates([cand(category="family", text="The successor trustee of the family trust is a relative.")]))
        self.assertTrue(it.validate_candidates([cand(subject_key="estate.plan.review")]))
        for bad in ("The irrevocable trust holds the house since 2021.", "The trust holds the house since 2021.",
                    "His will names a relative as executor of everything.", "The trust agreement was signed in 2021.",
                    "His last testament was updated in 2024.", "Trust beneficiaries are the two children.",
                    "The estate attorney sent the documents in 2024."):
            self.assertTrue(it.validate_candidates([cand(text=bad)]), bad)
        self.assertTrue(it.validate_candidates([cand(subject_key="family.estate.trustee")]))
        self.assertTrue(it.validate_candidates([cand(subject_key="legal.will.executor")]))
        self.assertTrue(it.validate_candidates([cand(note="The successor trustee is named in the 2021 papers.")]))
        self.assertEqual(it.validate_candidates([cand(subject_key="property.real-estate.cabin")]), [])
        for ok in ("He will renew the example club membership in June.", "He trusts the club's renewal notice dates.",
                   "He will pay the club fee in June.", "He is on the club board of trustees' mailing list.",
                   "The club's renewal will be due in June each year."):
            self.assertEqual(it.validate_candidates([cand(text=ok)]), [], ok)
    def test_nested_fields_cannot_hide_identifiers(self):
        self.assertTrue(it.validate_candidates([cand(note={"src": "account 123456789 at 12 Oak Hollow Way"})]))
        self.assertTrue(it.validate_candidates([cand(entities=[{"src": "account 123456789"}])]))
        self.assertTrue(it.validate_candidates([cand(entities=["not a node id"])]))
        self.assertTrue(it.validate_candidates([cand(extra_field="x")]))
    def test_trailing_newline_and_tabs_rejected(self):
        for k, v in (("subject_key", "membership.example-club.renewal\n"), ("src", "owner:live\n"),
                     ("learned_by", "a\nb"), ("learned_by", "a\tb")):
            self.assertTrue(it.validate_candidates([cand(**{k: v})]), (k, v))
        self.assertTrue(it.validate_candidates([cand(entities=["per-test\n"])]))
    def test_invisible_characters_rejected(self):
        for ch in ("\u200b", "\ufeff", "\u202e"):
            self.assertTrue(it.validate_candidates([cand(text="The example club" + ch + " membership renews every June.")]), repr(ch))
    def test_line_separators_rejected(self):
        for ch in ("\u2028", "\u2029", "\x85", "\x0c", "\x1c", "\r"):
            self.assertTrue(it.validate_candidates([cand(text="The example club membership renews" + ch + " every June.")]), repr(ch))
    def test_wrong_types_are_errors_not_crashes(self):
        self.assertTrue(it.validate_candidates([cand(kind=["x"]), cand(category=["x"])]))
    def test_tier3_kinds_allowed_contents_rejected(self):
        self.assertEqual(it.validate_candidates([cand(tier=3, text="A school allergy form for 2026 is on file in the folder.")]), [])
        self.assertEqual(it.validate_candidates([cand(tier=3, text="Results are available in the school portal for 2026.")]), [])
        for bad in ("The note says 50mg twice a day for the child.", "The record says the child has asthma.",
                    "The child tested positive in the 2026 screening.", "Peanut allergy noted on the 2026 school form.",
                    "An ADHD evaluation report from 2025 is on file."):
            self.assertTrue(it.validate_candidates([cand(tier=3, text=bad)]), bad)

class Apply(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(); self.p = os.path.join(self.dir.name, "FACTS.jsonl")
        old = {"id": m.fid("An older fact that is already on record here."), "text": "An older fact that is already on record here.",
               "subject_key": "membership.example-club.fee", "status": "as-recorded", "provenance": ["old"], "grants_authority": False}
        self.old_line = json.dumps(old)                 # deliberately not in sort_keys order
        open(self.p, "w").write(self.old_line + "\n")
    def tearDown(self): self.dir.cleanup()
    def test_appends_and_keeps_old_lines_byte_identical(self):
        added, dup, conflicts = it.apply([cand()], "test-origin", self.p)
        lines = open(self.p).read().splitlines()
        self.assertEqual((added, dup, conflicts), (1, 0, [])); self.assertEqual(lines[0], self.old_line)
        new = json.loads(lines[1])
        self.assertEqual(new["id"], m.fid(cand()["text"])); self.assertEqual(new["provenance"], ["test-origin"])
        self.assertFalse(new["grants_authority"])
    def test_duplicate_adds_provenance_only(self):
        it.apply([cand()], "first", self.p); added, dup, _ = it.apply([cand()], "second", self.p)
        self.assertEqual((added, dup), (0, 1))
        self.assertEqual(json.loads(open(self.p).read().splitlines()[1])["provenance"], ["first", "second"])
    def test_conflict_is_pending_not_overwritten(self):
        c = cand(text="The example club fee changed to a new amount in 2026.", subject_key="membership.example-club.fee")
        added, dup, conflicts = it.apply([c], "test-origin", self.p)
        lines = open(self.p).read().splitlines()
        self.assertEqual(len(conflicts), 1); self.assertEqual(lines[0], self.old_line)
        self.assertEqual(json.loads(lines[1])["status"], "conflict-pending")
    def test_conflict_written_to_conflicts_md(self):
        md = os.path.join(self.dir.name, "CONFLICTS.md"); open(md, "w").write("# CONFLICTS\n")
        c = cand(text="The example club fee changed to a new amount in 2026.", subject_key="membership.example-club.fee")
        it.apply([c], "test-origin", self.p, conflicts_md=md, today="2026-01-14")
        self.assertIn("decision_card_needed", open(md).read())
    def test_bad_origin_rejected(self):
        for bad in ("someone@example.com", "a\n", 5):
            with self.assertRaises(ValueError): it.apply([cand()], bad, self.p)
    def test_non_ascii_store_survives(self):
        line = json.dumps({"id": m.fid("Café fact on record with a non-ASCII letter."), "text": "Café fact on record with a non-ASCII letter.",
                           "status": "as-recorded", "provenance": [], "grants_authority": False}, ensure_ascii=False)
        open(self.p, "a", encoding="utf-8").write(line + "\n")
        it.apply([cand()], "test-origin", self.p); it.apply([cand()], "again", self.p)
        lines = open(self.p, encoding="utf-8").read().split("\n")
        self.assertEqual(lines[0], self.old_line); self.assertEqual(lines[1], line)
    def test_invalid_candidates_change_nothing(self):
        with self.assertRaises(ValueError): it.apply([cand(), cand(tier=9)], "test-origin", self.p)
        self.assertEqual(open(self.p).read(), self.old_line + "\n")

class ConfiguredStore(unittest.TestCase):
    """Without an explicit path, apply() writes to the fact store the config names."""
    def test_apply_uses_the_configured_fact_store(self):
        import tools.config as config
        with tempfile.TemporaryDirectory() as t:
            old = os.environ.get("MEMORY_ROOT"); os.environ["MEMORY_ROOT"] = t
            try:
                os.makedirs(os.path.join(t, "store"))
                with open(os.path.join(t, config.CONFIG_NAME), "w") as f: json.dump({"data_dir": "store"}, f)
                open(config.path("facts"), "w").close()
                self.assertEqual(it.apply([cand()], "test-origin")[:2], (1, 0))
                self.assertEqual(len(open(os.path.join(t, "store", "FACTS.jsonl")).read().splitlines()), 1)
            finally:
                if old is None: os.environ.pop("MEMORY_ROOT", None)
                else: os.environ["MEMORY_ROOT"] = old

if __name__ == "__main__":
    unittest.main()
