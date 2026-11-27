---
name: setup-project
description: Kickoff interview kit that the orchestrator (the owner's single point of contact) runs in chat to produce docs/kickoff-brief.md for a new project. It is the source of truth for card rules, including the PR approval card, plus the mandatory interview questions.
---

# Setup project (kickoff interview)

Kickoff version: 0.1.0

This file is the kickoff interview kit. It is the source of truth for card
rules, including the PR approval card, plus the mandatory interview questions
below. The rest of the interview (the decision cards, the completeness check
and the one-card brief summary) arrives in a later version.

## Card rules

These apply to every card, not just the closing one.

- Never show a card with only one button. A card needs at least two real
  choices, or one choice plus the free-text path.
- Every card has exactly one free-text path. If the interface already provides
  one (a built-in "Other" choice, such as Claude's AskUserQuestion), add nothing.
  Otherwise add a single option "Other: type your answer". Never add a second
  free-text option.
- Visible typing comes only through that one free-text path: the interface's own
  "Other" where it has one, otherwise the single "Other: type your answer" line.
  Never add a second box or field. Any open or free-form question must make that
  path visibly obvious and have the lead-in say plainly that they can type an
  answer. A card with tap options offers it next to options such as "Nothing
  else". A pure text card with no options (the opening question) has its answer
  field as its one free-text path. Merely allowing free-form in the background is
  not enough.
- One question and one kind of option per card; multi-select where several
  answers can be true.
- Every interview card after the opening one starts with a progress hint, such
  as "Question 3 of about 20". The total is the opening card's count;
  completeness follow-ups may push past it, so it always says "about". The
  closing card may say "Last question" instead.
- Cards are tap-to-select. Use single-select only for a true either/or;
  otherwise use multi-select. Never use a multi-select whose options exclude
  each other.
- Mark the recommended option with ★. The recommendation must not contradict
  the card's default.
- Every card has a default, so the build never blocks while waiting for an
  answer. A default never stands in for a required answer: kickoff still
  cannot continue until the opening question has a real answer, and cannot be
  marked complete until the closing question has a recorded answer (see
  below).
- The orchestrator shows one card at a time. Agents
  send it the full verbatim card text: the prompt, every option, the ★
  recommendation, and whether it is single- or multi-select.
- Review the cards together with the spec before sending them. The options are
  design decisions; avoid double-counting (two cards asking the same thing).
- Card definitions are versioned: bump the kit version (above) whenever a card
  changes.

### PR approval card

The owner never approves on GitHub. Every PR is first checked by a reviewer and
a separate tester, both from a different company than the author. Then the
orchestrator sends them this executive card. Its parts come in this exact
order:

1. Lead-in: "Tap one, or type a note."
2. A verdict and recommendation line.
3. 📝 What changed, in 12 words or fewer.
4. Risk: 🟢 / 🟡 / 🔴.
5. 💵 Cost and lines.
6. 🔎 Checked by: the reviewer and the tester, with their companies.
7. The reference line: PR number and short commit SHA.
8. Options: Approve / Hold, plus the one free-text path ("Other: type your
   answer", or the interface's own "Other" choice).

Their tap is recorded in the approval ledger, and the merge happens only after
it. The card's default is its ★ recommendation, but a default never merges by
itself: the PR waits for their tap while other work goes on.

Example card (made up):

```
Tap one, or type a note.

Verdict: ready. ★ Recommend: Approve.
📝 Adds a weekly chore list page for the kids
Risk: 🟢 low
💵 $0.40 · 120 lines
🔎 Checked by: reviewer GPT (OpenAI), tester Grok (xAI); author Claude (Anthropic)
PR #12 · a1b2c3d

[ ★ Approve ]   [ Hold ]   [ Other: type your answer ]
```

## Opening question (mandatory, never skipped, always first)

Every kickoff/spec interview starts with an open question asking them to briefly
describe what they are trying to achieve.

Rules:

- It is asked before any other card.
- It is free-form (with the closing question, the only exceptions to
  tap-to-select), a pure text card: its answer field is its one free-text path and
  is always visible, the lead-in says they can type, no tap buttons, no "Skip" or
  "Nothing else".
- Kickoff cannot continue until it has a real answer; an empty, "nothing"-style
  or placeholder reply does not count, so ask again gently.
- The answer is recorded verbatim in the brief as the anchor and seeds the first
  specify description. Every later question builds on it and refers back to it.

### Opening card

The lead-in sets expectations in about three short sentences, then asks the
question. It must say: a few sentences is enough, no detail needed yet; a short
guided interview follows, one question at a time, mostly taps, built on what they
write, with a rough count and time; they can type freely and add anything at any
point; and it ends with an "anything we missed?" question.

Example card:

```
A few sentences is enough, no detail needed yet. After that I'll ask about 20
quick questions, one at a time, mostly taps, built on what you write: about 5
to 8 minutes. You can type freely and add anything at any point, and the last
question is "anything we missed?".

In a sentence or two, what are you trying to achieve with this project?
(greyed) e.g. A chore chart so the kids see their jobs each week

[ text box: type your answer here ________________ ]
```

The greyed example is a hint only; it is never pre-filled as the answer.

Count source: until the kit defines its cards in a `cards.yaml`, the count
in the lead-in is an estimate from a sample interview. Once `cards.yaml`
exists, the count must be taken from it (the cards defined, rounded), never
invented.

### Wording

Word the question naturally, as a single open question; the lead-in above stays
whichever wording is used. Default: "In a sentence or two, what are you trying
to achieve with this project?" Alternatives:

- "What are you hoping to get out of this project? A sentence or two is plenty."
- "Briefly, what's the goal here? Type it in your own words below."

Referring back: "You said you want to track gym sessions, so should it work
offline?"

### Delivery question

The delivery question is asked right after the opening goal: "How will you open
the result?" It is a tap card, multi-select, with the options phone / laptop /
printed / shared with someone else, plus the one free-text path ("Other: type
your answer", or the interface's own "Other" choice). It follows the card rules
above. Its answer is recorded
under `## How you'll open the result` in the brief and sets the deliverable per
rule 1 of `rules/delivery.md` (the simplest thing they can open with zero setup).

## Closing question (mandatory, never skipped)

Every spec interview must always end with an open question asking whether there
is anything else we didn't ask about but should have captured, such as
requirements, data or constraints.

Rules:

- It is mandatory. It has no "Skip" option and can never be skipped.
- It is presented as a card with "Nothing else" plus the one free-text path
  ("Other: type your answer", or the interface's own "Other" choice), so it is
  never a one-button card. The lead-in must say they can type an answer.
- It is asked last: after the completeness check and before the one-card brief
  summary.
- Kickoff cannot be marked complete without a recorded answer.

### Wording

Do not use a fixed phrase. Word it naturally, in the context of this project,
mentioning the kinds of things that might be missing (requirements, data,
constraints). Examples:

- "Before I wrap up: is there anything we didn't talk about that I should
  know, like a requirement, some data, or a constraint? Tap "Other" to type
  your answer."
- "Anything else about this project that I should have asked but didn't? Tap
  "Other" to type your answer."

Example card:

```
Before I wrap up: is there anything we didn't cover that I should know, like a
requirement, some data, or a constraint? Tap "Other" to type your answer.

[ Nothing else ]   [ Other: type your answer ]
```

### What happens to the answer

- Any answer, including "nothing else", is recorded verbatim (it may span
  several lines: everything from `Answer:` up to `Folded into:`) in
  `docs/kickoff-brief.md` under `## Anything else we should have asked`,
  which is always the last section of the brief.
- A substantive answer must be folded into the spec inputs (PROJECT.md,
  constitution args, the first specify description, evals config, as relevant)
  before clarify runs. Record where it went on the `Folded into:` line.
- The coding lane must not run clarify until that is done.
- Natural negatives count as nothing else, recorded verbatim: "Nothing else",
  "No, nothing else.", "Nope", "Nothing else to add", "No, that is everything",
  "That is all" (one line; case and punctuation ignored). Anything else,
  including any multi-line answer, is substantive.
- Placeholders count as unfilled: empty, or a value that is just `TODO` or
  starts with `TODO:`.

### Gate

The orchestrator runs
`python skills/setup-project/check_kickoff_brief.py docs/kickoff-brief.md` (it checks the opening and closing questions) and it must pass before
kickoff is marked complete and before the brief is handed off. The coding lane
runs it again and must not run clarify until it passes.
