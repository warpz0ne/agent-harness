"""Memory class (episodic | semantic | rule) defaults and the memory_class field (v0.3.0). Synthetic fixtures only.
Run: python3 -m unittest discover -s framework/tests"""
import os, sys, unittest
FRAMEWORK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, FRAMEWORK)
import tools.backfill as bf
import tools.classify as c
import tools.factcheck as fc

def rec(text, **kw):
    r = {"id": fc.fid(text), "text": text, "date": "2026-01-15", "category": "other", "memory_type": "profile",
         "kind": "reported-fact", "status": "as-recorded", "grants_authority": False, "source": "owner:test", "learned_by": "t"}
    r.update(kw); return r


class Classify(unittest.TestCase):
    def test_defaults(self):
        cases = [
            (rec("Always confirm before booking anything.", category="preference"), "rule"),
            (rec("A later rule replaces the earlier one.", kind="superseding-rule"), "rule"),
            (rec("Past approval of a merge lane.", kind="authority-claim-historical"), "rule"),
            (rec("Agents open pull requests for every change.", category="process"), "rule"),
            (rec("Session summary for the week.", memory_type="journal"), "episodic"),
            (rec("A note.", sub_type="episode"), "episodic"),
            (rec("The owner attended the example conference in March.", category="other"), "episodic"),
            (rec("The owner prefers aisle seats on flights.", category="preference"), "semantic"),
            (rec("Example Person is the owner's sister.", category="family"), "semantic"),
        ]
        for r, want in cases: self.assertEqual(c.memory_class(r)[0], want, r["text"])
    def test_field_wins_and_is_validated(self):
        self.assertEqual(c.memory_class(rec("Always do it.", memory_class="semantic"))[0], "semantic")
        self.assertEqual(fc.validate_fact(rec("The club renews in June.", memory_class="episodic")), [])
        self.assertTrue(fc.validate_fact(rec("The club renews in June.", memory_class="procedural")))
        self.assertTrue(fc.validate_fact(rec("The club renews in June.", kind="semantic")),
                        "kind keeps its own values; the class is a separate field")
    def test_tier_defaults_fail_safe(self):
        self.assertEqual(c.tier(rec("The daughter's dance class is on Fridays.", category="family"))[0], 3)
        self.assertEqual(c.tier(rec("A dentist appointment is booked for spring.", category="other"))[0], 3)
        self.assertEqual(c.tier(rec("The family trust is masked.", category="estate"))[0], 2)
        self.assertEqual(c.tier(rec("Taxes are filed by an accountant.", category="other"))[0], 2)
        self.assertEqual(c.tier(rec("The harness repo runs CI on every pull request.", category="process"))[0], 0)
        self.assertEqual(c.tier(rec("Briefings are short.", category="interaction"))[0], 1)
        self.assertEqual(c.tier(rec("Likes jazz.", category="preference"))[0], 1)
        self.assertEqual(c.tier(rec("Likes jazz.", tier=0))[0], 0)
    def test_backfill_class_proposals(self):
        recs = [rec("Always confirm first.", category="preference"), rec("Likes jazz.", memory_class="semantic")]
        self.assertEqual([(i, v) for i, v, _ in bf.proposals(recs, "class")], [(recs[0]["id"], "rule")])


if __name__ == "__main__":
    unittest.main()
