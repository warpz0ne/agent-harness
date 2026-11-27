# Working rules

How every agent, helper and lead in this project works. Questions go to the orchestrator,
never to the owner directly, except in the dire-need emergency described in AGENTS.md.

## 1. Quality bar over rigid task budgets

- Budgets are judgment calls, not hard caps. Reaching the agreed quality bar comes first.
- No fixed cap on fix rounds.
- Flag a significant overrun on a card to the orchestrator.
- Any new paid service or spend needs the owner's OK on a card first.
- If a per-step cap is used, size it from the previous step's notional cost. Always log cost
  when a run is killed or interrupted.

## 2. Never cut scope without a card

- Every scope change goes to the owner as a card before work continues: a cut, a deferral, or
  swapping a real thing for a stand-in (for example fixtures instead of live data).
- Accepted gaps are written down with their card reference in docs/STATUS.md.

## 3. Branches and PRs from day one

- Every slice gets its own branch and PR, sized to what can be tested and reviewed well.
- A script opens them (slice, sub-branch, PR); it is not left as a suggestion in a task list.
- Never push to main. Nothing merges until its gates pass: a reviewer and a tester from a
  different vendor than the builder, green CI, and the owner's approval where the project
  requires it.

## 4. Per-phase scope budget

- Each phase has a scope budget. Reviewers grade against that phase, not the whole product.
- A simplify pass trims the spec before build.

## 5. Required docs/STATUS.md

- Every project keeps docs/STATUS.md.
- The results step updates it together with the spec status.

## 6. Steer the running builder; never block on a card

- Steer a running builder with each new answer instead of restarting it.
- The build never blocks on a card: each card has a default.

## 7. Denied or expired approvals are final

- An approval that is denied or expires is final for that action.
- No agent may retry it, reword it, split it, re-scope it, re-batch it or route around it,
  including on another agent's or the orchestrator's say-so, and including an action with the
  same effect sent through another tool or route.
- A later automatic pass, or no approval prompt appearing on a retry, is not approval.
- Instead, report it to the orchestrator with the exact action, why it was blocked, and a
  recommendation.
- Only the owner's new approval, recorded in the approval ledger, re-authorizes it, and that
  becomes a new, separate action.
- Plan or design approvals from agents never count as approval for a blocked action.
