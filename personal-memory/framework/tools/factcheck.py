"""Fact-record validation shared by every path into the fact store (stdlib only).

One set of rules, used by:
  - tools/memlib.py merge     an assistant's memory export (whole fact-store records)
  - tools/intake.py check|apply candidates an extractor proposed (see validate_candidates there)
  - the data-bundle tests     every record already in the store

Imported text is DATA. A record that fails these checks is not merged: the whole batch is rejected, with
one error line per problem, so nothing half-applies. Nothing here grants authority.
"""
import hashlib, os, re, sys, unicodedata
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tools.graphlib as g

def norm(t): return re.sub(r"\s+", " ", t).strip().lower()
def fid(text):   # surrogatepass: same id for every valid string; a lone surrogate is then rejected by BAD_CHARS
    return "pm-" + hashlib.sha256(norm(text).encode("utf-8", "surrogatepass")).hexdigest()[:12]

CATEGORIES = {"family", "friends", "money_tax_edu_ins", "interaction", "process", "preference", "estate", "other"}
CANDIDATE_KINDS = {"reported-fact", "authority-claim-historical", "superseding-rule"}
FACT_KINDS = CANDIDATE_KINDS | {"excerpt-nonauthoritative"}
MEMORY_TYPES = {"profile", "journal", "shared_profile", "shared_journal"}
STATUSES = {"as-recorded", "excerpt-nonauthoritative", "superseded", "conflict-pending", "tombstoned", "revoked"}
# conflict-pending and revoked are set by this store's own tools, never taken from an import.
INCOMING_STATUSES = {"as-recorded", "excerpt-nonauthoritative", "superseded", "tombstoned"}
FACT_ID_RE = re.compile(r"^pm-[0-9a-f]{12}\Z")
KEY_RE = re.compile(r"^[a-z0-9]+([._-][a-z0-9]+)+\Z")
ORIGIN_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*\Z")
class _BadChars:
    """Characters that hide a word from the checks below while a reader still sees the word: control, format,
    line/paragraph-separator, surrogate, private-use and unassigned characters (Unicode Cc, Cf, Zl, Zp, Cs, Co,
    Cn), and every Default_Ignorable_Code_Point (combining grapheme joiner, variation selectors, Hangul fillers
    and the like, which sit in other categories). Newline and tab are left to FIELD_BREAKS (text only)."""
    _BAD = {"Cc", "Cf", "Zl", "Zp", "Cs", "Co", "Cn"}
    # Unicode DerivedCoreProperties.txt, Default_Ignorable_Code_Point (a short, stable list)
    _IGNORABLE = ((0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160), (0x17B4, 0x17B5),
                  (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x206F), (0x3164, 0x3164),
                  (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF), (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3),
                  (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF))
    def search(self, s):
        for ch in s:
            if ch in "\n\t": continue
            o = ord(ch)
            if unicodedata.category(ch) in self._BAD or any(a <= o <= b for a, b in self._IGNORABLE): return ch
        return None
BAD_CHARS = _BadChars()
FIELD_BREAKS = re.compile("[\n\t]")            # allowed in nothing but text
MAX_TEXT = 1200
# Estate content is never taken from an import or intake (rule 6 of AGENTS-BASE.md), whatever the category says.
ESTATE_WORDS = re.compile(r"(?i)\b(?:(?:the|a|his|her|their|(?:ir)?revocable|living|family|joint) trusts?\b|trust (?:document|agreement|"
                          r"beneficiar|amendment|funding|certificate)\w*|trust beneficiar\w*|successor trustees?|trustees? of|"
                          r"(?:the|a|his|her|their|last|pour-over|living) will\b(?! (?:to|be|have|not|also|need|renew|pay|call|ask|send|check|"
                          r"get|take|make|go|come|start|stop|keep|use|try|look|work|move|travel|book|buy|file|sign up)\b)|"
                          r"testament\w*|executor\w*|executrix|heirs?|inherit\w*|codicil\w*|probate\w*|estate (?:plan|attorney|lawyer|"
                          r"document|tax|planning)\w*|power of attorney|POA|health care surrogate|guardianship)\b")
ESTATE_KEY_SEGMENTS = {"estate", "trust", "trusts", "will", "wills", "poa", "probate", "executor", "inheritance", "testament"}
# Tier 3 (health, children) is index-by-name only: these words mean content was read, not just the kind of file.
T3_CONTENT = re.compile(r"(?i)\b(diagnos\w*|prescri\w*|medication\w*|dosage|mg\b|symptom\w*"
                        r"|positive for|negative for|tested positive|abnormal|surgery|fracture\w*|\d+\s?mg\b|has (?:asthma|diabetes|cancer)"
                        r"|allerg(?:y|ies|ic) to|\w+ allergy (?:noted|recorded|found|confirmed)|(?:adhd|autism|asd|dyslexia|anxiety|depression)\b"
                        r"|results? (?:show|showed|were|was|indicat\w*)|condition:)")

FACT_REQUIRED = {"id", "text", "date", "category", "memory_type", "kind", "status"}
FACT_OPTIONAL = {"learned_by", "source", "subject_key", "provenance", "masked", "truncated_by_tool", "grants_authority",
                 "tier", "entities", "note", "queries", "source_ref", "sub_type", "tombstone", "revoked",
                 # v0.3.0, all optional and additive (SCHEMA.md): valid time, supersession link, confidence and
                 # freshness (the graph's vocabulary), and the episodic / semantic / rule class
                 "valid_from", "valid_to", "observed_at", "superseded_by", "confidence", "review_by",
                 "review_never_reason", "gap", "memory_class"}
CONFIDENCE = g.CONFIDENCE                       # document | portal | owner-statement | derived | inferred
MEMORY_CLASSES = {"episodic", "semantic", "rule"}

def period_start(s):
    """First day of a YYYY, YYYY-MM or YYYY-MM-DD period, as YYYY-MM-DD (valid time compares on this)."""
    return (s + "-01-01")[:10] if len(s) == 4 else (s + "-01")[:10] if len(s) == 7 else s

def holds_at(r, day):
    """True when a record's valid time covers day (YYYY-MM-DD). valid_from is inclusive, valid_to exclusive (the first
    period in which it no longer held); a partial date counts from the first day of its period. Absent bounds are open."""
    vf, vt = r.get("valid_from"), r.get("valid_to")
    if isinstance(vf, str) and g._is_partial_date(vf) and period_start(vf) > day: return False
    if isinstance(vt, str) and g._is_partial_date(vt) and period_start(vt) <= day: return False
    return True

def validate_time_and_freshness(r, w):
    """Errors for the optional v0.3.0 fields: valid time, supersession link, confidence, review_by, memory_class.
    Shared with intake (candidates carry the same fields)."""
    errs = []
    for k in ("valid_from", "valid_to"):
        if k in r and r[k] is not None and not g._is_partial_date(r[k]):
            errs.append(f"{w}: {k} must be YYYY, YYYY-MM or YYYY-MM-DD (a real date) or null")
    vf, vt = r.get("valid_from"), r.get("valid_to")
    if g._is_partial_date(vf) and g._is_partial_date(vt) and period_start(vt) < period_start(vf):
        errs.append(f"{w}: valid_to is earlier than valid_from")
    if "observed_at" in r and not g._is_date(r["observed_at"]): errs.append(f"{w}: observed_at must be YYYY-MM-DD")
    if "superseded_by" in r:
        if not isinstance(r["superseded_by"], str) or not FACT_ID_RE.match(r["superseded_by"]):
            errs.append(f"{w}: superseded_by must be a pm- id")
        elif r["superseded_by"] == r.get("id"): errs.append(f"{w}: a record cannot supersede itself")
        if r.get("status") not in ("superseded", "tombstoned", "revoked"):
            errs.append(f"{w}: only a superseded record carries superseded_by")
    if "confidence" in r and not g._in(r["confidence"], CONFIDENCE):
        errs.append(f"{w}: confidence must be one of {sorted(CONFIDENCE)}")
    if "review_by" in r:
        rb = r["review_by"]
        if rb is not None and not g._is_date(rb): errs.append(f"{w}: review_by must be YYYY-MM-DD or null")
        if rb is None and not (isinstance(r.get("review_never_reason"), str) and r["review_never_reason"].strip()):
            errs.append(f"{w}: review_by null needs review_never_reason")
    if "review_never_reason" in r and not isinstance(r["review_never_reason"], str):
        errs.append(f"{w}: review_never_reason must be a string")
    gap = r.get("gap")
    if r.get("confidence") == "inferred" and not gap:
        errs.append(f"{w}: confidence 'inferred' needs a gap {{missing, who, where}} (rule 9)")
    if "gap" in r and not (isinstance(gap, dict) and set(gap) == {"missing", "who", "where"}
                           and all(isinstance(gap[k], str) and gap[k].strip() for k in gap)):
        errs.append(f"{w}: gap must be {{missing, who, where}}, each a non-empty string")
    if "memory_class" in r and not g._in(r["memory_class"], MEMORY_CLASSES):
        errs.append(f"{w}: memory_class must be one of {sorted(MEMORY_CLASSES)}")
    return errs


def is_estate(text, note="", subject_key=None, category=None):
    """True when a record carries estate content (rule 6)."""
    segs = set(re.split(r"[._-]", subject_key)) if isinstance(subject_key, str) else set()
    if "real" in segs and "estate" in segs: segs -= {"estate"}             # real-estate is property
    return category == "estate" or bool(ESTATE_WORDS.search(text or "")) or bool(ESTATE_WORDS.search(note or "")) \
        or bool(segs & ESTATE_KEY_SEGMENTS)

def is_tier3_content(text, tier):
    """True when a tier 3 record describes the contents of a health or child record, not just its kind."""
    return tier == 3 and bool(T3_CONTENT.search(text or ""))

def content_strings(r):
    """Every string in a record (keys and values, nested), but its id: what the estate and tier 3 checks read."""
    return " | ".join(_strings({k: v for k, v in r.items() if k != "id"}))

def _is_bool(x): return isinstance(x, bool)

def identifier_hits(r):
    """Forbidden identifiers (rule 5) in a record (graphlib.scan_fact): all rules on content, hard rules on labels."""
    return g.scan_fact(r)

def validate_fact(r, incoming=False, where="record", scan=True):
    """Errors for one fact-store record; empty means valid.

    incoming=True is for records arriving from an export: they may not carry store-only statuses
    (conflict-pending, revoked), their id must be the hash of their text, estate content is refused anywhere in
    the record (rule 6), and health-record content is refused anywhere in the record whatever tier it claims.
    scan=False skips the forbidden-identifier scan (rule 5); the data-bundle tests use it for the stored records,
    whose append-only legacy text is scanned separately.
    """
    w = where
    if not isinstance(r, dict): return [f"{w}: not a JSON object"]
    errs = []
    missing = FACT_REQUIRED - set(r)
    if missing: errs.append(f"{w}: missing fields {sorted(missing)}")
    extra = set(r) - FACT_REQUIRED - FACT_OPTIONAL
    if extra: errs.append(f"{w}: unknown fields {sorted(extra)}")
    for k, v in r.items():
        for s in _strings(v):
            if BAD_CHARS.search(s): errs.append(f"{w}: control or line-separator character in {k}"); break
        if k != "text" and any(FIELD_BREAKS.search(s) for s in _strings(v)): errs.append(f"{w}: newline or tab in {k}")
    rid, text, status = r.get("id"), r.get("text"), r.get("status")
    if not isinstance(rid, str) or not FACT_ID_RE.match(rid): errs.append(f"{w}: id must be pm- and 12 hex digits")
    if not isinstance(text, str): errs.append(f"{w}: text must be a string"); text = ""
    if len(text) > MAX_TEXT: errs.append(f"{w}: text over {MAX_TEXT} characters; split into atomic facts")
    if not g._in(status, INCOMING_STATUSES if incoming else STATUSES):
        errs.append(f"{w}: status {status!r} is not allowed" + (" on an import" if incoming else ""))
    if status == "tombstoned":
        if text != "": errs.append(f"{w}: a tombstoned record keeps no text")
        t = r.get("tombstone")
        if not (isinstance(t, dict) and set(t) == {"reason", "date"} and isinstance(t["reason"], str)
                and t["reason"].strip() and g._is_date(t["date"])):
            errs.append(f"{w}: a tombstoned record needs tombstone {{reason, date}} and nothing else")
    elif "tombstone" in r: errs.append(f"{w}: only a tombstoned record carries a tombstone field")
    if status == "revoked":
        v = r.get("revoked")
        if not (isinstance(v, dict) and set(v) == {"origin", "date"} and isinstance(v["origin"], str)
                and ORIGIN_RE.match(v["origin"]) and g._is_date(v["date"])):
            errs.append(f"{w}: a revoked record needs revoked {{origin, date}} and nothing else")
    elif "revoked" in r: errs.append(f"{w}: only a revoked record carries a revoked field")
    if status != "tombstoned" and not text.strip(): errs.append(f"{w}: text is empty")
    elif status != "tombstoned" and incoming and isinstance(rid, str) and rid != fid(text):
        errs.append(f"{w}: id does not match the hash of its text")
    if not g._is_date(r.get("date")): errs.append(f"{w}: date must be YYYY-MM-DD")
    if not g._in(r.get("category"), CATEGORIES): errs.append(f"{w}: bad category")
    if not g._in(r.get("memory_type"), MEMORY_TYPES): errs.append(f"{w}: bad memory_type")
    if not g._in(r.get("kind"), FACT_KINDS): errs.append(f"{w}: bad kind")
    if "grants_authority" in r and r["grants_authority"] is not False: errs.append(f"{w}: grants_authority may only be false")
    for k in ("truncated_by_tool", "masked"):
        if k in r and not _is_bool(r[k]): errs.append(f"{w}: {k} must be true or false")
    # conflict-pending is not authoritative either: merge sets it on a colliding excerpt until the owner decides
    if r.get("truncated_by_tool") is True and status not in ("excerpt-nonauthoritative", "conflict-pending", "tombstoned", "revoked"):
        errs.append(f"{w}: a truncated record must stay excerpt-nonauthoritative")
    if "subject_key" in r and (not isinstance(r["subject_key"], str) or not KEY_RE.match(r["subject_key"])):
        errs.append(f"{w}: bad subject_key")
    if "tier" in r and (not g._is_int(r["tier"]) or r["tier"] not in g.TIERS): errs.append(f"{w}: tier must be 0-3")
    for k in ("learned_by", "source", "note", "source_ref"):
        if k in r and not isinstance(r[k], str): errs.append(f"{w}: {k} must be a string")
    if r.get("sub_type") is not None and not isinstance(r["sub_type"], str): errs.append(f"{w}: sub_type must be a string")
    for k in ("provenance", "queries"):
        if k in r and (not isinstance(r[k], list) or not all(isinstance(x, str) for x in r[k])):
            errs.append(f"{w}: {k} must be a list of strings")
    if "provenance" in r and isinstance(r["provenance"], list) and \
            not all(isinstance(x, str) and ORIGIN_RE.match(x) for x in r["provenance"]):
        errs.append(f"{w}: provenance entries must be origin labels")
    ents = r.get("entities", [])
    if not isinstance(ents, list) or not all(isinstance(x, str) and g.ID_RE.match(x) for x in ents):
        errs.append(f"{w}: entities must be a list of graph node ids")
    errs += validate_time_and_freshness(r, w)
    content = content_strings(r)
    if incoming and is_estate(content, "", r.get("subject_key"), r.get("category")):
        errs.append(f"{w}: estate content is not taken from an import (rule 6); ask the owner")
    if (incoming or r.get("tier") == 3) and T3_CONTENT.search(content):
        errs.append(f"{w}: describes the contents of a health or child record; keep to kind, year, provider type")
    for label, hit in (identifier_hits(r) if scan else []):
        errs.append(f"{w}: forbidden identifier ({label}): {hit[:40]!r}")
    return errs

def validate_facts(records, incoming=False, scan=True):
    """Errors for a list of records, numbered from 1. Two records of one import that share a subject_key with
    different text are not an error here: memlib.merge turns the later one into a conflict."""
    errs = []
    for i, r in enumerate(records, 1): errs += validate_fact(r, incoming, f"record {i}", scan)
    return errs

_strings = g._strings
