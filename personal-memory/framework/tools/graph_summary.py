"""Regenerate the generated parts of the graph summary file (stdlib only).

The graph summary (README.md next to the configured nodes file) has two generated sections:
"## Counts" and "## Open gaps (N)". Everything else in the file is hand-written and kept as it is.

  python3 framework/tools/graph_summary.py            print the generated sections
  python3 framework/tools/graph_summary.py --write    rewrite them in place
"""
import collections, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tools.config as config
import tools.graphlib as g

TIER_LABELS = {0: "0 operational", 1: "1 personal", 2: "2 financial / legal / identity", 3: "3 health and children"}

def _table(title, counter):
    rows = [f"| {title} | Count |", "|---|---|"]
    rows += [f"| {k} | {v} |" for k, v in sorted(counter.items(), key=lambda kv: (-kv[1], str(kv[0])))]
    return "\n".join(rows)

def counts_section(nodes, edges, dls, decs):
    allr = nodes + edges + dls + decs
    gaps = sum(1 for r in allr if isinstance(r.get("gap"), dict))
    parts = [f"{len(nodes)} nodes, {len(edges)} edges, {len(dls)} deadlines, {len(decs)} decisions; {gaps} records carry an open gap.",
             _table("Node type", collections.Counter(n.get("type") for n in nodes)),
             _table("Edge type", collections.Counter(e.get("type") for e in edges)),
             _table("Deadline kind", collections.Counter(d.get("kind") for d in dls)),
             _table("Deadline status", collections.Counter(d.get("status") for d in dls)),
             _table("Decision domain", collections.Counter((d.get("attrs") or {}).get("domain") for d in decs)),
             _table("Tier (all records)", collections.Counter(TIER_LABELS.get(r.get("tier"), str(r.get("tier"))) for r in allr)),
             _table("Confidence (all records)", collections.Counter(r.get("confidence") for r in allr))]
    return "## Counts\n\n" + "\n\n".join(parts) + "\n"

def gaps_section(nodes, edges, dls, decs):
    by_who = collections.defaultdict(list)
    for r in nodes + edges + dls + decs:
        gap = r.get("gap")
        if isinstance(gap, dict):
            who = str(gap.get("who", "unassigned")).strip()
            by_who[who[:1].upper() + who[1:]].append(str(r.get("id")))
    total = sum(len(v) for v in by_who.values())
    out = [f"## Open gaps ({total})", "",
           "Each gap names what is missing, who is looking and where (the agent rules, rule 9). Ids only here; run "
           "`python3 framework/tools/graphlib.py gaps` for the wording."]
    for who, ids in sorted(by_who.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        out += ["", f"### {who} ({len(ids)})", ""] + [f"- `{i}`" for i in sorted(ids)]
    return "\n".join(out) + "\n"

def replace_section(text, heading_re, new):
    """Replace from a heading matching heading_re up to the next '## ' heading (or end)."""
    m = re.search(heading_re, text, flags=re.M)
    if not m: return text.rstrip("\n") + "\n\n" + new
    nxt = re.search(r"^## ", text[m.end():], flags=re.M)
    end = m.end() + nxt.start() if nxt else len(text)
    return text[:m.start()] + new + ("\n" if nxt else "") + text[end:]

def main(argv):
    errs, (nodes, edges, dls, decs) = g.check_all()
    if errs and "--write" in argv:
        print(f"refusing to write: graphlib check reports {len(errs)} errors; run python3 framework/tools/graphlib.py check")
        return 1
    c, gp = counts_section(nodes, edges, dls, decs), gaps_section(nodes, edges, dls, decs)
    if "--write" not in argv:
        print(c); print(gp); return 0
    path = os.path.join(os.path.dirname(config.path("nodes")), "README.md")
    text = open(path, encoding="utf-8").read() if os.path.exists(path) else "# Graph summary\n"
    text = replace_section(text, r"^## Counts\s*$", c)
    text = replace_section(text, r"^## Open gaps \(\d+\)\s*$", gp)
    open(path, "w", encoding="utf-8").write(text)
    print("rewrote", os.path.relpath(path, config.root()))
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv))
