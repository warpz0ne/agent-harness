"""Sensitive-category policy: validate the owner's table (stdlib only). Format and meaning: docs/SENSITIVE-CATEGORIES.md.

  python3 framework/tools/sensitive_policy.py check [FILE]     validate (default: the configured sensitive_policy file)
  python3 framework/tools/sensitive_policy.py show  [FILE]     print the table as Markdown

The table is data (it lives in the data layer); this validator is framework. A missing file is not an error
(exit 0 with a note): an owner adopts the policy by copying templates/data/SENSITIVE_POLICY.json and editing it.
The validator also holds the table to the framework's fixed rules, which the owner's table may tighten but never
loosen: estate content is never extracted (rule 6), health and children are tier 3 and index-only at most, and no
category may be used proactively without asking when its tier is 3.
"""
import json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tools.config as config
import tools.graphlib as g

REQUIRED_CATEGORIES = ("health", "children", "finances", "estate", "beliefs", "location")
EXTRACTED = {"yes", "index-only", "no"}                # index-only: where a record is, its kind and year; never contents
PROACTIVE = {"allowed", "ask-first", "never"}          # may an agent bring it up unprompted?
EXPIRY_RE = re.compile(r"^(never|until-superseded|\d{1,4}[dmy])\Z")
READER_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*\Z")
FIELDS = {"category", "extracted", "tier", "readers", "expiry", "proactive_use", "notes"}
# framework floors: category -> (extracted values allowed, lowest tier allowed)
FLOORS = {"health": ({"index-only", "no"}, 3), "children": ({"index-only", "no"}, 3), "estate": ({"no"}, 2)}


def validate(policy):
    """Errors for a policy object; empty means valid."""
    if not isinstance(policy, dict): return ["policy: not a JSON object"]
    errs = []
    if policy.get("version") != 1: errs.append("policy: version must be 1")
    extra = set(policy) - {"version", "categories", "_comment"}
    if extra: errs.append(f"policy: unknown keys {sorted(extra)}")
    rows = policy.get("categories")
    if not isinstance(rows, list): return errs + ["policy: categories must be a list"]
    seen = set()
    for i, r in enumerate(rows, 1):
        w = f"row {i}"
        if not isinstance(r, dict): errs.append(f"{w}: not a JSON object"); continue
        c = r.get("category"); w = f"row {i} ({c})"
        if not isinstance(c, str) or not READER_RE.match(c): errs.append(f"{w}: category must be a lowercase slug"); continue
        if c in seen: errs.append(f"{w}: duplicate category")
        seen.add(c)
        missing = FIELDS - {"notes"} - set(r)
        if missing: errs.append(f"{w}: missing {sorted(missing)}")
        if set(r) - FIELDS: errs.append(f"{w}: unknown fields {sorted(set(r) - FIELDS)}")
        if not g._in(r.get("extracted"), EXTRACTED): errs.append(f"{w}: extracted must be one of {sorted(EXTRACTED)}")
        if not g._is_int(r.get("tier")) or r["tier"] not in g.TIERS: errs.append(f"{w}: tier must be 0-3")
        rd = r.get("readers")
        if not isinstance(rd, list) or not rd or not all(isinstance(x, str) and READER_RE.match(x) for x in rd):
            errs.append(f"{w}: readers must be a non-empty list of lowercase labels")
        if not isinstance(r.get("expiry"), str) or not EXPIRY_RE.match(r["expiry"]):
            errs.append(f"{w}: expiry must be never, until-superseded, or a number with d, m or y (e.g. 365d, 18m, 7y)")
        if not g._in(r.get("proactive_use"), PROACTIVE): errs.append(f"{w}: proactive_use must be one of {sorted(PROACTIVE)}")
        if "notes" in r and not isinstance(r["notes"], str): errs.append(f"{w}: notes must be a string")
        if c in FLOORS:
            allowed, min_tier = FLOORS[c]
            if g._in(r.get("extracted"), EXTRACTED) and r["extracted"] not in allowed:
                errs.append(f"{w}: extracted may be at most {sorted(allowed)} (framework rule)")
            if g._is_int(r.get("tier")) and r["tier"] < min_tier: errs.append(f"{w}: tier may not be below {min_tier} (framework rule)")
        if g._is_int(r.get("tier")) and r["tier"] == 3 and r.get("proactive_use") == "allowed":
            errs.append(f"{w}: a tier 3 category is never used proactively without asking")
        for label, hit in g.scan_record(r):
            errs.append(f"{w}: forbidden identifier ({label}): {hit[:40]!r}")
    for c in REQUIRED_CATEGORIES:
        if c not in seen: errs.append(f"policy: category {c} is missing (required: {', '.join(REQUIRED_CATEGORIES)})")
    return errs


def load(path=None):
    path = path or config.path("sensitive_policy")
    if not os.path.isfile(path): return None
    with open(path, encoding="utf-8") as f: return json.load(f)


def rule_for(policy, category):
    """The row for a category, or None. Callers that find no row treat the category as tier 3, ask-first."""
    for r in (policy or {}).get("categories", []):
        if isinstance(r, dict) and r.get("category") == category: return r
    return None


def to_markdown(policy):
    L = ["| Category | Extracted | Tier | Readers | Expiry | Proactive use |", "|---|---|---|---|---|---|"]
    for r in policy.get("categories", []):
        L.append(f"| {r.get('category')} | {r.get('extracted')} | {r.get('tier')} | {', '.join(r.get('readers', []))} | "
                 f"{r.get('expiry')} | {r.get('proactive_use')} |")
    return "\n".join(L)


def main(argv):
    if len(argv) < 2 or argv[1] not in ("check", "show"): print(__doc__); return 2
    path = argv[2] if len(argv) > 2 else config.path("sensitive_policy")
    try: pol = load(path)
    except json.JSONDecodeError as e: print("ERROR", f"{path}: {e}"); return 1
    if pol is None: print(f"no sensitive-category policy at {path} (adopt templates/data/SENSITIVE_POLICY.json)"); return 0
    if argv[1] == "show": print(to_markdown(pol)); return 0
    errs = validate(pol)
    for e in errs: print("ERROR", e)
    print(f"{len(pol.get('categories', []) if isinstance(pol, dict) else [])} categories, {len(errs)} errors")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
