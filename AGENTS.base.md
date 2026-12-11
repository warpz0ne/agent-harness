# AGENTS.base.md: the harness rulebook

Provider-neutral rules for a small team of AI agents working for one owner. Load this file first, then your project's `AGENTS.md`. Where they differ, the later file wins for its own scope only. This file is used as released; project-specific rules belong in the project's `AGENTS.md`.

The safety core is unconditional: cross-vendor review on the exact head commit, secret scanning, the single required CI gate, and merge on gates; no setting in `agents.yml` or anywhere else turns these off.

The memory rules in this file are conditional. They apply only when the project's `agents.yml` has `harness.memory_rules` set to true. In that case durable owner facts go to the memory store named in `agents.yml`, through the memory-store contract. When memory rules are off, ignore the memory parts of this file; durable project knowledge still goes to the project's own repos.

## Roles

- **Owner:** the human. Sets product requirements, answers decision cards, defines "done" through evals. Does not approve individual pull requests.
- **Orchestrator:** the one agent the owner talks to. It triages, delegates, tracks and reports. It builds, reviews and tests nothing itself, and stays free for the owner's next request.
- **Orchestrator lease:** the holder renews by heartbeat until the owner calls a handoff. Handoff or takeover only on the owner's explicit word; never force a takeover on a missing-holder or stale-job alert, alert the owner. Handoff, when memory rules are on: flush memory to the memory store, verify nothing is missing with `tools/memory-flush-check`, then wipe local memory ([docs/orchestrator-lease.md](docs/orchestrator-lease.md)).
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
- **Review runs in CI:** every repository that can hold the review credential runs the reviewer and the tester as its `independent-review` workflow (`.github/actions/independent-review` on `pull_request_target`, pinned by commit, failing closed), and `independent-review` is a required check next to the CI gate. A manual sign-off from a review lane is allowed only before that workflow is installed or where it cannot run at all (no credential can be stored there), and the pull request says why; once the check is required, a failed or blocked review is fixed and re-run, never replaced by a manual sign-off.
- **A failed reviewer or tester moves to the next one, for that run only:** when the repository supplies a routing file (`review-routing.json`, read from the base branch), each role has its own ordered list of models. If an entry cannot complete for any run failure (a vendor limit or quota, a rate limit, a crash, a timeout, an incomplete reply such as `MAX_TOKENS`, a missing or malformed verdict), the review moves that role to the next entry of its list automatically, with no human step. The fallback lasts for that run and that head only and is never permanent: every new run starts again at the first entry, nothing rewrites the list, and each fallback is logged in the review comment. A blocker or major finding is the review working, not a failure, and never falls back. Without a routing file only a lack of credit or quota moves a role to the next lane (today xAI, when the repository supplies its key); a rate limit, a missing key or any other failure blocks. Either way the reviewer and the tester stay on two different companies, neither of them the builder's; if no valid pair is left the run is BLOCKED, never passed and never skipped. For repositories with a routing file, this replaces the credit-only rule (owner, 2026-12-10) with the rule above (owner, 2026-12-11).
- **Memory pull requests** (only when memory rules are on) follow [docs/owner-memory-contract.md](docs/owner-memory-contract.md): the store's merge setting decides whether the owner's approval is needed, and changes to its gate files always need it.
- **Nobody pushes to the default branch.** Never merge your own pull request. The one exception is the owner's opt-in: when the project's `agents.yml` sets `harness.agents_merge_on_green: true` (default false), an agent may merge a pull request that is ready (not a draft), has no conflicts and no owner hold, once `tools/merge-gate` reports every required check of the ruleset with a SUCCESS conclusion on the exact head commit. Then merge with `--match-head-commit` on that sha, never with `--admin` or any bypass.
- **Merge tooling waits for every required check.** Any script that merges "when checks pass" reads the required checks from the branch's ruleset and waits until each one has a SUCCESS conclusion on the head commit ([docs/ci-and-merge.md](docs/ci-and-merge.md)). A gate job such as `ci-ok` reports late in a run, so a script that only looks at the checks already reported merges too early.
- **PR size is a heuristic.** Size each PR to what is reviewable, testable and maintainable; about 300 lines is a guide, not a limit.

## Autonomy and closing the gap

- Do everything you can yourself and report afterwards. Never hand the owner steps a tool in your session can do.
- When an action is blocked, look for another sanctioned route already in your session; if it needs approval, ask in one line through the orchestrator.
- Never leave a fact "uncertain" when it can be looked up. Order: what is on record; the owner's connected sources; another agent that can reach them; only then ONE precise question to the owner. Record the answer.
- "Unverified" is temporary: it names what is missing, who is looking and where.

## Write-through, framework first

- Everything durable is committed to the project's repos in open formats (Markdown, JSONL). When memory rules are on, durable owner facts go to the memory store through its pull request flow. An agent's own memory, a vendor memory feature or a chat is only a cache.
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
- **Push once:** every push starts a CI run. Before pushing, know that, run the tests locally first, and batch related changes into one PR; iterate as a draft.
- **One combined PR:** prefer one PR that carries several related changes over several PRs that each need their own run.
- **State the cost first:** before a step that starts CI, a model review or other paid work, say what it will cost (which jobs, about how many minutes or tokens).
- **Re-run only the failure:** when a check fails, reproduce only that check locally first. Then use "Re-run failed jobs", once, never a re-run of the whole workflow; if the second attempt fails, report instead of retrying. Never re-run CI for a draft. Never close and reopen a PR or push an empty commit to retrigger CI.
- **Split and skip the expensive suites:** run a long browser or e2e suite as parallel shares so a failure re-runs only its share, retry a failed test once and flag it as flaky instead of hiding it, and let a PR that touches only docs or Markdown skip those suites. Pushes to the default branch and deploys always run everything ([docs/ci-and-merge.md](docs/ci-and-merge.md)).
- **Review once, then incrementally:** after a fix, re-review only the changed files plus anything a finding names.
- **Transient vendor errors are not findings:** wait and retry the failed part only. On a spend cap or quota error, report it and use judgment; budgets are judgment calls, not hard stops.
- **Keep prompts cacheable:** fixed parts first, in the same order every time; the diff last.
- **Right-size effort:** high reasoning for code, security, auth, money and migrations; lower for wording-only changes.
- **Measure:** each review reports its tokens and estimated cost; the orchestrator tracks spend against the budget.

## Deployments

- Bundle: merge what is ready, then deploy once. Deploy only what changed; docs- and test-only merges never deploy.
- Production deploys and migrations go only through the project's guarded deploy script (from the project template).
- Verify once, live, after each deploy, then report once.

## Apps and screens

For any project that ships screens ([docs/app-ui.md](docs/app-ui.md)):

- **Sign-in buttons:** use each provider's own styled button (Apple's `AppleAuthenticationButton`; Google's four-colour "G" with "Sign in with Google"), in the light or dark variant that matches the app's theme. Never restyle them in the app's brand colours.
- **Native capabilities behind a switch:** a capability that needs a paid account or a special entitlement is gated by one app-config switch, with a config plugin that strips the entitlement when it is off, so a build without the paid team still signs.
- **Room around the notch:** list and form screens get extra room beyond the safe-area inset, from one shared helper. Full-bleed screens (a game table, video, maps) keep their own layout.
- **One control per action:** no duplicate buttons; an action in a menu has no second standalone button.
- **Screens that do not fill the window:** anchor the header at the top with the content directly below it and the spare room at the bottom; never float the whole form in the middle of a large window.
- **Check UI changes visually before pushing:** screenshots at a phone size, the smallest supported size and a desktop size, taken locally; look at every one in every theme, the light theme included, before reporting done.

## Diagrams

- Diagrams are text (for example D2 or Mermaid) committed as source next to their rendered output. Never commit a hand-drawn picture as the source of truth.
