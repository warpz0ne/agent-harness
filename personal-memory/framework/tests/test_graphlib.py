"""Tests for tools/graphlib.py (synthetic fixtures only). Run: python3 -m unittest discover -s framework/tests"""
import datetime, os, sys, unittest
FRAMEWORK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, FRAMEWORK)
import tools.graphlib as g
import tools.config as config

def node(**kw):
    n = {"id": "per-test-person", "type": "person", "label": "Test Person", "attrs": {}, "tier": 1,
         "provenance": [{"src": "owner:test-session", "date": "2026-01-13"}], "confidence": "owner-statement",
         "last_verified": "2026-01-13", "review_by": "2027-01-13", "status": "active", "grants_authority": False}
    n.update(kw); return n

def edge(frm="per-test-person", typ="employed-by", to="org-test-employer", **kw):
    e = {"from": frm, "type": typ, "to": to, "since": None, "until": None, "attrs": {}, "tier": 1,
         "provenance": [{"src": "owner:test-session", "date": "2026-01-13"}], "confidence": "owner-statement",
         "last_verified": "2026-01-13", "review_by": "2027-01-13", "status": "active", "grants_authority": False}
    e.update(kw); e["id"] = g.edge_id(e["from"], e["type"], e["to"], e["since"]); return e

def ddl(**kw):
    d = {"id": "ddl-test-renewal", "title": "Test renewal", "kind": "renewal", "due": "2027-06-15", "recurrence": None,
         "lead_days": 30, "entities": [], "tier": 2, "status": "open",
         "provenance": [{"src": "owner:test-session", "date": "2026-01-13"}], "confidence": "owner-statement",
         "last_verified": "2026-01-13", "review_by": "2027-06-15", "grants_authority": False}
    d.update(kw); return d

class Nodes(unittest.TestCase):
    def test_valid_node(self): self.assertEqual(g.validate_nodes([node()]), [])
    def test_prefix_must_match_type(self): self.assertTrue(g.validate_nodes([node(type="organisation")]))
    def test_duplicate_id(self): self.assertTrue(g.validate_nodes([node(), node()]))
    def test_never_grants_authority(self):
        self.assertTrue(g.validate_nodes([node(grants_authority=True)]))
        n = node(); del n["grants_authority"]; self.assertTrue(g.validate_nodes([n]))
    def test_provenance_required_and_typed(self):
        self.assertTrue(g.validate_nodes([node(provenance=[])]))
        self.assertTrue(g.validate_nodes([node(provenance=[{"src": "somewhere", "date": "2026-01-13"}])]))
        self.assertEqual(g.validate_nodes([node(provenance=[{"src": "doc-0123456789ab", "date": "2026-01-13"}])]), [])
    def test_inferred_needs_gap(self):
        self.assertTrue(g.validate_nodes([node(confidence="inferred")]))
        ok = node(confidence="inferred", gap={"missing": "x", "who": "the lead", "where": "document folder"})
        self.assertEqual(g.validate_nodes([ok]), [])
    def test_review_by_or_reason(self):
        self.assertTrue(g.validate_nodes([node(review_by=None)]))
        self.assertEqual(g.validate_nodes([node(review_by=None, review_never_reason="date of birth does not change")]), [])
    def test_forbidden_identifiers_rejected(self):
        for bad in ("reach me at someone@example.com", "call 212-555-0100", "id 123456789", "group 123456",
                    "123 Main Street", "123 main street", "45 Oak Hollow Terrace", "PO Box 4421",
                    "Anytown ZZ 62701", "123-45-6789", "123 45 6789", "password: hunter2",
                    "the password is hunter2", "PIN 4821", "card 4111 1111 1111 1111", "VIN 1HGCM82633A004352",
                    "policy LP-0042391755", "member id a123456789", "EIN 12-3456789", "+91 98765 43210",
                    "https://example.com/file?token=abc"):
            self.assertTrue(g.validate_nodes([node(attrs={"note": bad})]), bad)
    def test_more_identifier_shapes_rejected(self):
        for bad in ("PIN is 4821", "the password is hunter", "password hunter2", "12 Oak Hollow Way", "7 Elm Court",
                    "221B Baker Street", "Apt 4B", "+44 20 7946 0958", "1234-5678-9012"):
            self.assertTrue(g.validate_nodes([node(attrs={"note": bad})]), bad)
        self.assertTrue(g.validate_nodes([node(provenance=[{"src": "source:x:123-45-6789", "date": "2026-01-13"}])]))
        self.assertTrue(g.validate_nodes([node(attrs={"account_usd": 123456789012})]))
        self.assertTrue(g.validate_nodes([node(attrs={"src": "account 123456789 at 12 Oak Hollow Way"})]))   # not provenance
        self.assertTrue(g.validate_nodes([node(**{"provenance[]": {"src": "account 123456789"}})]))
        self.assertTrue(g.validate_nodes([node(id="per-test-person\n")]))
        self.assertTrue(g.validate_nodes([node(last_verified="2026-01-13\n")]))
    def test_legitimate_text_passes(self):
        for ok in ("holds 14 files for St. Marks County", "3 Example Health St. Marks County cards",
                   "the 2 Example Life St. Louis letters", "in 2019 Main Street was renamed",
                   "no password is needed", "the password is stored in the vault", "5 years on the way"):
            self.assertEqual(g.validate_nodes([node(attrs={"note": ok})]), [], ok)
    def test_malformed_records_are_errors_not_crashes(self):
        self.assertTrue(g.validate_nodes(["not an object", node(tier=[1]), node(status={"a": 1}), node(type=["person"])]))
        e = edge(); e["type"] = ["x"]
        self.assertTrue(g.validate_edges([7, e], {"per-test-person", "org-test-employer"}))
        self.assertTrue(g.validate_deadlines([None, ddl(kind=[1]), ddl(entities=[["x"]])], set()))
        bad = [ddl(due="soon"), ddl(review_by="later"), {"id": "x", "gap": "text", "status": "open"}]
        g.overdue(bad, datetime.date(2027, 1, 1)); g.stale(bad, datetime.date(2027, 1, 1)); g.gaps(bad)
        g.upcoming(bad, datetime.date(2027, 1, 1))
    def test_numbers_are_scanned_too(self):
        self.assertTrue(g.validate_nodes([node(attrs={"account_number": 123456789012})]))
        self.assertTrue(g.validate_nodes([node(attrs={"anything": 54321})]))
        self.assertEqual(g.validate_nodes([node(attrs={"face_amount_usd": 750000, "count": 82})]), [])
    def test_digit_runs_in_ids_rejected(self):
        self.assertTrue(g.validate_nodes([node(id="acct-bank-1234567890", type="account")]))
    def test_dates_amounts_and_own_ids_allowed(self):
        ok = node(attrs={"born": "1970-01-31", "face_amount_usd": 750000,
                         "note": "premium $123.00 a year, due 2027-06-15; limit $7,250,000; see pm-0123456789ab; "
                                 "the 2027 plan year; no password is needed; a 20-year term"})
        self.assertEqual(g.validate_nodes([ok]), [])
    def test_connector_source_ids_allowed_in_provenance_only(self):
        ok = node(provenance=[{"src": "source:drive:1AbC9876543Zq", "date": "2026-01-13"}])
        self.assertEqual(g.validate_nodes([ok]), [])
        self.assertTrue(g.validate_nodes([node(attrs={"note": "file 1AbC9876543Zq"})]))
    def test_types_and_date_sanity(self):
        self.assertTrue(g.validate_nodes([node(tier=True)]))
        self.assertTrue(g.validate_nodes([node(id=7)]))
        self.assertTrue(g.validate_nodes([node(last_verified="2999-01-01", review_by="2999-06-01")]))
        self.assertTrue(g.validate_nodes([node(review_by="2026-01-01")]))
        self.assertTrue(g.validate_nodes([node(last_verified="2026-02-30")]))

class FactStoreScan(unittest.TestCase):
    """The fact store gets the same identifier scan (issue 31); reviewed shape-only matches can be acknowledged by hash."""
    def fact(self, text, **k):
        r = {"id": "pm-" + "a" * 12, "text": text, "source": "test fixture", "learned_by": "test", "provenance": ["provider-a"]}
        r.update(k); return r
    def test_luhn(self):
        self.assertTrue(g.luhn_ok("4111111111111111")); self.assertFalse(g.luhn_ok("4111111111111112"))
    def test_card_numbers_found_ungrouped_and_grouped(self):
        for t in ("card 4111111111111111 on file", "card 4111-1111-1111-1111", "amex 378282246310005"):
            self.assertIn("card-number", [lab for lab, _ in g.scan_forbidden(t)], t)
        self.assertNotIn("card-number", [lab for lab, _ in g.scan_forbidden("ticket 4111111111111112")])
        self.assertIn("card-number", [lab for lab, _ in g.scan_forbidden("msg id ab4111111111111111cd")])   # content: glued counts
        self.assertNotIn("card-number", [lab for lab, _ in g.scan_forbidden("msg id ab4111111111111111cd", strict_cards=True)])
        for t in ("card 4111.1111.1111.1111", "card 4111/1111/1111/1111", "card 4111_1111_1111_1111",
                  "card 4111  1111  1111  1111", "card4111111111111111", "card 4111 - 1111 - 1111 - 1111",
                  "card 4111, 1111, 1111, 1111", "card 4111:1111:1111:1111"):
            self.assertIn("card-number", [lab for lab, _ in g.scan_forbidden(t)], t)
    def test_dates_and_times_are_not_cards(self):
        import random
        rnd = random.Random(7)
        def d(): return f"20{rnd.randint(10, 39)}-{rnd.randint(1, 12):02d}-{rnd.randint(1, 28):02d}"
        def t(): return f"{rnd.randint(0, 23):02d}:{rnd.randint(0, 59):02d}"
        for _ in range(500):
            for text in (f"on {d()}, {d()}", f"from {d()} - {d()}", f"at {t()}, {t()}, {t()}, {t()}", f"{d()} {t()}:{rnd.randint(0, 59):02d}"):
                self.assertNotIn("card-number", [lab for lab, _ in g.scan_forbidden(text)], text)
        self.assertIn("card-number", [lab for lab, _ in g.scan_forbidden("card 4111:1111:1111:1111")])
    def test_every_rule_runs_on_fact_text(self):
        for bad in ("Write to someone@example.org today.", "Mail him at a.b@example.co.uk", "call 212-555-0100",
                    "SSN 123-45-6789", "card 4111111111111111", "lives at 123 Main Street", "account 123456789",
                    "the password is hunter2", "PO Box 4421"):
            self.assertTrue(g.scan_facts([self.fact(bad)]), bad)
        self.assertEqual(g.scan_facts([self.fact("Prefers plain language; reviewed on 2026-01-02 for $7,250.")]), [])
    def test_label_fields_get_the_hard_rules_only(self):
        self.assertEqual(g.scan_facts([self.fact("A plain fact.", source="source:gmail:18c2f4a9b7e1d0aa",
                                                 provenance=["claude-20260108"])]), [])
        for k, v in (("source", "from someone@example.com"), ("learned_by", "call 212-555-0100"),
                     ("provenance", ["card 4111111111111111"]), ("source_ref", "123-45-6789"),
                     ("source", "letter to 123 Main Street"), ("source", "PO Box 4421"), ("source", "Apt 4B"),
                     ("source", "https://example.com/f?token=abc"), ("learned_by", "password is hunter2"),
                     ("source", "pin 4821"), ("source", "account 123456789"), ("source", "card_4111111111111111"),
                     ("source", "acct123456789"), ("source_ref", "card4111111111111111")):
            self.assertTrue(g.scan_facts([self.fact("A plain fact.", **{k: v})]), (k, v))
        self.assertEqual(g.scan_facts([self.fact("A plain fact.", learned_by="session 20260108")]), [])   # a date tag
        self.assertEqual(g.scan_facts([self.fact("A plain fact.", source="source:mail:f1234567")]), [])  # a hex message id
    def ack(self, match, label="alphanumeric-id", **k):
        a = {"id": "pm-" + "a" * 12, "label": label, "sha256": g.match_hash(match), "reason": "a bot's system id"}
        a.update(k); return a
    def test_acknowledged_shape_match_passes(self):
        f = [self.fact("Bot id ab12cd34ef56 was created.")]
        self.assertTrue(g.scan_facts(f))
        self.assertEqual(g.scan_facts(f, [self.ack("ab12cd34ef56")]), [])
        self.assertTrue(g.scan_facts(f, [self.ack("ab12cd34ef57")]))                         # another match: not covered
        self.assertTrue(g.scan_facts(f, [self.ack("ab12cd34ef56", id="pm-" + "b" * 12)]))    # another record: not covered
    def test_hard_identifiers_cannot_be_acknowledged(self):
        for t, lab in (("Write to someone@example.com", "email"), ("SSN 123-45-6789", "ssn"),
                       ("card 4111111111111111", "card-number"), ("call 212-555-0100", "phone")):
            m = [h for l, h in g.scan_forbidden(t) if l == lab][0]
            errs = g.scan_facts([self.fact(t)], [self.ack(m, label=lab)])
            self.assertTrue(any("cannot be acknowledged" in e for e in errs), lab)
    def test_identifier_length_digit_runs_cannot_be_acknowledged(self):
        for t, m in (("ref 123456789 noted", "123456789"), ("ref 2125550100 noted", "2125550100"),
                     ("ref 12125550100 noted", "12125550100"), ("ref 123456789012 noted", "123456789012")):
            errs = g.scan_facts([self.fact(t)], [self.ack(m, label="long-number")])
            self.assertTrue(any("cannot be acknowledged" in e for e in errs), t)
        self.assertEqual(g.scan_facts([self.fact("ref 12345678 noted")], [self.ack("12345678", label="long-number")]), [])
    def test_duplicate_nonstring_and_leaky_acknowledgements_are_errors(self):
        f = [self.fact("Bot id ab12cd34ef56 was created.")]
        self.assertTrue(any("repeats" in e for e in g.scan_facts(f, [self.ack("ab12cd34ef56"), self.ack("ab12cd34ef56")])))
        self.assertTrue(g.scan_facts(f, [self.ack("ab12cd34ef56", id=5)]))
        self.assertTrue(any("reason itself" in e for e in g.scan_facts(f, [self.ack("ab12cd34ef56", reason="see someone@example.com")])))
    def test_stale_and_malformed_acknowledgements_are_errors(self):
        self.assertTrue(any("matches nothing" in e for e in g.scan_facts([self.fact("A plain fact.")], [self.ack("ab12cd34ef56")])))
        for bad in ({"id": "pm-x"}, self.ack("x", reason=""), self.ack("x", sha256="abc"), dict(self.ack("x"), extra=1)):
            self.assertTrue(g.scan_facts([], [bad]), bad)
    def test_check_all_scans_the_fact_store(self):
        import tempfile, json as j
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(os.path.join(t, "store"))
            with open(os.path.join(t, "store", "FACTS.jsonl"), "w") as f: f.write(j.dumps(self.fact("Call 212-555-0100 soon.")) + "\n")
            cfg = config.load_config(); cfg = dict(cfg, data_dir="store"); old = os.environ.get("MEMORY_ROOT")
            os.environ["MEMORY_ROOT"] = t
            try: errs, _ = g.check_all(dict(cfg))
            finally:
                if old is None: os.environ.pop("MEMORY_ROOT", None)
                else: os.environ["MEMORY_ROOT"] = old
        self.assertTrue(any("forbidden identifier (phone) in the fact store" in e for e in errs), errs)


class Edges(unittest.TestCase):
    ids = {"per-test-person", "org-test-employer"}
    def test_valid_edge(self): self.assertEqual(g.validate_edges([edge()], self.ids), [])
    def test_unknown_endpoint(self): self.assertTrue(g.validate_edges([edge(to="org-missing")], self.ids))
    def test_unknown_type(self): self.assertTrue(g.validate_edges([edge(typ="likes")], self.ids))
    def test_id_recomputes(self):
        e = edge(); e["id"] = "edg-000000000000"; self.assertTrue(g.validate_edges([e], self.ids))
    def test_since_until_sanity(self):
        self.assertTrue(g.validate_edges([edge(since="2021-13-45")], self.ids))
        self.assertTrue(g.validate_edges([edge(since="2021-05", until="2020")], self.ids))
        self.assertEqual(g.validate_edges([edge(since="2021-05", until="2021")], self.ids), [])
        e = edge(); e["since"] = 2021
        self.assertTrue(g.validate_edges([e], self.ids))            # an error, not a crash
    def test_evidence_can_point_at_documents_and_facts(self):
        e = edge(frm="doc-0123456789ab", typ="evidence-for", to="per-test-person")
        self.assertEqual(g.validate_edges([e], self.ids, doc_ids={"doc-0123456789ab"}), [])

class Deadlines(unittest.TestCase):
    def test_valid(self): self.assertEqual(g.validate_deadlines([ddl()], set()), [])
    def test_needs_due_or_recurrence(self): self.assertTrue(g.validate_deadlines([ddl(due=None)], set()))
    def test_upcoming_one_off_and_yearly(self):
        today = datetime.date(2027, 3, 20)
        yearly = ddl(id="ddl-test-yearly", due=None, lead_days=0, recurrence={"freq": "yearly", "month": 4, "day": 10})
        got = [r[1] for r in g.upcoming([ddl(lead_days=0), yearly], today, 90)]
        self.assertEqual(got, ["ddl-test-yearly", "ddl-test-renewal"])
        self.assertEqual(g.upcoming([ddl(lead_days=0), yearly], today, 5), [])
    def test_yearly_rolls_to_next_year(self):
        d = ddl(due=None, recurrence={"freq": "yearly", "month": 1, "day": 15})
        self.assertEqual(g.next_due(d, datetime.date(2026, 11, 13)), datetime.date(2027, 1, 15))
    def test_overdue_includes_watch_items(self):
        self.assertEqual(len(g.overdue([ddl()], datetime.date(2027, 7, 1))), 1)
        self.assertEqual(len(g.overdue([ddl(status="watch")], datetime.date(2027, 7, 1))), 1)
        self.assertEqual(g.overdue([ddl(status="done")], datetime.date(2027, 7, 1)), [])
    def test_recurrence_and_entities_sanity(self):
        bad = [{"freq": "yearly", "month": 4, "day": 31}, {"freq": "yearly", "month": 4.0, "day": 1},
               {"freq": "yearly", "month": 13, "day": 1}, {"freq": "monthly", "month": 1, "day": 1}]
        for rec in bad:
            self.assertTrue(g.validate_deadlines([ddl(due=None, recurrence=rec)], set()), rec)
        self.assertTrue(g.validate_deadlines([ddl(entities=None)], set()))
        self.assertTrue(g.validate_deadlines([ddl(lead_days=True)], set()))
    def test_lead_days_widens_the_window(self):
        today = datetime.date(2027, 3, 20)
        self.assertEqual(len(g.upcoming([ddl(lead_days=120)], today, 30)), 1)
        self.assertEqual(g.upcoming([ddl(lead_days=10)], today, 30), [])

def dec(**kw):
    d = node(id="dec-2026-06-15-test-choice", type="decision", label="Test choice", review_by=None,
             review_never_reason="a past decision does not change; its outcome is reviewed separately",
             attrs={"domain": "shopping", "decided_on": "2026-06-15", "situation": "Which of two test items to buy.",
                    "options": ["A", "B"], "chosen": "A", "stated_reason": "cheaper", "reason_source": "stated",
                    "recommended_by_agent": None, "stakes": "low", "reversible": True, "outcome": None})
    d.update(kw); return d

class Decisions(unittest.TestCase):
    def test_valid(self): self.assertEqual(g.validate_decisions([dec()]), [])
    def test_required_attrs(self):
        for k in ("domain", "options", "chosen", "reason_source", "stakes", "reversible", "decided_on"):
            d = dec(); del d["attrs"][k]; self.assertTrue(g.validate_decisions([d]), k)
    def test_inferred_reason_needs_gap(self):
        d = dec(); d["attrs"]["reason_source"] = "inferred"; d["attrs"]["stated_reason"] = None
        self.assertTrue(g.validate_decisions([d]))
        d["gap"] = {"missing": "the reason", "who": "owner question", "where": "daily cards"}
        self.assertEqual(g.validate_decisions([d]), [])
    def test_closed_domain_and_never_authority(self):
        d = dec(); d["attrs"]["domain"] = "anything"; self.assertTrue(g.validate_decisions([d]))
        self.assertTrue(g.validate_decisions([dec(grants_authority=True)]))

class Freshness(unittest.TestCase):
    def test_stale_lists_past_review_by(self):
        recs = [node(), node(id="per-test-other", review_by="2026-01-01")]
        self.assertEqual(g.stale(recs, datetime.date(2026, 11, 13)), [("2026-01-01", "per-test-other")])
    def test_gaps_listed(self):
        n = node(gap={"missing": "start date", "who": "the lead", "where": "employer portal"})
        self.assertEqual(g.gaps([n]), [("per-test-person", "start date")])

class Repo(unittest.TestCase):
    """The configured data directory must always validate (missing or empty files are valid)."""
    def test_repo_graph_is_valid(self):
        errs, _ = g.check_all()
        self.assertEqual(errs, [], "\n".join(errs[:20]))
    def test_roundtrip_is_stable(self):
        import tempfile
        recs = [node(id="per-test-b"), node(id="per-test-a")]
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, "n.jsonl"); g.dump(recs, p); a = open(p).read(); g.dump(g.load(p), p)
            self.assertEqual(a, open(p).read()); self.assertEqual([r["id"] for r in g.load(p)], ["per-test-a", "per-test-b"])

if __name__ == "__main__":
    unittest.main()
