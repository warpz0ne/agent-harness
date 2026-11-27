"""Sensitive-category policy table and its validator (v0.3.0). Run: python3 -m unittest discover -s framework/tests"""
import copy, json, os, sys, unittest
FRAMEWORK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, FRAMEWORK)
import tools.sensitive_policy as sp

TEMPLATE = os.path.join(FRAMEWORK, "templates", "data", "SENSITIVE_POLICY.json")

def template():
    with open(TEMPLATE, encoding="utf-8") as f: return json.load(f)

def row(pol, cat): return next(r for r in pol["categories"] if r["category"] == cat)


class Policy(unittest.TestCase):
    def test_template_is_valid_and_covers_required(self):
        pol = template()
        self.assertEqual(sp.validate(pol), [])
        self.assertEqual({r["category"] for r in pol["categories"]} >= set(sp.REQUIRED_CATEGORIES), True)
    def test_missing_category(self):
        pol = template(); pol["categories"] = [r for r in pol["categories"] if r["category"] != "beliefs"]
        self.assertTrue(any("beliefs is missing" in e for e in sp.validate(pol)))
    def test_framework_floors_cannot_be_loosened(self):
        for cat, field, value in (("estate", "extracted", "yes"), ("estate", "extracted", "index-only"),
                                  ("health", "extracted", "yes"), ("health", "tier", 2), ("children", "tier", 1)):
            pol = template(); row(pol, cat)[field] = value
            self.assertTrue(sp.validate(pol), (cat, field, value))
        pol = template(); row(pol, "children")["proactive_use"] = "allowed"
        self.assertTrue(sp.validate(pol))
        pol = template(); row(pol, "location")["tier"] = 3                      # tightening is fine
        self.assertEqual(sp.validate(pol), [])
    def test_field_shapes(self):
        for field, value in (("readers", []), ("readers", ["Owner"]), ("expiry", "soon"), ("expiry", "12w"),
                             ("proactive_use", "maybe"), ("tier", "2"), ("extracted", True)):
            pol = template(); row(pol, "location")[field] = value
            self.assertTrue(sp.validate(pol), (field, value))
        pol = template(); row(pol, "location")["extra"] = 1
        self.assertTrue(sp.validate(pol))
        pol = template(); pol["categories"].append(copy.deepcopy(row(pol, "location")))
        self.assertTrue(any("duplicate" in e for e in sp.validate(pol)))
        self.assertTrue(sp.validate({"version": 2, "categories": []}))
        self.assertTrue(sp.validate([]))
    def test_notes_are_scanned_for_identifiers(self):
        pol = template(); row(pol, "location")["notes"] = "Home is 12 Oak Hollow Way."
        self.assertTrue(any("forbidden identifier" in e for e in sp.validate(pol)))
    def test_rule_for(self):
        self.assertEqual(sp.rule_for(template(), "health")["tier"], 3)
        self.assertIsNone(sp.rule_for(template(), "unknown"))
    def test_missing_file_is_not_an_error(self):
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(sp.main(["sensitive_policy.py", "check", "/nonexistent/SENSITIVE_POLICY.json"]), 0)
            self.assertEqual(sp.main(["sensitive_policy.py", "check", TEMPLATE]), 0)


if __name__ == "__main__":
    unittest.main()
