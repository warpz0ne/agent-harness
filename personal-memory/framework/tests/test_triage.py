"""Inbox triage rule files (docs/INBOX-TRIAGE.md): the template validates, broken files fail, and the configured
data file, when present, validates.
Run: python3 -m unittest discover -s framework/tests
"""
import copy, json, os, sys, unittest
FRAMEWORK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, FRAMEWORK)
import tools.config as config
import tools.triage as triage

TEMPLATE = os.path.join(FRAMEWORK, "templates", "data", "INBOX_TRIAGE.json")

def template():
    with open(TEMPLATE, encoding="utf-8") as f: return json.load(f)

class Template(unittest.TestCase):
    def test_template_is_valid(self):
        self.assertEqual(triage.validate(template()), [])

class Broken(unittest.TestCase):
    def errs(self, mutate):
        d = copy.deepcopy(template()); mutate(d); return triage.validate(d)
    def test_authority_must_be_false(self):
        self.assertTrue(self.errs(lambda d: d.update(grants_authority=True)))
    def test_unknown_action(self):
        self.assertTrue(self.errs(lambda d: d["rules"][0].update(actions=["delete_forever"])))
    def test_report_section_must_exist(self):
        self.assertTrue(self.errs(lambda d: d["rules"][0].update(actions=["report:NOWHERE"])))
    def test_duplicate_id(self):
        self.assertTrue(self.errs(lambda d: d["rules"].append(copy.deepcopy(d["rules"][0]))))
    def test_no_email_addresses(self):
        self.assertTrue(self.errs(lambda d: d["rules"][1]["match"]["any_of"].append({"sender_name": ["news@example.com"]})))
    def test_domain_is_bare(self):
        self.assertTrue(self.errs(lambda d: d["rules"][1]["match"]["any_of"].append({"from_domain": ["https://example.com/x"]})))
    def test_guarded_needs_fallback(self):
        self.assertTrue(self.errs(lambda d: d["rules"][4].pop("unattended")))
    def test_scope_query_required_and_typed(self):
        self.assertTrue(self.errs(lambda d: d.update(scope={"enabled": True})))
        for k, v in (("query", {"a": 1}), ("query", " "), ("schedule", 1), ("enabled_note", [])):
            self.assertTrue(self.errs(lambda d: d["scope"].update({k: v})), k)
    def test_optional_fields_typed(self):
        for k, v in (("condition", False), ("condition", ["x"]), ("group", {}), ("note", 1), ("report_fields", "x"), ("report_fields", [1])):
            self.assertTrue(self.errs(lambda d: d["rules"][0].update({k: v})), k)
        self.assertTrue(self.errs(lambda d: d["summary"].update(style=1)))
        self.assertTrue(self.errs(lambda d: d["defaults"].update(known_type=[])))
    def test_unknown_sub_keys(self):
        for obj in ("scope", "defaults", "summary"):
            self.assertTrue(self.errs(lambda d: d[obj].update(extra=1)), obj)
        self.assertTrue(self.errs(lambda d: d["rules"][2]["variants"][0].update(extra=1)))
    def test_cluster_section_must_exist(self):
        self.assertTrue(self.errs(lambda d: d["rules"][0].update(actions=["cluster:NOWHERE", "archive"])))
    def test_unsubscribe_must_be_followed_by_trash_or_archive(self):
        self.assertTrue(self.errs(lambda d: d["rules"][1].update(actions=["trash", "unsubscribe"])))
        self.assertTrue(self.errs(lambda d: d["rules"][1].update(actions=["unsubscribe", "leave"])))
    def test_unsubscribe_never_with_spam(self):
        self.assertTrue(self.errs(lambda d: d["rules"][1].update(actions=["unsubscribe", "spam", "trash"])))
    def test_unsubscribe_not_allowed_in_default(self):
        self.assertTrue(self.errs(lambda d: d["defaults"].update(unknown_type=["unsubscribe", "trash"])))
    def test_nested_any_of_rejected(self):
        self.assertTrue(self.errs(lambda d: d["rules"][1]["match"]["any_of"].append({"any_of": [{"content": "x"}]})))

    def test_guarded_in_variant_needs_fallback(self):
        def m(d): d["rules"][2]["variants"].append({"when": "x", "actions": ["read_portal"]})
        self.assertTrue(self.errs(m))
    def test_guarded_not_allowed_in_unattended(self):
        self.assertTrue(self.errs(lambda d: d["rules"][4].update(unattended=["read_portal"])))
    def test_guarded_not_allowed_in_default(self):
        self.assertTrue(self.errs(lambda d: d["defaults"].update(unknown_type=["read_portal"])))
    def test_calendar_update_needs_settings_everywhere(self):
        self.assertTrue(self.errs(lambda d: d["rules"][0].update(actions=["calendar_update"])))
        def m(d): d["rules"][2]["variants"].append({"when": "x", "actions": ["calendar_update"]})
        self.assertTrue(self.errs(m))
    def test_malformed_structures_report_not_crash(self):
        for mutate in (lambda d: d.update(scope=[]), lambda d: d.update(summary="x"), lambda d: d.update(defaults=None),
                       lambda d: d["rules"][0].update(actions=[{"a": 1}]), lambda d: d["rules"][0].update(variants={"a": 1}),
                       lambda d: d["rules"][4].update(unattended=[{"a": 1}]), lambda d: d.update(rules=[1, "x"]),
                       lambda d: d.update(version=True),
                       lambda d: d["rules"][0]["match"].update(from_domain=1),
                       lambda d: d["rules"][0]["match"].update(sender_name=True),
                       lambda d: d["rules"][0]["match"].update(subject=None),
                       lambda d: d["rules"][1]["match"].update(any_of=1),
                       lambda d: d["rules"][0].update(match=[1]),
                       lambda d: d["rules"][0].update({"except": 1})):
            self.assertTrue(self.errs(mutate))

    def test_no_type_substitution_crashes(self):
        """Every value in the template, swapped for each wrong type, gives errors or passes, never an exception."""
        vals = [1, True, None, "x", [], {}, [1], {"a": 1}, [{"a": 1}], 1.5]
        def paths(o, p=()):
            yield p
            items = o.items() if isinstance(o, dict) else enumerate(o) if isinstance(o, list) else []
            for k, v in items: yield from paths(v, p + (k,))
        base = template()
        for p in list(paths(base))[1:]:
            for v in vals:
                d = copy.deepcopy(base); o = d
                for k in p[:-1]: o = o[k]
                o[p[-1]] = v
                try: triage.validate(d)
                except Exception as e: self.fail(f"{p} = {v!r}: {type(e).__name__}")

class Cli(unittest.TestCase):
    def test_exit_codes(self):
        import io, contextlib, tempfile
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(triage.main(["triage.py", "check", TEMPLATE]), 0)
            self.assertEqual(triage.main(["triage.py"]), 2)
            self.assertEqual(triage.main(["triage.py", "check", "/nonexistent/x.json"]), 2)
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f: f.write("{not json")
            try: self.assertEqual(triage.main(["triage.py", "check", f.name]), 2)
            finally: os.unlink(f.name)
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
                json.dump({"schema": "x"}, f)
            try: self.assertEqual(triage.main(["triage.py", "check", f.name]), 1)
            finally: os.unlink(f.name)

class Configured(unittest.TestCase):
    def test_configured_file_validates(self):
        cfg = config.load_config()
        if "inbox_triage" not in cfg["files"]: self.skipTest("no inbox_triage key")
        p = config.path("inbox_triage", cfg)
        if not os.path.isfile(p): self.skipTest("no inbox triage data file")
        doc, errs = triage.check_path(p)
        self.assertEqual(errs, [], "\n".join(errs))
