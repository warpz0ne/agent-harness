"""Check that a kickoff brief records the opening goal, how they will open the result
and the closing question.

Usage: python check_kickoff_brief.py [path]   (default docs/kickoff-brief.md)
"""
import re
import sys

OPENING = "## What you're trying to achieve"
DELIVERY = "## How you'll open the result"
HEADING = "## Anything else we should have asked"
# Normalized (lowercase, punctuation stripped) "nothing else" replies.
NOTHING = re.compile(
    r"(no|nope)?( ?(nothing( else)?( to add)?|none|that is (all|everything)|thats (all|everything)))?"
)


def _section(text):
    """Text under HEADING to the end of the file (it must be the last section)."""
    m = re.search(rf"^{re.escape(HEADING)}[ \t]*$", text, re.M)
    return text[m.end():] if m else None


def _answer(section):
    m = re.search(r"^Answer:(.*?)(?=^Folded into:|\Z)", section, re.M | re.S | re.I)
    return m.group(1).strip() if m else ""


def _folded(section):
    m = re.search(r"^Folded into:[ \t]*(.*)$", section, re.M | re.I)
    return m.group(1).strip() if m else ""


def _empty(value):
    v = value.strip().rstrip(".!?,;: ").lower()
    return not v or v == "todo" or v.startswith("todo:")


def _normalize(value):
    value = value.lower().replace("'", "").replace("’", "")
    # \W keeps letters and digits from every script, so non-English text
    # never disappears before the "nothing else" match.
    return " ".join(re.sub(r"[\W_]+", " ", value).split())


def _opening(text):
    """Return an error message for the opening goal section, or None."""
    # A fence closes only on the same character, at least as long as the opener.
    text = re.sub(
        r"^ {0,3}(?:(`{3,})[^`\n]*|(~{3,})[^\n]*)$.*?(?:^ {0,3}(?:\1`*|\2~*)[ \t]*$|\Z)",
        "", text, flags=re.M | re.S,
    )
    first = re.search(r"^ {0,3}#{2,6}[ \t].*$", text, re.M)
    if not first or first.group(0).strip() != OPENING:
        return f"the first section must be '{OPENING}'"
    body = text[first.end():]
    end = re.search(r"^ {0,3}#{1,6}[ \t]", body, re.M)
    body = body[: end.start()] if end else body
    q = re.search(r"^Question:[ \t]*(.*)$", body, re.M | re.I)
    question = q.group(1).strip() if q else ""
    if _empty(question):
        return "opening question is missing, empty or TODO"
    if "?" not in question or re.search(r"\bor\b(?! two\b)", question, re.I) or not (
        re.search(r"\bwhat\b", question, re.I)
        and re.search(r"\b(achieve|goal|hoping|trying|accomplish|aim|outcome|like to)\b", question, re.I)
    ):
        return "opening question must ask what they are trying to achieve"
    s = re.search(r"^Skippable:[ \t]*(.*)$", body, re.M | re.I)
    if not s or _normalize(s.group(1)) != "no":
        return "opening question must have 'Skippable: no'"
    a = re.search(r"^Answer:(.*)\Z", body, re.M | re.S | re.I)
    # Drop a list number and a task-list "x" mark from each line, then judge the bare text.
    lines = [re.sub(r"^(?:\d+(?: |$))?(?:x(?: |$))?", "", _normalize(l)) for l in a.group(1).split("\n")] if a else []
    answer = next((l for l in lines if l), "")
    if not answer or answer == "todo" or answer.startswith("todo ") or NOTHING.fullmatch(answer):
        return "opening goal has no real answer (empty, TODO or 'nothing')"
    return None


def _delivery(text):
    """Return an error message for the delivery section, or None."""
    m = re.search(rf"^{re.escape(DELIVERY)}[ \t]*$", text, re.M)
    if not m:
        return f"missing heading '{DELIVERY}' (how they will open the result)"
    body = text[m.end():]
    end = re.search(r"^ {0,3}#{1,6}[ \t]", body, re.M)
    body = body[: end.start()] if end else body
    a = re.search(r"^Answer:(.*)\Z", body, re.M | re.S | re.I)
    answer = _normalize(a.group(1)) if a else ""
    if not answer or answer == "todo" or answer.startswith("todo "):
        return "delivery question has no answer (empty or TODO)"
    return None


def check(text):
    """Return an error message, or None if the brief is OK."""
    return _opening(text) or _closing(text) or _delivery(text)


def _closing(text):
    """Return an error message for the closing question, or None."""
    section = _section(text)
    if section is None:
        return f"missing heading '{HEADING}'"
    start = re.search(r"^Answer:", section, re.M | re.I)
    if not start or section[: start.start()].strip():
        return "the section must start with the 'Answer:' line and be the last in the brief"
    answer = _answer(section)
    if _empty(answer):
        return "closing question has no answer (empty or TODO)"
    normalized = _normalize(answer)
    if not normalized:
        return "closing question has no answer (empty or TODO)"
    tail = re.search(r"^Folded into:.*$", section, re.M | re.I)
    if tail and section[tail.end():].strip():
        return "nothing may follow the 'Folded into:' line"
    if "\n" not in answer and NOTHING.fullmatch(normalized):
        return None
    folded = _folded(section)
    if _empty(folded) or folded.strip().rstrip(".!?,;: ").lower() in ("n/a", "na", "none"):
        return "substantive answer is not folded into the spec inputs ('Folded into' is empty, TODO or n/a)"
    return None


def main(argv):
    path = argv[1] if len(argv) > 1 else "docs/kickoff-brief.md"
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        print(f"kickoff brief: cannot read {path}: {e}")
        return 1
    error = check(text)
    if error:
        print(f"kickoff brief: {error}")
        return 1
    print("kickoff brief: opening goal and closing question recorded")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
