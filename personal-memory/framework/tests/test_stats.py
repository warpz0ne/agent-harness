"""Tests for tools/stats.py (synthetic)."""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tools.stats as s

class Stats(unittest.TestCase):
    def test_each_table_counts_its_own_field(self):
        facts = [{"memory_type": "profile", "kind": "excerpt", "status": "excerpt", "category": "other"},
                 {"memory_type": "profile", "kind": "reported-fact", "status": "as-recorded", "category": "other"}]
        text = ("## FACTS.jsonl — 1 records as of 2020-01-01\n\n"
                "| `memory_type` | Records | Note |\n|---|---|---|\n| `profile` | 1 | note |\n\n"
                "| `kind` | Records |\n|---|---|\n| `excerpt` | 9 |\n| `reported-fact` | 9 |\n| `gone` | 4 |\n\n"
                "| `status` | Records |\n|---|---|\n| `excerpt` | 9 |\n")
        out, missing = s.rewrite_stats(text, 2, s.counts(facts), "2020-02-02", "FACTS.jsonl")
        self.assertIn("— 2 records as of 2020-02-02", out)
        self.assertIn("| `profile` | 2 | note |", out)
        self.assertEqual(out.count("| `excerpt` | 1 |"), 2)          # shared value counted per field, not summed
        self.assertIn("| `gone` | 0 |", out)
        self.assertEqual(missing, ["category=other", "status=as-recorded"])

    def test_rerun_with_same_counts_keeps_the_date(self):
        facts = [{"memory_type": "profile", "kind": "excerpt", "status": "excerpt", "category": "other"}]
        text = ("## FACTS.jsonl — 1 records as of 2020-01-01\n\n"
                "| `kind` | Records |\n|---|---|\n| `excerpt` | 1 |\n")
        out, _ = s.stable_rewrite(text, 1, s.counts(facts), "2020-02-02", "FACTS.jsonl")
        self.assertEqual(out, text)
        out, _ = s.stable_rewrite(text, 2, s.counts(facts * 2), "2020-02-02", "FACTS.jsonl")
        self.assertIn("— 2 records as of 2020-02-02", out)

if __name__ == "__main__":
    unittest.main()
