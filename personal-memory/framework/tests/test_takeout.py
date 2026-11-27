"""Tests for tools/takeout.py (synthetic fixtures only). Run: python3 -m unittest discover -s framework/tests"""
import json, os, sys, tempfile, unittest
FRAMEWORK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, FRAMEWORK)
import tools.takeout as t

STORE = [
    {"id": "pm-000000000001", "status": "as-recorded", "text": "The example club membership renews every June, per the renewal notice."},
    {"id": "pm-000000000002", "status": "as-recorded", "text": "The owner prefers window seats on long flights."},
    {"id": "pm-000000000003", "status": "superseded", "text": "The owner walks the dog every morning before work."},
]

class Triage(unittest.TestCase):
    def rows(self, *texts):
        return t.triage([{"n": i, "text": x} for i, x in enumerate(texts)], STORE)
    def test_covered(self):
        r = self.rows("The example club membership renews every June, per the renewal notice.")[0]
        self.assertEqual((r["class"], r["best"]), ("covered", "pm-000000000001"))
    def test_partial(self):
        r = self.rows("The owner prefers window seats on long flights, and aisle seats on short hops.")[0]
        self.assertEqual(r["class"], "partial")
    def test_new(self):
        r = self.rows("The owner follows chess tournaments and listens to history podcasts.")[0]
        self.assertEqual((r["class"], r["best"]), ("new", None) if r["score"] == 0 else ("new", r["best"]))
    def test_reports_status_of_match(self):
        r = self.rows("The owner walks the dog every morning before work.")[0]
        self.assertEqual(r["best_status"], "superseded")
    def test_empty_store(self):
        r = t.triage([{"n": 0, "text": "Anything at all here."}], [])[0]
        self.assertEqual((r["class"], r["best"]), ("new", None))

class Load(unittest.TestCase):
    def write(self, obj):
        fd, p = tempfile.mkstemp(suffix=".json"); os.close(fd)
        with open(p, "w") as fh: json.dump(obj, fh)
        self.addCleanup(os.remove, p); return p
    def test_object_and_list_shapes(self):
        a = t.load_takeout(self.write({"facts": [{"fact": "One fact.", "date": "2026-01-01", "category": "x"}]}))
        b = t.load_takeout(self.write([{"text": "One fact."}]))
        self.assertEqual(a[0]["text"], b[0]["text"])
    def test_bad_items_rejected(self):
        for bad in ({"facts": ["str"]}, {"facts": [{"fact": ""}]}, {"facts": "x"}):
            with self.assertRaises(ValueError): t.load_takeout(self.write(bad))

if __name__ == "__main__": unittest.main()
