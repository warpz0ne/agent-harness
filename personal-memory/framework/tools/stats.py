"""Recompute the record counts that a data layer's STATS file and manifest quote (stdlib only).

Counting by hand drifts. This tool rewrites the numbers in the count tables of the configured STATS
file from the fact store, and prints them.

  python3 framework/tools/stats.py            print counts
  python3 framework/tools/stats.py --write    also rewrite the STATS file in place

STATS file format it understands: a heading "## <facts file name> — N records as of YYYY-MM-DD", then
Markdown tables whose first column is a backticked value (`profile`, `reported-fact`, ...) and whose second
column is the count. Rows for values no longer present are set to 0; values not yet in a table are reported
so a person can add a row (the tool does not invent row descriptions).
"""
import collections, datetime, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tools.config as config

FIELDS = ("memory_type", "kind", "status", "category")

def counts(facts):
    return {f: collections.Counter(str(r.get(f)) for r in facts) for f in FIELDS}

def rewrite_stats(text, total, c, today, facts_name):
    """Rewrite the heading count and every count table. Each table is counted against its own field, named by its
    header's first cell (e.g. | `kind` | Records |), so a value present in two fields is never summed."""
    text = re.sub(r"(## %s — )\d+( records as of )\d{4}-\d{2}-\d{2}" % re.escape(facts_name),
                  lambda m: f"{m.group(1)}{total}{m.group(2)}{today}", text)
    out, field, seen = [], None, {f: set() for f in FIELDS}
    for line in text.split("\n"):
        h = re.match(r"^\| `([a-z_]+)`[^|]*\| *Records *\|", line)
        if h and h.group(1) in FIELDS:
            field = h.group(1); out.append(line); continue
        if not line.startswith("|"): field = None
        m = re.match(r"^(\| `([^`]+)` \| )\d+( \|.*)$", line)
        if m and field:
            seen[field].add(m.group(2))
            line = f"{m.group(1)}{c[field].get(m.group(2), 0)}{m.group(3)}"
        out.append(line)
    missing = sorted(f"{f}={v}" for f in FIELDS for v in c[f] if v not in seen[f])
    return "\n".join(out), missing

def stable_rewrite(text, total, c, today, facts_name):
    """rewrite_stats, but keep the heading's old date when no count changes, so a rerun on another day is a
    no-op and a 'generated files are current' check stays green."""
    old = re.search(r"## %s — \d+ records as of (\d{4}-\d{2}-\d{2})" % re.escape(facts_name), text)
    if old:
        same, missing = rewrite_stats(text, total, c, old.group(1), facts_name)
        if same == text: return same, missing
    return rewrite_stats(text, total, c, today, facts_name)

def main(argv):
    facts_path = config.path("facts")
    facts = [json.loads(l) for l in open(facts_path, encoding="utf-8") if l.strip()]
    c = counts(facts); total = len(facts); today = datetime.date.today().isoformat()
    print(total, "records"); [print(f, dict(c[f])) for f in FIELDS]
    if "--write" not in argv: return 0
    stats = os.path.join(config.data_dir(), "STATS.md")
    if os.path.exists(stats):
        t = open(stats, encoding="utf-8").read()
        t2, missing = stable_rewrite(t, total, c, today, os.path.basename(facts_path))
        if t2 != t: open(stats, "w", encoding="utf-8").write(t2)
        if missing: print("values with no row in STATS.md (add rows by hand):", missing)
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv))
