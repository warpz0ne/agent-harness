"""Propose (and, only with --apply, write) defaults for fact-store records that lack a tier or a memory class.

  python3 framework/tools/backfill.py tier  [--apply] [--out FILE]   records with no tier
  python3 framework/tools/backfill.py class [--apply] [--out FILE]   records with no memory_class

Without --apply nothing is written to the fact store: one proposal per line is printed (id, proposed value, reason),
or written as JSONL to --out (a review file; keep it off main, it is a work list, not data). With --apply the
proposals are written through memlib.save_preserving: only the lines of records that gain the field change, key
order kept; every other line stays byte-identical. Tombstoned and revoked records are never touched.

The proposals come from tools/classify.py and are heuristics. Review them (the independent reviewer reads the diff)
before applying; correct a wrong one by setting the field on the record by hand. Nothing here moves data between
files.
"""
import argparse, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tools.classify as classify
import tools.config as config
import tools.factcheck as factcheck
import tools.memlib as memlib

FIELDS = {"tier": ("tier", classify.tier), "class": ("memory_class", classify.memory_class)}


def proposals(facts, what):
    """[(id, value, reason)] for live records missing the field."""
    field, fn = FIELDS[what]
    out = []
    for r in facts:
        if field in r or r.get("status") in memlib.DEAD: continue
        value, reason = fn(r)
        out.append((r["id"], value, reason))
    return out


def apply(facts_path, what, props):
    """Write the proposals into the fact store. Returns (lines rewritten, skipped). A proposal that would make its
    record fail tools/factcheck.py (for example tier 3 on a text that describes record contents) is not written: it is
    returned in skipped as (id, first error) for the owner to decide (rewrite or tombstone the record)."""
    field = FIELDS[what][0]
    facts = memlib.load(facts_path)
    want = {i: v for i, v, _ in props}
    skipped = []
    for r in facts:
        if r["id"] not in want or field in r: continue
        trial = dict(r); trial[field] = want[r["id"]]
        errs = factcheck.validate_fact(trial, where=r["id"], scan=False)
        if errs: skipped.append((r["id"], errs[0])); continue
        r[field] = want[r["id"]]
    return memlib.save_preserving(facts_path, facts), skipped


def main(argv):
    ap = argparse.ArgumentParser(prog="backfill.py", description="Propose tiers or memory classes for records lacking them.")
    ap.add_argument("what", choices=sorted(FIELDS))
    ap.add_argument("--apply", action="store_true", help="write the proposals into the fact store")
    ap.add_argument("--out", help="write proposals as JSONL here instead of printing them")
    ap.add_argument("--facts", help="fact store path (default: from memory.config.json)")
    a = ap.parse_args(argv[1:])
    path = a.facts or config.path("facts")
    if not os.path.isfile(path): print(f"no fact store at {path}"); return 0
    props = proposals(memlib.load(path), a.what)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            for i, v, why in props: f.write(json.dumps({"id": i, FIELDS[a.what][0]: v, "reason": why}) + "\n")
    else:
        for i, v, why in props: print(i, v, why, sep="\t")
    counts = {}
    for _, v, _ in props: counts[v] = counts.get(v, 0) + 1
    print(f"{len(props)} proposals", dict(sorted(counts.items(), key=str)), file=sys.stderr)
    if a.apply:
        n, skipped = apply(path, a.what, props)
        for i, why in skipped: print("SKIPPED", i, why, sep="\t")
        print(f"applied: {n} records updated, {len(skipped)} skipped (owner decides)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
