"""Tests for tools/config.py (synthetic only). Run: python3 -m unittest discover -s framework/tests"""
import json, os, sys, tempfile, unittest
FRAMEWORK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, FRAMEWORK)
import tools.config as config
import tools.graphlib as g

class Config(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(); self.old = os.environ.get("MEMORY_ROOT")
        os.environ["MEMORY_ROOT"] = self.dir.name
    def tearDown(self):
        if self.old is None: os.environ.pop("MEMORY_ROOT", None)
        else: os.environ["MEMORY_ROOT"] = self.old
        self.dir.cleanup()
    def write(self, obj):
        with open(os.path.join(self.dir.name, config.CONFIG_NAME), "w") as f: json.dump(obj, f)

    def test_defaults_without_a_config_file(self):
        cfg = config.load_config()
        self.assertEqual(cfg["data_dir"], "data"); self.assertEqual(cfg["owner_label"], "the owner")
        self.assertEqual(config.path("facts"), os.path.join(self.dir.name, "data", "FACTS.jsonl"))
        self.assertFalse(config.has_data())
    def test_config_overrides_and_merges_files(self):
        self.write({"data_dir": "elsewhere", "files": {"facts": "store.jsonl"}, "private_tokens_extra": ["X"]})
        cfg = config.load_config()
        self.assertEqual(config.path("facts", cfg), os.path.join(self.dir.name, "elsewhere", "store.jsonl"))
        self.assertEqual(config.rel("nodes", cfg), os.path.join("elsewhere", "graph", "NODES.jsonl"))   # default kept
        self.assertEqual(cfg["private_tokens_extra"], ["X"])
        self.assertEqual(config.DEFAULTS["files"]["facts"], "FACTS.jsonl")                              # defaults untouched
    def test_config_must_be_an_object(self):
        self.write(["not", "an", "object"])
        with self.assertRaises(ValueError): config.load_config()
    def test_empty_data_dir_validates(self):
        """The framework runs on an empty data directory: nothing to check is not an error."""
        self.write({"data_dir": "data"}); os.makedirs(os.path.join(self.dir.name, "data"))
        errs, (nodes, edges, dls, decs) = g.check_all()
        self.assertEqual((errs, nodes, edges, dls, decs), ([], [], [], [], []))
    def test_check_all_reads_the_configured_directory(self):
        self.write({"data_dir": "d", "files": {"nodes": "n.jsonl"}}); os.makedirs(os.path.join(self.dir.name, "d"))
        node = {"id": "per-test-person", "type": "person", "label": "Test Person", "attrs": {}, "tier": 1,
                "provenance": [{"src": "owner:test-session", "date": "2026-01-13"}], "confidence": "owner-statement",
                "last_verified": "2026-01-13", "review_by": "2027-01-13", "status": "active", "grants_authority": False}
        g.dump([node], config.path("nodes"))
        errs, (nodes, *_) = g.check_all()
        self.assertEqual(errs, []); self.assertEqual(len(nodes), 1)
        node["grants_authority"] = True; g.dump([node], config.path("nodes"))
        self.assertTrue(g.check_all()[0])

if __name__ == "__main__":
    unittest.main()
