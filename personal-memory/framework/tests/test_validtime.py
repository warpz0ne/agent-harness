"""Valid time on facts (valid_from / valid_to / observed_at) and supersession closing the old window (v0.3.0).
Synthetic fixtures only. Run: python3 -m unittest discover -s framework/tests"""
import json, os, sys, tempfile, unittest
FRAMEWORK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, FRAMEWORK)
import tools.factcheck as fc
import tools.intake as it
import tools.memlib as m

def fact(text="The example club membership renews every June, per the notice.", **kw):
    r = {"id": fc.fid(text), "text": text, "date": "2026-01-15", "category": "other", "memory_type": "profile",
         "kind": "reported-fact", "status": "as-recorded", "grants_authority": False, "source": "owner:test",
         "learned_by": "test", "subject_key": "membership.example-club.renewal", "provenance": ["test-origin"]}
    r.update(kw); return r

def cand(**kw):
    c = {"text": "The example club membership renews every June, per the renewal notice.", "date": "2026-06-01",
         "category": "other", "subject_key": "membership.example-club.renewal", "src": "owner:test", "tier": 1,
         "learned_by": "test-session"}
    c.update(kw); return c


class Schema(unittest.TestCase):
    def test_old_records_still_valid(self):
        self.assertEqual(fc.validate_fact(fact()), [])
    def test_valid_time_forms(self):
        for vf, vt in (("2020", "2021"), ("2020-03", "2020-04"), ("2020-03-01", "2020-03-01"), ("2020", None)):
            self.assertEqual(fc.validate_fact(fact(valid_from=vf, valid_to=vt)), [], (vf, vt))
        self.assertTrue(fc.validate_fact(fact(valid_from="2021", valid_to="2020")))
        self.assertTrue(fc.validate_fact(fact(valid_from="2020-13")))
        self.assertTrue(fc.validate_fact(fact(valid_to="soon")))
        self.assertTrue(fc.validate_fact(fact(observed_at="2020")))          # observed_at is a full date
        self.assertEqual(fc.validate_fact(fact(observed_at="2020-02-29")), [])
    def test_superseded_by_only_on_superseded(self):
        other = fc.fid("another text entirely for this test")
        self.assertTrue(fc.validate_fact(fact(superseded_by=other)))
        self.assertEqual(fc.validate_fact(fact(status="superseded", superseded_by=other, valid_to="2026-02-01")), [])
        self.assertTrue(fc.validate_fact(fact(status="superseded", superseded_by="pm-xyz")))
    def test_holds_at(self):
        r = fact(valid_from="2020-03", valid_to="2021")
        self.assertFalse(fc.holds_at(r, "2020-02-28")); self.assertTrue(fc.holds_at(r, "2020-03-01"))
        self.assertTrue(fc.holds_at(r, "2020-12-31")); self.assertFalse(fc.holds_at(r, "2021-01-01"))
        self.assertTrue(fc.holds_at(fact(), "1990-01-01"))


class Supersede(unittest.TestCase):
    def setUp(self):
        self.old = fact(valid_from="2020")
        self.new = fact("The example club membership renews every July now, per the later notice.", valid_from="2026-07",
                        date="2026-06-20")
    def test_closes_window_at_new_valid_from(self):
        facts = m.supersede([self.old, self.new], self.old["id"], self.new["id"])
        self.assertEqual((facts[0]["status"], facts[0]["valid_to"], facts[0]["superseded_by"]),
                         ("superseded", "2026-07", self.new["id"]))
        self.assertEqual(fc.validate_fact(facts[0]), [])
    def test_falls_back_to_new_date_and_keeps_existing_valid_to(self):
        new = dict(self.new); new.pop("valid_from")
        self.assertEqual(m.supersede([dict(self.old), new], self.old["id"], new["id"])[0]["valid_to"], "2026-06-20")
        old = dict(self.old, valid_to="2025")
        self.assertEqual(m.supersede([old, self.new], old["id"], self.new["id"])[0]["valid_to"], "2025")
    def test_refusals(self):
        with self.assertRaises(ValueError): m.supersede([self.old], self.old["id"], self.old["id"])
        with self.assertRaises(ValueError): m.supersede([self.old], self.old["id"], self.new["id"])
        dead = dict(self.old, status="tombstoned", text="", tombstone={"reason": "x", "date": "2026-01-01"})
        with self.assertRaises(ValueError): m.supersede([dead, self.new], dead["id"], self.new["id"])
        early = dict(self.new, valid_from="2019")
        with self.assertRaises(ValueError): m.supersede([self.old, early], self.old["id"], early["id"])
        self.assertEqual(self.old["status"], "as-recorded")                 # nothing changed on refusal

    def test_merge_with_supersedes_is_not_a_conflict(self):
        incoming = dict(self.new); incoming["provenance"] = []
        merged, conflicts = m.merge([self.old], [incoming], "test-origin", supersedes={self.new["id"]: self.old["id"]})
        self.assertEqual(conflicts, [])
        by = {r["id"]: r for r in merged}
        self.assertEqual(by[self.old["id"]]["status"], "superseded")
        self.assertEqual(by[self.old["id"]]["valid_to"], "2026-07")
        self.assertEqual(by[self.new["id"]]["status"], "as-recorded")
        merged, conflicts = m.merge([self.old], [incoming], "test-origin")  # without it: a conflict, as before
        self.assertEqual(len(conflicts), 1)
        with self.assertRaises(ValueError):
            m.merge([self.old], [incoming], "test-origin", supersedes={self.new["id"]: fc.fid("not in the store at all")})


class Intake(unittest.TestCase):
    def test_candidate_time_fields_validated_and_copied(self):
        c = cand(valid_from="2026-06", observed_at="2026-06-01")
        self.assertEqual(it.validate_candidates([c]), [])
        f = it.to_fact(c)
        self.assertEqual((f["valid_from"], f["observed_at"]), ("2026-06", "2026-06-01"))
        self.assertNotIn("valid_to", it.to_fact(cand()))                    # nothing added when not given
        self.assertTrue(it.validate_candidates([cand(valid_from="June")]))
        self.assertTrue(it.validate_candidates([cand(supersedes="pm-1")]))
        self.assertTrue(it.validate_candidates([cand(superseded_by=fc.fid("x y z abc"))]))   # set by supersession only

    def test_apply_supersedes_closes_old(self):
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, "FACTS.jsonl")
            it.apply([cand(valid_from="2020")], "test-origin", facts_path=p)
            old_id = fc.fid(cand()["text"])
            new = cand(text="The example club membership renews every July, per the later notice.", valid_from="2026-07",
                       supersedes=old_id)
            added, _, conflicts = it.apply([new], "test-origin", facts_path=p)
            self.assertEqual((added, conflicts), (1, []))
            recs = {r["id"]: r for r in m.load(p)}
            self.assertEqual(recs[old_id]["status"], "superseded")
            self.assertEqual(recs[old_id]["valid_to"], "2026-07")
            self.assertNotIn("supersedes", recs[fc.fid(new["text"])])
            for r in recs.values(): self.assertEqual(fc.validate_fact(r), [])

    def test_cli_supersede(self):
        with tempfile.TemporaryDirectory() as t:
            with open(os.path.join(t, "memory.config.json"), "w") as f: json.dump({"data_dir": "data"}, f)
            os.makedirs(os.path.join(t, "data"))
            old, new = fact(valid_from="2020"), fact("The example club renews in July from 2026 on, per the notice.", valid_from="2026-07")
            with open(os.path.join(t, "data", "FACTS.jsonl"), "w") as f:
                for r in (old, new): f.write(json.dumps(r) + "\n")
            env = os.environ.get("MEMORY_ROOT"); os.environ["MEMORY_ROOT"] = t
            try:
                import contextlib, io
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(m.main(["memlib.py", "supersede", old["id"], new["id"]]), 0)
                    self.assertEqual(m.main(["memlib.py", "supersede", old["id"], new["id"]]), 1)   # already superseded
            finally:
                if env is None: os.environ.pop("MEMORY_ROOT", None)
                else: os.environ["MEMORY_ROOT"] = env
            lines = open(os.path.join(t, "data", "FACTS.jsonl")).read().splitlines()
            self.assertEqual(lines[1], json.dumps(new))                      # untouched line stays byte-identical
            self.assertEqual(json.loads(lines[0])["status"], "superseded")


if __name__ == "__main__":
    unittest.main()
