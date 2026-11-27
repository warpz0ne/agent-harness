"""Personal graph library (stdlib only). Extends memlib; replaces nothing.

Files (all JSONL, one object per line, UTF-8, sorted by id), in the configured data directory:
  nodes       entities                 edges      typed links between ids
  deadlines   dated obligations        journal    decision records (nodes of type "decision")
Their locations come from tools/config.py (memory.config.json); nothing here names a data path.
Every record is DATA about the owner. grants_authority is always false here.
Schema and rules: docs/GRAPH-DESIGN.md.

CLI (run from the repository root; in a standalone framework checkout drop the "framework/" prefix):
  python3 framework/tools/graphlib.py check                 validate everything (graph files, and the fact store's
                                                            identifier scan), exit 1 on any error
  python3 framework/tools/graphlib.py stale [YYYY-MM-DD]    records whose review_by has passed
  python3 framework/tools/graphlib.py upcoming [DAYS]       deadlines due in the next DAYS (default 90)
  python3 framework/tools/graphlib.py gaps                  records that are inferred or carry an open gap
"""
import datetime, hashlib, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tools.config as config

NODE_TYPES = {  # id prefix -> entity type
    "per": "person", "pet": "pet", "org": "organisation", "plc": "place", "acct": "account",
    "pol": "policy", "ast": "asset", "evt": "event", "prj": "project", "skl": "skill",
    "dec": "decision", "prn": "principle", "cred": "credential-document",
}
EDGE_TYPES = {
    "relationship", "member-of", "employed-by", "educated-at", "owns", "held-at", "custodian-of",
    "covers", "insures", "issued-by", "issued-to", "beneficiary-of", "role-in", "located-in",
    "evidence-for", "supersedes", "decided-because", "supports", "has-skill", "participates-in",
    "pertains-to",
}
CONFIDENCE = {"document", "portal", "owner-statement", "derived", "inferred"}
NODE_STATUS = {"active", "ended", "superseded", "tombstoned"}
DEADLINE_KINDS = {"expiry", "renewal", "premium", "tax", "enrollment", "license", "school",
                  "review", "legal", "travel-rule"}
DEADLINE_STATUS = {"open", "watch", "done", "superseded"}
DECISION_DOMAINS = {"money", "insurance", "benefits", "health", "kids-education", "travel", "home", "vehicles", "career",
                    "software-product", "software-architecture", "agents-process", "privacy-security", "estate", "social",
                    "shopping", "work"}
DECISION_REQUIRED = ("domain", "decided_on", "situation", "options", "chosen", "stated_reason", "reason_source", "stakes",
                     "reversible")
TIERS = {0, 1, 2, 3}   # 0 operational, 1 personal, 2 financial/legal/identity, 3 health + children

ID_RE = re.compile(r"^(%s)-[a-z0-9]+(-[a-z0-9]+)*\Z" % "|".join(NODE_TYPES))
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\Z")
SRC_RE = re.compile(r"^(doc-[0-9a-f]{12}|pm-[0-9a-f]{12}|owner:[a-z0-9-]+|portal:[a-z0-9-]+"
                    r"|session:[a-z0-9-]+|file:[A-Za-z0-9_./-]+|source:[a-z0-9-]+:[A-Za-z0-9_.-]+)\Z")

# Things that must never appear in any graph file (rule 5 of AGENTS-BASE.md, SCHEMA.md masking rules).
# Amounts go in numeric attrs whose key ends in "_usd", or in text with thousands separators ("$7,250,000").
_STREET_WORDS = r"(?:[A-Za-z][A-Za-z.]*\s+){1,4}"
FORBIDDEN = [
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("ssn", re.compile(r"(?<!\d)\d{3}[- ]\d{2}[- ]\d{4}(?!\d)")),
    ("phone", re.compile(r"(?<![\d-])(?:\+?\d{1,3}[ .-])?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?![\d-])")),
    ("card-number", re.compile(r"(?<!\d)(?:\d{4}[ -]){2,}\d{4}(?!\d)")),
    ("phone", re.compile(r"\+\d{1,3}(?:[ .-]\d{2,5}){2,4}(?!\d)")),
    ("long-number", re.compile(r"(?<!\d)\d{5,}(?!\d)")),          # same 5+ digit rule as SCHEMA.md path masking
    ("alphanumeric-id", re.compile(r"\b(?=[A-Za-z0-9]*[A-Za-z])(?=(?:[A-Za-z0-9]*\d){4})[A-Za-z0-9]{8,}\b")),
    ("street-address", re.compile(r"(?<!\d)(?!(?:19|20)\d\d\s)\d{1,6}\s+" + _STREET_WORDS +
                                  r"(?:St(?!\.?\s+[A-Z])|Ave|Rd|Dr|Ln|Blvd|Ct|Pkwy|Cir|Trl|Ter|Pl)\b\.?")),      # "St. Mark's" is a saint, not a street
    ("street-address", re.compile(r"(?<!\d)(?!(?:19|20)\d\d\s)\d{1,6}[A-Z]?\s+(?:[A-Z][a-z]+\s+){1,3}"
                                  r"(?:Way|Court|Place|Circle|Trail|Drive|Lane|Road|Street|Avenue|Terrace)\b")),
    ("unit-number", re.compile(r"\b(?:Apt|Apartment|Unit|Suite|Ste)\.?\s*#?\d+[A-Za-z]?\b")),
    ("street-address", re.compile(r"(?i)(?<!\d)(?!(?:19|20)\d\d\s)\d{1,6}\s+" + _STREET_WORDS +
                                  r"(?:street|avenue|road|boulevard|lane|terrace|parkway)\b")),
    ("po-box", re.compile(r"(?i)\bP\.?\s?O\.?\s+box\s+\d+")),
    ("secret", re.compile(r"(?i)\b(?:password|passcode|api[_ -]?key|secret|token)\s*(?:is|[:=])\s*"
                          r"(?!(?:needed|required|not|never|stored|kept|held|managed|unknown|in|on|a|the)\b)\S+")),
    ("secret", re.compile(r"(?i)\b(?:password|passcode)\s+\S*\d\S*")),
    ("secret", re.compile(r"(?i)\b(?:pin|otp|cvv)\b(?:\s+is)?[ :=#]*\d{3,}")),
    ("url-with-token", re.compile(r"(?i)https?://\S*[?&](?:token|key|sig|signature|auth|access_token|code)=")),
]
_OWN_ID = re.compile(r"\b(?:doc|pm|edg)-[0-9a-f]{12}\b")   # the store's own hash ids are not personal identifiers
_SRC_KEYS = {"src"}       # provenance source: format fixed by SRC_RE; scanned only for the rules below
_SRC_RULES = {"email", "ssn", "phone", "card-number"}
_MAX_USD = 100_000_000    # a larger "amount" is more likely an identifier in the wrong field

def load(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]

def dump(records, path):
    """Stable, diff-friendly serialisation: sorted by id, sorted keys, one object per line."""
    with open(path, "w", encoding="utf-8") as f:
        for r in sorted(records, key=lambda r: r["id"]):
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")

def edge_id(frm, typ, to, since=None):
    return "edg-" + hashlib.sha256("|".join([frm, typ, to, since or ""]).encode()).hexdigest()[:12]

# 13 to 19 digits, maybe grouped by up to three of space . _ / , : -. In content a card may touch letters;
# in labels and provenance ids it must stand alone, because message ids are hex strings with long digit runs.
_CARD_SEP = r"(?:[ ._/,:-]{0,3}\d){12,18}"
_CARD_RUN = re.compile(r"(?<!\d)\d" + _CARD_SEP + r"(?!\d)")
_CARD_RUN_STRICT = re.compile(r"(?<![\dA-Za-z])\d" + _CARD_SEP + r"(?![\dA-Za-z])")
# Dates and clock times are masked before the card search: "2026-01-02, 2026-01-05" or "09:30, 10:45, 11:00" would
# otherwise read as one 13-19 digit run, about one in ten of which passes Luhn.
_NOT_CARD = re.compile(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)|(?<![\d:])\d{1,2}:\d{2}(?::\d{2})?(?![\d:])")

def luhn_ok(digits):
    """True when a digit string passes the Luhn check that payment card numbers carry."""
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2: d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0

def scan_forbidden(text, strict_cards=False):
    """Return [(label, match)] for forbidden identifiers found in a string. strict_cards: a Luhn card number must
    stand alone (for labels and provenance ids)."""
    text = _OWN_ID.sub(" ", text)
    hits = [(label, m.group(0)) for label, rx in FORBIDDEN for m in rx.finditer(text)]
    seen = {h for lab, h in hits if lab == "card-number"}
    masked = _NOT_CARD.sub(lambda m: "#" * len(m.group(0)), text)
    for m in (_CARD_RUN_STRICT if strict_cards else _CARD_RUN).finditer(masked):           # an ungrouped or oddly grouped card number: digits that pass Luhn
        digits = re.sub(r"\D", "", m.group(0))
        if m.group(0) not in seen and len(set(digits)) > 1 and luhn_ok(digits): hits.append(("card-number", m.group(0)))
    return hits

def _walk(o, key="", path=()):
    """Yield (key, scalar) for every key and value in a nested record. Only provenance[].src is reported as "src"."""
    if isinstance(o, dict):
        for k, v in o.items():
            yield "", str(k)
            is_prov_src = (k == "src" and path == ("provenance", "[]"))
            yield from _walk(v, "src" if is_prov_src else ("" if k == "src" else str(k)), path + (str(k),))
    elif isinstance(o, list):
        for v in o: yield from _walk(v, key, path + ("[]",))
    else:
        yield key, o

def scan_record(r):
    """Forbidden identifiers anywhere in a record: strings, and numbers that are not amounts."""
    hits = []
    for key, v in _walk(r):
        if isinstance(v, bool) or v is None: continue
        if isinstance(v, (int, float)):
            if abs(v) >= 10_000 and not (key.endswith("_usd") and abs(v) < _MAX_USD):
                hits.append(("number-outside-_usd-key", f"{key}={v}"))
        elif isinstance(v, str):
            found = scan_forbidden(v, strict_cards=key in _SRC_KEYS)
            if key in _SRC_KEYS: found = [h for h in found if h[0] in _SRC_RULES]
            hits += found
    return hits

# Fact-store records: label fields (who learned it, from where) are free text that also holds message and document
# ids and dated origin tags. They get every rule but the two shape rules those ids trip (long-number,
# alphanumeric-id); instead a standalone run of 5+ digits that is not a YYYYMMDD date is reported.
FACT_LABEL_FIELDS = {"source", "source_ref", "learned_by", "provenance"}
_LABEL_SKIP = {"long-number", "alphanumeric-id"}
_LABEL_NUMBER = re.compile(r"(?<![\dA-Za-z])\d{5,}(?![\dA-Za-z])")
# "acct" + digits as one token. The prefix must hold a non-hex letter: a hex message id ("f" + digits) is not one.
_LABEL_PREFIXED = re.compile(r"(?<![\dA-Za-z])(?=[A-Za-z]{0,5}[g-zG-Z])[A-Za-z]{1,6}\d{5,}(?![\dA-Za-z])")
# Shape-only labels: a match may be a system id rather than a personal one, so a reviewed match may be acknowledged.
# The others (email, ssn, phone, card-number, secret, url-with-token, addresses) never can: remove the record instead.
ACKNOWLEDGEABLE = {"long-number", "alphanumeric-id", "number-outside-_usd-key"}
_NEVER_ACK_DIGITS = set(range(9, 20))      # SSN, phone (with country code), national-id and card lengths, unseparated

def _strings(v):
    if isinstance(v, str): yield v
    elif isinstance(v, list):
        for x in v: yield from _strings(x)
    elif isinstance(v, dict):
        for k, x in v.items(): yield str(k); yield from _strings(x)

def scan_fact(r, label_fields=FACT_LABEL_FIELDS):
    """Forbidden identifiers (rule 5) in a fact-store record: every rule on its content; on its label fields every
    rule but the two shape rules, plus standalone digit runs that are not a YYYYMMDD date."""
    hits = scan_record({k: v for k, v in r.items() if k not in label_fields})
    for k in label_fields:
        for s in _strings(r.get(k)):
            hits += [h for h in scan_forbidden(s, strict_cards=True) if h[0] not in _LABEL_SKIP]
            hits += [("number-in-label", m.group(0)) for m in _LABEL_NUMBER.finditer(_OWN_ID.sub(" ", s))
                     if not (len(m.group(0)) == 8 and _is_date(f"{m.group(0)[:4]}-{m.group(0)[4:6]}-{m.group(0)[6:]}"))]
            hits += [("number-in-label", m.group(0)) for m in _LABEL_PREFIXED.finditer(_OWN_ID.sub(" ", s))]
    return hits

def match_hash(match):
    return hashlib.sha256(match.encode("utf-8")).hexdigest()

def scan_facts(facts, acks=()):
    """Errors for forbidden identifiers in the fact store, less reviewed acknowledgements.

    An acknowledgement is {"id": fact id, "label": an ACKNOWLEDGEABLE label, "sha256": sha256 of the match,
    "reason": why it is not a personal identifier}. It holds a hash, never the match. One acknowledgement
    covers that match wherever it repeats in that record. One that no longer matches anything is an error too, so
    the list cannot go stale. A digit run of SSN, phone or card length is never covered."""
    errs, ok, used = [], {}, set()
    for i, a in enumerate(acks, 1):
        if not isinstance(a, dict) or set(a) != {"id", "label", "sha256", "reason"} \
                or not all(isinstance(a[k], str) for k in ("id", "label", "sha256", "reason")) \
                or not a["reason"].strip() or not re.match(r"^[0-9a-f]{64}\Z", a["sha256"]):
            errs.append(f"scan acknowledgement {i}: needs exactly id, label, sha256 (64 hex) and a reason, all strings"); continue
        if a["label"] not in ACKNOWLEDGEABLE:
            errs.append(f"scan acknowledgement {i}: {a['label']!r} cannot be acknowledged; remove the identifier"); continue
        if scan_forbidden(a["reason"]):
            errs.append(f"scan acknowledgement {i}: the reason itself holds an identifier"); continue
        key = (a["id"], a["label"], a["sha256"])
        if key in ok: errs.append(f"scan acknowledgement {i}: repeats acknowledgement {ok[key]}"); continue
        ok[key] = i
    for r in facts:
        if not isinstance(r, dict): continue
        for label, hit in scan_fact(r):
            key = (r.get("id"), label, match_hash(hit))
            if key in ok and label == "long-number" and len(hit) in _NEVER_ACK_DIGITS:
                used.add(key); errs.append(f"{r.get('id')}: a {len(hit)}-digit number (SSN, phone or card length) cannot be acknowledged")
                continue
            if key in ok: used.add(key); continue
            errs.append(f"{r.get('id')}: forbidden identifier ({label}) in the fact store")
    for key, i in ok.items():
        if key not in used: errs.append(f"scan acknowledgement {i}: matches nothing in {key[0]}; remove it")
    return errs

def _is_date(s): 
    if not isinstance(s, str) or not DATE_RE.match(s): return False
    try: datetime.date.fromisoformat(s); return True
    except ValueError: return False

def _is_partial_date(s):
    """YYYY, YYYY-MM or YYYY-MM-DD, and a real calendar date."""
    if not isinstance(s, str) or not re.match(r"^\d{4}(-\d{2}(-\d{2})?)?\Z", s): return False
    try: datetime.date.fromisoformat((s + "-01-01")[:10]); return True
    except ValueError: return False

def _is_int(x): return isinstance(x, int) and not isinstance(x, bool)

def _in(x, allowed):
    """Membership test that is false (not a crash) for unhashable values."""
    return isinstance(x, (str, int)) and not isinstance(x, bool) and x in allowed

def _objects(records, kind, errs):
    """Only JSON objects are records; anything else is reported and skipped."""
    out = []
    for r in records:
        if isinstance(r, dict): out.append(r)
        else: errs.append(f"{kind}: a record is not a JSON object: {str(r)[:40]!r}")
    return out

def _common(r, errs, where, today=None):
    """Checks shared by nodes, edges and deadlines: provenance, confidence, freshness, authority."""
    if r.get("grants_authority") is not False:
        errs.append(f"{where}: grants_authority must be false")
    prov = r.get("provenance")
    if not isinstance(prov, list) or not prov:
        errs.append(f"{where}: provenance must be a non-empty list")
    else:
        for p in prov:
            if not isinstance(p, dict) or not SRC_RE.match(str(p.get("src", ""))) or not _is_date(p.get("date")):
                errs.append(f"{where}: bad provenance entry {p!r}")
    if not _in(r.get("confidence"), CONFIDENCE):
        errs.append(f"{where}: confidence must be one of {sorted(CONFIDENCE)}")
    if not _is_date(r.get("last_verified")):
        errs.append(f"{where}: last_verified must be YYYY-MM-DD")
    rb = r.get("review_by")
    if rb is not None and not _is_date(rb):
        errs.append(f"{where}: review_by must be YYYY-MM-DD or null")
    if rb is None and not r.get("review_never_reason"):
        errs.append(f"{where}: review_by null needs review_never_reason")
    today = today or datetime.date.today()
    lv = r.get("last_verified")
    if _is_date(lv) and datetime.date.fromisoformat(lv) > today:
        errs.append(f"{where}: last_verified is in the future")
    if _is_date(lv) and _is_date(rb) and rb < lv:
        errs.append(f"{where}: review_by is earlier than last_verified")
    if not _is_int(r.get("tier")) or r.get("tier") not in TIERS:
        errs.append(f"{where}: tier must be 0-3")
    gap = r.get("gap")
    if r.get("confidence") == "inferred" and not gap:
        errs.append(f"{where}: confidence 'inferred' needs a gap {{missing, who, where}} (rule 9)")
    if gap is not None and not (isinstance(gap, dict) and all(gap.get(k) for k in ("missing", "who", "where"))):
        errs.append(f"{where}: gap must name missing, who and where")
    for label, m in scan_record(r):
        errs.append(f"{where}: forbidden identifier ({label}): {m[:40]!r}")

def validate_nodes(nodes, today=None):
    errs, seen = [], set()
    for n in _objects(nodes, "node", errs):
        w = f"node {n.get('id')}"
        i = n.get("id", "")
        if not isinstance(i, str) or not ID_RE.match(i): errs.append(f"{w}: bad id"); i = str(i)
        elif n.get("type") != NODE_TYPES[i.split("-", 1)[0]]: errs.append(f"{w}: type does not match id prefix")
        if i in seen: errs.append(f"{w}: duplicate id")
        seen.add(i)
        if not n.get("label"): errs.append(f"{w}: label required")
        if not _in(n.get("status"), NODE_STATUS): errs.append(f"{w}: bad status")
        if not isinstance(n.get("attrs", {}), dict): errs.append(f"{w}: attrs must be an object")
        _common(n, errs, w, today)
    return errs

def validate_edges(edges, node_ids, doc_ids=(), fact_ids=(), today=None):
    errs, seen = [], set()
    known = set(node_ids) | set(doc_ids) | set(fact_ids)
    for e in _objects(edges, "edge", errs):
        w = f"edge {e.get('id')}"
        if not _in(e.get("type"), EDGE_TYPES): errs.append(f"{w}: unknown edge type {e.get('type')!r}")
        for end in ("from", "to"):
            if not _in(e.get(end), known): errs.append(f"{w}: {end} {e.get(end)!r} is not a known id")
        parts = [e.get("from"), e.get("type"), e.get("to")]
        if not all(isinstance(x, str) for x in parts) or not isinstance(e.get("since"), (str, type(None))):
            errs.append(f"{w}: from, type, to must be strings and since a string or null")
        elif e.get("id") != edge_id(*parts, e.get("since")):
            errs.append(f"{w}: id does not recompute from from|type|to|since")
        if str(e.get("id")) in seen: errs.append(f"{w}: duplicate id")
        seen.add(str(e.get("id")))
        for k in ("since", "until"):
            if e.get(k) is not None and not _is_partial_date(e[k]):
                errs.append(f"{w}: {k} must be YYYY, YYYY-MM or YYYY-MM-DD (a real date)")
        s, u = e.get("since"), e.get("until")
        if _is_partial_date(s) and _is_partial_date(u):
            n = min(len(s), len(u))
            if u[:n] < s[:n]: errs.append(f"{w}: until is earlier than since")
        if not _in(e.get("status"), NODE_STATUS): errs.append(f"{w}: bad status")
        _common(e, errs, w, today)
    return errs

def _valid_recurrence(rec):
    if not (isinstance(rec, dict) and rec.get("freq") == "yearly" and _is_int(rec.get("month")) and _is_int(rec.get("day"))):
        return False
    try: datetime.date(2028, rec["month"], rec["day"]); return True     # 2028 is a leap year: Feb 29 allowed
    except ValueError: return False

def validate_deadlines(dls, node_ids, doc_ids=(), fact_ids=(), today=None):
    errs, seen = [], set()
    known = set(node_ids) | set(doc_ids) | set(fact_ids)
    for d in _objects(dls, "deadline", errs):
        w = f"deadline {d.get('id')}"
        if not isinstance(d.get("id"), str) or not re.match(r"^ddl-[a-z0-9]+(-[a-z0-9]+)*\Z", d["id"]): errs.append(f"{w}: bad id")
        if str(d.get("id")) in seen: errs.append(f"{w}: duplicate id")
        seen.add(str(d.get("id")))
        if not d.get("title"): errs.append(f"{w}: title required")
        if not _in(d.get("kind"), DEADLINE_KINDS): errs.append(f"{w}: bad kind")
        if not _in(d.get("status"), DEADLINE_STATUS): errs.append(f"{w}: bad status")
        due, rec = d.get("due"), d.get("recurrence")
        if due is None and rec is None: errs.append(f"{w}: needs due or recurrence")
        if due is not None and not _is_date(due): errs.append(f"{w}: due must be YYYY-MM-DD")
        if rec is not None and not _valid_recurrence(rec):
            errs.append(f"{w}: recurrence must be {{freq: yearly, month, day}} with a real month and day")
        if not _is_int(d.get("lead_days")) or d["lead_days"] < 0: errs.append(f"{w}: lead_days must be an integer >= 0")
        ents = d.get("entities", [])
        if not isinstance(ents, list): errs.append(f"{w}: entities must be a list"); ents = []
        for x in ents:
            if not _in(x, known): errs.append(f"{w}: entity {x!r} is not a known id")
        _common(d, errs, w, today)
    return errs

def validate_decisions(decs, today=None):
    """Decision journal records: nodes of type decision with the attrs of docs/GRAPH-DESIGN.md section 2.1."""
    errs = validate_nodes(decs, today)
    for d in _objects(decs, "decision", []):
        w = f"decision {d.get('id')}"
        if d.get("type") != "decision": errs.append(f"{w}: type must be decision"); continue
        a = d.get("attrs") if isinstance(d.get("attrs"), dict) else {}
        for k in DECISION_REQUIRED:
            if k not in a: errs.append(f"{w}: attrs.{k} required")
        if not _in(a.get("domain"), DECISION_DOMAINS): errs.append(f"{w}: attrs.domain must be one of the closed list")
        if not _is_date(a.get("decided_on")): errs.append(f"{w}: attrs.decided_on must be YYYY-MM-DD")
        if not (isinstance(a.get("options"), list) and len(a["options"]) >= 1 and all(isinstance(o, str) for o in a["options"])):
            errs.append(f"{w}: attrs.options must be a non-empty list of strings")
        if not isinstance(a.get("chosen"), str) or not a.get("chosen"): errs.append(f"{w}: attrs.chosen required")
        if not _in(a.get("reason_source"), ("stated", "inferred")): errs.append(f"{w}: attrs.reason_source must be stated or inferred")
        if a.get("reason_source") == "inferred" and not d.get("gap"):
            errs.append(f"{w}: an inferred reason needs a gap (ask the owner once)")
        if a.get("reason_source") == "stated" and not a.get("stated_reason"):
            errs.append(f"{w}: reason_source stated needs stated_reason")
        if not _in(a.get("stakes"), ("low", "medium", "high")): errs.append(f"{w}: attrs.stakes must be low, medium or high")
        if not isinstance(a.get("reversible"), bool): errs.append(f"{w}: attrs.reversible must be true or false")
    return errs

def next_due(d, today):
    """Next occurrence (date) of a deadline on or after today; None if a one-off already past."""
    if _valid_recurrence(d.get("recurrence")):
        r = d["recurrence"]
        for y in (today.year, today.year + 1):
            try: c = datetime.date(y, r["month"], r["day"])
            except ValueError: c = datetime.date(y, 2, 28)       # Feb 29 in a non-leap year
            if c >= today: return c
    if _is_date(d.get("due")):
        c = datetime.date.fromisoformat(d["due"])
        return c if c >= today else None
    return None

def upcoming(dls, today, days=90):
    out = []
    for d in dls:
        if not _in(d.get("status"), ("open", "watch")): continue
        n = next_due(d, today)
        if n and (n - today).days <= max(days, d.get("lead_days") or 0):   # lead_days widens the window
            out.append((n.isoformat(), d["id"], d["title"]))
    return sorted(out)

def overdue(dls, today):
    return sorted((d["due"], d["id"], d["title"]) for d in dls
                  if d.get("status") in ("open", "watch") and _is_date(d.get("due")) and not d.get("recurrence")
                  and datetime.date.fromisoformat(d["due"]) < today)

def stale(records, today):
    """Records whose review_by date has passed: the staleness register's work list."""
    return sorted((r["review_by"], r["id"]) for r in records
                  if _is_date(r.get("review_by")) and r.get("status") in ("active", "open", "watch")
                  and datetime.date.fromisoformat(r["review_by"]) < today)

def gaps(records):
    return sorted((str(r.get("id")), str(r["gap"].get("missing"))) for r in records if isinstance(r.get("gap"), dict))

def neighbours(edges, node_id):
    return [e for e in edges if node_id in (e.get("from"), e.get("to")) and e.get("status") == "active"]

def check_all(cfg=None):
    """Validate the configured data directory. Missing files count as empty, so an empty data directory is valid."""
    cfg = cfg or config.load_config()
    p = lambda key: config.path(key, cfg)
    nodes, edges, dls, decs = load(p("nodes")), load(p("edges")), load(p("deadlines")), load(p("journal"))
    doc_ids = {r["id"] for r in load(p("document_index"))}
    facts = load(p("facts"))
    fact_ids = {r["id"] for r in facts}
    dead = {r["id"] for r in facts if r.get("status") in ("tombstoned", "revoked")}
    node_ids = {n.get("id") for n in nodes} | {d.get("id") for d in decs}
    errs = validate_nodes(nodes) + validate_edges(edges, node_ids, doc_ids, fact_ids) \
        + validate_deadlines(dls, node_ids, doc_ids, fact_ids) + validate_decisions(decs)
    errs += scan_facts(facts, load(p("scan_acknowledged")))
    if {n.get("id") for n in nodes} & {d.get("id") for d in decs}: errs.append("an id is used in both the nodes file and the journal")
    # provenance must resolve: every doc-/pm- source has to exist in the index / fact store
    for r in nodes + edges + dls + decs:
        if not isinstance(r, dict): continue
        for pr in r.get("provenance", []) if isinstance(r.get("provenance"), list) else []:
            s = str(pr.get("src", "")) if isinstance(pr, dict) else ""
            if (s.startswith("doc-") and s not in doc_ids) or (s.startswith("pm-") and s not in fact_ids):
                errs.append(f"{r.get('id')}: provenance {s} does not resolve")
            if s in dead: errs.append(f"{r.get('id')}: provenance {s} is tombstoned or revoked")
        for end in ("from", "to"):
            if r.get(end) in dead: errs.append(f"{r.get('id')}: {end} {r.get(end)} is tombstoned or revoked")
    for key, recs in (("nodes", nodes), ("edges", edges), ("deadlines", dls), ("journal", decs)):
        if recs and [r["id"] for r in recs] != sorted(r["id"] for r in recs):
            errs.append(f"{config.rel(key, cfg)}: not sorted by id (use graphlib.dump)")
    return errs, (nodes, edges, dls, decs)

def main(argv):
    cmd = argv[1] if len(argv) > 1 else "check"
    errs, (nodes, edges, dls, decs) = check_all()
    today = datetime.date.today()
    if cmd == "check":
        for e in errs: print("ERROR", e)
        print(f"{len(nodes)} nodes, {len(edges)} edges, {len(dls)} deadlines, {len(decs)} decisions, {len(errs)} errors")
        return 1 if errs else 0
    if cmd == "stale":
        if len(argv) > 2: today = datetime.date.fromisoformat(argv[2])
        for row in stale(nodes + edges + dls + decs, today): print(*row)
    elif cmd == "upcoming":
        days = int(argv[2]) if len(argv) > 2 else 90
        for row in overdue(dls, today): print("OVERDUE", *row)
        for row in upcoming(dls, today, days): print(*row)
    elif cmd == "gaps":
        for row in gaps(nodes + edges + dls + decs): print(*row, sep="  ")
    else:
        print(__doc__); return 2
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv))
