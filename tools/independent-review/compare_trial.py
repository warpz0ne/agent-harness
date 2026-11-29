#!/usr/bin/env python3
"""Tally a review-model trial (a candidate reviewer/tester pair against the current pair).

Reads the side-by-side shadow records (.github/scripts/review_shadow.py, one JSON line per review run) and prints,
for the current pair and the candidate pair: catch rate, false alarms and cost per PR. Optionally adds the
planted-bug replay summary (replay_trial.py --out DIR writes DIR/summary.json).

Definitions (simple on purpose, see README "Model trial"):
- One judgement per (PR, head): the latest record for that head counts.
- Only merged PRs count; the final head is the PR's head when it merged.
- Confirmed problem: a head that at least one pair blocked AND that got more commits before the merge (someone
  changed the code after the flag). Catch rate of a pair = confirmed heads it blocked / all confirmed heads.
- False alarm: a pair blocked the final head, i.e. the PR merged unchanged after the flag (for the current pair
  that means an override). False-alarm rate = false alarms / merged PRs judged by that pair.
- Cost per PR counts every shadow run of the PR (re-runs included); merged PRs only.
- A head where a pair had an error, was skipped or has no record is not judged for that pair. When either pair's
  catch rate or false-alarm rate cannot be measured, the rule reads "too few data", never "met".
- Known bias: the current pair blocks merges, so its flags are always followed by a change; the candidate's flags
  are not. Read the side-by-side catch rate with the replay's catch rate, which has no such bias.

Switch rule: switch only if the candidate's catch rate is no lower and its false alarms no higher, on both
the replay and the side-by-side. Stdlib only; tests use fixtures and no network.

  python3 tools/independent-review/compare_trial.py --records DIR --merged merged.json [--replay summary.json]
  GITHUB_TOKEN=... python3 tools/independent-review/compare_trial.py --fetch example-org/repo-a [--replay ...]
"""
import argparse, io, json, os, sys, urllib.error, urllib.request, zipfile
from pathlib import Path

PAIRS = ("current", "candidate")
API = "https://api.github.com"


def load_records(paths):
    recs = []
    for p in paths:
        p = Path(p)
        for f in ([p] if p.is_file() else sorted(p.rglob("*.jsonl"))):
            for line in f.read_text().splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict) and r.get("kind") == "review-shadow" and r.get("head"):
                    recs.append(r)
    return recs


def latest_per_head(recs):
    best = {}
    for r in recs:
        k = (r.get("repo", ""), int(r.get("pr", 0)), r["head"])
        if k not in best or (r.get("at", ""), str(r.get("run_id", ""))) >= (best[k].get("at", ""), str(best[k].get("run_id", ""))):
            best[k] = r
    return best


def judged(pair_rec):
    """True/False when the pair produced a usable verdict for the head, None when it did not."""
    if not isinstance(pair_rec, dict) or pair_rec.get("status") != "ok":
        return None
    return bool(pair_rec.get("blocked"))


def tally(recs, merged):
    """merged: {"repo#pr": final head sha, or null when not merged}. Returns a dict of numbers per pair."""
    heads = latest_per_head(recs)
    by_pr = {}
    for (repo, pr, head), r in heads.items():
        by_pr.setdefault(f"{repo}#{pr}", []).append(r)
    res = {p: {"confirmed_seen": 0, "caught": 0, "false_alarms": 0, "merged_judged": 0, "usd": 0.0, "prs_costed": 0,
               "not_judged": 0, "blocks": 0, "heads_judged": 0} for p in PAIRS}
    confirmed_total, agree, both = 0, 0, 0
    prs_used = 0
    for key, runs in sorted(by_pr.items()):
        final = merged.get(key)
        if not final:
            continue                                    # open, closed unmerged, or unknown: not counted
        prs_used += 1
        final_seen = {p: None for p in PAIRS}
        for r in runs:
            v = {p: judged(r.get(p)) for p in PAIRS}
            for p in PAIRS:
                if v[p] is None:
                    res[p]["not_judged"] += 1
                else:
                    res[p]["heads_judged"] += 1
                    res[p]["blocks"] += v[p]
            if v["current"] is not None and v["candidate"] is not None:
                both += 1
                agree += v["current"] == v["candidate"]
            if r["head"] == final:
                final_seen = v
            elif any(v[p] for p in PAIRS):              # flagged, then changed before merge: a confirmed problem
                confirmed_total += 1
                for p in PAIRS:
                    if v[p] is not None:
                        res[p]["confirmed_seen"] += 1
                        res[p]["caught"] += v[p]
        for p in PAIRS:
            if final_seen[p] is not None:
                res[p]["merged_judged"] += 1
                res[p]["false_alarms"] += final_seen[p]
        for p in PAIRS:                                 # cost counts every run, re-runs on the same head included
            costs = [(r.get(p) or {}).get("usd") for r in recs if f"{r.get('repo', '')}#{int(r.get('pr', 0))}" == key]
            costs = [c for c in costs if isinstance(c, (int, float))]
            if costs:
                res[p]["usd"] += sum(costs); res[p]["prs_costed"] += 1
    for p in PAIRS:
        x = res[p]
        x["catch_rate"] = round(x["caught"] / x["confirmed_seen"], 3) if x["confirmed_seen"] else None
        x["false_alarm_rate"] = round(x["false_alarms"] / x["merged_judged"], 3) if x["merged_judged"] else None
        x["usd_per_pr"] = round(x["usd"] / x["prs_costed"], 4) if x["prs_costed"] else None
        x["usd"] = round(x["usd"], 4)
    return {"prs": prs_used, "confirmed": confirmed_total, "both_judged": both, "agreement": round(agree / both, 3) if both else None,
            "pairs": res}


def decision(side, replay=None, min_prs=5):
    """'met', 'not met' or 'too few data', with the reasons."""
    why, ok = [], True
    c, k = side["pairs"]["current"], side["pairs"]["candidate"]
    if side["prs"] < min_prs or k["merged_judged"] < min_prs:
        return "too few data", [f"side-by-side: {k['merged_judged']} merged PRs judged by the candidate (need {min_prs})"]
    missing = [f"{n} {m}" for n, x in (("current", c), ("candidate", k)) for m in ("catch_rate", "false_alarm_rate")
               if x.get(m) is None]
    if missing:                                         # a rate that could not be measured never counts as passing
        return "too few data", [f"side-by-side: not measured: {', '.join(missing)}"]
    if k["catch_rate"] < c["catch_rate"]:
        ok = False; why.append(f"side-by-side catch rate lower ({k['catch_rate']} < {c['catch_rate']})")
    if k["false_alarm_rate"] > c["false_alarm_rate"]:
        ok = False; why.append(f"side-by-side false alarms higher ({k['false_alarm_rate']} > {c['false_alarm_rate']})")
    if replay:
        rc, rk = replay.get("current") or {}, replay.get("candidate") or {}
        if rk.get("caught", 0) < rc.get("caught", 0):
            ok = False; why.append(f"replay catches lower ({rk.get('caught')} < {rc.get('caught')} of {rk.get('cases')})")
        if rk.get("false_alarms", 0) > rc.get("false_alarms", 0):
            ok = False; why.append(f"replay false alarms higher ({rk.get('false_alarms')} > {rc.get('false_alarms')})")
    else:
        why.append("no replay summary given: the replay half of the rule is not checked")
    verdict = "not met" if not ok else ("met" if replay else "replay missing")
    return verdict, why or ["catch rate no lower and false alarms no higher, on the replay and the side-by-side"]


def fmt(v, pct=False):
    if v is None:
        return "n/a"
    return f"{v * 100:.0f}%" if pct else (f"${v:.3f}" if isinstance(v, float) else str(v))


def report(side, replay=None):
    lines = [f"Review-model trial: {side['prs']} merged PRs, {side['confirmed']} confirmed problems, "
             f"{side['both_judged']} heads judged by both (agreement {fmt(side['agreement'], True)})", "",
             "| pair | catch rate | false alarms | cost per PR | heads judged | not judged |", "|---|---|---|---|---|---|"]
    for p in PAIRS:
        x = side["pairs"][p]
        lines.append(f"| {p} | {fmt(x['catch_rate'], True)} ({x['caught']}/{x['confirmed_seen']}) | "
                     f"{fmt(x['false_alarm_rate'], True)} ({x['false_alarms']}/{x['merged_judged']}) | {fmt(x['usd_per_pr'])} | "
                     f"{x['heads_judged']} | {x['not_judged']} |")
    if replay:
        lines += ["", "Planted-bug replay:", "| pair | caught | false alarms (controls) | cost |", "|---|---|---|---|"]
        for p in PAIRS:
            x = replay.get(p) or {}
            lines.append(f"| {p} | {x.get('caught', 'n/a')}/{x.get('cases', 'n/a')} | {x.get('false_alarms', 'n/a')}/"
                         f"{x.get('controls', 'n/a')} | {fmt(x.get('usd'))} |")
    verdict, why = decision(side, replay)
    lines += ["", f"Switch rule: {verdict}"] + [f"- {w}" for w in why]
    return "\n".join(lines)


# ---- --fetch: shadow artifacts and merge heads from GitHub (not used by the tests) ---------------------------------
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _get(url, token, raw=False):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                               "X-GitHub-Api-Version": "2022-11-28"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=60) as r:
            return r.read() if raw else json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307) and e.headers.get("Location"):   # signed blob URL: fetched without the token
            with urllib.request.urlopen(e.headers["Location"], timeout=120) as r:
                return r.read()
        raise


def fetch(repo, token, cache):
    cache = Path(cache); cache.mkdir(parents=True, exist_ok=True)
    page, prs = 1, set()
    while True:
        d = _get(f"{API}/repos/{repo}/actions/artifacts?per_page=100&page={page}", token)
        arts = [a for a in d.get("artifacts", []) if a.get("name", "").startswith("review-shadow-")]
        for a in arts:
            if a.get("expired"):
                continue
            dest = cache / f"{a['name']}.jsonl"
            if not dest.exists():
                with zipfile.ZipFile(io.BytesIO(_get(a["archive_download_url"], token, raw=True))) as z:
                    dest.write_bytes(b"".join(z.read(n) for n in z.namelist() if n.endswith(".jsonl")))
        if len(d.get("artifacts", [])) < 100:
            break
        page += 1
    recs = load_records([cache])
    merged = {}
    for pr in sorted({int(r["pr"]) for r in recs if r.get("repo") == repo}):
        p = _get(f"{API}/repos/{repo}/pulls/{pr}", token)
        merged[f"{repo}#{pr}"] = p["head"]["sha"] if p.get("merged_at") else None
    (cache / "merged.json").write_text(json.dumps(merged, indent=1, sort_keys=True))
    return recs, merged


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--records", nargs="*", default=[], help="shadow record files or folders (*.jsonl)")
    ap.add_argument("--merged", help='JSON {"owner/repo#pr": final head sha or null}')
    ap.add_argument("--fetch", metavar="OWNER/REPO", help="download review-shadow-* artifacts and merge heads (needs GITHUB_TOKEN)")
    ap.add_argument("--cache", default="/tmp/review-trial", help="where --fetch keeps what it downloads")
    ap.add_argument("--replay", help="replay_trial.py summary.json")
    ap.add_argument("--json", action="store_true", help="print the numbers as JSON")
    a = ap.parse_args(argv)
    if a.fetch:
        tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if not tok:
            print("compare_trial: --fetch needs GITHUB_TOKEN", file=sys.stderr); return 2
        recs, merged = fetch(a.fetch, tok, a.cache)
    else:
        if not a.records or not a.merged:
            print("compare_trial: give --records and --merged, or --fetch", file=sys.stderr); return 2
        recs, merged = load_records(a.records), json.loads(Path(a.merged).read_text())
    replay = json.loads(Path(a.replay).read_text()) if a.replay else None
    side = tally(recs, merged)
    if a.json:
        verdict, why = decision(side, replay)
        print(json.dumps({"side_by_side": side, "replay": replay, "switch_rule": verdict, "why": why}, indent=1, sort_keys=True))
    else:
        print(report(side, replay))
    return 0


if __name__ == "__main__":
    sys.exit(main())
