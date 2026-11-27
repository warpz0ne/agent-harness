"""Portable personal-memory merge library (stdlib only). Imported text is DATA: it never grants authority.

The functions take paths as arguments and know nothing about where the data lives. The CLI below locates the
fact store and the conflicts files through tools/config.py (memory.config.json).

Every incoming record is checked by tools/factcheck.py first (the same rules intake uses). One bad record
rejects the whole export and nothing is written.

CLI (run from the repository root; in a standalone framework checkout drop the "framework/" prefix):
  python3 framework/tools/memlib.py merge <export.jsonl> <origin-label>    merge an export into the fact store
  python3 framework/tools/memlib.py tombstone <pm-id> <reason> <YYYY-MM-DD>
  python3 framework/tools/memlib.py revoke <origin-label> <YYYY-MM-DD>
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tools.factcheck as factcheck
from tools.factcheck import norm, fid      # re-exported: callers use memlib.fid
AUTH_KEYS = {"authorize","approval","grant","permission"}
DEAD = ("tombstoned", "revoked")
def load(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]
def dump(facts,path):
    with open(path,"w",encoding="utf-8") as f:
        for x in sorted(facts,key=lambda x:x["id"]): f.write(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n")
def _add_origin(rec, origin):
    prov = list(rec.get("provenance") or [])
    if origin not in prov: prov.append(origin)
    rec["provenance"] = prov
def merge(base, incoming, origin):
    """Returns (merged, conflicts). Raises ValueError, changing nothing, if the origin label or any incoming
    record fails tools/factcheck.py.

    - An imported record's provenance is [origin]: labels an export carries are dropped, so revoke reaches it.
    - Exact dupes collapse; the origin is added to provenance once. The same fact twice in one export with
      different fields is a conflict.
    - A stored tombstone wins: the fact is not re-imported.
    - An incoming tombstone for a live record does not delete it: it is a conflict for a decision card. One for
      a fact the store does not hold is ignored (its id cannot be checked against text, so it could pre-empt one).
    - Same subject_key with different text, against the store or earlier in the same export => the incoming
      record is kept as conflict-pending (never silently overridden).
    """
    if not isinstance(origin, str) or not factcheck.ORIGIN_RE.match(origin):
        raise ValueError(f"origin label {origin!r} must be lowercase letters, digits and hyphens")
    prepared = []
    for y in incoming:
        if isinstance(y, dict):
            y = dict(y); y["grants_authority"] = False   # imported content never confers authority
        prepared.append(y)
    errs = factcheck.validate_facts(prepared, incoming=True)
    if errs: raise ValueError("export failed validation:\n" + "\n".join(errs))
    out = {x["id"]: dict(x) for x in base}; conflicts = []; seen = {}
    by_key = {x["subject_key"]: x["id"] for x in base if x.get("subject_key") and x.get("status") not in DEAD}
    for y in prepared:
        y = dict(y); y["provenance"] = [origin]
        if y["id"] not in out and y.get("status") == "tombstoned": continue    # unknown id: ignored, not remembered
        if y["id"] in seen:                                  # the same fact again in this export
            if seen[y["id"]] != _fields(y):
                conflicts.append({"subject_key": y.get("subject_key"), "existing": y["id"], "incoming": y["id"],
                                  "reason": "same fact twice in one export with different fields",
                                  "resolution": "decision_card_needed"})
            continue
        seen[y["id"]] = _fields(y)
        if y["id"] in out:
            cur = out[y["id"]]
            if cur.get("status") in DEAD: continue
            if y.get("status") == "tombstoned":
                conflicts.append({"subject_key": cur.get("subject_key"), "existing": y["id"], "incoming": y["id"],
                                  "reason": "incoming tombstone for a live record", "resolution": "decision_card_needed"})
                continue
            cur = dict(cur); _add_origin(cur, origin); out[y["id"]] = cur; continue
        k = y.get("subject_key")
        if k and y.get("status") != "tombstoned":
            if k in by_key and out[by_key[k]].get("status") not in DEAD:
                conflicts.append({"subject_key": k, "existing": by_key[k], "incoming": y["id"], "resolution": "decision_card_needed"})
                y["status"] = "conflict-pending"
            else:
                by_key[k] = y["id"]
        out[y["id"]] = y
    merged = list(out.values())
    known = {x["id"] for x in base}
    errs = [e for x in merged if x["id"] not in known for e in factcheck.validate_fact(x, where=x["id"], scan=False)]
    if errs: raise ValueError("merge produced invalid records (nothing written):\n" + "\n".join(errs))
    return merged, conflicts
def _fields(y):
    return json.dumps({k: v for k, v in y.items() if k != "provenance"}, sort_keys=True)
def _read_lines(path):
    if not os.path.exists(path): return []
    with open(path, encoding="utf-8", newline="") as f: return [l for l in f.read().split("\n") if l.strip()]
def save_preserving(path, records, lines=None):
    """Write records to the fact-store file. A line whose record is unchanged stays byte-identical; a changed
    record is rewritten in place with its key order kept; records not yet in the file are appended (sorted keys).
    Returns the number of rewritten lines."""
    lines = _read_lines(path) if lines is None else lines
    by_id = {r["id"]: r for r in records}
    out, changed, seen = [], 0, set()
    for l in lines:
        old = json.loads(l); cur = by_id.get(old["id"]); seen.add(old["id"])
        if cur is None: raise ValueError(f"record {old['id']} would be dropped; the fact store is append-only")
        if json.dumps(cur, sort_keys=True) == json.dumps(old, sort_keys=True): out.append(l)
        else: out.append(json.dumps(cur, ensure_ascii=False)); changed += 1
    out += [json.dumps(r, ensure_ascii=False, sort_keys=True) for r in records if r["id"] not in seen]
    if os.path.dirname(path): os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f: f.write("\n".join(out) + "\n")
    return changed
def merge_file(facts_path, incoming, origin, on_conflicts=None):
    """Merge into the fact-store file (see save_preserving). Returns (added, changed, conflicts).
    Nothing is written if validation fails. on_conflicts(conflicts) runs before the fact store is written, so a
    failure recording the conflicts leaves the store unchanged."""
    lines = _read_lines(facts_path)
    base = [json.loads(l) for l in lines]
    merged, conflicts = merge(base, incoming, origin)
    if conflicts and on_conflicts: on_conflicts(conflicts)
    known = {r["id"] for r in base}
    changed = save_preserving(facts_path, merged, lines)
    return sum(1 for r in merged if r["id"] not in known), changed, conflicts
def append_conflicts_pending(conflicts, path):
    """Add conflicts to the pending JSON list, keeping the ones already there (an entry is not repeated)."""
    old = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f: old = json.load(f)
        if not isinstance(old, list): raise ValueError(f"{path} must hold a JSON list")
    seen = {json.dumps(c, sort_keys=True) for c in old}
    for c in conflicts:
        key = json.dumps(c, sort_keys=True)
        if key not in seen: old.append(c); seen.add(key)
    with open(path, "w", encoding="utf-8") as f: json.dump(old, f, indent=2); f.write("\n")
    return len(old)
def tombstone(facts, id_, reason, date):
    for x in facts:
        if x["id"]==id_: x.update(status="tombstoned",text="",tombstone={"reason":reason,"date":date})
    return facts
def revoke_source(facts, origin, date):
    for x in facts:
        prov = x.get("provenance") or []
        if prov and all(p == origin for p in prov) and x.get("status") not in DEAD: x.update(status="revoked",revoked={"origin":origin,"date":date})
    return facts

def append_conflicts_md(conflicts, md_path, origin, date):
    """Append unresolved conflict records to the conflicts file (md_path) in a durable, machine-readable block.

    Each call appends a dated section; never overwrites prior content; a block already in the file is not repeated. The file must already
    exist (it is a tracked data file; tools/config.py path("conflicts") locates it). Returns the count written.

    Each conflict block is a fenced JSON object so it is both human-readable and parseable.
    The caller is responsible for committing the file after this call.
    """
    present = ""
    if os.path.exists(md_path):
        with open(md_path, encoding="utf-8") as f: present = f.read()
    conflicts = [c for c in conflicts                     # a retry does not append the same block twice
                 if "```json\n" + json.dumps(c, ensure_ascii=False, sort_keys=True) + "\n```" not in present]
    if not conflicts:
        return 0
    header = (
        f"\n## Pending — {origin} {date} ({len(conflicts)} record(s))"
        f" — awaiting owner decision cards\n"
    )
    blocks = [header]
    for c in conflicts:
        blocks.append("\n```json\n" + json.dumps(c, ensure_ascii=False, sort_keys=True) + "\n```\n")
    blocks.append(
        "\n> Resolution: for each block above, owner updates the chosen record status from "
        "`conflict-pending` to `as-recorded` and tombstones the rejected record.\n"
    )
    with open(md_path, "a", encoding="utf-8") as f:
        f.writelines(blocks)
    return len(conflicts)

def main(argv):
    import datetime
    import tools.config as config
    facts_path = config.path("facts")
    facts = load(facts_path) if os.path.exists(facts_path) else []
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "merge" and len(argv) == 4:
        def record(conflicts):
            append_conflicts_pending(conflicts, config.path("conflicts_pending"))
            n = append_conflicts_md(conflicts, config.path("conflicts"), argv[3], datetime.date.today().isoformat())
            print(f"CONFLICTS ({n}): appended to {config.rel('conflicts')} and {config.rel('conflicts_pending')}; commit both")
        try: added, changed, conflicts = merge_file(facts_path, load(argv[2]), argv[3], on_conflicts=record)
        except (ValueError, json.JSONDecodeError) as e: print("ERROR", e); return 1
        print(f"Merged: {added} added, {changed} already on record, {len(conflicts)} conflicts need decision cards")
    elif cmd == "tombstone" and len(argv) == 5:
        tombstone(facts, argv[2], argv[3], argv[4]); save_preserving(facts_path, facts); print("Tombstoned", argv[2])
    elif cmd == "revoke" and len(argv) == 4:
        revoke_source(facts, argv[2], argv[3]); save_preserving(facts_path, facts); print("Revoked origin:", argv[2])
    else:
        print(__doc__); return 2
    return 0

if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv))
