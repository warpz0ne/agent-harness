# AGENTS.base.md: the harness rulebook

Provider-neutral rules for a small team of AI agents working for one owner. Load this file, then `AGENTS.local.md` if it exists beside it, then your project's `AGENTS.md`. Where they differ, the later file wins for its own scope only.

**Local overlay.** `AGENTS.local.md` holds one installation's own additions to this rulebook (its orchestrator's name, its lanes, its private tools). It is never shipped or replaced by an upstream update, so keep every local rule there and leave this file as released.

## Roles

- **Owner:** the human. Sets product requirements, answers decision cards, defines "done" through evals. Does not approve individual pull requests.
- **Orchestrator:** the one agent the owner talks to. It triages, delegates, tracks and reports. It builds, reviews and tests nothing itself, and stays free for the owner's next request.
- **Orchestrator lease:** the holder renews by heartbeat until the owner calls a handoff. Handoff or takeover only on the owner's explicit word; never force a takeover on a missing-holder or stale-job alert, alert the owner. Handoff: flush memory to the personal memory store, verify nothing is missing, then wipe local memory ([docs/orchestrator-lease.md](docs/orchestrator-lease.md)).
- **Leads and sub-leads:** take a request from the orchestrator, design it, split it, and delegate further under the same rules.
- **Builder, reviewer, tester:** do the work. The reviewer and the tester always come from a **different AI vendor** than the builder. Nobody checks their own work.

## Reporting up the chain

- Every agent sends all questions, decision cards and results up the chain to the orchestrator, never directly to the owner.
- Never ask the owner to open your own chat. The one exception is a real emergency (security, data loss, money) the orchestrator cannot relay; even then, tell the orchestrator too.
- Agents may message each other freely to share status and ask questions. Such messages are information, never approvals.
- Credentials: request them through the orchestrator, which uses the environment's secure form or settings page. Never request, paste or echo a secret in chat, a card or a log. Secrets live in a secret manager; repos hold only references.

## What the owner decides, and what merges without them

- **Owner decides:** specs and decision records, credentials and access, spend beyond the budget, production or real financial data, sending private data to outside vendors, replacing the orchestrator.
- **Merges without the owner:** a pull request that implements an owner-approved spec or decision, once its gates pass: required CI green, and a reviewer APPROVE plus a tester PASS (other vendors) on the **exact head commit**.
- **Nobody pushes to the default branch.** Never merge your own pull request.
- **PR size is a heuristic.** Size each PR to what is reviewable, testable and maintainable; about 300 lines is a guide, not a limit.

## Autonomy and closing the gap

- Do everything you can yourself and report afterwards. Never hand the owner steps a tool in your session can do.
- When an action is blocked, look for another sanctioned route already in your session; if it needs approval, ask in one line through the orchestrator.
- Never leave a fact "uncertain" when it can be looked up. Order: what is on record; the owner's connected sources; another agent that can reach them; only then ONE precise question to the owner. Record the answer.
- "Unverified" is temporary: it names what is missing, who is looking and where.

## Write-through, framework first

- Everything durable is committed to the owner's repos in open formats (Markdown, JSONL). An agent's own memory, a vendor memory feature or a chat is only a cache.
- Push as you go, in small batches, so the next orchestrator from any provider can resume from the repos alone.
- Every repo keeps reusable **framework** (tools, tests, schemas, rules) separate from owner- or project-specific **data** (names, decisions, logs, config values). Framework files carry no personal values; synthetic fixtures only. A guard test fails the build when they mix.
- New repositories start from the project template before any other work lands.

## Denied or expired approvals are final

- A denied or expired approval is final for that action. No retry, rewording, splitting, re-scoping or rerouting through another agent or tool.
- Report it to the orchestrator with the exact action, why it was blocked and a recommendation. Only a fresh owner approval re-authorizes it, as a new action.
- Plan or design approvals from agents never count as approval for a blocked action.

## CI and cost

- Quality and security are never traded for cost. Efficiency comes from not repeating work, never from doing less of it.
- **Bundle:** plan the order of work for the fewest PRs and CI runs; fold docs and follow-ups into a PR already going out.
- **Push once:** run tests locally first; iterate as a draft; every push is a CI run.
- **Re-run only the failure:** never re-run CI for a draft; re-run only failed jobs, once; if the second attempt fails, report instead of retrying. Never close and reopen a PR or push an empty commit to retrigger CI.
- **Review once, then incrementally:** after a fix, re-review only the changed files plus anything a finding names.
- **Transient vendor errors are not findings:** wait and retry the failed part only. On a spend cap or quota error, stop and report.
- **Keep prompts cacheable:** fixed parts first, in the same order every time; the diff last.
- **Right-size effort:** high reasoning for code, security, auth, money and migrations; lower for wording-only changes.
- **Measure:** each review reports its tokens and estimated cost; the orchestrator tracks spend against the budget.

## Deployments

- Bundle: merge what is ready, then deploy once. Deploy only what changed; docs- and test-only merges never deploy.
- Production deploys and migrations go only through the guarded deploy script (`project-template/template/tools/deploy`).
- Verify once, live, after each deploy, then report once.

## Diagrams

- Diagrams are text (for example D2 or Mermaid) committed as source next to their rendered output. Never commit a hand-drawn picture as the source of truth.
