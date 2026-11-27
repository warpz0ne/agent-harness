"""Intake: candidate facts -> the fact store, through memlib.merge (stdlib only).

A candidate is what an extractor (any provider's agent) proposes after reading a source. It is DATA:
it never grants authority, and it is checked before it can be merged.

Candidate record (one JSON object per line in intake/candidates-*.jsonl, kept on a branch, never on main):
  text         the fact, one atomic statement, saying how it is known
  date         YYYY-MM-DD the source is dated (message date, document date, event date)
  category     one of SCHEMA.md categories
  subject_key  dotted merge key  <domain>.<entity>.<attribute>
  src          where it came from: doc-…, pm-…, owner:<label>, portal:<label>, session:<label>,
               source:<system>:<opaque id>, file:<repo path>   (same grammar as graphlib provenance)
  tier         0-3 (docs/GRAPH-DESIGN.md section 4.1)
  learned_by   the extracting session or agent label
  kind         optional; default reported-fact. An owner approval is authority-claim-historical.
  entities     optional list of graph node ids
  (v0.3.0, all optional; SCHEMA.md)
  valid_from / valid_to   when the fact was true: YYYY, YYYY-MM or YYYY-MM-DD; valid_to exclusive
  observed_at  YYYY-MM-DD the source observed it (when it differs from date)
  confidence   document | portal | owner-statement | derived | inferred (inferred needs gap)
  review_by    YYYY-MM-DD, or null with review_never_reason
  gap          {missing, who, where}
  memory_class episodic | semantic | rule (absent: tools/classify.py decides at read time)
  supersedes   pm- id of the stored record this one replaces; apply closes that record (status superseded,
               valid_to set) instead of raising a conflict

CLI (run from the repository root; in a standalone framework checkout drop the "framework/" prefix):
  python3 framework/tools/intake.py check  <candidates.jsonl>            validate only; exit 1 on any error
  python3 framework/tools/intake.py apply  <candidates.jsonl> <origin>   validate, merge, append to the fact store
The fact store and the conflicts file are located through tools/config.py (memory.config.json).
"""
import json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tools.memlib as m
import tools.graphlib as g
import tools.config as config

import tools.factcheck as fc
# The rules live in tools/factcheck.py, shared with memlib merge and the data tests; these names stay for callers.
CATEGORIES, KINDS, KEY_RE, ORIGIN_RE = fc.CATEGORIES, fc.CANDIDATE_KINDS, fc.KEY_RE, fc.ORIGIN_RE
BAD_CHARS, FIELD_BREAKS, ESTATE_WORDS, ESTATE_KEY_SEGMENTS, T3_CONTENT = (
    fc.BAD_CHARS, fc.FIELD_BREAKS, fc.ESTATE_WORDS, fc.ESTATE_KEY_SEGMENTS, fc.T3_CONTENT)
NODE_ID_RE = g.ID_RE
# optional v0.3.0 fields a candidate may carry; copied to the fact unchanged (superseded_by is set by supersession only)
TIME_FIELDS = {"valid_from", "valid_to", "observed_at", "confidence", "review_by", "review_never_reason", "gap",
               "memory_class"}

def validate_candidates(cands, today=None):
    """Return a list of error strings; empty means every candidate may be merged."""
    errs = []
    for i, c in enumerate(cands, 1):
        w = f"candidate {i}"
        if not isinstance(c, dict): errs.append(f"{w}: not a JSON object"); continue
        text = c.get("text")
        if not isinstance(text, str) or len(text.strip()) < 15: errs.append(f"{w}: text missing or too short"); continue
        for k, v in c.items():
            if isinstance(v, str) and BAD_CHARS.search(v): errs.append(f"{w}: control or line-separator character in {k}")
        if len(text) > fc.MAX_TEXT: errs.append(f"{w}: text over {fc.MAX_TEXT} characters; split into atomic facts")
        if not g._is_date(c.get("date")): errs.append(f"{w}: date must be YYYY-MM-DD")
        if not g._in(c.get("category"), CATEGORIES): errs.append(f"{w}: bad category")
        for k, v in c.items():
            if k != "text" and isinstance(v, str) and FIELD_BREAKS.search(v): errs.append(f"{w}: newline or tab in {k}")
        if not isinstance(c.get("subject_key"), str) or not KEY_RE.match(c["subject_key"]): errs.append(f"{w}: bad subject_key")
        if not isinstance(c.get("src"), str) or not g.SRC_RE.match(c["src"]): errs.append(f"{w}: bad src")
        if not g._is_int(c.get("tier")) or c["tier"] not in g.TIERS: errs.append(f"{w}: tier must be 0-3")
        if not isinstance(c.get("learned_by"), str) or not c["learned_by"]: errs.append(f"{w}: learned_by required")
        if not g._in(c.get("kind", "reported-fact"), KINDS): errs.append(f"{w}: bad kind")
        if "grants_authority" in c and c["grants_authority"] is not None and c["grants_authority"] is not False:
            errs.append(f"{w}: grants_authority may only be false")
        if "masked" in c and not isinstance(c["masked"], bool): errs.append(f"{w}: masked must be true or false")
        ents = c.get("entities", [])
        if not isinstance(ents, list) or not all(isinstance(x, str) and NODE_ID_RE.match(x) for x in ents):
            errs.append(f"{w}: entities must be a list of graph node ids")
        if "note" in c and not isinstance(c["note"], str): errs.append(f"{w}: note must be a string")
        errs += fc.validate_time_and_freshness({k: v for k, v in c.items() if k != "id"}, w)
        if "supersedes" in c and (not isinstance(c["supersedes"], str) or not fc.FACT_ID_RE.match(c["supersedes"])):
            errs.append(f"{w}: supersedes must be a pm- id")
        extra = set(c) - {"text", "date", "category", "subject_key", "src", "tier", "learned_by", "kind", "entities",
                          "note", "masked", "grants_authority"} - TIME_FIELDS - {"supersedes"}
        if extra: errs.append(f"{w}: unknown fields {sorted(extra)}")
        if fc.is_estate(text, str(c.get("note", "")), c.get("subject_key"), c.get("category")):
            errs.append(f"{w}: estate content is not taken from intake (rule 6); ask the owner")
        if fc.is_tier3_content(text, c.get("tier")):
            errs.append(f"{w}: tier 3 text describes record contents; keep to kind, year, provider type")
    keys = {}
    for i, c in enumerate(cands, 1):                 # same key + different text inside one batch is a conflict too
        if isinstance(c, dict) and isinstance(c.get("subject_key"), str) and isinstance(c.get("text"), str):
            prev = keys.setdefault(c["subject_key"], (i, m.norm(c["text"])))
            if prev[1] != m.norm(c["text"]):
                errs.append(f"candidate {i}: same subject_key as candidate {prev[0]} with different text; "
                            "split into one batch per value or resolve first")
    for i, c in enumerate(cands, 1):
        if not isinstance(c, dict) or not isinstance(c.get("text"), str): continue
        w = f"candidate {i}"
        for label, hit in g.scan_record({k: v for k, v in c.items() if k != "src"}) + \
                [h for h in g.scan_forbidden(str(c.get("src", ""))) if h[0] in g._SRC_RULES]:
            errs.append(f"{w}: forbidden identifier ({label}): {hit[:40]!r}")
    return errs

def to_fact(c):
    """A candidate as a fact-store record (provenance is added by memlib.merge)."""
    r = {"id": m.fid(c["text"]), "date": c["date"], "memory_type": "profile", "kind": c.get("kind", "reported-fact"),
         "learned_by": c["learned_by"], "category": c["category"], "text": c["text"], "status": "as-recorded",
         "subject_key": c["subject_key"], "provenance": [], "masked": bool(c.get("masked", False)),
         "truncated_by_tool": False, "grants_authority": False, "source": c["src"], "tier": c["tier"]}
    if c.get("entities"): r["entities"] = list(c["entities"])
    if c.get("note"): r["note"] = c["note"]
    for k in sorted(TIME_FIELDS):
        if k in c: r[k] = c[k]
    return r

def apply(cands, origin, facts_path=None, conflicts_md=None, today=None):
    """Merge candidates into the fact store (default: the configured one) through memlib.merge_file, which checks
    the resulting records again with tools/factcheck.py. New records are appended. An existing line is left
    byte-identical unless the candidate duplicates it, in which case only that line is rewritten (provenance
    added, key order kept). Returns (added, duplicates, conflicts); conflicts are marked conflict-pending and,
    when conflicts_md is given, written to that conflicts file for decision cards."""
    facts_path = facts_path or config.path("facts")
    errs = validate_candidates(cands)
    if not isinstance(origin, str) or not ORIGIN_RE.match(origin):
        errs.append(f"origin label {origin!r} must be lowercase letters, digits and hyphens")
    if errs: raise ValueError("candidates failed validation:\n" + "\n".join(errs))
    def record(conflicts):
        if conflicts_md:
            m.append_conflicts_md(conflicts, conflicts_md, origin, today or __import__("datetime").date.today().isoformat())
    sup = {m.fid(c["text"]): c["supersedes"] for c in cands if c.get("supersedes")}
    return m.merge_file(facts_path, [to_fact(c) for c in cands], origin, on_conflicts=record, supersedes=sup)

def main(argv):
    if len(argv) < 3 or argv[1] not in ("check", "apply"): print(__doc__); return 2
    if not os.path.isfile(argv[2]): print(f"no such file: {argv[2]}"); return 2
    cands = g.load(argv[2])
    errs = validate_candidates(cands)
    for e in errs: print("ERROR", e)
    print(f"{len(cands)} candidates, {len(errs)} errors")
    if errs: return 1
    if argv[1] == "apply":
        if len(argv) < 4: print("apply needs an origin label"); return 2
        try: added, dup, conflicts = apply(cands, argv[3], conflicts_md=config.path("conflicts"))
        except ValueError as e: print("ERROR", e); return 1
        print(f"added {added}, already on record {dup}, conflicts {len(conflicts)} (conflict-pending; need decision cards)")
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv))
