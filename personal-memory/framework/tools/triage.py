"""Validate a portable inbox triage rule file (stdlib only). Format and semantics: docs/INBOX-TRIAGE.md.

CLI:  python3 framework/tools/triage.py check [path]   default path: the data file named by key "inbox_triage"
Exit: 0 valid (or no file configured), 1 problems found, 2 unreadable.
"""
import json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tools.config as config

SCHEMA = "inbox-triage/1"
PLAIN = {"archive", "keep", "leave", "trash", "spam", "calendar_update", "read_portal", "unsubscribe"}
GUARDED = {"read_portal"}          # can stop short (failed authenticity check, no saved login): needs a fallback
SECTIONED = {"report", "cluster"}   # kind:<section>, the section must be in summary.sections
ID_RE = re.compile(r"^[a-z0-9-]{1,48}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SECTION_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,31}$")
DOMAIN_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9-]{1,63}\.)+[a-z]{2,63}$")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
MATCH_KEYS = {"from_domain", "sender_name", "subject", "content"}
RULE_KEYS = {"id", "group", "match", "except", "condition", "actions", "unattended", "variants",
             "report_fields", "calendar_update", "note", "since"}
SUB_KEYS = {"scope": {"query", "schedule", "enabled", "enabled_note"},
            "defaults": {"known_type", "unknown_type", "never"},
            "summary": {"style", "sections", "post_when_nothing_to_report"}}
TOP_KEYS = {"schema", "version", "account_role", "timezone", "updated", "grants_authority", "scope",
            "defaults", "summary", "rules", "_comment"}

def _str(v): return isinstance(v, str) and bool(v.strip())

def _strs(v): return isinstance(v, list) and v and all(isinstance(x, str) and x.strip() for x in v)

def check_actions(acts, sections, where, errs):
    if not _strs(acts): errs.append(f"{where}: actions must be a non-empty list of strings"); return
    for a in acts:
        if a in PLAIN: continue
        kind, _, arg = a.partition(":")
        if kind == "label" and arg.strip(): continue
        if kind in SECTIONED and arg in sections: continue
        if kind in SECTIONED: errs.append(f"{where}: {kind} section {arg!r} is not in summary.sections")
        else: errs.append(f"{where}: unknown action {a!r}")

def check_match(m, where, errs, nested=False):
    if not isinstance(m, dict) or not m: errs.append(f"{where}: match must be a non-empty object"); return
    if "any_of" in m:
        if nested or set(m) != {"any_of"} or not isinstance(m["any_of"], list) or not m["any_of"]:
            errs.append(f"{where}: any_of must be the only key, at the top, with a non-empty list"); return
        for i, sub in enumerate(m["any_of"]): check_match(sub, f"{where}.any_of[{i}]", errs, nested=True)
        return
    bad = set(m) - MATCH_KEYS
    if bad: errs.append(f"{where}: unknown match keys {sorted(bad)}")
    for k in ("from_domain", "sender_name", "subject"):
        if k in m and not _strs(m[k]): errs.append(f"{where}.{k}: must be a non-empty list of strings")
    for d in m["from_domain"] if isinstance(m.get("from_domain"), list) else []:
        if isinstance(d, str) and not DOMAIN_RE.match(d): errs.append(f"{where}.from_domain: {d!r} is not a bare lowercase domain")
    if "content" in m and not (isinstance(m["content"], str) and m["content"].strip()):
        errs.append(f"{where}.content: must be a non-empty string")

def _obj(doc, key, errs):
    v = doc.get(key)
    if not isinstance(v, dict): errs.append(f"{key} must be an object"); return {}
    return v

def _acts(v):
    """The action strings of a list, ignoring anything malformed (already reported by check_actions)."""
    return [a for a in v if isinstance(a, str)] if isinstance(v, list) else []

def check_effective(lists, rule, where, errs):
    """Rules for every action list a rule can run: base actions, each variant's, and the unattended fallback."""
    for name, acts in lists:
        if "calendar_update" in acts and not isinstance(rule.get("calendar_update"), dict):
            errs.append(f"{where}.{name}: calendar_update needs calendar_update settings on the rule")
        if "unsubscribe" in acts:
            after = acts[acts.index("unsubscribe") + 1:]
            if "spam" in acts: errs.append(f"{where}.{name}: never unsubscribe from mail treated as spam")
            elif not {"trash", "archive"} & set(after): errs.append(f"{where}.{name}: unsubscribe must be followed by trash or archive")
        if GUARDED & set(acts):
            if name == "unattended": errs.append(f"{where}.unattended: may not contain a guarded action")
            elif not _acts(rule.get("unattended")): errs.append(f"{where}.{name}: a guarded action requires an 'unattended' fallback")

def validate(doc):
    errs = []
    if not isinstance(doc, dict): return ["file must hold a JSON object"]
    for k in sorted(set(doc) - TOP_KEYS): errs.append(f"unknown top-level key {k!r}")
    if doc.get("schema") != SCHEMA: errs.append(f"schema must be {SCHEMA!r}")
    v = doc.get("version")
    if not isinstance(v, int) or isinstance(v, bool) or v < 1: errs.append("version must be an integer >= 1")
    if doc.get("grants_authority") is not False: errs.append("grants_authority must be false")
    for k in ("account_role", "timezone"):
        if not (isinstance(doc.get(k), str) and doc[k].strip()): errs.append(f"{k} must be a non-empty string")
    if not DATE_RE.match(str(doc.get("updated", ""))): errs.append("updated must be YYYY-MM-DD")
    scope, summ, dflt = _obj(doc, "scope", errs), _obj(doc, "summary", errs), _obj(doc, "defaults", errs)
    for name, obj in (("scope", scope), ("defaults", dflt), ("summary", summ)):
        for k in sorted(set(obj) - SUB_KEYS[name]): errs.append(f"{name}: unknown key {k!r}")
    for name, obj, k in (("summary", summ, "style"), ("defaults", dflt, "known_type")):
        if k in obj and not _str(obj[k]): errs.append(f"{name}.{k} must be a non-empty string")
    if isinstance(doc.get("scope"), dict):
        if not isinstance(scope.get("enabled"), bool): errs.append("scope.enabled must be true or false")
        if not (isinstance(scope.get("query"), str) and scope["query"].strip()): errs.append("scope.query must be a non-empty string")
        for k in ("schedule", "enabled_note"):
            if k in scope and not (isinstance(scope[k], str) and scope[k].strip()): errs.append(f"scope.{k} must be a non-empty string")
    sections = summ.get("sections")
    if not _strs(sections) or len(set(sections)) != len(sections) or not all(SECTION_RE.match(s) for s in sections):
        errs.append("summary.sections must be a list of unique UPPER_CASE ids"); sections = []
    if not isinstance(summ.get("post_when_nothing_to_report"), bool): errs.append("summary.post_when_nothing_to_report must be a bool")
    if not _strs(dflt.get("never")): errs.append("defaults.never must be a non-empty list")
    unk = dflt.get("unknown_type")
    unk = unk if isinstance(unk, list) else [unk] if isinstance(unk, str) else None
    check_actions(unk, sections, "defaults.unknown_type", errs)
    bad = (GUARDED | {"calendar_update", "unsubscribe"}) & set(_acts(unk))
    if bad: errs.append(f"defaults.unknown_type: may not contain {sorted(bad)}")
    rules = doc.get("rules")
    if not isinstance(rules, list) or not rules: errs.append("rules must be a non-empty list"); rules = []
    seen = set()
    for i, r in enumerate(rules):
        where = f"rules[{i}]"
        if not isinstance(r, dict): errs.append(f"{where}: must be an object"); continue
        rid = r.get("id")
        if not (isinstance(rid, str) and ID_RE.match(rid)): errs.append(f"{where}: bad id {rid!r}")
        elif rid in seen: errs.append(f"{where}: duplicate id {rid!r}")
        else: seen.add(rid); where = f"rule {rid}"
        for k in sorted(set(r) - RULE_KEYS): errs.append(f"{where}: unknown key {k!r}")
        check_match(r.get("match"), f"{where}.match", errs)
        check_actions(r.get("actions"), sections, f"{where}.actions", errs)
        lists = [("actions", _acts(r.get("actions")))]
        if "unattended" in r:
            check_actions(r["unattended"], sections, f"{where}.unattended", errs)
            lists.append(("unattended", _acts(r["unattended"])))
        variants = r.get("variants", [])
        if not isinstance(variants, list): errs.append(f"{where}.variants: must be a list"); variants = []
        for j, var in enumerate(variants):
            if not (isinstance(var, dict) and isinstance(var.get("when"), str) and var["when"].strip()):
                errs.append(f"{where}.variants[{j}]: needs a 'when' description"); continue
            for k in sorted(set(var) - {"when", "actions"}): errs.append(f"{where}.variants[{j}]: unknown key {k!r}")
            check_actions(var.get("actions"), sections, f"{where}.variants[{j}]", errs)
            lists.append((f"variants[{j}]", _acts(var.get("actions"))))
        check_effective(lists, r, where, errs)
        for k in ("except", "report_fields"):
            if k in r and not _strs(r[k]): errs.append(f"{where}.{k}: must be a non-empty list of strings")
        for k in ("group", "condition", "note"):
            if k in r and not _str(r[k]): errs.append(f"{where}.{k}: must be a non-empty string")
        if not DATE_RE.match(str(r.get("since", ""))): errs.append(f"{where}: since must be YYYY-MM-DD")
    raw = json.dumps(doc)
    if EMAIL_RE.search(raw): errs.append("an email address appears in the file; name mailboxes by role and senders by domain or name")
    return errs

def check_path(p):
    try:
        with open(p, encoding="utf-8") as f: doc = json.load(f)
    except (OSError, ValueError) as e:
        return None, [f"cannot read {p}: {e}"]
    try:
        return doc, validate(doc)
    except Exception as e:                     # a validator bug must never pass a file: report it as a problem
        return doc, [f"validator could not finish ({type(e).__name__}); treat the file as invalid"]

def main(argv):
    if len(argv) < 2 or argv[1] != "check": print(__doc__); return 2
    if len(argv) > 2: p = argv[2]
    else:
        cfg = config.load_config()
        if "inbox_triage" not in cfg["files"]: print("no inbox_triage file configured"); return 0
        p = config.path("inbox_triage", cfg)
        if not os.path.isfile(p): print(f"{config.rel('inbox_triage', cfg)}: absent (nothing to check)"); return 0
    doc, errs = check_path(p)
    if doc is None: print(errs[0]); return 2
    for e in errs: print(e)
    if not errs: print(f"ok: {len(doc['rules'])} rules, version {doc['version']}")
    return 1 if errs else 0

if __name__ == "__main__":
    sys.exit(main(sys.argv))
