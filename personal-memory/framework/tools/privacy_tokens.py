"""Private tokens from the data layer, and a scanner that finds them in text (stdlib only).

Shared by tests/test_framework_guard.py and tools/export_framework.py. The tokens are built at run time from
the configured data directory and are never written anywhere. Three kinds:

  names    labels and aliases of nodes whose type is person, organisation, place, project, pet, asset, account
           or policy, split into words: a word counts when it carries a capital letter anywhere, and every word of
           project and pet labels counts (those are often one invented lowercase word); the capitalised words of
           the family file; the config's "private_tokens_extra", taken whole. Words shorter than 4 letters and the
           generic words in STOP and month names are ignored. Matched case-insensitively, whole word, and also inside
           glued words: a run of letters and digits is split at camelCase / PascalCase boundaries and its digits
           are stripped before its parts are compared ("ZebulonQuince", "zebulon42").
  dates    every full calendar date (YYYY-MM-DD, "Month D, YYYY", "D Month YYYY") in the family file and in the
           attrs of person nodes. Stored as YYYY-MM-DD; any date written in one of those forms in scanned text is
           normalised and compared, and so is one written as MM/DD/YYYY or DD/MM/YYYY (both readings), YYYY/MM/DD,
           DD.MM.YYYY or YYYYMMDD.
  amounts  every amount in the fact store's texts with 4 or more digits that carries a currency marker or a
           thousands separator (invented examples: "$12,345", "EUR 67,890", "1,23,456"). Stored as digits (decimals kept unless
           zero). Scanned text is checked for numbers written with a marker or separator, and for bare runs of 5+
           digits; a bare 4-digit number is not compared (it is far more often a year or a limit than an amount).
           AMOUNT_ALLOW lists the few round numbers the framework's own docs and code use; they are never tokens.

Street-address shapes and other identifiers are the job of graphlib.scan_forbidden, which the scanner can run too.

CLI:  python3 framework/tools/privacy_tokens.py     print how many tokens of each kind the data layer yields
"""
import calendar, datetime, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tools.config as config
import tools.graphlib as g

TOKEN_NODE_TYPES = {"person", "organisation", "place", "project", "pet", "asset", "account", "policy"}
ALL_WORD_TYPES = {"project", "pet"}   # often one invented lowercase word, which is a name all the same
MIN_LEN = 4
# Generic vocabulary only: dictionary words that entity labels share with any framework text. Never a name.
STOP = set("""
account accounts agency agent agents apartment association bank benefit benefits board border card care center centre
city clinic club college community company country county credit custodial custom customs dental department direct
disability district document documents edge education election eligibility employer engineering estate family federal fund general
government grand group harness health high home hospital house household index institute insurance international
legal life listing listings long medical memory national north northeast office paid park pension personal plan
planner plans policy portal primary program project property protection protective public record records
reimbursement retirement review savings school science service services social south standard state system tax
template term trip trust union university vehicle vision voluntary west with from this that also other open full
close closest live lives moved money kids wife husband spouse child children parents mother father brother sister
daughter relatives friends friend younger elder older given note inferred superseded details check still shows
both lived until called written their them they there those these were have does about into over under after
before since year years date dates name names item items file files folder scan found none first second third
valid expired status passport passports cards global entry computer electronics communication block building
advisor unknown goal masked recorded goes each when what where which while only same more most much many some
such than then very well will would could should must need needs done make made keep kept take took
owner pets relationship loaded never whether example person
""".split())
STOP |= {"yyyy"}   # the templates' date placeholder "[YYYY-MM-DD]"
# Round numbers the framework itself uses as generic examples or thresholds. Each needs a reason; keep it tiny.
AMOUNT_ALLOW = {
    str(10_000): "graphlib's documented threshold: a number of 10,000 or more outside a _usd key is rejected",
}
WORD = re.compile(r"[A-Za-z][A-Za-z]*")
CHUNK = re.compile(r"[A-Za-z0-9]+")
CAMEL = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")   # "QuinceHall2" -> Quince, Hall; "XMLQuince" -> XML, Quince
_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
_MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m})
_MON = r"(%s)\.?" % "|".join(sorted(_MONTHS, key=len, reverse=True))
DATE_FORMS = [
    ("ymd", re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")),
    ("mdy", re.compile(r"(?i)\b" + _MON + r"\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})(?!\d)")),
    ("dmy", re.compile(r"(?i)(?<!\d)(\d{1,2})(?:st|nd|rd|th)?\s+" + _MON + r",?\s+(\d{4})(?!\d)")),
]
# All-numeric forms, matched only when scanning (a slash date is ambiguous, so both readings are compared).
NUMERIC_DATE_FORMS = [
    ("n-slash", re.compile(r"(?<![\d/.])(\d{1,2})/(\d{1,2})/(\d{4})(?![\d/])")),     # MM/DD/YYYY or DD/MM/YYYY
    ("n-ymd", re.compile(r"(?<![\d/.])(\d{4})/(\d{1,2})/(\d{1,2})(?![\d/])")),       # YYYY/MM/DD
    ("n-dot", re.compile(r"(?<![\d.])(\d{1,2})\.(\d{1,2})\.(\d{4})(?![\d.])")),      # DD.MM.YYYY
    ("n-compact", re.compile(r"(?<![\d])(\d{4})(\d{2})(\d{2})(?!\d)")),              # YYYYMMDD
]
_CUR = r"(?:[$₹€£]|\b(?:USD|INR|Rs\.?|EUR|GBP)\b)"
_NUM = r"\d[\d,]*(?:\.\d+)?"
AMOUNT_MARKED = re.compile(r"(?i)" + _CUR + r"\s?(" + _NUM + r")|(" + _NUM + r")\s?" + _CUR)
AMOUNT_GROUPED = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?)(?![\d,])")
BARE_LONG = re.compile(r"(?<![\d.,])(\d{5,})(?![\d,])")

def words(text, capitalised_only=False):
    for w in WORD.findall(text.replace("’", "'").replace("'s ", " ")):
        if len(w) >= MIN_LEN and w.lower() not in STOP and w.lower() not in _MONTHS and (any(ch.isupper() for ch in w) or not capitalised_only):
            yield w.lower()

def _read(path):
    if not os.path.isfile(path): return ""
    with open(path, encoding="utf-8") as f: return f.read()

def private_tokens(cfg):
    """(names, sources): every private name word the framework must not contain, and how many came from each source."""
    toks, src = set(), {}
    before = len(toks)
    for n in g.load(config.path("nodes", cfg)):
        if isinstance(n, dict) and n.get("type") in TOKEN_NODE_TYPES:
            for s in [n.get("label", "")] + list(n.get("aliases") or []):
                if isinstance(s, str):   # names carry a capital somewhere ("zWendrix" too); project names are kept whatever their case
                    toks.update(words(s, capitalised_only=n.get("type") not in ALL_WORD_TYPES))
    src["node labels and aliases"] = len(toks) - before
    before = len(toks)
    toks.update(words(_read(config.path("family", cfg)), capitalised_only=True))
    src["family file"] = len(toks) - before
    before = len(toks)
    toks.update(str(x).lower() for x in (cfg.get("private_tokens_extra") or []) if str(x).strip())
    src["config private_tokens_extra"] = len(toks) - before
    return toks, src

def dates_in(text, numeric=False):
    """Every real calendar date written in text, as YYYY-MM-DD, with the matched string: [(iso, match)].
    numeric=True also reads MM/DD/YYYY and DD/MM/YYYY (both readings), YYYY/MM/DD, DD.MM.YYYY and YYYYMMDD."""
    out = []
    for form, rx in DATE_FORMS + (NUMERIC_DATE_FORMS if numeric else []):
        for m in rx.finditer(text):
            gr = m.groups()
            if form in ("ymd", "n-ymd", "n-compact"): ymd = [(int(gr[0]), int(gr[1]), int(gr[2]))]
            elif form == "mdy": ymd = [(int(gr[2]), _MONTHS[gr[0].lower()], int(gr[1]))]
            elif form == "dmy": ymd = [(int(gr[2]), _MONTHS[gr[1].lower()], int(gr[0]))]
            elif form == "n-dot": ymd = [(int(gr[2]), int(gr[1]), int(gr[0]))]
            else: ymd = [(int(gr[2]), int(gr[0]), int(gr[1])), (int(gr[2]), int(gr[1]), int(gr[0]))]
            for iso in dict.fromkeys(_iso(*t) for t in ymd):
                if iso: out.append((iso, m.group(0)))
    return out

def _iso(y, mo, d):
    try: return datetime.date(y, mo, d).isoformat()
    except ValueError: return None

def _strings(o):
    if isinstance(o, dict):
        for v in o.values(): yield from _strings(v)
    elif isinstance(o, list):
        for v in o: yield from _strings(v)
    elif isinstance(o, str): yield o

def date_tokens(cfg):
    toks = {iso for iso, _ in dates_in(_read(config.path("family", cfg)))}
    for n in g.load(config.path("nodes", cfg)):
        if isinstance(n, dict) and n.get("type") == "person":
            for s in _strings(n.get("attrs") or {}): toks.update(iso for iso, _ in dates_in(s))
    return toks

def _norm_amount(s):
    s = s.replace(",", "")
    if "." in s:
        whole, frac = s.split(".", 1)
        s = whole if not frac.strip("0") else f"{whole}.{frac.rstrip('0')}"
    return s.lstrip("0") or "0"

def _digits(n): return len(n.split(".", 1)[0])

def amounts_in(text, bare=False):
    """Amount-shaped numbers in text: [(normalised, match)], one per number. bare=True adds plain runs of 5+ digits."""
    out, taken = [], []
    rules = [(AMOUNT_MARKED, lambda m: m.group(1) or m.group(2)), (AMOUNT_GROUPED, lambda m: m.group(1))]
    if bare: rules.append((BARE_LONG, lambda m: m.group(1)))
    for rx, num in rules:
        for m in rx.finditer(text):
            if any(m.start() < e and s < m.end() for s, e in taken): continue    # already found in a stronger form
            taken.append(m.span()); out.append((_norm_amount(num(m).rstrip(",")), m.group(0)))
    return out

def amount_tokens(cfg):
    toks = set()
    for r in g.load(config.path("facts", cfg)) if os.path.isfile(config.path("facts", cfg)) else []:
        if isinstance(r, dict) and isinstance(r.get("text"), str):
            toks.update(n for n, _ in amounts_in(r["text"]) if _digits(n) >= 4)
    return toks - set(AMOUNT_ALLOW)

def real_data(cfg=None):
    """True when the configured data directory holds files and is not inside the framework (the template set is not private)."""
    cfg = cfg or config.load_config()
    d = os.path.realpath(config.data_dir(cfg))
    inside = os.path.commonpath([d, os.path.realpath(config.FRAMEWORK_DIR)]) == os.path.realpath(config.FRAMEWORK_DIR)
    return config.has_data(cfg) and not inside

def build(cfg=None):
    """{"names": set, "dates": set, "amounts": set} from the configured data directory (all empty when there is none)."""
    cfg = cfg or config.load_config()
    if not real_data(cfg): return {"names": set(), "dates": set(), "amounts": set()}
    return {"names": private_tokens(cfg)[0], "dates": date_tokens(cfg), "amounts": amount_tokens(cfg)}

WORKFLOW_TEMPLATES = "templates/workflows/"
_PIN_LINE = re.compile(r"^([ \t]*(?:-[ \t]+)?uses:[ \t]+[\w.-]+/[\w.-]+@)[0-9a-f]{40}([ \t]+#[^\n]*)?$")

def mask_action_pins(rel, text):
    """text with the commit id masked on each line of exactly the form `uses: owner/repo@<40-hex commit> [# comment]`
    (a public GitHub Action pinned by commit, as GitHub recommends), for the identifier scan only, and only in a
    workflow template (templates/workflows/*.yml). Anywhere else, or in any other form, a 40-hex value is a hit."""
    rel = rel.replace(os.sep, "/")
    if not (rel.startswith(WORKFLOW_TEMPLATES) and rel.endswith((".yml", ".yaml"))):
        return text
    return "\n".join(_PIN_LINE.sub(lambda m: m.group(1) + "pinned" + (m.group(2) or ""), line)
                     for line in text.split("\n"))

class Scanner:
    """Finds tokens of every kind in lines of text. forbidden=True also runs graphlib.scan_forbidden."""
    def __init__(self, tokens):
        self.names, self.dates, self.amounts = tokens.get("names", set()), tokens.get("dates", set()), tokens.get("amounts", set())
        self.rx = re.compile(r"(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])" % "|".join(
            sorted(map(re.escape, self.names), key=len, reverse=True)), re.IGNORECASE) if self.names else None

    def scan_line(self, line, forbidden=False, allowed_shapes=()):
        hits = []
        if self.rx:
            spans = []
            for m in self.rx.finditer(line): hits.append(("name", m.group(0))); spans.append(m.span())
            for c in CHUNK.finditer(line):          # glued forms: "ZebulonQuince", "zebulon42", "QuinceHall2"
                if any(c.start() < e and s < c.end() for s, e in spans): continue
                parts = WORD.findall(c.group(0))
                cands = ["".join(parts)] if len(parts) > 1 else []   # digits stripped, letters kept together
                cands += [p for w in parts for p in CAMEL.findall(w)]
                hits += [("name", p) for p in dict.fromkeys(cands) if p.lower() in self.names]
        if self.dates:
            seen = set()
            for iso, s in dates_in(line, numeric=True):
                if iso in self.dates and s not in seen: seen.add(s); hits.append(("date", s))
        if self.amounts: hits += [("amount", s) for n, s in amounts_in(line, bare=True) if n in self.amounts]
        if forbidden: hits += [(f"identifier ({lab})", s) for lab, s in g.scan_forbidden(line) if (lab, s) not in allowed_shapes]
        return hits

    def scan_text(self, text, forbidden=False, allowed_shapes=()):
        """[(line number, kind, match)]. kind is name, date, amount or "identifier (<graphlib label>)"."""
        return [(i, k, s) for i, line in enumerate(text.split("\n"), 1)
                for k, s in self.scan_line(line, forbidden, allowed_shapes)]

if __name__ == "__main__":
    t = build()
    print({k: len(v) for k, v in t.items()}, "" if real_data() else "(no data layer: nothing to build from)")
    print("amount allow-list:", AMOUNT_ALLOW)
