"""Tests for tools/graph_summary.py (synthetic)."""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tools.graph_summary as s

N = [{"id": "per-a", "type": "person", "tier": 1, "confidence": "document"},
     {"id": "org-b", "type": "organisation", "tier": 2, "confidence": "derived",
      "gap": {"missing": "x", "who": "owner question", "where": "cards"}}]
E = [{"id": "edg-1", "type": "owns", "tier": 2, "confidence": "document"}]
D = [{"id": "ddl-1", "kind": "review", "status": "open", "tier": 0, "confidence": "derived",
      "gap": {"missing": "y", "who": "lookup session", "where": "files"}}]
J = [{"id": "dec-1", "attrs": {"domain": "money"}, "tier": 1, "confidence": "owner-statement"}]

class Summary(unittest.TestCase):
    def test_counts(self):
        c = s.counts_section(N, E, D, J)
        self.assertIn("2 nodes, 1 edges, 1 deadlines, 1 decisions; 2 records carry an open gap.", c)
        self.assertIn("| person | 1 |", c); self.assertIn("| 2 financial / legal / identity | 2 |", c)
    def test_gaps_grouped(self):
        gp = s.gaps_section(N, E, D, J)
        self.assertIn("## Open gaps (2)", gp); self.assertIn("### Owner question (1)", gp); self.assertIn("- `ddl-1`", gp)
    def test_replace_keeps_hand_written_parts(self):
        text = "# T\n\nintro\n\n## Counts\n\nold\n\n## Conventions\n\nkeep me\n\n## Open gaps (9)\n\nold gaps\n"
        out = s.replace_section(text, r"^## Counts\s*$", "## Counts\n\nnew\n")
        out = s.replace_section(out, r"^## Open gaps \(\d+\)\s*$", "## Open gaps (1)\n\nnew gaps\n")
        self.assertIn("intro", out); self.assertIn("keep me", out); self.assertIn("new gaps", out)
        self.assertNotIn("old", out)

if __name__ == "__main__":
    unittest.main()
