"""Tests for tools/memory-flush-check (stdlib only, synthetic data)."""
import json, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "tools", "memory-flush-check", "memory_flush_check.py")
SECRET = "synthetic-sentence-that-must-not-be-echoed"


def run(*args):
    return subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True)


class FlushCheck(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.d = self._t.name
        self.addCleanup(self._t.cleanup)
        self.store = os.path.join(self.d, "store")
        os.makedirs(os.path.join(self.store, "data"))

    def facts(self, records, rel="data/FACTS.jsonl"):
        p = os.path.join(self.store, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write("\n".join(json.dumps(r) for r in records) + "\n")

    def notes(self, lines, name="notes.txt"):
        p = os.path.join(self.d, name)
        with open(p, "w") as f:
            f.write("\n".join(lines) + "\n")
        return p

    def jsonl(self, items):
        return self.notes([json.dumps(i) for i in items])

    def test_covered_ignores_case_space_and_trailing_punctuation(self):
        self.facts([{"text": "Example Person prefers   short answers.", "status": "active"}])
        r = run("--store", self.store, "--notes", self.jsonl([{"text": "example person prefers short answers!!"}]))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("covered: 1", r.stdout)

    def test_markdown_bullets(self):
        self.facts([{"text": "likes tea"}])
        n = self.notes(["# Notes", "", "- Likes tea.", "* works late", "plain line is ignored"])
        r = run("--store", self.store, "--notes", n)
        self.assertEqual(r.returncode, 1)
        self.assertIn("notes: 2, covered: 1, superseded: 0, missing: 1", r.stdout)
        self.assertIn("missing: line 4, subject_key (none)", r.stdout)

    def test_inactive_records_do_not_cover(self):
        for status in ("tombstoned", "revoked", "superseded"):
            self.facts([{"text": "a fact", "status": status}])
            r = run("--store", self.store, "--notes", self.jsonl([{"text": "a fact"}]))
            self.assertEqual(r.returncode, 1, status)

    def test_superseded_by_chain(self):
        self.facts([{"subject_key": "k.one", "text": "old", "status": "superseded", "superseded_by": "x"}])
        r = run("--store", self.store, "--notes", self.jsonl([{"subject_key": "k.one", "text": "old wording", "date": "2026-01-01"}]))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("superseded: 1", r.stdout)

    def test_superseded_by_newer_active_record(self):
        self.facts([{"subject_key": "k.two", "text": "new", "date": "2026-02-01"}])
        r = run("--store", self.store, "--notes", self.jsonl([{"subject_key": "k.two", "text": "old", "date": "2026-02-01"}]))
        self.assertEqual(r.returncode, 0)
        r = run("--store", self.store, "--notes", self.jsonl([{"subject_key": "k.two", "text": "newer", "date": "2026-03-01"}]))
        self.assertEqual(r.returncode, 1)
        self.assertIn("missing: line 1, subject_key k.two", r.stdout)

    def test_undated_note_with_existing_key_is_superseded(self):
        self.facts([{"subject_key": "k.three", "text": "anything"}])
        r = run("--store", self.store, "--notes", self.jsonl([{"subject_key": "k.three", "text": "other"}]))
        self.assertEqual(r.returncode, 0)
        self.assertIn("superseded: 1", r.stdout)

    def test_unknown_key_is_missing(self):
        self.facts([{"subject_key": "k.four", "text": "x"}])
        r = run("--store", self.store, "--notes", self.jsonl([{"subject_key": "k.other", "text": "y"}]))
        self.assertEqual(r.returncode, 1)

    def test_output_never_contains_note_text(self):
        self.facts([{"text": "something else"}])
        n = self.jsonl([{"subject_key": "k.five", "text": SECRET}])
        for extra in ([], ["--json"]):
            r = run("--store", self.store, "--notes", n, *extra)
            self.assertEqual(r.returncode, 1)
            self.assertNotIn(SECRET, r.stdout + r.stderr)
        out = json.loads(run("--store", self.store, "--notes", n, "--json").stdout)
        self.assertEqual(out["missing_items"], [{"line": 1, "subject_key": "k.five"}])
        self.assertEqual(out["missing"], 1)

    def test_config_data_dir_and_facts_file(self):
        with open(os.path.join(self.store, "memory.config.json"), "w") as f:
            json.dump({"data_dir": "records", "files": {"facts": "my-facts.jsonl"}}, f)
        self.facts([{"text": "in custom file"}], rel="records/my-facts.jsonl")
        r = run("--store", self.store, "--notes", self.jsonl([{"text": "In custom file"}]))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_config_data_dir_with_default_facts_name(self):
        with open(os.path.join(self.store, "memory.config.json"), "w") as f:
            json.dump({"data_dir": "records"}, f)
        self.facts([{"text": "in records"}], rel="records/FACTS.jsonl")
        self.assertEqual(run("--store", self.store, "--notes", self.jsonl([{"text": "in records"}])).returncode, 0)

    def test_bad_input_exits_two(self):
        n = self.jsonl([{"text": "x"}])
        self.assertEqual(run("--store", os.path.join(self.d, "nope"), "--notes", n).returncode, 2)
        self.assertEqual(run("--store", self.store, "--notes", n).returncode, 2)           # no facts file
        self.facts([{"text": "x"}])
        self.assertEqual(run("--store", self.store, "--notes", os.path.join(self.d, "none")).returncode, 2)
        bad = self.notes(["{not json " + SECRET])
        r = run("--store", self.store, "--notes", bad)
        self.assertEqual(r.returncode, 2)
        self.assertNotIn(SECRET, r.stderr)
        with open(os.path.join(self.store, "data", "FACTS.jsonl"), "w") as f:
            f.write("{broken\n")
        self.assertEqual(run("--store", self.store, "--notes", n).returncode, 2)
        self.assertEqual(run().returncode, 2)

    def test_data_dir_cannot_escape_store(self):
        with open(os.path.join(self.store, "memory.config.json"), "w") as f:
            json.dump({"data_dir": ".."}, f)
        with open(os.path.join(self.d, "FACTS.jsonl"), "w") as f:
            f.write(json.dumps({"text": "x"}) + "\n")
        self.assertEqual(run("--store", self.store, "--notes", self.jsonl([{"text": "x"}])).returncode, 2)


if __name__ == "__main__":
    unittest.main()
