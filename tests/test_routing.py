"""Tests for tools/routing. Python 3.9+; PyYAML is needed to read YAML files (the kit defaults are YAML); JSON files need nothing extra."""
import json, os, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "tools", "routing", "routing.py")
ENV_KEYS = ("HARNESS_ROUTING", "HARNESS_CONFIG", "HARNESS_TZ")

def run(*args, env=None, cwd=None):
    base = {k: v for k, v in os.environ.items() if k not in ENV_KEYS}
    return subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True, env={**base, **(env or {})}, cwd=cwd)

LANES = {"lanes": {"builder": {"vendor": "a"}, "reviewer": {"vendor": "b"}, "tester": {"vendor": "c"}}}

def entry(**kw):
    e = {"id": "example-heavy-builder", "reason": "synthetic", "decided": "decisions/2026-01-01.md#1",
         "since": "2026-01-01", "expires": "2026-01-15", "set": {"lanes": {"builder": {"effort": "high"}}}}
    e.update(kw)
    return e

class Routing(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory(); self.d = self._t.name; self.addCleanup(self._t.cleanup)
        self.nocfg = {"HARNESS_CONFIG": os.path.join(self.d, "none.json")}

    def write(self, name, data):
        p = os.path.join(self.d, name)
        with open(p, "w") as f: json.dump(data, f)
        return p

    def show(self, local, *extra, today="2026-01-05", env=None):
        p = self.write("local.json", local)
        r = run("--rules", p, "--today", today, "show", "--json", *extra, env={**self.nocfg, **(env or {})})
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_defaults_only(self):
        r = run("--today", "2026-01-05", "show", "--json", env=self.nocfg, cwd=self.d)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["lanes"]["builder"]["vendor"], "anthropic"); self.assertEqual(out["active_overrides"], [])
        c = run("check", env=self.nocfg, cwd=self.d)
        self.assertEqual(c.returncode, 0); self.assertIn("0 active", c.stdout)

    def test_local_merge_replaces_lists_and_scalars(self):
        out = self.show({"lanes": {"reviewer": {"effort": "low"}}, "budget": {"monthly_usd": 5}, "tags": ["a"]})
        self.assertEqual(out["lanes"]["reviewer"], {"vendor": "openai", "tool": "api", "effort": "low"})
        self.assertEqual(out["budget"], {"monthly_usd": 5, "daily_pace_usd": 5, "on_cap": "report_and_use_judgment"})
        d = self.write("defaults.json", {"lanes": {"builder": {"vendor": "a"}, "reviewer": {"vendor": "b"}, "tester": {"vendor": "c"}}, "tags": ["x", "y"]})
        r = run("--defaults", d, "--rules", self.write("l.json", {"tags": ["z"]}), "show", "--json", env=self.nocfg)
        self.assertEqual(json.loads(r.stdout)["tags"], ["z"])

    def test_null_deletes(self):
        out = self.show({"budget": {"daily_pace_usd": None}, "overrides": None})
        self.assertNotIn("daily_pace_usd", out["budget"]); self.assertNotIn("overrides", out)

    def test_resolution_order(self):
        def lane_effort(**kw):
            r = run(*kw.get("args", []), "show", "--json", env=kw.get("env"), cwd=self.d)
            self.assertEqual(r.returncode, 0, r.stderr); return json.loads(r.stdout)["lanes"]["reviewer"]["effort"]
        mk = lambda n, e: self.write(n, {"lanes": {"reviewer": {"effort": e}}})
        cli, env, cfgp = mk("cli.json", "cli"), mk("env.json", "env"), mk("cfgrule.json", "config")
        cfg = self.write("config.json", {"routing": cfgp})
        with open(os.path.join(self.d, "routing.yaml"), "w") as f: json.dump({"lanes": {"reviewer": {"effort": "cwd"}}}, f)
        e = {"HARNESS_CONFIG": cfg, "HARNESS_ROUTING": env}
        self.assertEqual(lane_effort(args=["--rules", cli], env=e), "cli")
        self.assertEqual(lane_effort(env=e), "env")
        self.assertEqual(lane_effort(env={"HARNESS_CONFIG": cfg}), "config")
        self.assertEqual(lane_effort(env=self.nocfg), "cwd")

    def test_malformed_config_ignored_with_one_line(self):
        bad = os.path.join(self.d, "bad.json")
        with open(bad, "w") as f: f.write("{nope")
        r = run("check", env={"HARNESS_CONFIG": bad}, cwd=self.d)
        self.assertEqual(r.returncode, 0); self.assertEqual(len(r.stderr.strip().splitlines()), 1)

    def test_temporary_override_states(self):
        ovs = [entry(id="active-one"),
               entry(id="open-ended", since="2026-01-02", expires=None, set={"budget": {"daily_pace_usd": 9}})]
        out = self.show({"temporary_overrides": ovs})
        self.assertEqual(out["active_overrides"], ["active-one", "open-ended"])
        self.assertEqual(out["lanes"]["builder"]["effort"], "high"); self.assertEqual(out["budget"]["monthly_usd"], 100)
        self.assertEqual(out["budget"]["daily_pace_usd"], 9); self.assertNotIn("temporary_overrides", out)
        self.assertEqual(self.show({"temporary_overrides": ovs[:1]}, today="2026-01-01")["active_overrides"], ["active-one"])
        far = self.show({"temporary_overrides": [ovs[1]]}, today="2030-01-01")      # null never expires
        self.assertEqual(far["active_overrides"], ["open-ended"])

    def test_future_since_is_rejected_so_routing_never_changes_by_date(self):
        l = self.write("l.json", {"temporary_overrides": [entry(id="later", since="2026-03-01", expires="2026-04-01")]})
        for cmd in (["check"], ["show"], ["fingerprint"], ["ledger", "check"]):
            r = run("--rules", l, "--today", "2026-02-01", *cmd, env=dict(self.nocfg, HARNESS_ROUTING_LEDGER=os.path.join(self.d, "x.jsonl")))
            self.assertEqual(r.returncode, 1, cmd)
            self.assertIn("later", r.stderr); self.assertIn("future", r.stderr); self.assertIn("commit it on the day", r.stderr)
            self.assertEqual(r.stdout, "")
        ok = run("--rules", l, "--today", "2026-03-01", "check", env=self.nocfg)          # on its own day it is accepted
        self.assertEqual(ok.returncode, 0, ok.stderr)
        listing = run("--rules", l, "--today", "2026-02-01", "overrides", env=self.nocfg)  # listing still shows it
        self.assertEqual(listing.returncode, 0); self.assertIn("later\tfuture", listing.stdout)

    def test_expired_override_fails_closed(self):
        ovs = [entry(id="active-one"), entry(id="open-ended", since="2026-01-02", expires=None)]
        l = self.write("l.json", {"temporary_overrides": ovs})
        for cmd in (["check"], ["show"], ["fingerprint"], ["show", "--json"]):
            ok = run("--rules", l, "--today", "2026-01-14", *cmd, env=self.nocfg)
            self.assertEqual(ok.returncode, 0, ok.stderr)
            r = run("--rules", l, "--today", "2026-01-15", *cmd, env=self.nocfg)       # expires is exclusive
            self.assertEqual(r.returncode, 1, cmd)
            self.assertIn("active-one", r.stderr); self.assertIn("expired", r.stderr); self.assertIn("logged commit", r.stderr)
            self.assertEqual(r.stdout, "")
        r = run("--rules", l, "--today", "2026-01-15", "overrides", env=self.nocfg)    # listing still works
        self.assertEqual(r.returncode, 0); self.assertIn("active-one\texpired", r.stdout)
        l2 = self.write("l2.json", {"temporary_overrides": [ovs[1]]})
        self.assertEqual(run("--rules", l2, "--today", "2040-01-01", "check", env=self.nocfg).returncode, 0)   # until revoked

    def fp(self, local, today="2026-01-05", defaults=None):
        args = ["--defaults", defaults] if defaults else []
        r = run(*args, "--rules", self.write("fp.json", local), "--today", today, "fingerprint", env=self.nocfg)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout.strip(), r"^[0-9a-f]{12}$")
        return r.stdout.strip()

    def test_fingerprint_stability(self):
        base = self.fp({})
        self.assertEqual(self.fp({}), base)
        defaults = self.write("d1.json", {"lanes": {"builder": {"vendor": "a", "tool": "t"}, "reviewer": {"vendor": "b"}, "tester": {"vendor": "c"}},
                                          "budget": {"monthly_usd": 1}, "note": "x"})
        reordered = self.write("d2.json", {"note": "y", "budget": {"monthly_usd": 99},
                                           "lanes": {"tester": {"vendor": "c"}, "reviewer": {"vendor": "b"}, "builder": {"tool": "t", "vendor": "a"}}})
        self.assertEqual(self.fp({}, defaults=defaults), self.fp({}, defaults=reordered))   # key order, budget, unknown keys
        self.assertEqual(self.fp({"budget": {"monthly_usd": 5}}), base)
        self.assertNotEqual(self.fp({"lanes": {"reviewer": {"effort": "low"}}}), base)
        self.assertNotEqual(self.fp({"overrides": {"docs_only": {"reviewer": {"effort": "high"}}}}), base)
        self.assertNotEqual(self.fp({"defaults": {"x": 1}}), base)
        self.assertNotEqual(self.fp({"jev": {"x": 1}}), base)

    def test_fingerprint_ignores_reason_decided_but_not_set_or_id(self):
        a = self.fp({"temporary_overrides": [entry()]})
        self.assertNotEqual(a, self.fp({}))
        self.assertEqual(a, self.fp({"temporary_overrides": [entry(reason="other words", decided="decisions/2026-02-02.md#9", expires="2026-02-01")]}))
        self.assertNotEqual(a, self.fp({"temporary_overrides": [entry(id="renamed-one")]}))
        self.assertNotEqual(a, self.fp({"temporary_overrides": [entry(set={"lanes": {"builder": {"effort": "low"}}})]}))

    def test_fingerprint_changes_when_an_override_is_committed_not_when_a_date_passes(self):
        l = {"temporary_overrides": [entry(since="2026-01-10", expires=None)]}
        self.assertNotEqual(self.fp(l, today="2026-01-10"), self.fp({}))
        self.assertEqual(self.fp(l, today="2026-01-10"), self.fp(l, today="2027-06-01"))

    def test_fingerprint_json(self):
        r = run("--rules", self.write("l.json", {"temporary_overrides": [entry()]}), "--today", "2026-01-05", "fingerprint", "--json", env=self.nocfg)
        out = json.loads(r.stdout)
        self.assertEqual(out["active_overrides"], ["example-heavy-builder"]); self.assertEqual(len(out["fingerprint"]), 12)

    def ledger(self, *args, local=None, today="2026-01-05", env=None):
        led = os.path.join(self.d, "ledger", "routing-ledger.jsonl")
        p = self.write("lg.json", local or {})
        return run("--rules", p, "--today", today, *args, env={**self.nocfg, "HARNESS_ROUTING_LEDGER": led, **(env or {})}), led

    def test_ledger_check_and_add(self):
        r, led = self.ledger("ledger", "check")
        self.assertEqual(r.returncode, 1)                                    # no ledger yet
        self.assertIn("ledger add --source", r.stderr); self.assertIn("--ref", r.stderr); self.assertIn("--reason", r.stderr)
        r, _ = self.ledger("ledger", "add", "--source", "initial", "--ref", "card-1", "--reason", "first row", "--harness-version", "v0.5.0")
        self.assertEqual(r.returncode, 0, r.stderr)
        row = json.loads(open(led).read().splitlines()[-1])
        self.assertEqual(set(row), {"rev", "since", "source", "ref", "reason", "harness_version"})
        self.assertEqual((row["since"], row["source"], row["harness_version"]), ("2026-01-05", "initial", "v0.5.0"))
        self.assertEqual(row["rev"], self.fp({}))
        self.assertEqual(self.ledger("ledger", "check")[0].returncode, 0)
        r, _ = self.ledger("ledger", "add", "--source", "manual", "--ref", "r", "--reason", "again")
        self.assertEqual(r.returncode, 1); self.assertIn("nothing to add", r.stderr)      # unchanged: refused
        self.assertEqual(len(open(led).read().splitlines()), 1)
        change = {"lanes": {"reviewer": {"effort": "low"}}}
        r, _ = self.ledger("ledger", "check", local=change)                   # a rule change is caught
        self.assertEqual(r.returncode, 1); self.assertIn(self.fp(change), r.stderr)
        r, _ = self.ledger("ledger", "add", "--source", "card", "--ref", "card-2", "--reason", "lower effort", local=change)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(open(led).read().splitlines()), 2)
        self.assertEqual(self.ledger("ledger", "check", local=change)[0].returncode, 0)
        self.assertEqual(self.ledger("ledger", "check")[0].returncode, 1)     # reverting is also a change

    def test_adding_an_override_is_caught_by_check_and_the_passing_of_a_date_is_not(self):
        l = {"temporary_overrides": [entry(since="2026-01-10", expires=None)]}
        self.ledger("ledger", "add", "--source", "initial", "--ref", "r", "--reason", "x", local={}, today="2026-01-10")
        self.assertEqual(self.ledger("ledger", "check", local=l, today="2026-01-10")[0].returncode, 1)   # the commit adds it
        self.ledger("ledger", "add", "--source", "manual", "--ref", "r2", "--reason", "y", local=l, today="2026-01-10")
        for day in ("2026-01-10", "2026-02-01", "2027-01-01"):                                           # a date never changes it
            self.assertEqual(self.ledger("ledger", "check", local=l, today=day)[0].returncode, 0, day)

    def test_ledger_fails_closed_on_expiry_and_needs_a_path(self):
        l = {"temporary_overrides": [entry()]}
        r, _ = self.ledger("ledger", "check", local=l, today="2026-02-01")
        self.assertEqual(r.returncode, 1); self.assertIn("expired", r.stderr)
        r = run("--rules", self.write("l.json", {}), "ledger", "check", env=self.nocfg)
        self.assertEqual(r.returncode, 1); self.assertIn("no ledger path", r.stderr)

    def test_ledger_path_resolution(self):
        flag, env_p, cfg_p = (os.path.join(self.d, n) for n in ("flag.jsonl", "env.jsonl", "cfg.jsonl"))
        cfg = self.write("c.json", {"routing_ledger": cfg_p})
        rules = self.write("l.json", {})
        add = ("ledger", "add", "--source", "manual", "--ref", "r", "--reason", "x")
        run("--rules", rules, "--ledger", flag, *add, env={"HARNESS_CONFIG": cfg, "HARNESS_ROUTING_LEDGER": env_p})
        self.assertTrue(os.path.exists(flag)); self.assertFalse(os.path.exists(env_p))
        run("--rules", rules, *add, env={"HARNESS_CONFIG": cfg, "HARNESS_ROUTING_LEDGER": env_p})
        self.assertTrue(os.path.exists(env_p)); self.assertFalse(os.path.exists(cfg_p))
        run("--rules", rules, *add, env={"HARNESS_CONFIG": cfg})
        self.assertTrue(os.path.exists(cfg_p))

    def test_ledger_add_validates_source_and_ledger_rows(self):
        r, _ = self.ledger("ledger", "add", "--source", "bogus", "--ref", "r", "--reason", "x")
        self.assertEqual(r.returncode, 2)
        bad = os.path.join(self.d, "bad.jsonl")
        with open(bad, "w") as f: f.write("{nope\n")
        r, _ = self.ledger("ledger", "check", env={"HARNESS_ROUTING_LEDGER": bad})
        self.assertEqual(r.returncode, 1); self.assertIn("line 1", r.stderr)

    GOOD_ROW = {"rev": "0123456789ab", "since": "2026-01-05", "source": "manual", "ref": "r", "reason": "x", "harness_version": None}

    def check_rows(self, rows):
        bad = os.path.join(self.d, "rows.jsonl")
        with open(bad, "w") as f: f.write("".join(json.dumps(r) + "\n" for r in rows))
        return self.ledger("ledger", "check", env={"HARNESS_ROUTING_LEDGER": bad})[0]

    def test_ledger_rows_need_every_field(self):
        r = self.check_rows([self.GOOD_ROW])
        self.assertEqual(r.returncode, 1); self.assertNotIn("ledger line", r.stderr)     # valid row, just not the current revision
        r = self.check_rows([{"rev": self.fp({}), "since": "2026-01-05"}])            # a fabricated final row cannot satisfy check
        self.assertEqual(r.returncode, 1); self.assertIn("line 1", r.stderr); self.assertIn("missing source", r.stderr)
        for k in self.GOOD_ROW:
            row = dict(self.GOOD_ROW); del row[k]
            r = self.check_rows([row])
            self.assertEqual(r.returncode, 1, k); self.assertIn("is missing " + k, r.stderr)

    def test_ledger_rows_have_valid_values(self):
        cases = [("rev", "0123456789a"), ("rev", "0123456789AB"), ("rev", "0123456789xy"), ("rev", 5),
                 ("since", "2026-13-01"), ("since", "yesterday"), ("since", "2026-1-5"), ("since", 20260105),
                 ("source", "bogus"), ("source", None), ("ref", ""), ("ref", 3), ("reason", "  "), ("reason", None),
                 ("harness_version", 5)]
        for k, v in cases:
            r = self.check_rows([dict(self.GOOD_ROW, **{k: v})])
            self.assertEqual(r.returncode, 1, (k, v)); self.assertIn("ledger line 1: ", r.stderr, (k, v))
            self.assertIn(k, r.stderr.split("ledger line 1: ")[1], (k, v))
        r = self.check_rows([self.GOOD_ROW, "not an object"])
        self.assertIn("ledger line 2: is not a JSON object", r.stderr)

    def test_ledger_good_final_row_passes_and_add_validates(self):
        r, led = self.ledger("ledger", "add", "--source", "manual", "--ref", "r", "--reason", "x")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.ledger("ledger", "check")[0].returncode, 0)
        r, _ = self.ledger("ledger", "add", "--source", "card", "--ref", "", "--reason", "x", local={"lanes": {"reviewer": {"effort": "low"}}})
        self.assertEqual(r.returncode, 1); self.assertIn("ref must be a non-empty string", r.stderr)

    def test_remediation_command_is_shell_safe(self):
        import shlex
        for name in ("plain.jsonl", "with space.jsonl", "meta $(x); a|b&c'd\".jsonl"):
            p = os.path.join(self.d, name)
            r = run("--rules", self.write("l.json", {}), "--ledger", p, "ledger", "check", env=self.nocfg)
            self.assertEqual(r.returncode, 1)
            line = next(l for l in r.stderr.splitlines() if "ledger add" in l)
            argv = shlex.split(line)                                           # one command: no pipes or stray words
            self.assertEqual(argv[:4], ["routing.py", "--ledger", p, "ledger"], name)
            self.assertEqual(argv[4:], ["add", "--source", "manual", "--ref", "REF", "--reason", "WHY"])
        r = run("--rules", self.write("l.json", {}), "ledger", "check", env=dict(self.nocfg, HARNESS_ROUTING_LEDGER=os.path.join(self.d, "e.jsonl")))
        self.assertIn("routing.py ledger add --source manual", r.stderr)

    def test_overrides_listing(self):
        ovs = [entry(id="a-one"), entry(id="b-open", expires=None), entry(id="c-future", since="2026-06-01", expires="2026-07-01")]
        r = run("--rules", self.write("l.json", {"temporary_overrides": ovs}), "--today", "2026-01-05", "overrides", env=self.nocfg)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.strip().splitlines()
        self.assertIn("a-one\tactive\tsince 2026-01-01\texpires 2026-01-15", lines[0])
        self.assertIn("b-open\tactive", lines[1]); self.assertIn("until revoked", lines[1])
        self.assertIn("c-future\tfuture", lines[2]); self.assertIn("decisions/2026-01-01.md#1", lines[2])
        r = run("--rules", self.write("l.json", {"temporary_overrides": ovs}), "--today", "2026-02-01", "overrides", env=self.nocfg)
        self.assertIn("a-one\texpired", r.stdout)

    def test_invalid_entries_name_id_and_field_only(self):
        secret = "do-not-echo-9f3a"
        cases = [("since", entry(since="01/01/2026", reason=secret)), ("expires", {k: v for k, v in entry(reason=secret).items() if k != "expires"}),
                 ("expires", entry(expires="2025-12-01", reason=secret)), ("decided", entry(decided="", reason=secret)),
                 ("set", entry(set=secret)), ("reason", entry(reason=7)), ("id", entry(id="Bad_ID " + secret))]
        for field, e in cases:
            r = run("--rules", self.write("l.json", {"temporary_overrides": [e]}), "check", env=self.nocfg)
            self.assertEqual(r.returncode, 1, field); self.assertIn("'%s'" % field, r.stderr); self.assertNotIn(secret, r.stderr)
            if field != "id": self.assertIn("example-heavy-builder", r.stderr)
        r = run("--rules", self.write("l.json", {"temporary_overrides": [entry(), entry()]}), "check", env=self.nocfg)
        self.assertEqual(r.returncode, 1); self.assertIn("duplicate", r.stderr)

    def test_vendor_rule_base_and_override(self):
        r = run("--rules", self.write("l.json", {"lanes": {"tester": {"vendor": "anthropic"}}}), "check", env=self.nocfg)
        self.assertEqual(r.returncode, 1); self.assertIn("base", r.stderr); self.assertIn("tester", r.stderr)
        r = run("--rules", self.write("l.json", {"overrides": {"my_task": {"reviewer": {"vendor": "anthropic"}}}}), "check", env=self.nocfg)
        self.assertEqual(r.returncode, 1); self.assertIn("my_task", r.stderr); self.assertIn("reviewer", r.stderr)
        bad = entry(set={"lanes": {"reviewer": {"vendor": "anthropic"}}})                # a temporary override can violate too
        r = run("--rules", self.write("l.json", {"temporary_overrides": [bad]}), "--today", "2026-01-05", "check", env=self.nocfg)
        self.assertEqual(r.returncode, 1)
        r = run("--rules", self.write("l.json", {"temporary_overrides": [bad]}), "--today", "2027-01-05", "check", env=self.nocfg)
        self.assertEqual(r.returncode, 1); self.assertIn("expired", r.stderr)             # expired: fails closed
        r = run("--rules", self.write("l.json", {"lanes": {"pre_review": {"vendor": "anthropic"}}}), "check", env=self.nocfg)
        self.assertEqual(r.returncode, 0, r.stderr)                                       # extra roles unchecked

    def test_show_task(self):
        out = self.show({}, "--task", "ui_visual")
        self.assertEqual(out["lanes"]["tester"]["vendor"], "openai"); self.assertEqual(out["lanes"]["builder"]["vendor"], "anthropic")
        self.assertNotIn("budget", out)
        out = self.show({}, "--task", "bugfix")                       # no override for this kind: the base lanes
        self.assertEqual(out["lanes"]["tester"]["vendor"], "google")

    def test_tz_and_today(self):
        l = self.write("l.json", {"temporary_overrides": [entry(expires=None, since="2026-01-01")]})
        self.assertEqual(run("--rules", l, "--today", "2026-01-01", "check", env=self.nocfg).stdout.count("1 active"), 1)
        early = run("--rules", l, "--today", "2025-12-31", "check", env=self.nocfg)       # a future since is rejected
        self.assertEqual(early.returncode, 1); self.assertIn("future", early.stderr)
        self.assertEqual(run("--rules", l, "--today", "bad", "check", env=self.nocfg).returncode, 1)
        r = run("--rules", l, "check", env={**self.nocfg, "HARNESS_TZ": "Asia/Tokyo"}); self.assertEqual(r.returncode, 0, r.stderr)
        r = run("--rules", l, "check", env={**self.nocfg, "HARNESS_TZ": "Not/AZone"}); self.assertEqual(r.returncode, 1)
        cfg = self.write("tzcfg.json", {"tz": "Not/AZone"})
        self.assertEqual(run("--rules", l, "check", env={"HARNESS_CONFIG": cfg}).returncode, 1)   # config tz is honoured
        self.assertEqual(run("--rules", l, "check", env={"HARNESS_CONFIG": cfg, "HARNESS_TZ": "UTC"}).returncode, 0)

    def test_usage_and_size_limit(self):
        self.assertEqual(run("bogus").returncode, 2); self.assertEqual(run().returncode, 2)
        big = os.path.join(self.d, "big.json")
        with open(big, "w") as f: f.write(" " * (256 * 1024 + 1))
        r = run("--rules", big, "check", env=self.nocfg); self.assertEqual(r.returncode, 1); self.assertIn("larger", r.stderr)

    def test_yaml_input(self):
        try: import yaml  # noqa: F401
        except ImportError: self.skipTest("PyYAML not installed")
        p = os.path.join(self.d, "local.yaml")
        with open(p, "w") as f:
            f.write("lanes:\n  reviewer: { effort: low }\ntemporary_overrides:\n  - id: yaml-one\n    reason: synthetic\n"
                    "    decided: 'decisions/2026-01-01.md#1'\n    since: 2026-01-01\n    expires: null\n    set: { budget: { monthly_usd: 3 } }\n")
        r = run("--rules", p, "--today", "2026-01-05", "show", "--json", env=self.nocfg)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout); self.assertEqual(out["budget"]["monthly_usd"], 3); self.assertEqual(out["active_overrides"], ["yaml-one"])

    def test_yaml_without_pyyaml_is_a_clear_error(self):
        stub = os.path.join(self.d, "stub"); os.mkdir(stub)
        with open(os.path.join(stub, "yaml.py"), "w") as f: f.write('raise ImportError("blocked")\n')
        env = {**self.nocfg, "PYTHONPATH": stub}
        defaults = self.write("defaults.json", LANES)
        p = os.path.join(self.d, "local.yaml")
        with open(p, "w") as f: f.write("lanes:\n  reviewer: { effort: low }\n")
        r = run("--defaults", defaults, "--rules", p, "check", env=env)
        self.assertEqual(r.returncode, 1); self.assertIn("PyYAML", r.stderr); self.assertIn("local.yaml", r.stderr)
        r = run("--defaults", defaults, "--rules", self.write("l.json", {"lanes": {"reviewer": {"effort": "low"}}}), "check", env=env)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_not_regular_file_and_oversize(self):
        if not hasattr(os, "mkfifo"): self.skipTest("no mkfifo")
        fifo = os.path.join(self.d, "pipe.json"); os.mkfifo(fifo)
        r = subprocess.run([sys.executable, TOOL, "--rules", fifo, "check"], capture_output=True, text=True, timeout=20,
                           env={**os.environ, **self.nocfg})
        self.assertEqual(r.returncode, 1); self.assertIn("pipe.json is not a regular file", r.stderr)
        big = os.path.join(self.d, "big2.json")
        with open(big, "w") as f: f.write(" " * (256 * 1024 + 1))
        link = os.path.join(self.d, "link.json"); os.symlink(big, link)
        r = run("--rules", link, "check", env=self.nocfg); self.assertEqual(r.returncode, 1); self.assertIn("larger", r.stderr)
        r = run("check", env={"HARNESS_CONFIG": fifo}, cwd=self.d)                   # a FIFO config is malformed: ignored
        self.assertEqual(r.returncode, 0); self.assertEqual(len(r.stderr.strip().splitlines()), 1)

    def test_overrides_must_be_mappings(self):
        for bad, msg in (({"overrides": []}, "overrides must be a mapping"), ({"overrides": {"k": "x"}}, "overrides k must be a mapping")):
            r = run("--rules", self.write("l.json", bad), "check", env=self.nocfg)
            self.assertEqual(r.returncode, 1); self.assertIn(msg, r.stderr)

    def test_vendor_compare_is_normalised(self):
        r = run("--rules", self.write("l.json", {"lanes": {"reviewer": {"vendor": "Anthropic "}}}), "check", env=self.nocfg)
        self.assertEqual(r.returncode, 1); self.assertIn("reviewer", r.stderr)

    def test_show_task_without_override_warns(self):
        p = self.write("l.json", {})
        r = run("--rules", p, "show", "--task", "bugfix", env=self.nocfg)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stderr.strip(), "routing: no override for task kind bugfix; showing the base lanes")
        self.assertIn("lanes", r.stdout)

    def test_id_must_start_with_alnum(self):
        r = run("--rules", self.write("l.json", {"temporary_overrides": [entry(id="-a")]}), "check", env=self.nocfg)
        self.assertEqual(r.returncode, 1); self.assertIn("'id'", r.stderr)

if __name__ == "__main__": unittest.main()
