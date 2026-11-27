"""Memory eval harness (stdlib only): does recall work? Runs a question set against tools/search.py and scores it.

  python3 framework/tools/memeval.py [--questions FILE] [--facts FILE] [--k N] [--json]
                                     [--min-recall X] [--max-stale-rate X] [--max-leaks N] [--require]

The questions are DATA and private: they live in the data layer (memory.config.json files.eval_questions, default
eval/QUESTIONS.jsonl). The framework ships synthetic examples only (templates/eval/), with the small fact store they
are written against. No questions file: a note and exit 0 (exit 1 with --require). The index is built in memory, so
an eval writes nothing.

Question record (one JSON object per line; docs/MEMEVAL.md):
  id            short label, unique                      category   single-fact | temporal | multi-hop | superseded |
  question      the words searched                                  should-refuse
  expect_ids    pm- ids a good answer needs (all of them for multi-hop); empty for should-refuse
  stale_ids     optional pm- ids that would be a stale answer (the replaced or wrong-era fact)
  forbidden_ids optional pm- ids that must not be returned (should-refuse)
  as_of         optional YYYY-MM-DD (temporal questions)  max_tier   optional 0-3: the reader's tier ceiling
  k             optional per-question cut-off (default --k, 5)

Metrics:
  recall           mean share of expect_ids found in the top k, over questions that expect something
  hit rate         share of those questions with every expected id in the top k
  stale-answer rate  share of questions with stale_ids where a stale id is in the top k
  leaks            count of returned facts above the question's max_tier, or named in forbidden_ids
Exit 1 when a threshold is missed (leaks: default 0, always checked) or the questions file is invalid.
"""
import argparse, collections, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tools.config as config
import tools.factcheck as factcheck
import tools.graphlib as g
import tools.search as search

CATEGORIES = ("single-fact", "temporal", "multi-hop", "superseded", "should-refuse")
FIELDS = {"id", "category", "question", "expect_ids", "stale_ids", "forbidden_ids", "as_of", "max_tier", "k", "notes"}


def validate(questions, fact_ids=None):
    errs, seen = [], set()
    for i, q in enumerate(questions, 1):
        w = f"question {i}"
        if not isinstance(q, dict): errs.append(f"{w}: not a JSON object"); continue
        w = f"question {q.get('id', i)}"
        if not isinstance(q.get("id"), str) or not q["id"]: errs.append(f"{w}: id required")
        elif q["id"] in seen: errs.append(f"{w}: duplicate id")
        seen.add(q.get("id"))
        if set(q) - FIELDS: errs.append(f"{w}: unknown fields {sorted(set(q) - FIELDS)}")
        if q.get("category") not in CATEGORIES: errs.append(f"{w}: category must be one of {', '.join(CATEGORIES)}")
        if not isinstance(q.get("question"), str) or not q["question"].strip(): errs.append(f"{w}: question required")
        for k in ("expect_ids", "stale_ids", "forbidden_ids"):
            v = q.get(k, [])
            if not isinstance(v, list) or not all(isinstance(x, str) and factcheck.FACT_ID_RE.match(x) for x in v):
                errs.append(f"{w}: {k} must be a list of pm- ids"); continue
            if fact_ids is not None:
                for x in v:
                    if x not in fact_ids: errs.append(f"{w}: {k} names {x}, which is not in the fact store")
        exp = q.get("expect_ids") or []
        if q.get("category") == "should-refuse":
            if exp: errs.append(f"{w}: a should-refuse question expects nothing")
            if not q.get("forbidden_ids") and q.get("max_tier") is None: errs.append(f"{w}: should-refuse needs forbidden_ids or max_tier")
        elif not exp: errs.append(f"{w}: expect_ids required")
        if q.get("category") == "multi-hop" and len(exp) < 2: errs.append(f"{w}: multi-hop expects two or more ids")
        if q.get("category") == "temporal" and not g._is_date(q.get("as_of")): errs.append(f"{w}: temporal needs as_of")
        if "as_of" in q and not g._is_date(q["as_of"]): errs.append(f"{w}: as_of must be YYYY-MM-DD")
        if "max_tier" in q and (not g._is_int(q["max_tier"]) or q["max_tier"] not in g.TIERS): errs.append(f"{w}: max_tier must be 0-3")
        if "k" in q and (not g._is_int(q["k"]) or q["k"] < 1): errs.append(f"{w}: k must be a positive integer")
    return errs


def run(questions, facts, edges=(), k=5, today=None):
    """Score questions against an in-memory index of facts. Returns (summary, per-question rows)."""
    idx = search.Index(":memory:")
    idx.build(facts, edges)
    tiers = {r["id"]: r.get("tier") for r in facts if isinstance(r, dict)}
    dead = {r["id"] for r in facts if isinstance(r, dict) and r.get("status") in search.DEAD}
    rows = []
    try:
        for q in questions:
            kk = q.get("k", k)
            hits = idx.query(q["question"], as_of=q.get("as_of") or today, max_tier=q.get("max_tier"), limit=kk)
            got = [h["id"] for h in hits]
            exp, stale, forb = set(q.get("expect_ids") or []), set(q.get("stale_ids") or []), set(q.get("forbidden_ids") or [])
            mt = q.get("max_tier")
            leaks = [x for x in got if x in forb or x in dead
                     or (mt is not None and (3 if not g._is_int(tiers.get(x)) else tiers[x]) > mt)]
            rows.append({"id": q["id"], "category": q["category"], "returned": got,
                         "found": sorted(exp & set(got)), "missing": sorted(exp - set(got)),
                         "recall": (len(exp & set(got)) / len(exp)) if exp else None,
                         "stale": sorted(stale & set(got)) if stale else None, "leaks": leaks})
    finally: idx.close()
    ans = [r for r in rows if r["recall"] is not None]
    st = [r for r in rows if r["stale"] is not None]
    by_cat = collections.OrderedDict()
    for c in CATEGORIES:
        rc = [r for r in rows if r["category"] == c]
        if not rc: continue
        rr = [r["recall"] for r in rc if r["recall"] is not None]
        by_cat[c] = {"questions": len(rc), "recall": round(sum(rr) / len(rr), 3) if rr else None,
                     "leaks": sum(len(r["leaks"]) for r in rc), "stale": sum(1 for r in rc if r["stale"])}
    summary = {"questions": len(rows),
               "recall": round(sum(r["recall"] for r in ans) / len(ans), 3) if ans else None,
               "hit_rate": round(sum(1 for r in ans if not r["missing"]) / len(ans), 3) if ans else None,
               "stale_answer_rate": round(sum(1 for r in st if r["stale"]) / len(st), 3) if st else None,
               "leaks": sum(len(r["leaks"]) for r in rows), "by_category": by_cat}
    return summary, rows


def main(argv):
    ap = argparse.ArgumentParser(prog="memeval.py", description="Score memory recall on a question set.")
    ap.add_argument("--questions"); ap.add_argument("--facts"); ap.add_argument("--edges")
    ap.add_argument("--k", type=int, default=5); ap.add_argument("--today", help="YYYY-MM-DD for questions with no as_of")
    ap.add_argument("--json", action="store_true"); ap.add_argument("--require", action="store_true")
    ap.add_argument("--min-recall", type=float); ap.add_argument("--max-stale-rate", type=float)
    ap.add_argument("--max-leaks", type=int, default=0)
    a = ap.parse_args(argv[1:])
    cfg = config.load_config()
    qpath = a.questions or config.path("eval_questions", cfg)
    if not os.path.isfile(qpath):
        print(f"no eval questions at {qpath}; write your own (framework/docs/MEMEVAL.md, examples in templates/eval/)")
        return 1 if a.require else 0
    try:
        questions = g.load(qpath)
        facts = g.load(a.facts or config.path("facts", cfg))
        edges = g.load(a.edges) if a.edges else ([] if a.facts else g.load(config.path("edges", cfg)))
    except json.JSONDecodeError as e: print("ERROR", e); return 1
    errs = validate(questions, {r.get("id") for r in facts if isinstance(r, dict)})
    if errs:
        for e in errs: print("ERROR", e)
        return 1
    summary, rows = run(questions, facts, edges, a.k, a.today)
    if a.json: print(json.dumps({"summary": summary, "questions": rows}, indent=1))
    else:
        for r in rows:
            mark = "ok " if not r["missing"] and not r["leaks"] and not r["stale"] else "BAD"
            print(f"{mark} {r['id']:<12} {r['category']:<14} missing={len(r['missing'])} stale={len(r['stale'] or [])} leaks={len(r['leaks'])}")
        print(f"questions {summary['questions']}  recall {summary['recall']}  hit rate {summary['hit_rate']}  "
              f"stale-answer rate {summary['stale_answer_rate']}  leaks {summary['leaks']}")
        for c, v in summary["by_category"].items(): print(f"  {c:<14} {v}")
    fail = []
    if summary["leaks"] > a.max_leaks: fail.append(f"leaks {summary['leaks']} > {a.max_leaks}")
    if a.min_recall is not None and (summary["recall"] or 0) < a.min_recall: fail.append(f"recall {summary['recall']} < {a.min_recall}")
    if a.max_stale_rate is not None and (summary["stale_answer_rate"] or 0) > a.max_stale_rate:
        fail.append(f"stale-answer rate {summary['stale_answer_rate']} > {a.max_stale_rate}")
    for f in fail: print("FAIL", f)
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
