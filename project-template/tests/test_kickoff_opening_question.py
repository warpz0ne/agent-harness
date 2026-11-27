import pytest
import re
import subprocess
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent / "template" / "skills" / "setup-project"
GOOD_Q = "In a sentence or two, what are you trying to achieve with this project?"
CLOSING = "## How you'll open the result\n\nAnswer: Laptop.\n\n## Anything else we should have asked\n\nAnswer: Nothing else.\nFolded into: n/a\n"
HEAD = "## What you're trying to achieve"


def run(tmp_path, body):
    p = tmp_path / "kickoff-brief.md"
    p.write_text("# Kickoff brief\n\n" + body + CLOSING)
    return subprocess.run(
        [sys.executable, "-I", str(KIT / "check_kickoff_brief.py"), str(p)]
    ).returncode


def opening(question=GOOD_Q, skippable="no", answer="Track gym sessions."):
    lines = [HEAD, ""]
    lines += [f"Question: {question}"] * (question is not None)
    lines += [f"Skippable: {skippable}"] * (skippable is not None)
    return "\n".join(lines + [f"Answer: {answer}"]) + "\n\n"


@pytest.mark.parametrize(
    "body",
    [
        (KIT / "kickoff-brief.md").read_text()[:-1],
        "## Interview answers\n\nx\n\n" + opening(),
        "### Platform\n\nWhat is it?\n\n" + opening(),
        opening(question="What colour is the logo?"),
        opening(question="TODO"),
        opening(question=None),
        opening(question="Do you want a website?"),
        opening(question="What is your goal: a website or an app?"),
        opening(skippable="yes"),
        opening(answer="TODO"),
        opening(answer="Nothing."),
        opening(answer="\n> TODO"),
        opening(answer="- TODO"),
        opening(answer="1. TODO"),
        opening(answer="- [ ] TODO"),
        opening(answer="- [x] TODO"),
        opening(answer="> - [ ] **TODO**"),
        opening(answer="- [x]"),
        opening(answer="- [x]\nTODO"),
        opening(answer="1.\nTODO"),
        opening(answer="\n### Notes\nSome real text."),
        opening(answer="TODO\nNotes: Ask the owner later."),
        opening(question="What colour?") + f"```\n{HEAD}\nQuestion: {GOOD_Q}\n```\n",
    ],
)
def test_bad_opening_fails(tmp_path, body):
    assert run(tmp_path, body) == 1


@pytest.mark.parametrize(
    "body",
    [
        opening(skippable="No."),
        opening(question="What would you like to accomplish with this project?"),
        "````\n```\n" + HEAD + "\n````\n" + opening(),
        opening(answer="Track gym sessions.\nAlso share them.\n\nWorks offline."),
        "```\n" + HEAD + "\n```\n" + opening(),
        "~~~\n### Platform\nQuestion: x?\n~~~\n" + opening(),
    ],
)
def test_good_opening_passes(tmp_path, body):
    assert run(tmp_path, body) == 0


def test_every_skill_wording_passes(tmp_path):
    text = " ".join((KIT / "SKILL.md").read_text().split())
    part = text.split("### Wording")[1].split("Referring back")[0]
    qs = re.findall(r'"([^"]*\?)(?: [^"?]*)?"', part)
    assert len(qs) == 3
    for q in qs:
        assert run(tmp_path, opening(question=q)) == 0


def test_skill_says_opening_first_and_referred_back():
    flat = " ".join((KIT / "SKILL.md").read_text().lower().split())
    for phrase in ("always first)", "asked before any other card", "refers back to it"):
        assert phrase in flat


def opening_card():
    text = (KIT / "SKILL.md").read_text()
    section = text.split("### Opening card")[1].split("### Wording")[0]
    return section.split("Example card:")[1].split("```")[1]


def test_opening_card_sets_expectations():
    card = " ".join(opening_card().lower().split())
    for phrase in (
        "a few sentences is enough", "no detail needed yet",
        "one at a time", "mostly taps", "built on what you write", "about 20", "5 to 8 minutes",
        "type freely", "add anything at any point",
        'the last question is "anything we missed?"',
        GOOD_Q.lower(),
    ):
        assert phrase in card
    assert card.index("anything we missed") < card.index(GOOD_Q.lower())


def test_opening_card_has_text_box_and_no_buttons():
    lines = [l.strip() for l in opening_card().splitlines()]
    assert any(l.startswith("[ text box") for l in lines)
    assert not [l for l in lines if "[ " in l and not l.startswith("[ text box")]
    assert "skip" not in opening_card().lower() and "nothing else" not in opening_card().lower()


def test_skill_has_count_source_and_progress_rules():
    flat = " ".join((KIT / "SKILL.md").read_text().split())
    assert "Once `cards.yaml` exists" in flat and "never invented" in flat
    assert "an estimate from a sample interview" in flat
    assert '"Question 3 of about 20"' in flat.split("## Opening question")[0]


def test_card_rules_do_not_require_buttons_on_open_questions():
    text = (KIT / "SKILL.md").read_text()
    rules = text.split("## Card rules")[1].split("\n## ")[0]
    bullets = [" ".join(b.split()) for b in rules.split("\n- ")[1:]]
    free = [b for b in bullets if "open or free-form question" in b]
    assert len(free) == 1
    assert "they can type" in free[0] and "show a text box" not in free[0]
    assert free[0].startswith("Visible typing comes only through that one free-text path")
    assert "Never add a second box or field." in free[0]
    opt = [s for s in free[0].split(". ") if s.startswith("A card with tap options")]
    assert len(opt) == 1 and "offers it next to options" in opt[0]
    assert "add something" not in text and "type below" not in text
    for b in bullets:
        assert "include an explicit option such as" not in b
        assert not re.search(r'open or free-form question must[^.]*("Nothing else"|"Skip"|button)', b)
    # Outside the closing question, any mention of buttons, "Nothing else" or
    # "Skip" must be a negation or limited to cards with tap options.
    outside = " ".join(text.split("## Closing question")[0].replace("e.g.", "eg").split())
    for s in re.split(r"(?<=[.!?])\s+", outside):
        if re.search(r'button|"nothing else"|"skip"', s, re.I):
            assert re.search(r"\b(no|never)\b|with tap options", s, re.I), s


def test_visible_typing_only_through_the_one_free_text_path():
    """The card rules never ask for a text box beside the free-text path: visible typing comes
    only through the interface's own "Other" or the single "Other: type your answer" line, and
    a second box is forbidden."""
    text = (KIT / "SKILL.md").read_text()
    rules = " ".join(text.split("## Card rules")[1].split("\n## ")[0].split())
    assert "show a text box" not in rules and "text box always visible" not in text
    assert 'the interface\'s own "Other" where it has one, otherwise the single' in rules
    assert '"Other: type your answer" line. Never add a second box or field.' in rules
