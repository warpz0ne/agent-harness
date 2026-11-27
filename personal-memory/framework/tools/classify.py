"""Default classifiers for fact-store records (stdlib only): memory class and privacy tier.

Neither function writes anything. A record that carries the field keeps it; these give the default a reader uses
when the field is absent (search, the stale report, the eval harness), and the proposal tools/backfill.py prints.
They are heuristics: a proposal is reviewed before tools/backfill.py --apply writes it, and an owner's value always
wins over a default.

memory_class (SCHEMA.md, "Memory class"):
  episodic   something that happened at a time: an event, a visit, a purchase, a session summary
  semantic   a stable fact or preference: who someone is, what the owner likes, how an account is set up
  rule       procedural: how the owner wants agents to act (always / never / must), approvals, process
tier (docs/GRAPH-DESIGN.md section 4.1): 0 operational, 1 personal, 2 financial / legal / identity, 3 health + children

CLI:  python3 framework/tools/classify.py "<text>" [category]     print the default class and tier for a text
"""
import os, re, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

RULE_WORDS = re.compile(r"(?i)\b(always|never|must(?:n't| not)?|do not|don't|should(?:n't| not)?|only (?:after|when|if)|"
                        r"no need to|without asking|ask (?:him|her|them|the owner|first)|confirm (?:first|before)|"
                        r"rule|policy|approval|approve[sd]?|go ahead)\b")
EVENT_WORDS = re.compile(r"(?i)\b(on \d{4}-\d{2}-\d{2}|(?:yesterday|last (?:week|month|year))|"
                         r"(?:attended|visited|booked|bought|ordered|paid|met|travel(?:l)?ed|flew|moved|signed|"
                         r"completed|finished|started|cancel(?:l)?ed|renewed|received|sent|called|happened|took place)\b)")
CHILD_WORDS = re.compile(r"(?i)\b(son|daughter|child(?:ren)?|kids?|school|grade|pediatric\w*|teen|minor)\b")
HEALTH_WORDS = re.compile(r"(?i)\b(health|medical|doctor|dentist|clinic|hospital|vaccin\w*|immuni[sz]\w*|insurance card|"
                          r"therap\w*|lab|prescription|pharmacy|appointment)\b")
MONEY_WORDS = re.compile(r"(?i)\b(bank|account|card|loan|mortgage|tax\w*|invest\w*|brokerage|retirement|401k|ira|hsa|"
                         r"529|insurance|policy|premium|passport|license|visa|identity|legal|contract|salary|payroll)\b")
OPS_WORDS = re.compile(r"(?i)\b(agent|harness|repo(?:sitory)?|pull request|pr\b|ci\b|deploy\w*|branch|merge|review lane|"
                       r"workflow|orchestrator|session|token budget|model)\b")


def memory_class(r):
    """(class, reason) for a record: its own memory_class if set, else a default from kind, store type and text."""
    mc = r.get("memory_class")
    if mc in ("episodic", "semantic", "rule"): return mc, "set on the record"
    kind, cat, text = r.get("kind"), r.get("category"), r.get("text") or ""
    if kind in ("superseding-rule", "authority-claim-historical"): return "rule", f"kind {kind}"
    if cat in ("process", "interaction"): return "rule", f"category {cat}"
    if r.get("sub_type") == "episode" or r.get("memory_type") in ("journal", "shared_journal"):
        return "episodic", "journal or episode record"
    if RULE_WORDS.search(text) and cat in ("preference", "other", None): return "rule", "imperative wording"
    if EVENT_WORDS.search(text): return "episodic", "dated or past-tense event wording"
    return "semantic", "default"


def tier(r):
    """(tier, reason): the record's own tier if set, else a proposal. Fail-safe: when in doubt, the higher tier."""
    t = r.get("tier")
    if isinstance(t, int) and not isinstance(t, bool) and t in (0, 1, 2, 3): return t, "set on the record"
    cat, text = r.get("category"), (r.get("text") or "") + " " + (r.get("subject_key") or "")
    if HEALTH_WORDS.search(text) or CHILD_WORDS.search(text): return 3, "health or children wording"
    if cat in ("estate", "money_tax_edu_ins"): return 2, f"category {cat}"
    if MONEY_WORDS.search(text): return 2, "financial, legal or identity wording"
    if cat in ("process", "interaction") and OPS_WORDS.search(text): return 0, f"operational ({cat})"
    if cat in ("process", "interaction"): return 1, f"category {cat}, not clearly operational"
    return 1, "personal (default)"


if __name__ == "__main__":
    if len(sys.argv) < 2: print(__doc__); sys.exit(2)
    rec = {"text": sys.argv[1], "category": sys.argv[2] if len(sys.argv) > 2 else "other"}
    print("memory_class", *memory_class(rec)); print("tier", *tier(rec))
    sys.exit(0)
