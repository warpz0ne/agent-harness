"""tools/memeval.py on the synthetic example question set (templates/eval/) (v0.3.0).
Run: python3 -m unittest discover -s framework/tests"""
import contextlib, io, json, os, sys, tempfile, unittest
FRAMEWORK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, FRAMEWORK)
import tools.factcheck as fc
import tools.graphlib as g
import tools.memeval as me
import tools.search as search

EV = os.path.join(FRAMEWORK, "templates", "eval")
FACTS = g.load(os.path.join(EV, "FACTS.example.jsonl"))
QUESTIONS = g.load(os.path.join(EV, "QUESTIONS.example.jsonl"))
TODAY = "2026-11-27"


class Examples(unittest.TestCase):
    def test_example_store_is_valid_and_synthetic(self):
        for r in FACTS: self.assertEqual(fc.validate_fact(r, where=r["id"]), [])
        for r in FACTS:
            if r["text"]: self.assertIn("invented example", r["text"])
    def test_ten_questions_two_per_category(self):
        self.assertEqual(len(QUESTIONS), 10)
        self.assertEqual(sorted(q["category"] for q in QUESTIONS), sorted(list(me.CATEGORIES) * 2))
        self.assertEqual(me.validate(QUESTIONS, {r["id"] for r in FACTS}), [])
    def test_examples_score_perfectly(self):
        s, rows = me.run(QUESTIONS, FACTS, today=TODAY)
        self.assertEqual((s["recall"], s["hit_rate"], s["stale_answer_rate"], s["leaks"]), (1.0, 1.0, 0.0, 0), rows)


class Metrics(unittest.TestCase):
    def test_leaks_are_counted_when_the_tier_ceiling_is_dropped(self):
        qs = [dict(q) for q in QUESTIONS if q["category"] == "should-refuse"]
        for q in qs: q.pop("max_tier")
        s, _ = me.run(qs, FACTS, today=TODAY)
        self.assertEqual(s["leaks"], 2)
    def test_stale_answers_are_counted_when_valid_time_is_ignored(self):
        real = search.Index._eligible
        search.Index._eligible = staticmethod(lambda r, day, inc: r.get("status") not in search.DEAD)
        try: s, _ = me.run(QUESTIONS, FACTS, today=TODAY)
        finally: search.Index._eligible = staticmethod(real)
        self.assertGreater(s["stale_answer_rate"], 0)
    def test_missing_answer_lowers_recall(self):
        q = dict(QUESTIONS[0], question="nothing matches this zebra")
        s, rows = me.run([q], FACTS, today=TODAY)
        self.assertEqual((s["recall"], rows[0]["missing"]), (0.0, q["expect_ids"]))
    def test_validation(self):
        ids = {r["id"] for r in FACTS}
        bad = [{"id": "a", "category": "nope", "question": "x", "expect_ids": ["pm-000000000000"]},
               {"id": "a", "category": "multi-hop", "question": "x", "expect_ids": [FACTS[0]["id"]]},
               {"id": "b", "category": "temporal", "question": "x", "expect_ids": [FACTS[0]["id"]]},
               {"id": "c", "category": "should-refuse", "question": "x"},
               {"id": "d", "category": "single-fact", "question": "x", "expect_ids": [FACTS[0]["id"]], "extra": 1}]
        errs = me.validate(bad, ids)
        for frag in ("category must be", "not in the fact store", "duplicate id", "two or more", "needs as_of",
                     "should-refuse needs", "unknown fields"):
            self.assertTrue(any(frag in e for e in errs), frag)


class Cli(unittest.TestCase):
    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out): code = me.main(["memeval.py", *args])
        return code, out.getvalue()
    def test_examples_pass_thresholds(self):
        code, out = self.run_cli("--questions", os.path.join(EV, "QUESTIONS.example.jsonl"),
                                 "--facts", os.path.join(EV, "FACTS.example.jsonl"), "--today", TODAY,
                                 "--min-recall", "0.9", "--max-stale-rate", "0")
        self.assertEqual(code, 0, out); self.assertIn("leaks 0", out)
    def test_threshold_miss_fails(self):
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, "q.jsonl")
            with open(p, "w") as f:
                for q in QUESTIONS:
                    q = dict(q); q.pop("max_tier", None); f.write(json.dumps(q) + "\n")
            code, out = self.run_cli("--questions", p, "--facts", os.path.join(EV, "FACTS.example.jsonl"), "--today", TODAY)
        self.assertEqual(code, 1); self.assertIn("FAIL leaks", out)
    def test_no_questions_file(self):
        self.assertEqual(self.run_cli("--questions", "/nonexistent/q.jsonl")[0], 0)
        self.assertEqual(self.run_cli("--questions", "/nonexistent/q.jsonl", "--require")[0], 1)


class Templates(unittest.TestCase):
    def test_workflow_templates_run_the_tools(self):
        wf = os.path.join(FRAMEWORK, "templates", "workflows")
        with open(os.path.join(wf, "memeval.yml")) as f: t = f.read()
        self.assertIn("framework/tools/memeval.py", t); self.assertIn("--max-leaks 0", t)
        self.assertIn("persist-credentials: false", t); self.assertIn("contents: read", t)
        with open(os.path.join(wf, "stale-report.yml")) as f: t = f.read()
        self.assertIn("framework/tools/stale_report.py", t); self.assertIn("cron:", t); self.assertIn("contents: read", t)


if __name__ == "__main__":
    unittest.main()
