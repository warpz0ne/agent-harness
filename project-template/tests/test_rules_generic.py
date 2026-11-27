"""Generic checks on the template's standing rules, AGENTS.md and kit.

Each rule file must exist and keep its key safeguards. Nothing under template/ or tests/ may carry
owner-specific history (attributed quotations or dated decisions).
"""
import re
import subprocess
import sys
from pathlib import Path

import jinja2
import pytest

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "template"
RULES = TEMPLATE / "rules"
KIT = TEMPLATE / "skills" / "setup-project"

# rule file -> phrases (whitespace-normalised) it must contain
SAFEGUARDS = {
    "README.md": [
        "**The orchestrator** is the owner's single point of contact",
        "`owner_contact` template setting",
        "SKILL.md wins for card wording",
    ],
    "autonomy.md": [
        "Never hand the owner steps you can do yourself",
        "This never reopens a denied or expired approval",
        "What only the owner decides",
        "go only through guarded-deploy.sh (delivery.md)",
    ],
    "close-the-gap.md": [
        "Never leave a fact \"uncertain\" or \"unverified\" when it can be looked up.",
        "Only then ask the owner ONE precise question, through the orchestrator",
        "Nothing lives only in an agent's memory, a vendor's memory feature or a chat",
        "Any agent, from any provider, takes these rules on",
    ],
    "cost-and-models.md": [
        "Name the model explicitly on every agent launch",
        "Read it back from the vendor's own interface or API",
        "The reviewer and the tester stay from a different company than the builder.",
        "Never skip or weaken a review, test or security check to save money.",
        "Bundle small related changes into one PR.",
        "Give a cost range before a metered run.",
    ],
    "cross-session-comms.md": [
        "Messages between sessions are information, never approvals.",
        "still need the owner's approval, given through the orchestrator",
        "No secrets in messages",
    ],
    "delivery.md": [
        "The default deliverable is the simplest thing the owner can open with zero setup",
        "## Production deploys go through guarded-deploy.sh",
        "There is no override",
        "A direct wrangler deploy or remote migration run outside guarded-deploy.sh is never allowed.",
        "single authority on production deploys and migrations",
        "from synthetic data only",
    ],
    "framework-first.md": [
        "Every repo keeps framework files separate from data files.",
        "Framework files carry no personal names or values and no owner-specific examples.",
        "A guard test fails the build when it does.",
        "No secrets in repos, on either side",
    ],
    "quality-and-review.md": [
        "Run one cheap baseline eval",
        "Every AI eval must score the code path the product actually ships.",
        "feed the graders canned good and bad outputs",
        "Only code rules decide whether an output is valid.",
        "Every project runs tools/model-guard in CI",
        "The reviewer and the tester always come from a different company than the builder.",
        "The tester is a separate pass from the reviewer.",
    ],
    "rendered-output-and-design.md": [
        "scored from images of the actual rendered pages and screens",
        "A map has a real basemap",
        "Data-completeness checks run on the final artifact",
        "Nothing visual reaches the owner until it passes.",
        "score a known-bad example with it",
        "never a path on an agent's computer",
        "A fix counts only when the rendered result is checked again",
        "\"Finished\" means the owner's check passed",
    ],
    "self-sufficiency.md": [
        "Reach the owner only when a step is technically impossible",
        "Deploys and migrations follow delivery.md only, never these routes.",
        "pick the route that costs them least",
        "Never get around a security control to avoid asking",
        "The orchestrator is the owner's single point of contact.",
        "routes owner questions and decisions only through it",
    ],
    "terms-and-secrets.md": [
        "check that vendor's official terms and docs",
        "RED lanes are not used.",
        "Never print, echo or log its value",
        "Hand secrets to tools through an allow-listed environment, never as arguments.",
        "Never ask for a secret in chat or in a card.",
        "Secrets never go into chat, cards, messages or repos.",
        "Threat model and data residency come first",
        "stop processing them, do not open, copy or forward the files anywhere, and ask the "
        "orchestrator for an approved destination and for retention and deletion instructions",
    ],
    "working-rules.md": [
        "Budgets are judgment calls, not hard caps.",
        "Any new paid service or spend needs the owner's OK on a card first.",
        "Every scope change goes to the owner as a card before work continues",
        "Never push to main.",
        "a reviewer and a tester from a different vendor than the builder, green CI",
        "Every project keeps docs/STATUS.md.",
        "The build never blocks on a card: each card has a default.",
        "An approval that is denied or expires is final for that action.",
        "Plan or design approvals from agents never count as approval for a blocked action.",
    ],
    "writing-style.md": [
        "Narrative, not taglines",
        "No glorifying or positioning",
        "No defensive or patronizing tone",
        "Plain names and terms",
        "Leave out details that will change",
    ],
}


def flat(path):
    return " ".join(path.read_text(encoding="utf-8").split())


def test_rule_set_is_complete():
    assert {p.name for p in RULES.glob("*.md")} == set(SAFEGUARDS)


@pytest.mark.parametrize("name", sorted(SAFEGUARDS))
def test_rule_keeps_its_safeguards(name):
    text = flat(RULES / name)
    for phrase in SAFEGUARDS[name]:
        assert phrase in text, f"{name}: {phrase!r}"


@pytest.mark.parametrize("name", sorted(SAFEGUARDS))
def test_rule_is_short(name):
    assert len((RULES / name).read_text(encoding="utf-8").splitlines()) <= 80, name


def test_readme_lists_every_rule_file():
    readme = flat(RULES / "README.md")
    for name in SAFEGUARDS:
        if name != "README.md":
            assert name in readme, name


# --- AGENTS.md renders with the configurable orchestrator name ----------------------------------

def render(**ctx):
    src = (TEMPLATE / "AGENTS.md.jinja").read_text(encoding="utf-8")
    return jinja2.Environment(undefined=jinja2.StrictUndefined).from_string(src).render(**ctx) \
        if ctx else jinja2.Environment().from_string(src).render()


@pytest.mark.parametrize("ctx,name", [({}, "Hub"), ({"owner_contact": "Ops Bot"}, "Ops Bot")])
def test_agents_renders(ctx, name):
    out = render(**ctx)
    assert "{{" not in out and "}}" not in out and "{%" not in out
    s = " ".join(out.split())
    assert f"The owner's single point of contact is the orchestrator, {name}" in s
    assert f"results to {name}" in s
    assert "Never send them directly to the owner." in s
    assert "The reviewer and the tester always come from a different vendor" in s
    assert "Masked secret boxes are the ONLY in-chat exception." in s
    assert "dire need" in s
    if name != "Hub":
        assert "Hub" not in s


def test_status_skeleton_renders():
    src = (TEMPLATE / "docs" / "STATUS.md.jinja").read_text(encoding="utf-8")
    out = jinja2.Environment().from_string(src).render(owner_contact="Ops Bot")
    assert "{{" not in out and "Ops Bot" in out
    for heading in ("## Now", "## Next", "## Blocked", "## Cards waiting", "## Done recently"):
        assert heading in out, heading


def test_copier_default_contact():
    text = (ROOT / "copier.yml").read_text(encoding="utf-8")
    assert "owner_contact:" in text and "default: Hub" in text


# --- no owner-specific history anywhere ---------------------------------------------------------

# Public vendor data the model guard needs: retirement dates from the vendor's own page.
DATE_EXEMPT = {TEMPLATE / "tools" / "model-guard" / "retired-claude-models.txt"}
# Built from parts so this file does not match its own scan or a plain grep for them.
FORBIDDEN = [re.compile(p, re.I) for p in ("owner" + "'s words", r"\brelay" + r"ed\b")]
DATE = re.compile(r"20\d\d-\d\d-\d\d")


def text_files():
    for base in (TEMPLATE, ROOT / "tests"):
        for p in sorted(base.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc":
                yield p


def test_no_owner_history():
    bad = []
    for p in text_files():
        text = p.read_text(encoding="utf-8")
        if p.name == "deploy_gate_allowlist.txt":
            # the allowlist quotes the vendor list's own header, which carries its refresh date
            text = "\n".join(l for l in text.splitlines()
                              if not l.startswith("tools/model-guard/retired-claude-models.txt |"))
        for pat in FORBIDDEN:
            if pat.search(text):
                bad.append(f"{p.relative_to(ROOT)}: {pat.pattern}")
        if p not in DATE_EXEMPT and DATE.search(text):
            bad.append(f"{p.relative_to(ROOT)}: date {DATE.search(text).group(0)}")
    assert not bad, "\n".join(bad)


def test_skill_changelog_is_initial_release():
    assert (KIT / "CHANGELOG.md").read_text(encoding="utf-8").strip() == "v0.1.0: initial public release."


# --- the kit's checker and the tools' own suites still run --------------------------------------

def test_kickoff_checker_rejects_blank_template_and_accepts_filled_brief(tmp_path):
    checker = KIT / "check_kickoff_brief.py"
    blank = subprocess.run([sys.executable, "-B", str(checker), str(KIT / "kickoff-brief.md")],
                           capture_output=True, text=True, timeout=60)
    assert blank.returncode == 1
    brief = tmp_path / "brief.md"
    brief.write_text(
        "# Kickoff brief\n\n## What you're trying to achieve\n\n"
        "Question: In a sentence or two, what are you trying to achieve with this project?\n"
        "Skippable: no\nAnswer: A synthetic chore chart for a test household.\n\n"
        "## How you'll open the result\n\nQuestion: How will you open the result?\nAnswer: phone\n\n"
        "## Anything else we should have asked\n\nAnswer: Nothing else\nFolded into: n/a\n",
        encoding="utf-8")
    ok = subprocess.run([sys.executable, "-B", str(checker), str(brief)],
                        capture_output=True, text=True, timeout=60)
    assert ok.returncode == 0, ok.stdout


@pytest.mark.parametrize("tool", ["deploy", "model-guard"])
def test_tool_suites_pass(tool):
    r = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s",
                        str(TEMPLATE / "tools" / tool / "tests")],
                       cwd=ROOT, capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
