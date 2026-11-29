#!/usr/bin/env python3
"""memory-flush-check: verify that an agent's local notes are all in the memory store before a handoff (stdlib only).

  python3 memory_flush_check.py --store PATH --notes FILE [--json]

Every note is sorted into covered, superseded or missing. Only counts and, for missing notes, the line number and
subject key are printed; note text is never printed. Exit 0 when nothing is missing, 1 when something is missing,
2 on bad input.
"""
import argparse, json, os, re, sys

INACTIVE = {"tombstoned", "revoked", "superseded"}
MAX_BYTES = 8 * 1024 * 1024


class BadInput(Exception):
    pass


def normalize(text):
    """Collapse whitespace, lowercase, and strip trailing punctuation."""
    t = re.sub(r"\s+", " ", text if isinstance(text, str) else "").strip().lower()
    return t.rstrip(".,;:!?")


def read_lines(path, label):
    try:
        if os.path.getsize(path) > MAX_BYTES:
            raise BadInput("%s is larger than %d MiB" % (label, MAX_BYTES // (1024 * 1024)))
        with open(path, encoding="utf-8") as f:
            return f.read().splitlines()
    except OSError as e:
        raise BadInput("cannot read %s: %s" % (label, e.strerror))
    except UnicodeDecodeError:
        raise BadInput("%s is not UTF-8 text" % label)


def facts_path(store):
    if not os.path.isdir(store):
        raise BadInput("store is not a directory")
    data_dir, name = "data", "FACTS.jsonl"
    cfg = os.path.join(store, "memory.config.json")
    if os.path.isfile(cfg):
        try:
            with open(cfg, encoding="utf-8") as f:
                c = json.load(f)
        except (OSError, ValueError):
            raise BadInput("memory.config.json is not valid JSON")
        if not isinstance(c, dict):
            raise BadInput("memory.config.json must hold an object")
        if isinstance(c.get("data_dir"), str) and c["data_dir"]:
            data_dir = c["data_dir"]
        files = c.get("files")
        if isinstance(files, dict) and isinstance(files.get("facts"), str) and files["facts"]:
            name = files["facts"]
    root = os.path.realpath(store)
    path = os.path.realpath(os.path.join(root, data_dir, name))
    if os.path.commonpath([root, path]) != root:
        raise BadInput("the facts file must be inside the store")
    if not os.path.isfile(path):
        raise BadInput("facts file not found in the store")
    return path


def load_facts(path):
    out = []
    for n, line in enumerate(read_lines(path, "facts file"), 1):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            raise BadInput("facts file line %d is not valid JSON" % n)
        if not isinstance(rec, dict):
            raise BadInput("facts file line %d is not an object" % n)
        status = rec.get("status")
        status = status.strip().lower() if isinstance(status, str) else ""
        key = rec.get("subject_key")
        date = rec.get("date")
        out.append({"key": key if isinstance(key, str) and key else None,
                    "text": normalize(rec.get("text")),
                    "date": date[:10] if isinstance(date, str) else None,
                    "status": status,
                    "active": status not in INACTIVE,
                    "superseded_by": bool(rec.get("superseded_by"))})
    return out


def load_notes(path):
    """Yield (line number, subject_key or None, normalized text, date or None) for each note."""
    notes = []
    for n, line in enumerate(read_lines(path, "notes file"), 1):
        s = line.strip()
        if not s:
            continue
        if s.startswith("{"):
            try:
                o = json.loads(s)
            except ValueError:
                raise BadInput("notes file line %d is not valid JSON" % n)
            if not isinstance(o, dict):
                raise BadInput("notes file line %d is not an object" % n)
            key, date = o.get("subject_key"), o.get("date")
            notes.append((n, key if isinstance(key, str) and key else None, normalize(o.get("text")),
                          date[:10] if isinstance(date, str) and date else None))
        else:
            m = re.match(r"[-*+]\s+(.*)", s)
            if m:
                notes.append((n, None, normalize(m.group(1)), None))
    return notes


def classify(note, facts, active_texts):
    _, key, text, date = note
    if text and text in active_texts:
        return "covered"
    if key:
        same = [f for f in facts if f["key"] == key]
        if same:
            if date is None:
                return "superseded"
            for f in same:
                if f["status"] == "superseded" and f["superseded_by"]:
                    return "superseded"
                if f["active"] and f["date"] and f["date"] >= date:
                    return "superseded"
    return "missing"


def run(store, notes_path):
    facts = load_facts(facts_path(store))
    notes = load_notes(notes_path)
    active_texts = {f["text"] for f in facts if f["active"] and f["text"]}
    result = {"covered": 0, "superseded": 0, "missing": 0, "missing_items": []}
    for note in notes:
        kind = classify(note, facts, active_texts)
        result[kind] += 1
        if kind == "missing":
            result["missing_items"].append({"line": note[0], "subject_key": note[1]})
    result["total"] = len(notes)
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check that local notes are covered by the memory store.")
    ap.add_argument("--store", required=True)
    ap.add_argument("--notes", required=True)
    ap.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        res = run(a.store, a.notes)
    except BadInput as e:
        print("memory_flush_check: %s" % e, file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(res, indent=2, sort_keys=True))
    else:
        print("notes: %d, covered: %d, superseded: %d, missing: %d" % (res["total"], res["covered"], res["superseded"], res["missing"]))
        for it in res["missing_items"]:
            print("missing: line %d, subject_key %s" % (it["line"], it["subject_key"] or "(none)"))
    return 1 if res["missing"] else 0


if __name__ == "__main__":
    sys.exit(main())
