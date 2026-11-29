# Handoff and wind-down: Definition of Done

**Owner-approved rule, 2026-11-28.** A project (or a lead session that owns one) is closed only when every item
below is verified. "Done" before that is not done. Each item has a line saying how to verify it; the orchestrator
runs those checks itself (item 8).

1. **No work in flight.** Nothing is running, queued or half-finished, or every open item is listed in the handoff
   doc with the owner's decision on it (keep, hand to whom, or drop).
   *Verify:* list running tasks, sessions and open PRs for the project; each one is finished or appears in the
   handoff doc's open items with a named decision.
2. **Nothing uncommitted or unpushed; branches clean.** Every PR is merged, or left open with a stated reason in
   the handoff doc. Leftover agent branches (for example `<agent-prefix>/*`, adoption and upgrade branches) are
   deleted once their PR is merged or their tip is contained in `main`.
   *Verify:* in every local clone, `git status --porcelain` is empty and `git log --branches --not --remotes` prints
   nothing; on every repo, list branches with the agent prefixes and check each has an open PR with a reason or is
   gone.
3. **Project memory flushed.** A handoff doc is merged on `main`, good enough for a cold pickup: decisions and why,
   the owner's rules, how to build, test and deploy, known flakes, and open items.
   *Verify:* the doc exists on `main` at its path (read it from the default branch, not a local copy) and has each
   of those sections.
4. **Personal memory flushed (only when `harness.memory_rules` is true in `agents.yml`).** Durable owner facts and
   preferences learned in the project are merged to the memory store through its privacy gate, following the store's
   merge rule in [owner-memory-contract.md](owner-memory-contract.md). When memory rules are off, this item is
   satisfied by item 3 alone.
   *Verify:* the memory PR is merged on the store's `main` with the privacy-gate check green on its head, and
   `tools/memory-flush-check` run against the store with the session's notes reports missing as zero.
5. **Schedules handed over.** Every future-dated schedule (reminders, recurring checks, scheduled jobs) is listed
   and moved to its new owner before the old copy is cancelled. None is dropped.
   *Verify:* compare the project's schedule list before and after; every entry is running under its new owner
   (next fire time shown) before the old copy is cancelled.
6. **Temporary resources gone, live services up.** Scratch deployments, preview environments, test accounts,
   temporary tokens and branches made for the work are removed; the live services the project touches still
   answer.
   *Verify:* each temporary resource returns "not found" from its provider; each live service passes its health
   check or smoke test.
7. **Local cache wiped last.** The session's local working memory of the owner is deleted only after items 3 and
   4 are verified merged. When memory rules are on, the wipe also waits for `tools/memory-flush-check` to report
   missing as zero.
   *Verify:* items 3 and 4 show merge commits before the wipe, the flush check shows missing as zero when memory
   rules are on, and the wipe is confirmed afterwards.
8. **The orchestrator verifies.** The orchestrator checks every item itself, from the sources named above, before
   declaring the project done. A lead's own report is not enough.
   *Verify:* the closing note lists each item with the evidence the orchestrator read (merge SHA, check result,
   schedule id).
9. **Merge gate.** "Done" may be declared only after every PR from items 2–4 is merged on `main`, verified by
   reading its merge commit SHA from GitHub. Open, approved, or green-but-unmerged PRs are not done. The same
   applies to any rule or doc said to be "in the repo".
   *Verify:* for each PR, the GitHub API shows `merged: true` and a `merge_commit_sha` that is reachable from
   `main`.
