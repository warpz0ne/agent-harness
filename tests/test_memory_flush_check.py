"""Tests for tools/memory-flush-check (stdlib only, synthetic stores that are not laid out like the kit's)."""
import json, os, shlex, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "tools", "memory-flush-check", "memory_flush_check.py")
SECRET = "synthetic-sentence-that-must-not-be-echoed"
HIT = "synthetic-search-output-that-must-not-be-echoed"

# A stand-in for a bring-your-own store's search command: it takes "--db FILE" and a query as its last argument,
# prints every record that contains the query (case-insensitive) and exits 0. It logs each query it receives.
SEARCH = '''import os, sys
db, query = sys.argv[2], sys.argv[-1]
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "queries.log"), "a") as f:
    f.write(query + "\\n")
with open(db) as f:
    for line in f:
        if query.lower() in line.lower():
            print("%s %s" % ("''' + HIT + '''", line.strip()))
'''

GOOD = {"contract": "1", "write": "pull_request", "required_checks": "[ci, privacy-review]", "merge": "cautious",
        "gate_paths": "[.kit/**, .github/**, memory-store.yml]"}


def run(*args):
    return subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True)


class FlushCheck(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.d = self._t.name
        self.addCleanup(self._t.cleanup)
        self.store = os.path.join(self.d, "my store")                       # a path with a space, and no kit layout
        os.makedirs(os.path.join(self.store, "bin"))
        with open(os.path.join(self.store, "bin", "lookup.py"), "w") as f:
            f.write(SEARCH)

    def config(self, search=None, **over):
        c = dict(GOOD, **over)
        c["search"] = search if search is not None else "%s bin/lookup.py --db records.txt" % shlex.quote(sys.executable)
        text = "# a bring-your-own store\n" + "".join("%s: %s\n" % (k, v) for k, v in c.items() if v is not None)
        with open(os.path.join(self.store, "memory-store.yml"), "w") as f:
            f.write(text)

    def records(self, *lines):
        with open(os.path.join(self.store, "records.txt"), "w") as f:
            f.write("\n".join(lines) + "\n")

    def queries(self):
        with open(os.path.join(self.store, "bin", "queries.log")) as f:
            return f.read().splitlines()

    def notes(self, lines, name="notes.txt"):
        p = os.path.join(self.d, name)
        with open(p, "w") as f:
            f.write("\n".join(lines) + "\n")
        return p

    def jsonl(self, items):
        return self.notes([json.dumps(i) for i in items])

    def ready(self):
        self.config()
        self.records("Example Person prefers short answers", "likes tea")

    def test_covered_and_missing_through_the_declared_search(self):
        self.ready()
        n = self.notes(["# Notes", "", "- Likes   TEA", "* works late", "plain line is ignored"])
        r = run("--store", self.store, "--notes", n)
        self.assertEqual(r.returncode, 1)
        self.assertIn("notes: 2, covered: 1, missing: 1", r.stdout)
        self.assertIn("missing: line 4, subject_key (none)", r.stdout)
        self.assertEqual(self.queries(), ["Likes TEA", "works late"])           # the note text is the last argument

    def test_all_covered_exits_zero_and_jsonl_notes(self):
        self.ready()
        r = run("--store", self.store, "--notes", self.jsonl([{"subject_key": "k.one", "text": "prefers short answers"}]))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("covered: 1", r.stdout)

    def test_note_without_text_is_searched_by_its_key(self):
        self.ready()
        self.records("subject k.two is recorded")
        self.assertEqual(run("--store", self.store, "--notes", self.jsonl([{"subject_key": "k.two"}])).returncode, 0)
        self.assertEqual(run("--store", self.store, "--notes", self.jsonl([{"subject_key": "k.other"}])).returncode, 1)
        self.assertEqual(run("--store", self.store, "--notes", self.jsonl([{"date": "2026-01-01"}])).returncode, 1)

    def test_query_is_one_argument_and_never_goes_through_a_shell(self):
        self.ready()
        marker = os.path.join(self.d, "injected")
        text = "x $(touch %s); touch %s | `id` 'q' \"d\" && y" % (marker, marker)
        r = run("--store", self.store, "--notes", self.jsonl([{"text": text}]))
        self.assertEqual(r.returncode, 1)
        self.assertFalse(os.path.exists(marker))
        self.assertEqual(self.queries(), [text])

    def test_output_never_contains_note_text_or_search_output(self):
        self.ready()
        self.records(SECRET + " is stored")
        covered = self.notes([json.dumps({"subject_key": "k.five", "text": SECRET})], "covered.txt")
        missing = self.notes([json.dumps({"subject_key": "k.six", "text": SECRET + " but not stored"})], "missing.txt")
        for n, code in ((covered, 0), (missing, 1)):
            for extra in ([], ["--json"]):
                r = run("--store", self.store, "--notes", n, *extra)
                self.assertEqual(r.returncode, code)
                self.assertNotIn(SECRET, r.stdout + r.stderr)
                self.assertNotIn(HIT, r.stdout + r.stderr)
        out = json.loads(run("--store", self.store, "--notes", missing, "--json").stdout)
        self.assertEqual(out["missing_items"], [{"line": 1, "subject_key": "k.six"}])
        self.assertEqual((out["missing"], out["covered"], out["total"]), (1, 0, 1))

    def test_a_missing_memory_store_yml_fails_loudly_with_no_fallback(self):
        os.makedirs(os.path.join(self.store, "data"))
        with open(os.path.join(self.store, "data", "FACTS.jsonl"), "w") as f:       # the old layout is not read
            f.write(json.dumps({"text": "a fact", "status": "active"}) + "\n")
        r = run("--store", self.store, "--notes", self.jsonl([{"text": "a fact"}]))
        self.assertEqual(r.returncode, 2)
        self.assertIn("memory-store.yml", r.stderr)

    def test_invalid_memory_store_yml_exits_two(self):
        n = self.jsonl([{"text": "likes tea"}])
        self.records("likes tea")
        bad = [dict(contract="2"), dict(contract="one"), dict(contract=None), dict(search=" "),
               dict(write="direct"), dict(write=None), dict(required_checks="[ci]"), dict(required_checks="[privacy-review]"),
               dict(required_checks="ci"), dict(merge="whenever"), dict(merge=None), dict(gate_paths=None),
               dict(gate_paths="memory-store.yml"), dict(gate_paths="[a, ]"), dict(required_checks="[ci, privacy-review")]
        for over in bad:
            self.config(**over)
            r = run("--store", self.store, "--notes", n)
            self.assertEqual(r.returncode, 2, over)
            self.assertIn("memory-store.yml", r.stderr, over)
        for text in ("contract: 1\ncontract: 1\n", "  indented: 1\n", "just words\n", "- a list\n", "contract:1\n"):
            with open(os.path.join(self.store, "memory-store.yml"), "w") as f:
                f.write(text)
            self.assertEqual(run("--store", self.store, "--notes", n).returncode, 2, text)

    def test_valid_variants_are_accepted(self):
        self.records("likes tea")
        n = self.jsonl([{"text": "likes tea"}])
        for over in (dict(merge="auto_on_green"), dict(gate_paths="[]"), dict(required_checks="[ci, privacy-review, extra]"),
                     dict(required_checks='["ci", "privacy-review"]'), dict(merge="cautious  # owner approval")):
            self.config(**over)
            self.assertEqual(run("--store", self.store, "--notes", n).returncode, 0, over)

    def test_search_command_failures_exit_two(self):
        self.records("likes tea")
        n = self.jsonl([{"text": "likes tea"}])
        for search in ("%s -c 'import sys; sys.exit(3)'" % shlex.quote(sys.executable), "no-such-command-here",
                       "%s 'unterminated" % shlex.quote(sys.executable)):
            self.config(search=search)
            r = run("--store", self.store, "--notes", n)
            self.assertEqual(r.returncode, 2, search)
            self.assertNotIn("likes tea", r.stderr)

    def test_search_runs_with_the_store_as_working_directory(self):
        self.records("likes tea")
        self.config(search="%s bin/lookup.py --db records.txt" % shlex.quote(sys.executable))
        self.assertEqual(run("--store", self.store, "--notes", self.jsonl([{"text": "likes tea"}])).returncode, 0)

    def test_bad_input_exits_two(self):
        self.ready()
        n = self.jsonl([{"text": "likes tea"}])
        self.assertEqual(run("--store", os.path.join(self.d, "nope"), "--notes", n).returncode, 2)
        self.assertEqual(run("--store", self.store, "--notes", os.path.join(self.d, "none")).returncode, 2)
        bad = self.notes(["{not json " + SECRET])
        r = run("--store", self.store, "--notes", bad)
        self.assertEqual(r.returncode, 2)
        self.assertNotIn(SECRET, r.stderr)
        self.assertEqual(run().returncode, 2)


if __name__ == "__main__":
    unittest.main()
