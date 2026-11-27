"""tools/search.py: derived FTS5 index over the fact store, honouring valid time, supersession and tiers (v0.3.0).
Uses the synthetic eval example store (templates/eval/). Run: python3 -m unittest discover -s framework/tests"""
import contextlib, io, json, os, shutil, sys, tempfile, types, unittest
FRAMEWORK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, FRAMEWORK)
import tools.config as config
import tools.graphlib as g
import tools.search as search

EXAMPLE = os.path.join(FRAMEWORK, "templates", "eval", "FACTS.example.jsonl")
FACTS = g.load(EXAMPLE)
BY = {r["text"].split(" (")[0]: r for r in FACTS if r.get("text")}
def fid(prefix): return next(r["id"] for t, r in BY.items() if t.startswith(prefix))


class Query(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.idx = search.Index(":memory:"); cls.idx.build(FACTS)
    @classmethod
    def tearDownClass(cls): cls.idx.close()
    def ids(self, q, **kw): return [h["id"] for h in self.idx.query(q, **kw)]

    def test_basic_match_and_stemming(self):
        self.assertEqual(self.ids("aisle seat flights", as_of="2026-11-27")[0], fid("The owner prefers an aisle seat"))
        self.assertIn(fid("Example Person lives"), self.ids("living harbor", as_of="2026-11-27"))
    def test_query_syntax_is_not_injectable(self):
        for q in ('seat" OR text:*', "NEAR(seat flights)", "seat AND", "*", '"', ""):
            self.idx.query(q, as_of="2026-11-27")                             # no sqlite error
        self.assertEqual(self.idx.query("", as_of="2026-11-27"), [])
    def test_valid_time(self):
        old, new = fid("The owner worked at Example Corp"), fid("The owner works at Example Labs")
        q = "Corp Labs analyst engineer"
        self.assertEqual(self.ids(q, as_of="2020-05-01"), [old])
        self.assertEqual(self.ids(q, as_of="2026-11-27"), [new])
        self.assertEqual(self.ids(q, as_of="2022-06-01"), [new], "valid_to is exclusive: the windows meet")
        self.assertEqual(self.ids(q, as_of="2022-05-31"), [old])
        self.assertEqual(self.ids(q, as_of="2010-01-01"), [], "neither had started")
    def test_superseded_match_returns_the_replacement(self):
        hits = self.idx.query("seven morning briefing", as_of="2026-11-27")
        new, old = fid("The owner wants the morning briefing at eight"), fid("The owner wants the morning briefing at seven")
        self.assertEqual(hits[0]["id"], new)
        self.assertNotIn(old, [h["id"] for h in hits])
        both = self.ids("morning briefing", as_of="2026-11-27", include_superseded=True)
        self.assertIn(old, both); self.assertIn(new, both)
    def test_tombstoned_never_indexed(self):
        self.assertEqual(self.ids("gym", include_superseded=True), [])
        n = self.idx.con.execute("SELECT count(*) FROM fact").fetchone()[0]
        self.assertEqual(n, sum(1 for r in FACTS if r["status"] not in ("tombstoned", "revoked")))
    def test_tier_filter_fails_closed(self):
        vacc = fid("A family member's 2025 vaccination record")
        self.assertIn(vacc, self.ids("vaccination record"))
        self.assertNotIn(vacc, self.ids("vaccination record", max_tier=2))
        untiered = dict(FACTS[0]); untiered.pop("tier"); untiered["id"] = "pm-000000000000"
        idx = search.Index(); idx.build([untiered])
        self.assertEqual([h["id"] for h in idx.query(untiered["text"], max_tier=2)], [])
        self.assertEqual(idx.query(untiered["text"], max_tier=3)[0]["tier"], None); idx.close()
    def test_tier_ceiling_applies_before_following_supersession(self):
        """A match above the reader's ceiling is never used to route to its replacement, nor named in a flag."""
        new, old = fid("The owner wants the morning briefing at eight"), fid("The owner wants the morning briefing at seven")
        recs = []
        for r in FACTS:
            r = dict(r)
            if r["id"] == old: r["tier"] = 3
            if r["id"] == new: r["tier"] = 1; r["text"] = "Briefing time changed."   # the replacement does not match
            recs.append(r)
        idx = search.Index(); idx.build(recs)
        try:
            hits = idx.query("seven", as_of="2026-11-27", max_tier=2)
            self.assertNotIn(new, [h["id"] for h in hits])
            self.assertFalse([f for h in hits for f in h["flags"] if old in f])
            self.assertEqual(idx.query("seven", as_of="2026-11-27", max_tier=3)[0]["id"], new)
        finally: idx.close()
    def test_filters(self):
        self.assertTrue(all(h["category"] == "family" for h in self.idx.query("Example Person", category="family")))
        self.assertTrue(all(h["memory_class"] == "rule" for h in self.idx.query("morning briefing", memory_class="rule")))
        ent = self.idx.query("Example", entity="per-example-person")
        self.assertTrue(ent and all("Example Person" in h["text"] for h in ent))
    def test_graph_expansion(self):
        edge = {"from": "per-example-person", "to": "org-example-club", "type": "member-of", "status": "active"}
        club = dict(BY["The Example Club membership fee is paid with the travel rewards card"], entities=["org-example-club"])
        idx = search.Index(); idx.build([club], [edge])
        self.assertEqual(idx.query("membership fee card", entity="per-example-person"), [])
        self.assertEqual(len(idx.query("membership fee card", entity="per-example-person", expand=True)), 1); idx.close()
    def test_flags(self):
        r = dict(BY["The owner prefers an aisle seat on flights"], review_by="2026-01-01", status="conflict-pending")
        idx = search.Index(); idx.build([r])
        self.assertEqual(idx.query("aisle seat", as_of="2026-11-27")[0]["flags"], ["conflict-pending", "past-review_by"]); idx.close()
    def test_bad_as_of(self):
        with self.assertRaises(ValueError): self.idx.query("seat", as_of="2026")


class Embeddings(unittest.TestCase):
    def test_off_by_default(self):
        self.assertIsNone(search.load_embedder(config.DEFAULTS))
        self.assertFalse(config.DEFAULTS["search"]["embeddings"]["enabled"])
    def test_local_hook_fuses_with_bm25(self):
        calls = []
        def embed(texts):
            calls.append(len(texts))
            return [[t.lower().count(ch) for ch in "aeioulnrst"] for t in texts]
        idx = search.Index(embed=embed); idx.build(FACTS)
        hits = idx.query("oat milk flat white", as_of="2026-11-27")
        self.assertEqual(hits[0]["id"], fid("The owner's usual coffee order")); self.assertGreaterEqual(len(calls), 2)
        idx.close()
    def test_hook_needs_a_module(self):
        with self.assertRaises(ValueError): search.load_embedder({"search": {"embeddings": {"enabled": True}}})


class OnDisk(unittest.TestCase):
    def test_rebuilds_when_the_store_changes_and_is_gitignored(self):
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(os.path.join(t, "data"))
            shutil.copy(EXAMPLE, os.path.join(t, "data", "FACTS.jsonl"))
            with open(os.path.join(t, "memory.config.json"), "w") as f: json.dump({"data_dir": "data"}, f)
            env = os.environ.get("MEMORY_ROOT"); os.environ["MEMORY_ROOT"] = t
            try:
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(search.main(["search.py", "query", "aisle seat", "--json"]), 0)
                self.assertEqual(json.loads(out.getvalue())[0]["id"], fid("The owner prefers an aisle seat"))
                p = search.index_path()
                self.assertTrue(p.startswith(os.path.join(t, ".memory-index")) and os.path.isfile(p))
                sha = search.Index(p).meta()["source_sha256"]
                with open(os.path.join(t, "data", "FACTS.jsonl"), "a") as f:
                    f.write(json.dumps(dict(FACTS[0], id="pm-111111111111", text="A new record about kayaks.")) + "\n")
                idx = search.open_index()
                self.assertNotEqual(idx.meta()["source_sha256"], sha)
                self.assertEqual(idx.query("kayaks")[0]["id"], "pm-111111111111"); idx.close()
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(search.main(["search.py", "status"]), 0)
                    self.assertEqual(search.main(["search.py", "build"]), 0)
                    self.assertEqual(search.main(["search.py", "query", "seat", "--as-of", "bad"]), 2)
            finally:
                if env is None: os.environ.pop("MEMORY_ROOT", None)
                else: os.environ["MEMORY_ROOT"] = env
    def _repo(self, t, **cfg):
        os.makedirs(os.path.join(t, "data"))
        shutil.copy(EXAMPLE, os.path.join(t, "data", "FACTS.jsonl"))
        with open(os.path.join(t, "memory.config.json"), "w") as f: json.dump({"data_dir": "data", **cfg}, f)
    def _in(self, t, fn):
        env = os.environ.get("MEMORY_ROOT"); os.environ["MEMORY_ROOT"] = t
        try: return fn()
        finally:
            if env is None: os.environ.pop("MEMORY_ROOT", None)
            else: os.environ["MEMORY_ROOT"] = env
    def test_index_never_written_through_a_link_or_outside_the_root(self):
        import tools.safefs as safefs
        with tempfile.TemporaryDirectory() as t, tempfile.TemporaryDirectory() as outside:
            self._repo(t)
            os.symlink(outside, os.path.join(t, ".memory-index"))          # a linked index folder
            with self.assertRaises(safefs.UnsafePath): self._in(t, search.open_index)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(self._in(t, lambda: search.main(["search.py", "query", "seat"])), 2)
            self.assertEqual(os.listdir(outside), [])
            os.remove(os.path.join(t, ".memory-index"))
            os.makedirs(os.path.join(t, ".memory-index"))
            with open(os.path.join(t, ".memory-index", ".gitignore"), "w") as f: f.write(search.GITIGNORE)
            target = os.path.join(outside, "keep.sqlite")
            with open(target, "w") as f: f.write("outside\n")
            os.symlink(target, os.path.join(t, ".memory-index", "search.sqlite"))   # a linked index file
            self._in(t, search.open_index).close()
            self.assertEqual(open(target).read(), "outside\n")
            self.assertFalse(os.path.islink(os.path.join(t, ".memory-index", "search.sqlite")))
        for bad in ("/tmp/x.sqlite", "../x.sqlite", "a/../../x.sqlite", "data/idx.sqlite", "README.md", "x.sqlite",
                    ".git/config", ".git/x.sqlite", "idx/.git/x.sqlite", ".GIT/x.sqlite", "idx/notes.md", "data/sub/x.sqlite"):
            with tempfile.TemporaryDirectory() as t:
                self._repo(t, search_index=bad)
                with self.assertRaises(safefs.UnsafePath, msg=bad): self._in(t, search.open_index)
    def test_index_folder_must_be_dedicated(self):
        import tools.safefs as safefs
        with tempfile.TemporaryDirectory() as t:                            # a folder holding a tracked file
            self._repo(t, search_index="docs/search.sqlite")
            os.makedirs(os.path.join(t, "docs"))
            with open(os.path.join(t, "docs", "GUIDE.md"), "w") as f: f.write("tracked\n")
            with self.assertRaises(safefs.UnsafePath): self._in(t, search.open_index)
            with open(os.path.join(t, "docs", ".gitignore"), "w") as f: f.write(search.GITIGNORE)
            with self.assertRaises(safefs.UnsafePath): self._in(t, search.open_index)   # marker or not, never shared
            self.assertEqual(sorted(os.listdir(os.path.join(t, "docs"))), [".gitignore", "GUIDE.md"])
        with tempfile.TemporaryDirectory() as t:                            # the index file name already taken, no marker
            self._repo(t, search_index="idx/search.sqlite")
            os.makedirs(os.path.join(t, "idx"))
            with open(os.path.join(t, "idx", "search.sqlite"), "w") as f: f.write("someone's file\n")
            with self.assertRaises(safefs.UnsafePath): self._in(t, search.open_index)
            self.assertEqual(open(os.path.join(t, "idx", "search.sqlite")).read(), "someone's file\n")
        with tempfile.TemporaryDirectory() as t:                            # a folder holding the data directory
            self._repo(t, search_index="data/../x.sqlite")
            with self.assertRaises(safefs.UnsafePath): self._in(t, search.open_index)
        with tempfile.TemporaryDirectory() as t:                            # a new folder is created and kept dedicated
            self._repo(t, search_index="cache/idx/search.sqlite")
            idx = self._in(t, search.open_index); self.assertTrue(idx.query("aisle seat")); idx.close()
            self.assertEqual(sorted(os.listdir(os.path.join(t, "cache", "idx"))), [".gitignore", "search.sqlite"])
            idx = self._in(t, search.open_index); idx.close()               # reopened from disk, still current
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(self._in(t, lambda: search.main(["search.py", "status"])), 0)
            self.assertIn("current", out.getvalue())

    def test_index_written_through_the_held_folder_even_if_it_is_swapped(self):
        """The folder is held by descriptor: swapping it for a link after it was opened cannot redirect the write."""
        import tools.safefs as safefs
        with tempfile.TemporaryDirectory() as t, tempfile.TemporaryDirectory() as outside:
            os.makedirs(os.path.join(t, "idx"))
            fd = safefs.open_dir(t, "idx", create=False)
            try:
                os.rename(os.path.join(t, "idx"), os.path.join(t, "idx-moved"))
                os.symlink(outside, os.path.join(t, "idx"))
                safefs.write_at(fd, "search.sqlite", b"data")
                self.assertEqual(safefs.read_at(fd, "search.sqlite"), b"data")
            finally:
                os.close(fd)
            self.assertEqual(os.listdir(outside), [])
            self.assertEqual(os.listdir(os.path.join(t, "idx-moved")), ["search.sqlite"])
            with self.assertRaises(safefs.UnsafePath): safefs.open_dir(t, "idx", create=False)
            with self.assertRaises(safefs.UnsafePath): safefs.open_dir(t, "idx/sub")
            os.symlink(os.path.join(t, "idx-moved", "search.sqlite"), os.path.join(t, "idx-moved", "l.sqlite"))
            fd = safefs.open_dir(t, "idx-moved", create=False)
            try:
                with self.assertRaises(safefs.UnsafePath): safefs.read_at(fd, "l.sqlite")
            finally:
                os.close(fd)

    def test_index_dir_is_ignored(self):
        """The index directory carries its own .gitignore ("*"), so it is never committed even when the repository
        root's .gitignore does not name it; the framework's and the template root's .gitignore name it too."""
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(os.path.join(t, "data"))
            shutil.copy(EXAMPLE, os.path.join(t, "data", "FACTS.jsonl"))
            with open(os.path.join(t, "memory.config.json"), "w") as f: json.dump({"data_dir": "data"}, f)
            env = os.environ.get("MEMORY_ROOT"); os.environ["MEMORY_ROOT"] = t
            try: search.open_index().close()
            finally:
                if env is None: os.environ.pop("MEMORY_ROOT", None)
                else: os.environ["MEMORY_ROOT"] = env
            with open(os.path.join(t, ".memory-index", ".gitignore")) as f: self.assertIn("\n*\n", f.read())
        with open(os.path.join(FRAMEWORK, ".gitignore")) as f: self.assertIn(".memory-index/", f.read())

if __name__ == "__main__":
    unittest.main()
