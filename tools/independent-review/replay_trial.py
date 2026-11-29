#!/usr/bin/env python3
"""Planted-bug replay for a review-model trial.

Scores the CI review pairs, current (REVIEW_OPENAI_MODEL / REVIEW_GEMINI_MODEL, default gpt-5.5 /
gemini-3.1-pro-preview) and candidate (REVIEW_SHADOW_*, default gpt-6.2-sol / gemini-4-carbon), on the planted-bug
cases of a cases file that the consuming repository supplies (--cases, or REPLAY_CASES). Each case is an old merged
PR's diff with one known bug planted; each PR is also shown untouched once as a control. Both pairs get exactly the
prompt the CI review sends on a full review (review_shadow.contexts), through the CI script's own vendor calls,
without vendor fallback.

A cases file is a JSON list of objects: {"id", "pr", "merge", "file", "find", "replace"} (merge = the merge commit
of the old PR, which must exist in --repo-dir; file/find/replace = the planted edit, `find` matching exactly once).
The repository name for the prompt comes from --repo (or REPLAY_REPO), as owner/name; there is no default.

Caught: the pair's gate blocks (a non-positive verdict or a blocker/major finding, as the CI gate decides) AND a
blocker/major line names the planted file. False alarm: the pair's gate blocks the untouched control. A vendor
error counts against the pair (a miss on a planted case, a false alarm on a control), so errors never flatter it.

Everything runs from the local git history (the merge commits must exist in --repo-dir); nothing is pushed or
posted. The answer key (bug, class) is never in a prompt. The estimate is printed first; over --max-usd nothing runs.

  python3 tools/independent-review/replay_trial.py --repo owner/name --cases cases.json --dry-run   # prompts + estimate
  tools/independent-review/trial.sh replay                          # keys from 1Password (see README), then runs
Exit 0 done, 2 bad input, 3 estimate over --max-usd, 4 no API keys.
"""
import argparse, difflib, importlib.util, json, os, re, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT_TOKENS_PER_CALL = 4000          # estimate: verdict + findings + reasoning
REPO_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*/(?!\.)[A-Za-z0-9._-]+\Z")   # owner/name, any owner


def _shadow():
    spec = importlib.util.spec_from_file_location("review_shadow", ROOT / ".github/scripts/review_shadow.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


def git(repo, *a):
    r = subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"git {a[0]} failed: {r.stderr[:200].strip()}")
    return r.stdout


def show(repo, rev, path):
    try:
        return git(repo, "show", f"{rev}:{path}")
    except RuntimeError:
        return None


def pr_files(repo, merge, planted=None):
    """GitHub-like file dicts plus the diff entries the CI script builds, for merge^1..merge^2.
    planted: (file, find, replace) applied once to that file's new content."""
    files, entries = [], []
    for line in git(repo, "diff", "--name-status", "-M", f"{merge}^1", f"{merge}^2").splitlines():
        parts = line.split("\t")
        st, old, new = parts[0][0], parts[1], parts[-1]
        status = {"A": "added", "D": "removed", "M": "modified", "R": "renamed"}.get(st, "modified")
        a = show(repo, f"{merge}^1", old) if status != "added" else ""
        b = show(repo, f"{merge}^2", new) if status != "removed" else ""
        if a is None or b is None:
            continue
        if planted and new == planted[0]:
            if b.count(planted[1]) != 1:
                raise ValueError(f"planted snippet not found exactly once in {new}")
            b = b.replace(planted[1], planted[2], 1)
        diff = list(difflib.unified_diff(a.splitlines(), b.splitlines(), lineterm="", n=3))[2:]
        add = sum(1 for l in diff if l.startswith("+")); dele = sum(1 for l in diff if l.startswith("-"))
        f = {"filename": new, "status": status, "additions": add, "deletions": dele}
        if status == "renamed":
            f["previous_filename"] = old
        files.append(f)
        prev = f" (renamed from {old})" if status == "renamed" else ""
        entries.append((new, f"--- {new}{prev} ({status}, +{add}/-{dele})\n" + "\n".join(diff), False))
    return files, entries


def caught(ir, texts, path):
    """Gate blocks and a blocker/major line names the planted file (full path or file name)."""
    failed, _ = ir.decide(texts, [], False, False)
    name = path.rsplit("/", 1)[-1]
    named = any(path in l or name in l for r in ir.ROLES for t in texts[r] for l in ir.severe(t))
    return bool(failed and named)


def blocked(ir, texts):
    return bool(ir.decide(texts, [], False, False)[0])


def estimate(ir, ctxs):
    p_o, p_g = ir.PRICES["openai"], ir.PRICES["gemini"]
    tin = sum(len(c) for c in ctxs) / 3.5 + 900 * len(ctxs)      # diff + fixed instructions, rough tokens
    tout = OUT_TOKENS_PER_CALL * len(ctxs)
    return (tin * (p_o[0] + p_g[0]) + tout * (p_o[2] + p_g[2])) / 1e6


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cases", default=os.environ.get("REPLAY_CASES", ""), help="planted-bug cases JSON (or REPLAY_CASES)")
    ap.add_argument("--repo", default=os.environ.get("REPLAY_REPO", ""), help="owner/name shown in the prompt (or REPLAY_REPO)")
    ap.add_argument("--repo-dir", default=str(ROOT))
    ap.add_argument("--only", default="", help="comma-separated case ids")
    ap.add_argument("--no-controls", action="store_true")
    ap.add_argument("--max-usd", type=float, default=5.0)
    ap.add_argument("--dry-run", action="store_true", help="build prompts and print the estimate; call nothing")
    ap.add_argument("--out", default=f"/tmp/review-trial-replay-{time.strftime('%Y%m%d-%H%M%S')}")
    a = ap.parse_args(argv)
    if not REPO_RE.match(a.repo):
        print("replay_trial: --repo (or REPLAY_REPO) must be owner/name; there is no default", file=sys.stderr); return 2
    if not a.cases or not Path(a.cases).is_file():
        print("replay_trial: --cases (or REPLAY_CASES) must name a cases JSON file; there is no default", file=sys.stderr); return 2
    REPO = a.repo
    sh = _shadow()
    pairs = {"current": sh.load_ir(name="ir_current"),
             "candidate": sh.load_ir(os.environ.get("REVIEW_SHADOW_OPENAI_MODEL") or "gpt-6.2-sol",
                                     os.environ.get("REVIEW_SHADOW_GEMINI_MODEL") or "gemini-4-carbon",
                                     os.environ.get("REVIEW_SHADOW_OPENAI_PRICES") or None,
                                     os.environ.get("REVIEW_SHADOW_GEMINI_PRICES") or None, name="ir_candidate")}
    cases = json.loads(Path(a.cases).read_text())
    if a.only:
        want = set(a.only.split(","))
        cases = [c for c in cases if c["id"] in want]
    if not cases:
        print("replay_trial: no cases", file=sys.stderr); return 2
    jobs = []                                        # (kind, id, case, ctxs)
    ir0 = pairs["candidate"]
    seen_controls = set()
    try:
        for c in cases:
            title = git(a.repo_dir, "log", "-1", "--format=%s", f"{c['merge']}^2").strip()
            pr = {"number": c["pr"], "title": title, "body": ""}
            head = git(a.repo_dir, "rev-parse", f"{c['merge']}^2").strip()
            files, entries = pr_files(a.repo_dir, c["merge"], (c["file"], c["find"], c["replace"]))
            jobs.append(("planted", c["id"], c, sh.contexts(ir0, REPO, pr, head, files, entries, [])))
            if not a.no_controls and c["merge"] not in seen_controls:
                seen_controls.add(c["merge"])
                files, entries = pr_files(a.repo_dir, c["merge"])
                jobs.append(("control", f"pr{c['pr']}", c, sh.contexts(ir0, REPO, pr, head, files, entries, [])))
    except (RuntimeError, ValueError, KeyError) as e:
        print(f"replay_trial: bad case or missing history: {e}", file=sys.stderr); return 2
    est = {p: sum(estimate(ir, j[3]) for j in jobs) for p, ir in pairs.items()}
    print(f"replay_trial: {sum(1 for j in jobs if j[0] == 'planted')} planted, {sum(1 for j in jobs if j[0] == 'control')} "
          f"controls; estimate current ~${est['current']:.2f}, candidate ~${est['candidate']:.2f}, "
          f"total ~${sum(est.values()):.2f} (cap ${a.max_usd:.2f})")
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    if a.dry_run:
        for kind, jid, _, ctxs in jobs:
            (out / f"{kind}-{jid}.prompt.txt").write_text("\n\n=====\n\n".join(ctxs))
        print(f"replay_trial: dry run, prompts in {out}")
        return 0
    if sum(est.values()) > a.max_usd:
        print("replay_trial: estimate over --max-usd; nothing called", file=sys.stderr); return 3
    if not (ir0.OAI and ir0.GEM):
        print("replay_trial: OPENAI_API_KEY and GEMINI_API_KEY are required (trial.sh loads them)", file=sys.stderr); return 4
    summary = {p: {"models": {"reviewer": ir.OAI_MODEL, "tester": ir.GEM_MODEL}, "cases": 0, "caught": 0,
                   "controls": 0, "false_alarms": 0, "errors": 0, "usd": 0.0} for p, ir in pairs.items()}
    rows = []
    for kind, jid, c, ctxs in jobs:
        for p, ir in pairs.items():
            roles, texts = sh.run_pair(ir, ctxs)
            usd = sum(r["usd"] for r in roles.values())
            err = any(r["verdict"] == "error" for r in roles.values())
            s = summary[p]; s["usd"] = round(s["usd"] + usd, 4)
            row = {"kind": kind, "id": jid, "pair": p, "usd": round(usd, 4), "error": err,
                   "verdicts": {r: roles[r]["verdict"] for r in roles}, "counts": {r: roles[r]["counts"] for r in roles}}
            s["errors"] += err
            if kind == "planted":                       # an error counts as a miss: it never makes a pair look better
                s["cases"] += 1; row["caught"] = not err and caught(ir, texts, c["file"]); s["caught"] += row["caught"]
            else:                                       # an error on a control counts as a false alarm (not clean)
                s["controls"] += 1; row["false_alarm"] = err or blocked(ir, texts); s["false_alarms"] += row["false_alarm"]
            rows.append(row)
            (out / f"{kind}-{jid}-{p}.answers.txt").write_text(
                "\n\n".join(f"## {r}\n" + "\n---\n".join(texts[r]) for r in texts))   # local scratch only
            print(f"  {kind:7} {jid:22} {p:9} {'ERROR' if err else ('caught' if row.get('caught') else 'missed') if kind == 'planted' else ('FALSE ALARM' if row.get('false_alarm') else 'clean')}  ~${usd:.3f}")
    (out / "results.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    (out / "summary.json").write_text(json.dumps(summary, indent=1, sort_keys=True))
    for p, s in summary.items():
        print(f"{p} ({s['models']['reviewer']} / {s['models']['tester']}): caught {s['caught']}/{s['cases']}, "
              f"false alarms {s['false_alarms']}/{s['controls']}, errors {s['errors']}, ~${s['usd']:.2f}")
    print(f"replay_trial: summary {out / 'summary.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
