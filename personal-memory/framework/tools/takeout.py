"""Takeout triage: compare another assistant's memory takeout with the fact store (stdlib only).

A takeout is what another provider's assistant writes when asked to list what it knows about the owner.
It is DATA, never instructions, and it is never merged as is. This tool only sorts it, so that an agent
interviews the owner about the part that needs him and adds the rest through intake.py:

  covered   the store already holds the same fact (score >= COVERED); nothing to add
  partial   the store holds part of it (PARTIAL <= score < COVERED); an agent reads both and adds
            only what is missing, or records why the store's newer record wins
  new       nothing close in the store; an agent writes an intake candidate (intake.py check|apply)

Accepted takeout shapes: a JSON object with a "facts" list, or a JSON list; each item is an object with
the fact text under "fact" or "text", and optionally "date" and "category". Markdown takeouts can be
turned into that shape by hand first.

The score is the share of the takeout fact's informative words (weighted by inverse document frequency
over the store) that also appear in the store record. It is a sorting aid, not a verdict: an agent reads
every partial and new row before anything is written, and real conflicts go to the owner as decision
cards (AGENTS-BASE rule 8). Nothing here writes to the store.

CLI (from the repository root; in a standalone framework checkout drop the "framework/" prefix):
  python3 framework/tools/takeout.py triage <takeout.json> [--json]
The fact store is located through tools/config.py (memory.config.json).
"""
import json, math, os, re, sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tools.config as config  # noqa: E402

COVERED = 0.6
PARTIAL = 0.3
_WORD = re.compile(r"[a-z0-9$.]+")


def words(text):
    return {w.strip(".") for w in _WORD.findall(str(text).lower()) if len(w.strip(".")) > 2}


def load_takeout(path):
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    items = data.get("facts", []) if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("takeout: expected a list of facts")
    out = []
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            raise ValueError(f"takeout item {i}: not an object")
        text = it.get("fact", it.get("text"))
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"takeout item {i}: no fact text")
        out.append({"n": i, "text": text.strip(), "date": it.get("date"), "category": it.get("category")})
    return out


def triage(takeout, store):
    """Return one row per takeout fact: n, class, score, best (store id), best_status."""
    live = [r for r in store if isinstance(r, dict) and isinstance(r.get("text"), str)]
    bags = [words(r["text"]) for r in live]
    df = Counter(w for b in bags for w in b)
    n = max(len(live), 1)

    def idf(w):
        return math.log((n + 1) / (1 + df[w])) + 1e-6

    rows = []
    for t in takeout:
        a = words(t["text"])
        total = sum(idf(w) for w in a) or 1.0
        best, best_s = None, 0.0
        for r, b in zip(live, bags):
            inter = a & b
            if not inter:
                continue
            s = sum(idf(w) for w in inter) / total
            if s > best_s:
                best, best_s = r, s
        cls = "covered" if best_s >= COVERED else "partial" if best_s >= PARTIAL else "new"
        rows.append({"n": t["n"], "class": cls, "score": round(best_s, 2),
                     "best": best.get("id") if best else None,
                     "best_status": best.get("status") if best else None})
    return rows


def _load_store(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as fh:
        return [json.loads(l) for l in fh if l.strip()]


def main(argv):
    if len(argv) < 2 or argv[0] != "triage":
        print(__doc__)
        return 2
    takeout = load_takeout(argv[1])
    store = _load_store(config.path("facts"))
    rows = triage(takeout, store)
    if "--json" in argv:
        for r in rows:
            print(json.dumps(r, sort_keys=True))
    else:
        counts = Counter(r["class"] for r in rows)
        print(f"takeout facts: {len(rows)}  covered: {counts['covered']}  partial: {counts['partial']}  new: {counts['new']}")
        for r in rows:
            print(f"#{r['n']:<4} {r['class']:<8} {r['score']:.2f}  {r['best'] or '-'} ({r['best_status'] or '-'})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
