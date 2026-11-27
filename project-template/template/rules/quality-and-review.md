# Rules: quality and review

Quality bars, evals, tests and review. Questions for the owner go through the orchestrator.

## 1. Baseline score before approving a quality bar

Run one cheap baseline eval and show its score on the card before the owner approves any pass
bar, so the bar is informed, not aspirational.

## 2. Scores test the end-to-end product output, not one component

Every AI eval must score the code path the product actually ships. At the analyze step, check:
"does each [ai] eval score the shipped code path?" For example, an eval that scores a drafting
component the product never calls says nothing about the product.

## 3. Prove the graders first

Before anyone trusts a score, feed the graders canned good and bad outputs. The good ones must
pass and the bad ones must fail.

## 4. Harness items get their own drift check

Harness items get their own drift check, just like acceptance criteria. A harness item (for
example "live data only") must not be quietly swapped for something else (synthetic data).

## 5. Write invariant tests early; reviewers re-check invariants

Write invariant tests early, for example: money adds up, units are applied, status is set only
by code rules. Reviewers re-check the invariants every round, not just the latest diff, because
fix code can introduce new defects.

## 6. Code, not the model, decides "valid"

Only code rules decide whether an output is valid. The model may draft, but it never sets the
status. An unsupported drafted claim downgrades the output to a draft.
Every project runs tools/model-guard in CI: a retired or deprecated Claude model ID fails the build.

## 7. Cross-vendor review of the spec before any code

- Have a reviewer from a different vendor review the spec before any code is written.
- Reuse one reviewer agent across rounds (send the reply and fresh attachments).
- Set an explicit model per role, so the vendors really differ.
- The reviewer and the tester always come from a different company than the builder.
- The tester is a separate pass from the reviewer.

## 8. Log usage completely

Log real and notional spend for every step, including the product's own model calls.
Notional means what the same tokens would cost on a metered API.

## 9. The orchestrator checks cheap facts itself, within data rules

The orchestrator verifies cheap, checkable facts itself instead of asking or delegating, but
only where data-residency rules allow it to touch the data.
