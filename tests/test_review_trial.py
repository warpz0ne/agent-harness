"""Review-model trial: shadow runner, price table, compare and replay tools, trial.sh input checks. No network."""
import importlib.util, json, os, pathlib, stat, subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIX = ROOT / "tests/fixtures/review_trial"
REPO = "example-org/repo-a"


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


sh = _load("review_shadow", ".github/scripts/review_shadow.py")
ct = _load("compare_trial", "tools/independent-review/compare_trial.py")
rt = _load("replay_trial", "tools/independent-review/replay_trial.py")


# ---- price table ------------------------------------------------------------------------------------------------
def test_default_prices_follow_the_model(monkeypatch):
    for k in ("REVIEW_OPENAI_MODEL", "REVIEW_GEMINI_MODEL", "REVIEW_OPENAI_PRICES", "REVIEW_GEMINI_PRICES"):
        monkeypatch.delenv(k, raising=False)
    cur = sh.load_ir(name="t_cur")
    assert cur.OAI_MODEL == "gpt-6.2-sol" and cur.PRICES["openai"] == (2.0, 0.2, 10.0)    # model list, not the 5/0.5/30 fallback
    assert cur.GEM_MODEL == "gemini-4-carbon" and cur.PRICES["gemini"] == (4.0, 0.4, 20.0)
    cand = sh.load_ir("gpt-6.2-sol", "gemini-4-carbon", name="t_cand")
    assert cand.PRICES["openai"] == (2.0, 0.2, 10.0) and cand.PRICES["gemini"] == (4.0, 0.4, 20.0)
    assert cand.model_prices("gemini", "gemini-4-carbon") == (4.0, 0.4, 20.0)
    assert cand.model_prices("gemini", "gemini-4-argon") == (4.0, 0.4, 20.0)
    assert cand.model_prices("openai", "gpt-6.1-sol") == (2.0, 0.1, 10.0)
    assert cand.model_prices("openai", "gpt-5.5") == (5.0, 0.5, 30.0)
    assert cand.model_prices("openai", "gpt-6.2-sol") == (2.0, 0.2, 10.0)
    assert cand.model_prices("gemini", "gemini-3.1-pro-preview") == (2.0, 0.2, 12.0)
    assert cand.model_prices("openai", "unlisted-model") == (5.0, 0.5, 30.0)              # unknown: priced high


def test_price_override_still_wins_and_shadow_does_not_inherit_it(monkeypatch):
    monkeypatch.setenv("REVIEW_OPENAI_PRICES", "1,0.1,2")
    assert sh.load_ir(name="t_o1").PRICES["openai"] == (1.0, 0.1, 2.0)
    assert sh.load_ir("gpt-6.2-sol", "gemini-4-carbon", name="t_o2").PRICES["openai"] == (2.0, 0.2, 10.0)
    assert sh.load_ir("gpt-6.2-sol", "gemini-4-carbon", "3,0.3,9", name="t_o3").PRICES["openai"] == (3.0, 0.3, 9.0)
    assert os.environ["REVIEW_OPENAI_PRICES"] == "1,0.1,2" and "REVIEW_OPENAI_MODEL" not in os.environ   # restored


# ---- shadow summaries -------------------------------------------------------------------------------------------
IR = sh.load_ir(name="t_ir")


def test_role_summary_mirrors_the_gate():
    ok = sh.role_summary(IR, "reviewer", ["VERDICT: APPROVE\nminor | a.py:1 | nit | fix"])
    assert ok["verdict"] == "positive" and not ok["blocked"] and ok["counts"]["minor"] == 1 and ok["severity"] == "minor"
    bad = sh.role_summary(IR, "reviewer", ["VERDICT: APPROVE\n- **major** | a.py:2 | bug | fix"])
    assert bad["blocked"] and bad["severity"] == "major"                                   # approve + major still blocks
    assert sh.role_summary(IR, "tester", ["VERDICT: FAIL"])["blocked"]
    minor_only = sh.role_summary(IR, "tester", ["VERDICT: FAIL\nminor | t.py | gap | add"])
    assert minor_only["verdict"] == "negative" and not minor_only["blocked"]                # block-on major (default)
    assert sh.role_summary(IR, "tester", ["looks fine"])["verdict"] == "malformed"
    assert sh.role_summary(IR, "tester", ["ERROR: incomplete reply"])["verdict"] == "error"


def test_run_pair_uses_no_fallback_and_records_numbers_only(monkeypatch):
    def fake_openai(system, data):
        IR._add_usage("openai", 1000, 200, 500); return "VERDICT: REQUEST CHANGES\nmajor | a.py:1 | x | y"
    def fake_gemini(system, data):
        raise IR.VendorLimit("gemini", "quota")
    monkeypatch.setattr(IR, "openai", fake_openai); monkeypatch.setattr(IR, "gemini", fake_gemini)
    roles, texts = sh.run_pair(IR, ["ctx1", "ctx2"])
    r, t = roles["reviewer"], roles["tester"]
    assert r["blocked"] and r["calls"] == 2 and r["tokens_in"] == 2000 and r["usd"] > 0
    assert t["verdict"] == "error" and t["error"].startswith("limit")
    rec = sh.pair_record(roles)
    assert rec["status"] == "error"
    assert "a.py" not in json.dumps(rec)                                                   # no finding text kept


def _comment(ir, key, head, verdict="FAIL", chain=0, findings=None):
    st = {"v": 2, "repo": REPO, "pr": 7, "head": head, "verdict": verdict, "chain": chain, "seq": 1,
          "findings": findings or {"reviewer": "VERDICT: REQUEST CHANGES\nmajor | a | b | c", "tester": "VERDICT: PASS"},
          "usage": {"reviewer": {"in": 10, "cached": 0, "out": 5, "calls": 1, "usd": 0.01,
                                 "vendors": {"openai": {"in": 10, "cached": 0, "out": 5, "calls": 1, "usd": 0.01}}},
                    "tester": {"in": 8, "cached": 0, "out": 4, "calls": 1, "usd": 0.002,
                               "vendors": {"gemini": {"in": 8, "cached": 0, "out": 4, "calls": 1, "usd": 0.002}}}}}
    return {"user": {"login": "github-actions[bot]"}, "body": f"{ir.MARK}\n{ir.encode_state(st, key)}\n## Independent review"}


def test_current_pair_read_from_the_signed_state():
    key, head = b"k" * 32, "a" * 40
    c = sh.current_from_comments(IR, [_comment(IR, key, head)], "github-actions[bot]", key, REPO, 7, head)
    assert c["status"] == "ok" and c["blocked"] and c["mode"] == "full"
    assert c["roles"]["reviewer"]["model"] == IR.OAI_MODEL and c["roles"]["reviewer"]["counts"]["major"] == 1
    assert abs(c["usd"] - 0.012) < 1e-9
    stale = sh.current_from_comments(IR, [_comment(IR, key, "b" * 40)], "github-actions[bot]", key, REPO, 7, head)
    assert stale["status"] == "stale"
    forged = sh.current_from_comments(IR, [_comment(IR, b"x" * 32, head)], "github-actions[bot]", key, REPO, 7, head)
    assert forged["status"] == "missing"                                                   # bad signature is ignored
    other = sh.current_from_comments(IR, [_comment(IR, key, head)], "someone", key, REPO, 7, head)
    assert other["status"] == "missing"


def test_shadow_stops_by_itself_after_the_end_date():
    import datetime
    assert sh.shadow_active(datetime.date(2026, 12, 4), "2026-12-04")
    assert not sh.shadow_active(datetime.date(2026, 12, 5), "2026-12-04")
    assert not sh.shadow_active(datetime.date(2026, 12, 5), "garbage")                     # bad value: off


def test_shadow_has_no_default_end_date(monkeypatch):
    import datetime
    monkeypatch.delenv("REVIEW_SHADOW_UNTIL", raising=False)
    assert not hasattr(sh, "UNTIL_DEFAULT")
    assert not sh.shadow_active(datetime.date(2000, 1, 1))                                 # unset: off
    monkeypatch.setenv("REVIEW_SHADOW_UNTIL", "")
    assert not sh.shadow_active(datetime.date(2000, 1, 1))                                 # empty: off
    monkeypatch.setenv("REVIEW_SHADOW_UNTIL", "2099-01-01")
    assert sh.shadow_active(datetime.date(2000, 1, 1))


def test_shadow_contexts_are_the_full_review_shape():
    files = [{"filename": "a.py", "status": "modified", "additions": 1, "deletions": 0}]
    entries = [("a.py", "--- a.py (modified, +1/-0)\n@@ -1 +1,2 @@\n x\n+y", False)]
    ctxs = sh.contexts(IR, "o/r", {"number": 3, "title": "T", "body": "B"}, "c" * 40, files, entries, [])
    assert len(ctxs) == 1 and "Part 1 of 1." in ctxs[0] and "[full diff sent this run]" in ctxs[0] and "+y" in ctxs[0]


def test_shadow_main_without_inputs_never_fails():
    r = subprocess.run(["python3", "-I", str(ROOT / ".github/scripts/review_shadow.py")], capture_output=True, text=True,
                       env={"REVIEW_SHADOW_UNTIL": "2099-01-01", "PATH": "/usr/bin:/bin"})
    assert r.returncode == 0 and "nothing run" in r.stdout


def test_shadow_main_is_off_without_an_end_date():
    r = subprocess.run(["python3", "-I", str(ROOT / ".github/scripts/review_shadow.py")], capture_output=True, text=True,
                       env={"PATH": "/usr/bin:/bin"})
    assert r.returncode == 0 and "off or trial window ended" in r.stdout


# ---- compare --------------------------------------------------------------------------------------------------
def test_compare_tally_on_fixtures():
    recs = ct.load_records([FIX / "shadow.jsonl"])
    merged = json.loads((FIX / "merged.json").read_text())
    side = ct.tally(recs, merged)
    assert side["prs"] == 4 and side["confirmed"] == 2                 # PR1 head a, PR2 head c; PR5 open ignored
    cur, cand = side["pairs"]["current"], side["pairs"]["candidate"]
    assert (cur["caught"], cur["confirmed_seen"], cur["catch_rate"]) == (2, 2, 1.0)
    assert (cand["caught"], cand["confirmed_seen"], cand["catch_rate"]) == (1, 2, 0.5)
    assert (cur["false_alarms"], cur["merged_judged"]) == (0, 4)       # PR4: the later re-run (pass) counts
    assert (cand["false_alarms"], cand["merged_judged"]) == (1, 3)     # PR3 flagged; PR4 final is an error
    assert cand["not_judged"] == 1 and cur["usd_per_pr"] == 0.0875     # PR1 .10, PR2 .10, PR3 .05, PR4 .10 (every run counts)
    verdict, why = ct.decision(side, json.loads((FIX / "replay_summary.json").read_text()), min_prs=3)
    assert verdict == "not met" and any("catch rate lower" in w for w in why) and any("false alarms higher" in w for w in why)
    assert ct.decision(side, None, min_prs=10)[0] == "too few data"


def test_compare_rule_met_and_replay_missing():
    side = {"prs": 6, "confirmed": 2, "pairs": {
        "current": {"catch_rate": 0.5, "false_alarm_rate": 0.2, "merged_judged": 6},
        "candidate": {"catch_rate": 0.5, "false_alarm_rate": 0.0, "merged_judged": 6}}}
    rep = {"current": {"caught": 5, "false_alarms": 1, "cases": 8}, "candidate": {"caught": 6, "false_alarms": 1, "cases": 8}}
    assert ct.decision(side, rep)[0] == "met"
    assert ct.decision(side, None)[0] == "replay missing"
    rep["candidate"]["caught"] = 4
    assert ct.decision(side, rep)[0] == "not met"
    side["pairs"]["candidate"]["catch_rate"] = None              # candidate judged no confirmed head
    verdict, why = ct.decision(side, dict(rep, candidate={"caught": 8, "false_alarms": 0, "cases": 8}))
    assert verdict == "too few data" and "candidate catch_rate" in why[0]


def test_compare_cli_prints_a_table(capsys):
    assert ct.main(["--records", str(FIX), "--merged", str(FIX / "merged.json"), "--replay", str(FIX / "replay_summary.json")]) == 0
    out = capsys.readouterr().out
    assert "| current | 100% (2/2)" in out and "| candidate | 50% (1/2)" in out and "Switch rule:" in out
    assert ct.main([]) == 2


# ---- replay ---------------------------------------------------------------------------------------------------
def _repo(tmp):
    g = lambda *a: subprocess.run(["git", "-C", str(tmp), "-c", "user.name=t", "-c", "user.email=t@example.com", *a], check=True,
                                  capture_output=True, text=True).stdout.strip()
    g("init", "-q"); (tmp / "a.py").write_text("x = 1\n"); g("add", "-A"); g("commit", "-qm", "base")
    base = g("rev-parse", "HEAD")
    g("checkout", "-qb", "f"); (tmp / "a.py").write_text("x = 1\nif n < 100: stop()\n"); (tmp / "b.md").write_text("doc\n")
    g("add", "-A"); g("commit", "-qm", "feature")
    g("checkout", "-q", base); g("merge", "-q", "--no-ff", "-m", "merge", "f")
    return g("rev-parse", "HEAD")


def _cases(tmp_path, merge, bug="k"):
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps([{"id": "c1", "pr": 1, "merge": merge, "file": "a.py", "find": "n < 100",
                                  "replace": "n <= 100", "class": "off-by-one", "bug": bug}]))
    return cases


def test_replay_errors_count_against_the_pair(tmp_path, monkeypatch):
    (tmp_path / "r").mkdir()
    merge = _repo(tmp_path / "r")
    cases = _cases(tmp_path, merge)
    monkeypatch.setenv("OPENAI_API_KEY", "x"); monkeypatch.setenv("GEMINI_API_KEY", "y")
    real = rt._shadow()
    def boom(ir, ctxs, docs=False):
        roles = {r: {"verdict": "error", "usd": 0.0, "counts": {}} for r in ir.ROLES}
        return roles, {r: ["ERROR: URLError"] for r in ir.ROLES}
    monkeypatch.setattr(real, "run_pair", boom)
    monkeypatch.setattr(rt, "_shadow", lambda: real)
    assert rt.main(["--cases", str(cases), "--repo", REPO, "--repo-dir", str(tmp_path / "r"), "--out", str(tmp_path / "o")]) == 0
    s = json.loads((tmp_path / "o/summary.json").read_text())
    for p in ("current", "candidate"):
        assert (s[p]["cases"], s[p]["caught"], s[p]["controls"], s[p]["false_alarms"], s[p]["errors"]) == (1, 0, 1, 1, 2)


def test_replay_builds_planted_and_control_diffs(tmp_path):
    merge = _repo(tmp_path)
    files, entries = rt.pr_files(tmp_path, merge, ("a.py", "n < 100", "n <= 100"))
    assert {f["filename"] for f in files} == {"a.py", "b.md"}
    planted = dict((n, p) for n, p, _ in entries)["a.py"]
    assert "+if n <= 100: stop()" in planted and "(modified, +1/-0)" in planted
    _, control = rt.pr_files(tmp_path, merge)
    assert "+if n < 100: stop()" in dict((n, p) for n, p, _ in control)["a.py"]
    with pytest.raises(ValueError):
        rt.pr_files(tmp_path, merge, ("a.py", "not there", "x"))


def test_replay_scoring():
    ir = IR
    hit = {"reviewer": ["VERDICT: REQUEST CHANGES\nmajor | tools/x/a.py:2 | off by one | fix"], "tester": ["VERDICT: PASS"]}
    wrong_file = {"reviewer": ["VERDICT: REQUEST CHANGES\nmajor | b.py:2 | other | fix"], "tester": ["VERDICT: PASS"]}
    clean = {"reviewer": ["VERDICT: APPROVE"], "tester": ["VERDICT: PASS"]}
    assert rt.caught(ir, hit, "tools/x/a.py") and not rt.caught(ir, wrong_file, "tools/x/a.py")
    assert rt.blocked(ir, wrong_file) and not rt.blocked(ir, clean)


def test_replay_dry_run_calls_nothing(tmp_path, monkeypatch):
    (tmp_path / "r").mkdir()
    merge = _repo(tmp_path / "r")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False); monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    cases = _cases(tmp_path, merge, bug="answer key")
    assert rt.main(["--cases", str(cases), "--repo", REPO, "--repo-dir", str(tmp_path / "r"), "--dry-run",
                    "--out", str(tmp_path / "o")]) == 0
    prompts = list((tmp_path / "o").glob("*.prompt.txt"))
    assert len(prompts) == 2 and all("answer key" not in p.read_text() and "off-by-one" not in p.read_text() for p in prompts)
    assert all(f"Repository: {REPO}" in p.read_text() for p in prompts)


def test_replay_has_no_default_repo_or_cases(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("REPLAY_REPO", raising=False); monkeypatch.delenv("REPLAY_CASES", raising=False)
    assert rt.main(["--dry-run", "--out", str(tmp_path / "o")]) == 2                  # nothing given
    assert "no default" in capsys.readouterr().err
    cases = _cases(tmp_path, "0" * 40)
    for bad in ("", "repo-only", "a/b/c", "o/..", "o/x y"):
        assert rt.main(["--cases", str(cases), "--repo", bad, "--dry-run", "--out", str(tmp_path / "o")]) == 2, bad
    assert rt.main(["--repo", REPO, "--cases", str(tmp_path / "missing.json"), "--dry-run"]) == 2


# ---- trial.sh input checks ------------------------------------------------------------------------------------
TRIAL_SH = ROOT / "tools/independent-review/trial.sh"


def _trial(tmp_path, mode, env):
    bindir = tmp_path / "bin"; bindir.mkdir(exist_ok=True)
    git = bindir / "git"
    git.write_text('#!/bin/bash\necho "git $*" >> "$STUB_LOG"\nexit 1\n')   # stops the script after the input checks
    git.chmod(git.stat().st_mode | stat.S_IXUSR)
    log = tmp_path / "calls.log"; log.write_text("")
    e = {"PATH": f"{bindir}:{os.environ.get('PATH', '/usr/bin:/bin')}", "STUB_LOG": str(log), "HOME": str(tmp_path),
         "TRIAL_OUT": str(tmp_path / "out"), **env}
    p = subprocess.run(["bash", str(TRIAL_SH), mode], env=e, capture_output=True, text=True, timeout=30)
    return p, log.read_text().splitlines()


@pytest.mark.parametrize("bad", ["other", "o/a/b", "o/..", "o/", "/x", ".o/x", "o/a*b", "o/x o/y;z", "o/$(id)"])
def test_trial_sh_rejects_bad_trial_repos(tmp_path, bad):
    p, calls = _trial(tmp_path, "compare", {"TRIAL_REPOS": bad})
    assert p.returncode == 2 and "bad TRIAL_REPOS entry" in p.stderr, bad
    assert calls == []                                                   # nothing ran before the check


def test_trial_sh_accepts_any_owner_and_has_no_default(tmp_path):
    p, calls = _trial(tmp_path, "compare", {"TRIAL_REPOS": "one-org/repo-a other_org/repo.b"})
    assert "bad TRIAL_REPOS" not in p.stderr and p.returncode == 1       # passed the checks, then the git stub failed
    assert calls and calls[0].startswith("git ")
    p, calls = _trial(tmp_path, "compare", {})
    assert p.returncode == 2 and "TRIAL_REPOS is not set" in p.stderr and calls == []


def test_trial_sh_replay_needs_vault_items_repo_and_cases(tmp_path):
    full = {"REVIEW_OP_VAULT": "v", "REVIEW_OP_ITEM_OPENAI": "i1", "REVIEW_OP_ITEM_GEMINI": "i2",
            "REPLAY_REPO": REPO, "REPLAY_CASES": "cases.json"}
    for missing in full:
        p, calls = _trial(tmp_path, "replay", {k: v for k, v in full.items() if k != missing})
        assert p.returncode == 2 and f"{missing} is not set" in p.stderr, missing
        assert calls == []
    p, calls = _trial(tmp_path, "replay", dict(full, REPLAY_REPO="nope"))
    assert p.returncode == 2 and "bad REPLAY_REPO" in p.stderr
    p, calls = _trial(tmp_path, "replay", dict(full, REVIEW_OP_VAULT="a/b"))
    assert p.returncode == 2 and "bad REVIEW_OP_VAULT" in p.stderr
