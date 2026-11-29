"""Tests for tools/arch-doc/schedules.py and notes_typography.py (standard library only)."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sch = load("schedules")
typo = load("notes_typography")


class PlainET(unittest.TestCase):
    def test_weekly(self):
        self.assertEqual(sch.plain_et("17 13 * * 1"), "Mondays, 9:17 AM EDT / 8:17 AM EST")

    def test_weekly_previous_day_in_et(self):
        self.assertTrue(sch.plain_et("30 2 * * 2").startswith("Mondays, 10:30 PM EDT"))

    def test_monthly(self):
        self.assertEqual(sch.plain_et("0 10 1 * *"), "day 1 of each month, 6:00 AM EDT / 5:00 AM EST")

    def test_complex_cron_is_left_raw(self):
        self.assertEqual(sch.plain_et("*/15 * * * *"), "`*/15 * * * *` (UTC)")


class Crons(unittest.TestCase):
    def test_reads_only_the_schedule_block(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "w.yml"
            f.write_text('on:\n  schedule:\n    - cron: "0 9 * * 1"  # note\n  # comment\n    - cron: \'5 1 * * *\'\n'
                         '  push:\njobs:\n  x:\n    steps:\n      - cron: "1 1 1 1 1"\n')
            self.assertEqual(sch.crons(f), ["0 9 * * 1", "5 1 * * *"])


class Render(unittest.TestCase):
    CH = ("x\n<!-- schedules:assistant:begin -->\n<!-- schedules:assistant:end -->\n"
          "<!-- schedules:actions:begin -->\n<!-- schedules:actions:end -->\n")
    REG = {"repos": ["harness", "other"], "purposes": {},
           "jobs": [{"id": "a", "kind": "orchestrator-run", "rule": {"cron": "0 0 * * *", "tz": "America/New_York"},
                     "purpose": "Do it"},
                    {"id": "b", "kind": "provider-native", "rule": {"note": "hourly"}, "purpose": "panel"}],
           "repo_run_jobs": [{"id": "other/w", "kind": "repo-run", "repo": "other", "workflow": ".github/workflows/w.yml",
                              "rule": {"cron": "0 9 * * 1", "tz": "Etc/UTC"}, "when_et": "Mondays", "purpose": "kept"}]}

    def test_keeps_entries_of_repos_not_given(self):
        with tempfile.TemporaryDirectory() as d:
            text, reg = sch.render(self.CH, self.REG, {"harness": Path(d)})
        self.assertIn("| other | w.yml | `0 9 * * 1` | Mondays | kept |", text)
        self.assertIn("| `a` | orchestrator-run | `0 0 * * *` | Do it |", text)
        self.assertIn("| `b` | provider-native | hourly | panel |", text)
        self.assertEqual([j["id"] for j in reg["repo_run_jobs"]], ["other/w"])

    def test_missing_markers_fail(self):
        with self.assertRaises(sch.Fail):
            sch.render("nothing", dict(self.REG), {})


def _spec_root():
    import sys
    sys.path.insert(0, str(HERE))
    from _root import repo_root
    return repo_root()


class Typography(unittest.TestCase):
    @unittest.skipUnless((_spec_root() / "docs/architecture/public").is_dir()
                         and (_spec_root() / "config/arch-doc.data.json").is_file(),
                         "needs a consuming repo with docs/architecture and config/arch-doc.data.json")
    def test_styles_a_real_public_build(self):
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["python3", str(HERE / "build.py"), "--profile", "public", "--out", d, "--date", "2026-11-26"],
                           check=True, capture_output=True)
            out = typo.transform((Path(d) / "report.html").read_text(encoding="utf-8"))
        self.assertEqual(out.count("family=Inter"), 1)
        self.assertIn("--f-figure: var(--f-sketch);", out)
        self.assertIn("font-size: 19px; line-height: 1.7; letter-spacing: .01em;", out)
        self.assertNotIn("--ink: #1d2126; --ink-soft", out)

    def test_refuses_an_unexpected_build(self):
        with self.assertRaises(ValueError):
            typo.transform("<style>body{}</style>")


if __name__ == "__main__":
    unittest.main()
