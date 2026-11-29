#!/usr/bin/env python3
"""routing: kit default routing rules + a local override file + temporary overrides. Python 3.9+; PyYAML is needed to read YAML files (the kit defaults are YAML); JSON files need nothing extra."""
import argparse, copy, datetime as dt, hashlib, json, os, re, shlex, stat, sys

MAX_BYTES = 256 * 1024
ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
DEFAULTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "examples", "routing.example.yaml")
ROLES = ("reviewer", "tester")
SOURCES = ("card", "manual", "harness-release", "initial")
FINGERPRINT_KEYS = ("lanes", "overrides", "defaults", "jev")

class E(Exception): pass

def read_text(path, name):
    """Read a regular file of at most MAX_BYTES as UTF-8 text (never blocks on a FIFO)."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode): raise E("%s is not a regular file" % name)
            raw = f.read(MAX_BYTES + 1)
    except OSError as e: raise E("cannot read %s: %s" % (name, e.strerror))
    if len(raw) > MAX_BYTES: raise E("%s is larger than %d KiB" % (name, MAX_BYTES // 1024))
    try: return raw.decode("utf-8")
    except UnicodeDecodeError: raise E("%s is not UTF-8 text" % name)

def config():
    """The harness config as a dict ({} when absent). A malformed file is ignored with one stderr line."""
    path = os.environ.get("HARNESS_CONFIG") or os.path.expanduser("~/.harness/config.json")
    try:
        c = json.loads(read_text(path, os.path.basename(path)))
        if not isinstance(c, dict): raise ValueError
        return c
    except (E, ValueError):
        if not os.path.lexists(path): return {}
        print("routing: harness config ignored (not a readable JSON object)", file=sys.stderr); return {}

def load(path):
    name = os.path.basename(path)
    text = read_text(path, name)
    try: data = json.loads(text)
    except ValueError:
        try: import yaml
        except ImportError: raise E("%s is not JSON and PyYAML is not installed (install pyyaml or use JSON)" % name)
        try: data = yaml.safe_load(text)
        except yaml.YAMLError: raise E("%s is not valid YAML" % name)
    if data is None: data = {}
    if not isinstance(data, dict): raise E("%s must hold a mapping at the top level" % name)
    return data

def local_path(rules, cfg):
    p = rules or os.environ.get("HARNESS_ROUTING") or (cfg.get("routing") if isinstance(cfg.get("routing"), str) else "")
    if p: return os.path.expanduser(p)
    return "routing.yaml" if os.path.exists("routing.yaml") else None

def merge(base, over):
    """Deep merge, over wins; lists and scalars are replaced; a None in over deletes the key."""
    out = copy.deepcopy(base)
    for k, v in over.items():
        if v is None: out.pop(k, None)
        elif isinstance(v, dict): out[k] = merge(out[k] if isinstance(out.get(k), dict) else {}, v)
        else: out[k] = copy.deepcopy(v)
    return out

def as_date(v):
    if isinstance(v, dt.date) and not isinstance(v, dt.datetime): return v
    if isinstance(v, str) and DATE_RE.fullmatch(v):
        try: return dt.date.fromisoformat(v)
        except ValueError: return None
    return None

def parse_overrides(raw):
    """Validate temporary_overrides. Errors name the entry id and the field, never other values."""
    if raw is None: return []
    if not isinstance(raw, list): raise E("temporary_overrides must be a list")
    out, seen = [], set()
    for i, e in enumerate(raw):
        eid = e.get("id") if isinstance(e, dict) else None
        name = eid if isinstance(eid, str) and ID_RE.fullmatch(eid) else "#%d" % (i + 1)
        def bad(field): return E("temporary_overrides %s: invalid or missing field '%s'" % (name, field))
        if not isinstance(e, dict): raise bad("entry")
        if name != eid: raise bad("id")
        if eid in seen: raise bad("id (duplicate)")
        seen.add(eid)
        for f in ("reason", "decided"):
            if not isinstance(e.get(f), str) or not e[f].strip(): raise bad(f)
        since = as_date(e.get("since"))
        if since is None: raise bad("since")
        if "expires" not in e: raise bad("expires")
        exp = None if e["expires"] is None else as_date(e["expires"])
        if e["expires"] is not None and (exp is None or exp <= since): raise bad("expires")
        if not isinstance(e.get("set"), dict): raise bad("set")
        out.append({"id": eid, "decided": e["decided"], "since": since, "expires": exp, "set": e["set"]})
    return out

def status(o, today):
    if today < o["since"]: return "future"
    return "expired" if o["expires"] is not None and today >= o["expires"] else "active"

def get_today(arg, cfg):
    if arg:
        d = as_date(arg)
        if d is None: raise E("--today must be YYYY-MM-DD")
        return d
    tz = os.environ.get("HARNESS_TZ") or (cfg.get("tz") if isinstance(cfg.get("tz"), str) else "") or "UTC"
    if tz == "UTC": return dt.datetime.now(dt.timezone.utc).date()
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo(tz)).date()
    except (ImportError, ValueError, KeyError, OSError): raise E("unknown time zone (use an IANA name)")

def vendor_check(rules):
    base = rules.get("lanes") if isinstance(rules.get("lanes"), dict) else {}
    scopes = [("base", base)]
    ov = rules.get("overrides", {})
    if not isinstance(ov, dict): raise E("overrides must be a mapping")
    for name, o in ov.items():
        if not isinstance(o, dict): raise E("overrides %s must be a mapping" % name)
        scopes.append((str(name), merge(base, o)))
    for name, lanes in scopes:
        def vendor(role):
            lane = lanes.get(role)
            v = lane.get("vendor") if isinstance(lane, dict) else None
            v = v.strip().lower() if isinstance(v, str) else ""
            return v or None
        b = vendor("builder")
        for role in ROLES:
            v = vendor(role)
            if b is None or v is None: raise E("vendor rule: %s needs a vendor for builder and %s" % (name, role))
            if v == b: raise E("vendor rule violated in %s: %s vendor equals the builder's" % (name, role))

def build(args, strict=True):
    """Returns (effective rules, all parsed temporary overrides, active ones, today).
    With strict (the default) an expired temporary override, or one whose since date is still in the future, is an
    error: routing never changes silently by date."""
    cfg = config()
    rules = load(args.defaults or DEFAULTS)
    lp = local_path(args.rules, cfg)
    local = load(lp) if lp else {}
    ovs = parse_overrides(local.pop("temporary_overrides", None))
    rules = merge(rules, local)
    today = get_today(args.today, cfg)
    if strict:
        expired = [o for o in ovs if status(o, today) == "expired"]
        if expired:
            raise E("temporary override %s expired (expires %s); remove it or extend its expiry in a logged commit, "
                    "because routing never changes silently by date" % (
                        ", ".join(o["id"] for o in expired), ", ".join(str(o["expires"]) for o in expired)))
        future = [o for o in ovs if status(o, today) == "future"]
        if future:
            raise E("temporary override %s has a since date in the future (since %s); commit it on the day it should "
                    "take effect, because routing never changes by date" % (
                        ", ".join(o["id"] for o in future), ", ".join(str(o["since"]) for o in future)))
    active = [o for o in ovs if status(o, today) == "active"]
    for o in active: rules = merge(rules, o["set"])
    rules.pop("temporary_overrides", None)
    vendor_check(rules)
    return rules, ovs, active, today

def fingerprint(rules, active):
    """First 12 hex characters of the sha256 of the canonical JSON of the routing-relevant rules:
    lanes, overrides, defaults and jev (when present), plus the ids and set blocks of the active temporary overrides.
    Comments, decided, reason, budget and unknown keys do not change it."""
    doc = {"rules": {k: rules[k] for k in FINGERPRINT_KEYS if k in rules},
           "temporary": [{"id": o["id"], "set": o["set"]} for o in active]}
    raw = json.dumps(doc, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]

def ledger_path(args, cfg):
    p = args.ledger or os.environ.get("HARNESS_ROUTING_LEDGER") or (cfg.get("routing_ledger") if isinstance(cfg.get("routing_ledger"), str) else "")
    if not p: raise E("no ledger path: use --ledger, $HARNESS_ROUTING_LEDGER or the harness config key routing_ledger")
    return os.path.expanduser(p)

REV_RE = re.compile(r"[0-9a-f]{12}")
ROW_FIELDS = ("rev", "since", "source", "ref", "reason", "harness_version")

def row_problem(row):
    """A plain description of what is wrong with a ledger row, or None when it matches the schema:
    rev (12 lowercase hex characters), since (ISO date), source (one of SOURCES), ref and reason (non-empty strings)
    and harness_version (a string or null, but always present)."""
    if not isinstance(row, dict): return "is not a JSON object"
    missing = [k for k in ROW_FIELDS if k not in row]
    if missing: return "is missing %s" % ", ".join(missing)
    if not isinstance(row["rev"], str) or not REV_RE.fullmatch(row["rev"]): return "rev must be 12 lowercase hex characters"
    since = row["since"]
    try:
        if not isinstance(since, str) or not DATE_RE.fullmatch(since): raise ValueError(since)
        dt.date.fromisoformat(since)
    except ValueError: return "since must be an ISO date (YYYY-MM-DD)"
    if row["source"] not in SOURCES: return "source must be one of %s" % ", ".join(SOURCES)
    for k in ("ref", "reason"):
        if not isinstance(row[k], str) or not row[k].strip(): return "%s must be a non-empty string" % k
    if row["harness_version"] is not None and not isinstance(row["harness_version"], str): return "harness_version must be a string or null"
    return None

def read_ledger(path):
    """The ledger rows in file order ([] when the file does not exist)."""
    if not os.path.lexists(path): return []
    rows = []
    for n, line in enumerate(read_text(path, os.path.basename(path)).splitlines(), 1):
        if not line.strip(): continue
        try: row = json.loads(line)
        except ValueError: raise E("ledger line %d is not valid JSON" % n)
        problem = row_problem(row)
        if problem: raise E("ledger line %d: %s" % (n, problem))
        rows.append(row)
    return rows

def ledger_command(args, rev, today, cfg):
    path = ledger_path(args, cfg)
    rows = read_ledger(path)
    newest = rows[-1]["rev"] if rows else None
    if args.ledger_cmd == "check":
        if newest == rev:
            print("ok: routing revision %s matches the newest ledger row (%d row(s))" % (rev, len(rows))); return 0
        flag = "--ledger %s " % shlex.quote(args.ledger) if args.ledger else ""
        print("routing: routing revision %s is not recorded (newest ledger row: %s). Routing changes only by a logged commit; run:\n"
              "  routing.py %sledger add --source manual --ref REF --reason WHY\n"
              "(source is one of %s; replace REF and WHY, quoting them for your shell)"
              % (rev, newest or "none", flag, ", ".join(SOURCES)), file=sys.stderr)
        return 1
    if newest == rev: raise E("routing revision %s is already the newest ledger row; nothing to add" % rev)
    row = {"rev": rev, "since": str(today), "source": args.source, "ref": args.ref, "reason": args.reason,
           "harness_version": args.harness_version}
    problem = row_problem(row)
    if problem: raise E("cannot record the row: %s" % problem)
    parent = os.path.dirname(path)
    if parent: os.makedirs(parent, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f: f.write(json.dumps(row, sort_keys=True) + "\n")
    print("ok: recorded routing revision %s in the ledger" % rev); return 0

def main(argv=None):
    ap = argparse.ArgumentParser(prog="routing")
    ap.add_argument("--defaults"); ap.add_argument("--rules"); ap.add_argument("--today"); ap.add_argument("--ledger")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check"); sub.add_parser("overrides")
    fp = sub.add_parser("fingerprint"); fp.add_argument("--json", action="store_true")
    lg = sub.add_parser("ledger"); ls = lg.add_subparsers(dest="ledger_cmd", required=True)
    ls.add_parser("check"); la = ls.add_parser("add")
    la.add_argument("--source", required=True, choices=SOURCES); la.add_argument("--ref", required=True)
    la.add_argument("--reason", required=True); la.add_argument("--harness-version", default=None)
    sp = sub.add_parser("show"); sp.add_argument("--json", action="store_true"); sp.add_argument("--task")
    try: args = ap.parse_args(argv)
    except SystemExit as e: return 2 if e.code else 0
    try:
        rules, ovs, active, today = build(args, strict=args.cmd != "overrides")
        if args.cmd == "fingerprint":
            rev = fingerprint(rules, active)
            print(json.dumps({"fingerprint": rev, "active_overrides": [o["id"] for o in active]}, sort_keys=True) if args.json else rev)
        elif args.cmd == "ledger":
            return ledger_command(args, fingerprint(rules, active), today, config())
        elif args.cmd == "check":
            print("ok: routing rules valid, %d active temporary override(s)" % len(active))
        elif args.cmd == "overrides":
            for o in ovs:
                print("%s\t%s\tsince %s\t%s\tdecided %s" % (o["id"], status(o, today), o["since"],
                      "expires %s" % o["expires"] if o["expires"] else "until revoked", o["decided"]))
        else:
            out = rules
            if args.task:
                ov = rules.get("overrides")
                o = ov.get(args.task) if isinstance(ov, dict) else None   # a kind with no override gets the base lanes
                if o is None: print("routing: no override for task kind %s; showing the base lanes" % args.task, file=sys.stderr)
                out = {"lanes": merge(rules.get("lanes") or {}, o if isinstance(o, dict) else {})}
            if args.json: print(json.dumps({**out, "active_overrides": [o["id"] for o in active]}, indent=2, sort_keys=True, default=str))
            else:
                print(json.dumps(out, indent=2, sort_keys=True, default=str))
                print("active temporary overrides: %s" % (", ".join(o["id"] for o in active) or "none"))
    except E as e:
        print("routing: %s" % e, file=sys.stderr); return 1
    return 0

if __name__ == "__main__": sys.exit(main())
