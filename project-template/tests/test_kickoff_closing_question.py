import pytest
import subprocess
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent / "template" / "skills" / "setup-project"
CHECK = KIT / "check_kickoff_brief.py"
TEMPLATE = KIT / "kickoff-brief.md"


OPENING = (
    "## What you're trying to achieve\n\nQuestion: What are you trying to achieve?\n"
    "Skippable: no\nAnswer: Track gym sessions.\n\n"
    "## How you'll open the result\n\nAnswer: Laptop.\n\n"
)


def run(path):
    return subprocess.run(
        [sys.executable, "-I", str(CHECK), str(path)], capture_output=True, text=True
    )


def brief(tmp_path, answer, folded):
    p = tmp_path / "kickoff-brief.md"
    p.write_text(
        "# Kickoff brief\n\n" + OPENING + "## Anything else we should have asked\n\n"
        f"Answer: {answer}\nFolded into: {folded}\n"
    )
    return p


def test_missing_heading_fails(tmp_path):
    p = tmp_path / "b.md"
    p.write_text("# Kickoff brief\n\nNothing here.\n")
    assert run(p).returncode == 1


def test_unfilled_template_fails():
    assert run(TEMPLATE).returncode == 1


CJK = "No, \u6570\u636e\u5fc5\u987b\u7559\u5728\u6b27\u76df\u3002"


@pytest.mark.parametrize(
    "answer, folded, code",
    [
        ("Nothing else.", "n/a", 0),
        ("No, nothing else.", "n/a", 0),
        ("todo", "n/a", 1),
        ("We must keep data in the EU.", "n/a", 1),
        ("We must keep data in the EU.", "n/a!", 1),
        ("We must keep data in the EU.", "constitution args", 0),
        ("Import TODO comments from source files", "first specify", 0),
        ("Nothing else.\nActually, all data must stay in the EU.", "n/a", 1),
        ("Requirements:\n### Data residency\nStay in the EU.", "PROJECT.md", 0),
        (CJK, "n/a", 1),
        (CJK, "PROJECT.md constraints", 0),
        ("Nothing else.", "n/a\nAll data must stay in the EU.", 1),
        ("No\n## Nothing else", "n/a", 1),
    ],
)
def test_answers(tmp_path, answer, folded, code):
    assert run(brief(tmp_path, answer, folded)).returncode == code


def test_empty_section_followed_by_other_heading_fails(tmp_path):
    p = tmp_path / "b.md"
    p.write_text(
        "# Brief\n\n" + OPENING + "## Anything else we should have asked\n\n"
        "## Other\n\nAnswer: Nothing else\n"
    )
    assert run(p).returncode == 1


def test_later_section_fails(tmp_path):
    p = brief(tmp_path, "Nothing else.", "n/a")
    p.write_text(p.read_text() + "## Data residency\nAll data must stay in the EU.\n")
    assert run(p).returncode == 1


def test_skill_says_mandatory_never_skipped():
    text = (KIT / "SKILL.md").read_text().lower()
    assert "mandatory" in text
    assert "never skipped" in text


def test_skill_documents_card_buttons_and_type_leadin():
    text = (KIT / "SKILL.md").read_text()
    flat = " ".join(text.lower().split())
    assert "Nothing else" in text
    closing = text.split("## Closing question")[1]
    assert '"Nothing else" plus the one free-text path' in " ".join(closing.split())
    assert "[ Nothing else ]   [ Other: type your answer ]" in closing
    assert "add something" not in text and "text box: type here" not in closing
    # no box below the card any more: the examples point to the "Other" option instead
    assert "answer below" not in text and 'Tap "Other" to type your answer.' in closing
    assert "never show a card with only one button" in flat
    assert "lead-in must say they can type an answer" in flat
