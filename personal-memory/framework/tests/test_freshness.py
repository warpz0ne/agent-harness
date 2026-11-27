"""Confidence and freshness on facts, the tier backfill, and the stale report (v0.3.0). Synthetic fixtures only.
Run: python3 -m unittest discover -s framework/tests"""
import contextlib, datetime, io, json, os, sys, tempfile, unittest
FRAMEWORK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, FRAMEWORK)
import tools.backfill as bf
import tools.factcheck as fc
import tools.intake as it
import tools.memlib as m
import tools.stale_report as sr

def fact(text, **kw):
    r = {"id": fc.fid(text), "text": text, "date": "2026-01-15", "category": "other", "memory_type": "profile",
         "kind": "reported-fact", "status": "as-recorded", "grants_authority": False, "source": "owner:test",
         "learned_by": "test", "provenance": ["test-origin"]}
    r.update(kw); return r

GAP = {"missing": "the renewal month", "who": "the front door", "where": "the club's member page"}


class Fields(unittest.TestCase):
    def test_confidence_enum_mirrors_graph(self):
        for c in ("document", "portal", "owner-statement", "derived"):
            self.assertEqual(fc.validate_fact(fact("The club renews in June.", confidence=c)), [], c)
        self.assertTrue(fc.validate_fact(fact("The club renews in June.", confidence="high")))
    def test_inferred_needs_a_gap(self):
        self.assertTrue(fc.validate_fact(fact("The club renews in June.", confidence="inferred")))
        self.assertEqual(fc.validate_fact(fact("The club renews in June.", confidence="inferred", gap=GAP)), [])
        self.assertTrue(fc.validate_fact(fact("The club renews in June.", gap={"missing": "x"})))
    def test_review_by(self):
        self.assertEqual(fc.validate_fact(fact("The club renews in June.", review_by="2027-01-01")), [])
        self.assertTrue(fc.validate_fact(fact("The club renews in June.", review_by="2027")))
        self.assertTrue(fc.validate_fact(fact("The club renews in June.", review_by=None)))
        self.assertEqual(fc.validate_fact(fact("Born in the spring.", review_by=None, review_never_reason="does not change")), [])
    def test_intake_takes_them(self):
        c = {"text": "The example club membership renews every June, per the renewal notice.", "date": "2026-06-01",
             "category": "other", "subject_key": "membership.example-club.renewal", "src": "owner:test", "tier": 1,
             "learned_by": "t", "confidence": "document", "review_by": "2027-06-01"}
        self.assertEqual(it.validate_candidates([c]), [])
        self.assertEqual(it.to_fact(c)["confidence"], "document")
        self.assertTrue(it.validate_candidates([dict(c, confidence="inferred")]))


class Backfill(unittest.TestCase):
    def test_proposes_only_for_untiered_live_records_and_writes_only_with_apply(self):
        recs = [fact("The owner likes window seats on trains.", category="preference"),
                fact("The brokerage account is at an example bank.", category="money_tax_edu_ins"),
                fact("The son's swim practice is on Tuesdays.", category="family"),
                fact("The agent opens a pull request for every change.", category="process"),
                fact("Already tiered record about the club.", tier=1),
                fact("", status="tombstoned", tombstone={"reason": "x", "date": "2026-01-01"})]
        recs[-1]["id"] = fc.fid("gone")
        props = {i: v for i, v, _ in bf.proposals(recs, "tier")}
        self.assertEqual(props, {recs[0]["id"]: 1, recs[1]["id"]: 2, recs[2]["id"]: 3, recs[3]["id"]: 0})
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, "FACTS.jsonl")
            with open(p, "w") as f:
                for r in recs: f.write(json.dumps(r) + "\n")
            before = open(p).read()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(bf.main(["backfill.py", "tier", "--facts", p]), 0)
            self.assertEqual(open(p).read(), before, "no --apply: nothing written")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(bf.main(["backfill.py", "tier", "--facts", p, "--apply"]), 0)
            after = open(p).read().splitlines()
            self.assertEqual(after[4:], before.splitlines()[4:], "untouched lines stay byte-identical")
            self.assertEqual([json.loads(l).get("tier") for l in after[:4]], [1, 2, 3, 0])
    def test_apply_skips_a_proposal_that_would_be_invalid(self):
        bad = fact("The son's medication dosage changed last week.", category="family")   # tier 3 + contents
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, "FACTS.jsonl")
            with open(p, "w") as f: f.write(json.dumps(bad) + "\n")
            n, skipped = bf.apply(p, "tier", bf.proposals([bad], "tier"))
            self.assertEqual((n, [s[0] for s in skipped]), (0, [bad["id"]]))
            self.assertNotIn("tier", m.load(p)[0])


class Stale(unittest.TestCase):
    TODAY = datetime.date(2026, 11, 27)
    def test_lists_review_by_age_and_ended(self):
        recs = [fact("Past review date record.", review_by="2026-11-01"),
                fact("Future review date record.", review_by="2027-11-01"),
                fact("Old preference that may have changed.", category="preference", date="2024-01-01"),
                fact("Never stale record by its stated reason.", date="2020-01-01", review_by=None, review_never_reason="fixed"),
                fact("The owner attended the example conference.", date="2020-01-01", memory_class="episodic"),
                fact("A fact that ended but is still live.", valid_to="2026-06"),
                fact("Superseded old record.", status="superseded", date="2020-01-01")]
        s = sr.stale_facts(recs, self.TODAY, sr.DEFAULT_LIMITS)
        self.assertEqual([i for _, i in s["review_by"]], [recs[0]["id"]])
        self.assertEqual([i for _, _, i in s["age"]], [recs[2]["id"]])
        self.assertEqual([i for _, i in s["ended"]], [recs[5]["id"]])
        text = sr.render(recs, [], self.TODAY, sr.DEFAULT_LIMITS)
        self.assertIn("# Stale memory: 2026-11-27", text)
        for r in recs: self.assertNotIn(r["text"], text, "the report never repeats record text")
    def test_observed_at_counts_for_age(self):
        r = fact("Old record observed recently.", date="2020-01-01", observed_at="2026-10-01")
        self.assertEqual(sr.stale_facts([r], self.TODAY)["age"], [])
    def test_cli_writes_reports_stale_md(self):
        with tempfile.TemporaryDirectory() as t:
            with open(os.path.join(t, "memory.config.json"), "w") as f:
                json.dump({"data_dir": "data", "stale_after_days": {"semantic": 30}}, f)
            os.makedirs(os.path.join(t, "data"))
            with open(os.path.join(t, "data", "FACTS.jsonl"), "w") as f:
                f.write(json.dumps(fact("A semantic record from last spring.", date="2026-02-10")) + "\n")
            env = os.environ.get("MEMORY_ROOT"); os.environ["MEMORY_ROOT"] = t
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(sr.main(["stale_report.py", "--today", "2026-11-27"]), 0)
            finally:
                if env is None: os.environ.pop("MEMORY_ROOT", None)
                else: os.environ["MEMORY_ROOT"] = env
            out = open(os.path.join(t, "data", "reports", "STALE.md")).read()
            self.assertIn("semantic 30d", out); self.assertIn("| Facts past the age limit for their class", out)
            self.assertIn("## Facts past the age limit (1)", out)

    def test_report_refused_when_data_dir_is_outside_the_repository(self):
        with tempfile.TemporaryDirectory() as top:
            t = os.path.join(top, "repo"); outside = os.path.join(top, "elsewhere")
            os.makedirs(t); os.makedirs(outside)
            open(os.path.join(outside, "FACTS.jsonl"), "w").close()
            for dd in ("../elsewhere", outside):
                with open(os.path.join(t, "memory.config.json"), "w") as f: json.dump({"data_dir": dd}, f)
                env = os.environ.get("MEMORY_ROOT"); os.environ["MEMORY_ROOT"] = t
                try:
                    with contextlib.redirect_stdout(io.StringIO()):
                        self.assertEqual(sr.main(["stale_report.py", "--today", "2026-11-27"]), 2, dd)
                finally:
                    if env is None: os.environ.pop("MEMORY_ROOT", None)
                    else: os.environ["MEMORY_ROOT"] = env
                self.assertEqual(os.listdir(outside), ["FACTS.jsonl"])

    def test_report_never_written_through_a_link(self):
        with tempfile.TemporaryDirectory() as t, tempfile.TemporaryDirectory() as outside:
            with open(os.path.join(t, "memory.config.json"), "w") as f: json.dump({"data_dir": "data"}, f)
            os.makedirs(os.path.join(t, "data"))
            open(os.path.join(t, "data", "FACTS.jsonl"), "w").close()
            os.symlink(outside, os.path.join(t, "data", "reports"))                 # a linked reports folder
            env = os.environ.get("MEMORY_ROOT"); os.environ["MEMORY_ROOT"] = t
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(sr.main(["stale_report.py", "--today", "2026-11-27"]), 2)
                self.assertEqual(os.listdir(outside), [])
                os.remove(os.path.join(t, "data", "reports")); os.makedirs(os.path.join(t, "data", "reports"))
                target = os.path.join(outside, "victim.md")
                with open(target, "w") as f: f.write("outside\n")
                os.symlink(target, os.path.join(t, "data", "reports", "STALE.md"))   # a linked report file
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(sr.main(["stale_report.py", "--today", "2026-11-27"]), 0)
                self.assertEqual(open(target).read(), "outside\n")
                p = os.path.join(t, "data", "reports", "STALE.md")
                self.assertFalse(os.path.islink(p)); self.assertIn("# Stale memory", open(p).read())
            finally:
                if env is None: os.environ.pop("MEMORY_ROOT", None)
                else: os.environ["MEMORY_ROOT"] = env


if __name__ == "__main__":
    unittest.main()
