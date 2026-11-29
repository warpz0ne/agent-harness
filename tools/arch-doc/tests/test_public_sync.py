import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from public_sync import check  # noqa: E402

CH = "docs/architecture/chapters/14-keeping-it-current.md"


class PublicSync(unittest.TestCase):
    def test_unrelated_change_passes(self):
        self.assertTrue(check(["README.md"], "")[0])

    def test_chapter_without_article_fails(self):
        ok, msg = check([CH], "")
        self.assertFalse(ok)
        self.assertIn(CH, msg)

    def test_decision_without_article_fails(self):
        self.assertFalse(check(["docs/decisions/0003-jev-takeover-card.md"], "")[0])

    def test_with_article_passes(self):
        self.assertTrue(check([CH, "docs/architecture/public/post.md"], "")[0])

    def test_opt_out_line_passes(self):
        self.assertTrue(check([CH], "x\nPublic-article: no change needed (typo fix)\n")[0])

    def test_opt_out_needs_reason(self):
        self.assertFalse(check([CH], "Public-article: no change needed ()\n")[0])
        self.assertFalse(check([CH], "Public-article: no change needed\n")[0])


if __name__ == "__main__":
    unittest.main()
