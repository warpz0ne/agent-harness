#!/usr/bin/env python3
"""memory-flush-check: verify that an agent's local notes are all in the memory store before a handoff (stdlib only).

  python3 memory_flush_check.py --store PATH --notes FILE [--json]

The store is reached only through its memory-store.yml (memory-store contract, major 1). For every note the tool
runs the store's declared search command with the note text as one extra argument (no shell, working directory
is the store) and counts the note as covered when the search prints anything. Only counts and, for missing notes,
the line number and subject key are printed; note text and search output are never printed.
Exit 0 when nothing is missing, 1 when something is missing, 2 on bad input (including a missing or invalid
memory-store.yml and a failing search command).
"""
import argparse, json, os, re, shlex, subprocess, sys

CONFIG = "memory-store.yml"
CONTRACT_MAJOR = 1
MAX_BYTES = 8 * 1024 * 1024
SEARCH_TIMEOUT = 60
REQUIRED_CHECKS = ("ci", "privacy-review")
MERGE_VALUES = ("cautious", "auto_on_green")
KEYS = ("contract", "search", "write", "required_checks", "merge", "gate_paths")


class BadInput(Exception):
    pass


def read_lines(path, label):
    """Read a UTF-8 text file of at most MAX_BYTES as a list of lines. Raises BadInput naming only `label`."""
    try:
        if os.path.getsize(path) > MAX_BYTES:
            raise BadInput("%s is larger than %d MiB" % (label, MAX_BYTES // (1024 * 1024)))
        with open(path, encoding="utf-8") as f:
            return f.read().splitlines()
    except OSError as e:
        raise BadInput("cannot read %s: %s" % (label, e.strerror))
    except UnicodeDecodeError:
        raise BadInput("%s is not UTF-8 text" % label)


def strip_comment(line):
    """Remove a trailing `#` comment that is not inside quotes."""
    quote = None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i]
    return line


def scalar(raw):
    """One scalar value: a quoted or bare string, true, false or an integer. Raises ValueError on anchors and maps."""
    v = raw.strip()
    if v[:1] in ("\"", "'"):
        if len(v) < 2 or v[-1] != v[0]:
            raise ValueError("unterminated quoted string")
        return v[1:-1]
    if v == "true":
        return True
    if v == "false":
        return False
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    if v[:1] in "{&*|>!":
        raise ValueError("anchors, maps and multi-line strings are not supported")
    return v


def inline_list(raw):
    """Split the inside of a one-line `[a, b]` list on commas that are not inside quotes."""
    items, cur, quote = [], "", None
    for ch in raw:
        if quote:
            cur += ch
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            cur += ch
        elif ch == ",":
            items.append(cur)
            cur = ""
        else:
            cur += ch
    if quote:
        raise ValueError("unterminated quoted string")
    items.append(cur)
    items = [i for i in items if i.strip()] if len(items) == 1 else items
    out = []
    for i in items:
        if not i.strip():
            raise ValueError("empty list item")
        out.append(scalar(i))
    return out


def parse_config(lines):
    """Parse the restricted YAML subset of memory-store.yml: top-level `key: value` lines, scalars or one-line lists."""
    out = {}
    for n, raw in enumerate(lines, 1):
        line = strip_comment(raw).rstrip()
        if not line.strip():
            continue
        if line[0] in " \t":
            raise BadInput("%s line %d: nested or indented lines are not supported" % (CONFIG, n))
        key, sep, rest = line.partition(":")
        if not sep or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) or (rest and not rest.startswith(" ")):
            raise BadInput("%s line %d: expected `key: value`" % (CONFIG, n))
        if key in out:
            raise BadInput("%s line %d: duplicate key %s" % (CONFIG, n, key))
        rest = rest.strip()
        try:
            if rest.startswith("["):
                if not rest.endswith("]"):
                    raise ValueError("lists must be on one line")
                out[key] = inline_list(rest[1:-1])
            elif rest == "":
                raise ValueError("a value is required")
            else:
                out[key] = scalar(rest)
        except ValueError as e:
            raise BadInput("%s line %d: %s" % (CONFIG, n, e))
    return out


def load_store(store):
    """Read and validate memory-store.yml; return the config. There is no fallback: a store without one is bad input."""
    if not os.path.isdir(store):
        raise BadInput("store is not a directory")
    path = os.path.join(store, CONFIG)
    if not os.path.isfile(path):
        raise BadInput("%s not found in the store; every store describes itself in that file" % CONFIG)
    cfg = parse_config(read_lines(path, CONFIG))
    for k in KEYS:
        if k not in cfg:
            raise BadInput("%s is missing the key %s" % (CONFIG, k))
    if type(cfg["contract"]) is not int or cfg["contract"] != CONTRACT_MAJOR:
        raise BadInput("%s declares contract %r but this tool supports major %d" % (CONFIG, cfg["contract"], CONTRACT_MAJOR))
    if not isinstance(cfg["search"], str) or not cfg["search"].strip():
        raise BadInput("%s: search must be a command" % CONFIG)
    if cfg["write"] != "pull_request":
        raise BadInput("%s: write must be pull_request in contract 1" % CONFIG)
    checks = cfg["required_checks"]
    if not isinstance(checks, list) or any(c not in checks for c in REQUIRED_CHECKS):
        raise BadInput("%s: required_checks must be a list that includes %s" % (CONFIG, " and ".join(REQUIRED_CHECKS)))
    if cfg["merge"] not in MERGE_VALUES:
        raise BadInput("%s: merge must be one of %s" % (CONFIG, ", ".join(MERGE_VALUES)))
    paths = cfg["gate_paths"]
    if not isinstance(paths, list) or any(not isinstance(p, str) or not p for p in paths):
        raise BadInput("%s: gate_paths must be a list of paths" % CONFIG)
    try:
        argv = shlex.split(cfg["search"])
    except ValueError:
        raise BadInput("%s: search is not a valid command line" % CONFIG)
    if not argv:
        raise BadInput("%s: search must be a command" % CONFIG)
    cfg["search_argv"] = argv
    return cfg


def load_notes(path):
    """Return (line number, subject_key or None, text) for each note."""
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
            key, text = o.get("subject_key"), o.get("text")
            notes.append((n, key if isinstance(key, str) and key else None,
                          " ".join(text.split()) if isinstance(text, str) else ""))
        else:
            m = re.match(r"[-*+]\s+(.*)", s)
            if m:
                notes.append((n, None, " ".join(m.group(1).split())))
    return notes


def covered(store, argv, query):
    """True when the store's search command prints anything for the query. A failing command is bad input."""
    try:
        r = subprocess.run(argv + [query], cwd=store, stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=SEARCH_TIMEOUT)
    except OSError as e:
        raise BadInput("cannot run the search command: %s" % (e.strerror or "failed"))
    except subprocess.TimeoutExpired:
        raise BadInput("the search command did not finish within %d seconds" % SEARCH_TIMEOUT)
    if r.returncode != 0:
        raise BadInput("the search command exited with status %d" % r.returncode)
    return bool(r.stdout.strip())


def run(store, notes_path):
    """Search the store for every note. Returns the counts `total`, `covered` and `missing`, and `missing_items`."""
    cfg = load_store(store)
    notes = load_notes(notes_path)
    result = {"covered": 0, "missing": 0, "missing_items": []}
    for line, key, text in notes:
        query = text or key
        if query and covered(store, cfg["search_argv"], query):
            result["covered"] += 1
        else:
            result["missing"] += 1
            result["missing_items"].append({"line": line, "subject_key": key})
    result["total"] = len(notes)
    return result


def main(argv=None):
    """Command-line entry point. Returns 0 when nothing is missing, 1 when a note is missing, 2 on bad input."""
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
        print("notes: %d, covered: %d, missing: %d" % (res["total"], res["covered"], res["missing"]))
        for it in res["missing_items"]:
            print("missing: line %d, subject_key %s" % (it["line"], it["subject_key"] or "(none)"))
    return 1 if res["missing"] else 0


if __name__ == "__main__":
    sys.exit(main())
