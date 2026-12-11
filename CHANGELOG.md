# Changelog

## Unreleased

## v0.7.0

Independent review: configurable reviewer and tester routing, with an ordered fallback per role (owner request 2026-12-11, which replaces the earlier "a limit blocks, no vendor switch" rule for run failures, within the cross-vendor rule).

**Contract change:** none. `contracts.json` stays at harness_rules 1.1.

**Migration notes:** pin `.kit/harness` at `v0.7.0` (move the submodule to the tag, or let Dependabot bump it once `stable` points there), change `project-ci.yml@v0.6.1` to `@v0.7.0`, and re-pin the consumer workflow's independent-review action to `v0.7.0`. The required status stays `ci / ci-ok`. Nothing else is required: without a routing file the review behaves exactly as in v0.6.1. To use routing, add `review-routing.json` at the repository root through a normal pull request (optionally owner-only via CODEOWNERS); once it is on the base branch, the workflow may drop `openai-model` and `gemini-model` (and `review-order`, `xai-model`), which a routing file overrides anyway. Keep `op-openai-ref` and `op-gemini-ref` (still required), and keep `op-xai-ref` if any list has an xAI entry. Update any workflow comment that says a limit never switches vendor.

- New optional action input `routing-file` (default `review-routing.json`, `REVIEW_ROUTING_FILE`; `none` skips the lookup). The script reads the file through the REST contents API at the pull request's BASE sha, never the head, so a pull request cannot pick its own judges. Missing (404): the action inputs decide, unchanged. Present: validated strictly (version 1; `reviewer` and `tester` as non-empty ordered lists of `{vendor: openai|google|gemini|xai, model, optional max_output_tokens}`; optional booleans `tester_areas` and `tester_terse`; optional short `reviewer_context`; 8192-byte cap; unknown or duplicate keys refused). An invalid or unreadable file, or one listing the builder's company, BLOCKS the run (exit 3) before any model call; it never falls back to the default lanes.
- Ordered fallback per role: an entry that cannot complete (any vendor limit, an HTTP error or crash after the existing retries, an incomplete reply such as `MAX_TOKENS`, a missing or malformed verdict) moves the whole role to the next entry, which re-runs the role's parts from the start, so one model signs each role. A `REQUEST CHANGES` / `FAIL` verdict with a blocker or major is the review working and never falls back. Entries without an API key are skipped and noted. No entry left: BLOCKED (exit 3), never a pass.
- Cross-vendor rules enforced in code: neither list may name the builder's company; the reviewer is chosen first; the tester's candidates exclude the reviewer's actual company (`google` and `gemini` are one), so a reviewer that falls back onto Gemini pushes the tester off Gemini.
- An incomplete reply is retried once as two halves (split by file) on the same model before the entry counts as failed.
- `tester_areas` groups the tester's files by area (server/src, browser JS, tests, e2e, docs, config, other) before size-splitting; `tester_terse` asks the tester for the verdict line plus one terse line per finding; a per-entry `max_output_tokens` replaces the output cap for that entry. Part verdicts still combine into one `Tested-by-agent` sign-off on the exact head.
- **The routing file is a default order, not a state machine** (owner, 2026-12-11: "that flexibility should be automatically applied as the need emerges and it is not permanent"). The action never writes the file and stores no "current model"; every run (push, re-run, new head) starts again at the first entry of each list, and a fallback lasts for that one run and head only. Fallbacks are never saved.
- Timeout is a fallback trigger in a routed run: each vendor call is bounded in wall-clock time (new optional input `vendor-timeout`, `REVIEW_VENDOR_TIMEOUT`, default 600 s, 30 to 3600), not only per socket read, so a hung or trickling reply cannot stall the run. There a timeout (socket or wall-clock) is never retried: it fails the entry and the role moves to the next one. Without a routing file nothing changes: no wall-clock bound, the socket timeout stays 600 s, and a socket timeout is retried up to three times (backoff 5 s, 15 s) as before.
- Sign-offs and the comment name the model that actually signed (for example `Reviewed-by-agent: openai-gpt-6.2-sol @ <sha>`). Every review comment has a short `### Routing` section: one line per event (which model failed or was skipped, why, which model took over) and the signers, or one line "no fallback was needed" naming the signing models. The per-entry `ROUTING:` detail lines go to the job log.
- Kept review state records each role's signing model. A kept result is built on only when the role's first entry this run (the first with an API key) signed it; one signed by a fallback entry, by an entry no longer listed, or by the builder's company is not reused, so a later head gets a fresh full review starting on the primary. Without a routing file the same holds for the xAI credit lane: a kept result produced on it is not carried to the next run. `reviewer_context` is added to the reviewer's input as owner advice inside the fenced untrusted-data block; the reviewer still judges for itself. The routing settings that shape prompts and parts are part of the state fingerprint.
- With a routing file in use, `review-order`, `openai-model`, `gemini-model`, `xai-model` and the xAI credit fallback are not used by the review (xAI is just one more possible entry, keyed by `op-xai-ref`); none of these inputs is removed. The shadow, the override, `block-on` and the never-send and summary lists are unchanged.
- `AGENTS.base.md` records the rule: with a routing file, any run failure of a reviewer or tester entry moves that role to the next entry for that run and head only, never a blocker or major finding; without one, only a credit failure moves a lane, as in v0.6.1; no valid cross-vendor pair left is BLOCKED.

## v0.6.1

Independent review: a reviewer or tester that runs out of credit moves to the next lane (xAI) instead of blocking, when the caller opts in.

**Contract change:** none. `contracts.json` stays at harness_rules 1.1.

**Migration notes:** pin `.kit/harness` at `v0.6.1` (move the submodule to the tag, or let Dependabot bump it once `stable` points there) and change `project-ci.yml@v0.6.0` to `@v0.6.1`. The required status stays `ci / ci-ok`. The xAI credit fallback stays off: nothing else is needed unless a caller of the independent-review action sets the new optional `op-xai-ref` input (and, if wanted, `xai-model`); without it a lane that runs out of credit is BLOCKED, as in v0.6.0.

- Independent review, credit fallback lane (owner rule 2026-12-10, which replaces the 2026-11-29 "nothing ever switches vendor" rule for credit failures only): when the reviewer's or the tester's vendor runs out of credit or quota, that role moves to the next lane, xAI (`XAI_API_KEY`, `REVIEW_XAI_MODEL`, default `grok-4.7`), and the same part is asked again. The lane is used only when it has a key, is not the builder's company, has not hit a limit this run and is not the other role's vendor (this run or a kept earlier run), so the two roles stay on two different non-builder companies. A rate limit, a missing key or any other error still blocks. The comment records the move (`LIMIT: … — moved to xai, the next lane (credit fallback)`), the sign-off names the lane that answered, and a fallback that also runs out says `— BLOCKED, no other lane left`. New optional action inputs `op-xai-ref` (default empty: no fallback, the behaviour is unchanged) and `xai-model`; the key is loaded in its own step that can fail without failing the run, and reaches only the review step, never the shadow. The local runner `tools/independent-review/run.sh` is unchanged. `AGENTS.base.md` records the rule.

## v0.6.0

CI cost, merging on green, and app and screen practices. Also releases the independent-review changes listed below, made since v0.5.0.

**Contract change:** harness_rules 1.1 (`contracts.json`): new rules, nothing removed. Projects that read the release notes set `harness.contract_minor_seen: 1` to clear kit_check's warning.

**Migration notes:** pin `.kit/harness` at `v0.6.0` (move the submodule to the tag, or let Dependabot bump it once `stable` points there) and change `project-ci.yml@v0.5.0` to `@v0.6.0`. The required status stays `ci / ci-ok`; nothing else is needed unless a project adopts the new `e2e_*` inputs or sets `harness.agents_merge_on_green`. A project that sets that key must pin v0.6.0 or later, because older readers reject unknown keys.

- CI cost and merging on green (lessons from a consuming project, 2026-12-08; [docs/ci-and-merge.md](docs/ci-and-merge.md)):
  - `.github/workflows/project-ci.yml`: new optional inputs `e2e_cmd`, `e2e_shards` (1–20, default 1), `e2e_skip_paths` (default `^docs/|\.md$`) and `e2e_timeout_minutes` (default 40). With `e2e_cmd` set, the suite runs as parallel share jobs (`E2E_SHARD`/`E2E_SHARDS` set), and a `plan` job lets a pull request whose changed files all match `e2e_skip_paths` skip it; the `ci-ok` gate accepts a skipped `e2e` only on a `pull_request` that `plan` cleared, so pushes, merge queues and manual runs always run everything. **Shape change:** the existing steps moved to a job named `checks`, and `ci-ok` is now the gate job that needs `checks`, `plan` and `e2e`; the required status name is unchanged (`ci / ci-ok`). Without `e2e_cmd`, `plan` and `e2e` are skipped and the checks are the same as before, at the cost of one short gate job.
  - `tools/shard-run`: runs one share of a test list, every test even after a failure, retries a failed test once and flags it with a `::warning::` when it then passes.
  - `tools/merge-gate`: reads the required checks from the base branch's rulesets and reports ready only when each has a SUCCESS conclusion on the exact head (a gate job that has not reported yet is pending, not passed). It never merges; merge with `--match-head-commit`, never `--admin`.
  - `agents.yml`: new key `harness.agents_merge_on_green` (default false). Only when the owner sets it may an agent merge a pull request once `tools/merge-gate` says ready; otherwise "never merge your own pull request" stands.
  - `AGENTS.base.md`, CI and cost: before a push, know it starts CI and batch related changes into one PR; prefer one combined PR; state a step's cost first; on a failure reproduce only that check locally, then "Re-run failed jobs", never a whole-workflow re-run; shard and skip expensive suites. Merge rules: the opt-in above, and merge tooling waits for every required check.
  - `AGENTS.base.md`, new section "Apps and screens", with details in the new [docs/app-ui.md](docs/app-ui.md): provider-styled sign-in buttons in the theme's light or dark variant; native capabilities behind an app-config switch plus a config plugin that strips the entitlement when off; extra room beyond the safe-area inset on list and form screens (full-bleed screens keep their layout); one control per action; top-anchored screens on large windows; local screenshots at phone, smallest and desktop sizes in every theme before a UI push.
  - Docs: a ruleset that requires branches to be up to date re-runs CI on every open PR after each merge; a merge queue or turning it off is cheaper, and the owner chooses.
- Independent review, architecture check (owner 2026-12-05): for a repository in the scope list, the reviewer's prompt gets one more section. An architecture or design change (a new service or component, a data flow, an authentication or trust boundary, storage, an external dependency, deploy topology) with no new or updated decision record in the same pull request is one **major** finding, which blocks; no such change means no finding. No extra model call. The bundled default, `.github/actions/independent-review/arch-scope.json`, lists only this project's public repositories, so nothing private is named or fetched at run time; the new optional action input `arch-scope` (`REVIEW_ARCH_SCOPE`, newline- or comma-separated `owner/name`, or `none`) replaces it, and a private repository passes its own list there. A bad value or an unreadable bundle fails the run. **Behaviour change:** callers whose repository is in the effective list (the bundled default, or what they pass) get the check once they pin this commit; `arch-scope: none` turns it off.
- Independent review: new optional action input `followup-on-merged` (default `"0"`). With `"1"`, a review that FAILs on a pull request already merged by the time it finishes (for example one the owner merged past review with a ruleset bypass) opens one `override-followup` issue naming the PR, its head sha and the run. It never changes the review result; a BLOCKED run (vendor limit) opens nothing.
- Independent review, minor findings no longer block (owner decision 2026-12-03): new action input `block-on` (`REVIEW_BLOCK_ON`), `major` (default) or `any`. With `major`, a negative verdict (`REQUEST CHANGES` / `FAIL`) whose findings are all rated minor counts as a pass: exit 0, the GOV-06 sign-offs say `Review-verdict: APPROVE` / `Test-verdict: PASS` for the exact head, and the minors stay listed in the comment under "Minor findings, follow up, not blocking". A blocker or major finding, a missing or malformed verdict, a negative verdict with no rated finding or with an unrated finding line, and any reviewer or tester error (an incomplete reply, a crash) still fail; a vendor limit is still BLOCKED (exit 3) with no sign-off. The owner-only override is unchanged. `any` keeps the earlier rule. **Behaviour change:** callers that pin the new commit get `major` unless they pass `block-on: any`. An unknown value fails the run. The shadow trial's `blocked` follows the same rule.
- Independent review, override: `review-override` now needs an unedited PR comment by a trusted person (`OWNER`/`MEMBER`/`COLLABORATOR` user account, never an app or bot; edit state read from GitHub's GraphQL edit record) whose first line is `Override reason: <full 40-character head sha> <why>` (a dedicated comment; nothing later in a comment counts). This makes PRs opened by a bot (such as the harness GitHub App, `author_association` `NONE`) overridable by the owner, where the override was silently ignored before, while the bot can never override itself. **Breaking:** the PR-description line no longer counts (any write-capable account, a bot included, can edit a description); post the line as a comment instead. A re-run of a push's run no longer removes the `review-override` label (only the push's first run does).
- `AGENTS.base.md`: one rule that review runs in CI where a repository can (the `independent-review` workflow, required next to the CI gate), with a manual lane sign-off only before the workflow is installed or where it cannot run at all, never in place of a failed or blocked required review.

## v0.5.0

- Independent review: the pull request's head is read again after the file listing and right before anything is posted or signed; if it moved, the run stops with exit 4 and posts nothing, so a verdict always covers exactly the commit it names.
The memory link is now optional and described by a contract, and routing changes are fingerprinted and logged.

**Contract change:** harness_rules 1.0 introduced (`contracts.json`).

### Added
- `contracts.json` at the repo root, with `harness_rules` set to `1.0`.
- `tools/agents-config`: reader and validator for a project's `agents.yml` (`check` and `show`). `memory_rules` counts as false when `harness.use_ours` is false, and `memory.store` (as `owner/name`) is required when memory rules are on.
- `docs/owner-memory-contract.md`: the harness half of the memory interface (the `agents.yml` keys, the three choices, bring-your-own store, the merge rule, handoff flush and verify, contract versions and how dependents are notified).
- `tools/memory-flush-check`: before a handoff, sorts local notes into covered or missing by running the search command declared in the store's `memory-store.yml` (a missing or invalid file is an error, with no fallback), and prints only counts, line numbers and subject keys.
- `tools/routing`: `fingerprint` (a 12-character routing revision), `ledger check` and `ledger add` (a JSONL ledger of routing changes, with the path from `--ledger`, `$HARNESS_ROUTING_LEDGER` or the config key `routing_ledger`).
- `tools/arch-doc`: generic architecture-spec tool (D2 sketch diagrams to sanitised SVG, fact drift checks, internal and public builds, privacy lint). Runs against the consuming repo root (`$ARCH_DOC_ROOT` or the current git top level), so it can be used from a pinned `.kit/harness` checkout; the spec and data stay in the consuming repo.
- `.github/actions/independent-review` and `.github/scripts/{independent_review,review_shadow}.py`: the cross-vendor PR review action (OpenAI reviews, Gemini tests; no fallback vendor: a missing key or a limit is a BLOCKED failure). The 1Password references are inputs (`op-openai-ref`, `op-gemini-ref`), and the generated-data and never-send path lists come from the caller (`summary-globs`, `never-send-globs`); the shadow trial has no default end date.
- `tools/independent-review`: the local review runner (`run.sh`), the model-trial scripts and their README. The vault and item names come only from the environment (`REVIEW_OP_VAULT`, `REVIEW_OP_ITEM_*`); there are no defaults.
- `tools/gh-app-token`: GitHub App private key to 1-hour installation token helper (`print`, `exec`, `check`). `owner` and `repo` come from the config file or flags; there is no default.
- `tools/routing`: layered routing rules (kit defaults + local overrides + temporary overrides with an expiry date or until revoked), with a vendor rule check.

### Changed
- `scripts/kit_check.py` is choice-aware. When `agents.yml` exists it requires `.kit/harness` only when `harness.use_ours` is true, `.kit/template` only when `template.use_ours` is true, and `.kit/memory` only when `memory.use_our_kit` is true. It fails when a present kit's contract major differs from the one the project declares, prints a `::warning::` line when the provider's minor is newer than `contract_minor_seen`, and fails when `.copier-answers.yml` disagrees with `agents.yml`. It never prints the memory store name. Without `agents.yml` it behaves as before.
- `AGENTS.base.md` states that the safety core is unconditional and marks the memory rules as conditional on `harness.memory_rules`. Handoff and the wind-down definition of done now call `tools/memory-flush-check` and require missing to be zero.
- `tools/routing`: an expired temporary override now fails `check`, `show` and `fingerprint` instead of being ignored, so routing never changes silently by date. `expires: null` still means until revoked, and `overrides` still lists every entry.
- README: submodules are added with `git submodule add -b stable` and then a tag checkout, and Dependabot bumps them when a release lands.
- `.github/workflows/project-ci.yml` has no off-switches. The `require_kit` and `model_guard` inputs are removed: the kit check, a gitleaks secret scan (pinned version, checksum verified, full history) and the model guard always run. A missing `model_guard.py` is an error when `.kit/template` is pinned instead of a silent skip, and the usage comment now names `@v0.5.0`. The README states the exact required status name: `ci / ci-ok` when the caller job is named `ci`, and the plain `ci-ok` for a project that does not use this harness.
- `tools/routing`: a temporary override whose `since` date is in the future is now an error in `check`, `show`, `fingerprint` and `ledger`, with a message to commit it on the day it should take effect. Routing never changes by date, so the fingerprint changes only in the commit that adds or removes an override. `overrides` still lists future entries.
- Review action and `tools/independent-review`: nothing switches vendor any more. A missing or empty vendor key, or the builder's own company holding a lane, ends the run with exit 3 (BLOCKED) before any model call, with one stderr line per problem. A vendor limit (quota, credit or rate limit) mid-run stops the run with exit 3 and the line `LIMIT: <vendor> <role> <kind> — BLOCKED, nothing switched to another vendor`; a re-run after the limit clears resumes the missing parts on the same two vendors. `REVIEW_ORDER` only assigns the two roles. `run.sh` no longer reads an optional key quietly: a failed read stops the script.
- Budgets are judgment calls, not hard stops. `docs/cost.md`, `AGENTS.base.md` and `examples/routing.example.yaml` now say that agents report spend near or over a ceiling and use judgment; the example `budget.on_cap` is `report_and_use_judgment` (was `stop_and_report`).
- `tools/arch-doc`: the schedule kind for jobs that run natively in the model provider's own scheduler is now named `provider-native` in the code comments and tests (the kinds come from the consuming repo's data file). The privacy-lint test fixture and the independent-review docs-only-effort wording use generic names.
- `docs/owner-memory-contract.md` links the kit's contract-test workflow at the `v1.1.0` tag and shows its `uses:` line, instead of `blob/main`.

### Removed
- The xAI path in the review action and script: the `op-xai-ref` input and its 1Password step, `XAI_API_KEY`, `REVIEW_XAI_MODEL`, `REVIEW_XAI_MAX_OUTPUT_TOKENS`, `REVIEW_XAI_PRICES`, `REVIEW_OP_ITEM_XAI` (setting it now fails `run.sh` with exit 2), and the vendor order, switching, start notes and shared-vendor fallback text.
- The `require_kit` and `model_guard` inputs of `project-ci.yml`.

### Migration notes for consumers
- Add an `agents.yml` file at the project root (new projects get it from `agent-project-template`). Without it, `kit_check.py` keeps the old behaviour and requires `.kit/harness` and `.kit/template`.
- Re-add the submodules on the stable branch: `git submodule add -b stable https://github.com/warpz0ne/agent-harness .kit/harness`, then `git -C .kit/harness checkout v0.5.0`. For an existing submodule, set `branch = stable` in `.gitmodules` and check out the tag.
- Overlays that use `tools/routing`: remove or extend any expired temporary override (it now fails closed), choose a ledger path, and record the current revision with `routing.py ledger add --source initial --ref REF --reason "..."`. From then on, add a ledger row in the same commit as any routing change, and run `routing.py ledger check` in CI.
- Point CI at `uses: warpz0ne/agent-harness/.github/workflows/project-ci.yml@v0.5.0`.

### Migration notes for callers of the review action
- **Contract change:** none (`contracts.json` is unchanged). This release is still breaking for callers of the three items below.
- Stop passing `op-xai-ref` (and `REVIEW_OP_ITEM_XAI` to `run.sh`); there is no xAI path. Expect exit 3 where a run used to switch vendor: fix the key or the builder setting, or wait for the limit to clear. A caller whose `builder-vendor` is `openai` or `google` now gets BLOCKED, because that company holds a lane.
- Stop passing `require_kit` and `model_guard` to `project-ci.yml`. Release blocker for this repository: the upstream SHA-256 of the gitleaks archive in `project-ci.yml` (`GITLEAKS_SHA256`) is empty and must be filled in before the release is tagged; until then the secret scan step fails the job on purpose.
- Overlays: remove any temporary override with a future `since` and commit it on the day it should apply; rename the old orchestrator-specific schedule kind to `provider-native` in the data file that `tools/arch-doc` reads; set `budget.on_cap` to `report_and_use_judgment`.
- The vault references are inputs now (`op-openai-ref`, `op-gemini-ref`), and per-repo path tables are inputs (`summary-globs`, `never-send-globs`; an invalid never-send entry fails the run). `shadow-until` has no default: a caller that runs the shadow must pass its end date.

## v0.4.0
**BREAKING: the kit is split into three public repos, consumed by reference with no overlays.**

### Changed
- The project template moved to agent-project-template v1.0.0 (`warpz0ne/agent-project-template`), and the personal memory framework to personal-memory-kit v1.0.0 (`warpz0ne/personal-memory-kit`). Both carry their public history.
- The harness now lives at the repo root (was `harness/`).
- The repo is renamed from `personal-agent-harness` to `agent-harness`. Tags and history carry over.
- The `AGENTS.local.md` / `*.local.md` overlay convention is gone. `AGENTS.base.md` is loaded first, then the project's `AGENTS.md`. Local settings (`routing.yaml`, `$HARNESS_CONFIG`) live in the consuming repo, never inside `.kit/`.
- `close-outside-prs.yml` exempts the owner's bot.

### Removed
- Upstream vendoring and drift machinery: `tools/upstream/`, `UPSTREAM-MANIFEST.json`, `upstream-drift.yml`, the root `copier.yml`. Projects pinned to older tags keep working.

### Added
- Reusable workflow `.github/workflows/project-ci.yml` (one job, `ci-ok`): checks the kit submodules, then runs the caller's lint and test commands.
- `scripts/kit_check.py`: fails if `.kit/harness` or `.kit/template` is missing or empty, and prints the checked-out versions.

### Migration notes for consumers
- Add the harness as a submodule: `git submodule add https://github.com/warpz0ne/agent-harness .kit/harness && git -C .kit/harness checkout v0.4.0`. New projects get it through `agent-project-template`.
- Replace vendored copies, `.upstream.json` and the drift check with the submodule; delete them.
- Move anything from `AGENTS.local.md` or other `*.local.*` files into your project's `AGENTS.md` or your own config, outside `.kit/`.
- Point CI at `uses: warpz0ne/agent-harness/.github/workflows/project-ci.yml@v0.4.0` and require the single `ci-ok` status.
- Use the new repo URL (`warpz0ne/agent-harness`); GitHub redirects the old name. Use the two new repos for the template and memory kit.

## v0.3.5
Documentation patch. No code, schema, data-layer or workflow behaviour changes (the one workflow edit is the example pin in a comment).

### Added
- `harness/docs/wind-down-definition-of-done.md`: a generic Definition of Done for a handoff or project wind-down. Nine items, each with a line saying how to verify it; a project is closed only when every item is verified. Listed in the `harness/README.md` table.
- Copier commands and the reusable-workflow examples in the READMEs pin v0.3.5.

<!-- arch-impact:start (generated by the publisher from the release diff; do not edit) -->
### Architecture impact

Material paths changed from v0.3.4 to v0.3.5 (framework, rules and AGENTS files, schedules and orchestrator, routing, privacy gate, workflows):

- **workflows** (1): modified `.github/workflows/upstream-drift.yml`
<!-- arch-impact:end -->

## v0.3.4
Kit fix for `tools/upstream`: a symbolic link on a folder above a pinned file. No framework, schema or data-layer changes.

### Kit fixes
- `tools/upstream/update.py` (update plan): the check for upstream files a release no longer ships used to read a symbolic link or non-directory on a folder above the file as "not there", so the file could be left in place, outside the removal and unchecked. It now walks the path one folder at a time without following links (`lexists_nofollow(..., strict=True)`); a link or non-directory on the path stops the update with an error, and nothing is changed. Only a folder that is really missing means the file is gone.
- `tools/upstream/upstream.py` `sha256_file`: every folder on the path is opened without following a link (from `root` when given, else from `/`), not only the file itself.
- `tools/upstream/tests/test_upstream.py` (shipped with the project-template kind): tests for a linked folder above a file being removed (the update and the plan step) and above a hashed file; the Copier round-trip test copies only the kit's own tool files into its fake repo, so a consumer's own `post-update` hook never runs inside the test.
- Copier commands and the reusable-workflow examples in the READMEs pin v0.3.4.

<!-- arch-impact:start (generated by the publisher from the release diff; do not edit) -->
### Architecture impact

Material paths changed from v0.3.3 to v0.3.4 (framework, rules and AGENTS files, schedules and orchestrator, routing, privacy gate, workflows):

- **workflows** (1): modified `.github/workflows/upstream-drift.yml`
<!-- arch-impact:end -->

## v0.3.3
Documentation and release-process patch. No code, schema or data-layer changes.

### Stable field name
- `memory_class` (`episodic` | `semantic` | `rule`, added in v0.3.0) is the permanent name of the field: stable since v0.3.0 and will not be renamed. Stated in `personal-memory/framework/SCHEMA.md` (field table and Memory class section), `framework/HARNESS_CONTRACT.md` (schema version) and `personal-memory/README.md`. Its values stay; a new value would only be added.

### Release process
- Releases now land on `main` through a pull request whose required checks (`scrub`, `tests`) pass on the exact release commit before it is merged; the tag points at the merge commit, whose tree is the reviewed tree. v0.2.0 to v0.3.2 were pushed to `main` directly, before those checks ran; those tags are unchanged.
- Copier commands and the reusable-workflow examples in the READMEs pin v0.3.3.

<!-- arch-impact:start (generated by the publisher from the release diff; do not edit) -->
### Architecture impact

Material paths changed from v0.3.2 to v0.3.3 (framework, rules and AGENTS files, schedules and orchestrator, routing, privacy gate, workflows):

- **workflows** (1): modified `.github/workflows/upstream-drift.yml`
- **framework** (2): modified `personal-memory/framework/HARNESS_CONTRACT.md`; modified `personal-memory/framework/SCHEMA.md`
<!-- arch-impact:end -->

## v0.3.2
Kit hardening patch for `tools/upstream`, from an independent review of a consumer's upgrade, plus SHA pins in two personal-memory workflow templates. No data-layer, schema or rule changes.

### Kit fixes
- `tools/upstream/update.py` `stage_pinned`: every pinned file, `.upstream.json`, `.upstream-manifest.json` and the Copier answers file must be a regular file reached without links (lstat/`S_ISREG`, path walked with `O_NOFOLLOW`) holding the exact bytes the update decided on, before staging; after `git add -f`, each index entry must be one stage-0 entry with mode 100644 or 100755 (never 120000 or a gitlink) whose blob id equals `git hash-object --no-filters` of those bytes. A `post-update` hook can no longer swap a pinned file for a symbolic link, or edit one, and still get a commit.
- `tools/upstream` (`update.py`, `drift_check.py`, `upstream.py`): no check follows a symbolic link and no check is separated from its use. One shared reader (`read_regular`: lstat, `O_NOFOLLOW|O_NONBLOCK` open through each folder, fstat must be the same regular file) and writer (`write_regular`) replace every `isfile`/`exists` + `open` pair: the update plan, the journal, release and render reads, the pin and manifest copy, exception and conflict-marker checks, the vendored and Copier drift checks (whose temporary copy no longer uses `shutil.copy2`), and `write_pin`. A FIFO or device at a pinned path is refused instead of blocking. The Copier answers file is read once and that reading is checked, rendered and written back. The `post-update` hook must be a regular file (a link there is refused, never run) and runs from the descriptor that was checked (`/dev/fd/N`; `$UPSTREAM_HOOK` names its path), so swapping the path afterwards changes nothing. Empty-folder cleanup after a removal or a rollback inspects and removes folders only through no-follow descriptors. A file with other hard links is replaced, never written through.
- `tools/upstream/tests/test_upstream.py` (shipped with the project-template kind): tests for each case above.
- personal-memory workflow templates `memeval.yml` and `stale-report.yml`: `actions/checkout` pinned to the v4.2.2 commit SHA. The framework's identifier scan (framework guard test and `export_framework.py`) treated that commit id as a possible private identifier, so `privacy_tokens.mask_action_pins` masks it, for the identifier scan only (private names, dates and amounts are always scanned in the original text), on lines of exactly the form `uses: owner/repo@<40-hex>` (optional `# comment`) in `templates/workflows/*.yml`; a 40-hex value anywhere else, or in any other form, is still a hit (tests cover both).
- Copier commands and the reusable-workflow examples in the READMEs pin v0.3.2.

<!-- arch-impact:start (generated by the publisher from the release diff; do not edit) -->
### Architecture impact

Material paths changed from v0.3.1 to v0.3.2 (framework, rules and AGENTS files, schedules and orchestrator, routing, privacy gate, workflows):

- **privacy gate** (1): modified `personal-memory/framework/tools/privacy_tokens.py`
- **workflows** (1): modified `.github/workflows/upstream-drift.yml`
- **framework** (5): modified `personal-memory/framework/templates/workflows/memeval.yml`; modified `personal-memory/framework/templates/workflows/stale-report.yml`; modified `personal-memory/framework/tests/test_export.py`; modified `personal-memory/framework/tests/test_framework_guard.py`; modified `personal-memory/framework/tools/export_framework.py`
<!-- arch-impact:end -->

## v0.3.1
Kit hardening patch: five fixes from an independent review of the project-template and `tools/upstream` kits. No framework or data-layer changes.

### Kit fixes
- project-template `tools/deploy`: a migration now also requires the migrations folder to exist (not the checkout's root) and the folder and every `.sql` file in it, by their real paths, to be tracked and committed at `HEAD` (`git ls-files --error-unmatch`, `git diff --quiet HEAD`, both with literal pathspecs so a file named with glob characters never matches a different tracked file); otherwise it is refused (94). An ignored or untracked file, such as one the install put under `node_modules/`, can no longer reach `wrangler d1 migrations apply`.
- project-template `tools/model-guard`: the skip config (`--config`, `$MODEL_GUARD_CONFIG` or `./.model-guard.json`) is read through no-follow descriptors like every scanned file; a config that is a symbolic link, sits under one, or has a `..` segment exits 2 instead of being followed.
- `tools/upstream/update.py`: every pinned file, `.upstream.json`, `.upstream-manifest.json` and the Copier answers file are staged with `git add -f` (literal paths) and checked to be tracked with the bytes on disk before the commit, so a pin can never list an ignored, untracked or missing file; any miss fails the update and restores everything.
- `tools/upstream/tests/test_upstream.py` (shipped with the project-template kind): hermetic. The fake consumer gets only the kit's own tool files, never the consuming repo's `post-update` hook or other overlay files.
- `tools/upstream/workflows/upstream-upgrade.yml`: every job's `GITHUB_TOKEN` has `contents: read` (the `open-pr` job had none, which broke checkout in private repos), and every action is pinned to a full commit SHA (`checkout` v4.2.2, `upload-artifact` v4.6.2, `download-artifact` v4.3.0, `create-github-app-token` v1.12.0).
- Copier commands and the reusable-workflow examples in the READMEs pin v0.3.1.

<!-- arch-impact:start (generated by the publisher from the release diff; do not edit) -->
### Architecture impact

Material paths changed from v0.3.0 to v0.3.1 (framework, rules and AGENTS files, schedules and orchestrator, routing, privacy gate, workflows):

- **workflows** (2): modified `.github/workflows/upstream-drift.yml`; modified `tools/upstream/workflows/upstream-upgrade.yml`
<!-- arch-impact:end -->

## v0.3.0
Memory upgrades (valid time, supersession, confidence, search, eval) and settings that let a consumer keep its local values and notes in an overlay instead of editing upstream files.

### personal-memory (framework; all changes additive and backward compatible)

#### Added
- **Valid time on facts.** Optional `valid_from` / `valid_to` (YYYY, YYYY-MM or YYYY-MM-DD; `valid_to` exclusive) and `observed_at`. `factcheck.holds_at()` is the shared "was it true on day X" test.
- **Supersession that closes, never deletes.** `memlib.supersede()` and `memlib.py supersede <old> <new>`: the old record becomes `superseded`, gets `superseded_by`, and its `valid_to` is closed at the new record's `valid_from` (or its `date`). Intake candidates may carry `supersedes: <pm-id>`; `merge(..., supersedes=)` then takes over the `subject_key` without a conflict.
- **Confidence and freshness on facts.** Optional `confidence` (the graph's enum; `inferred` needs `gap`), `review_by` (or null + `review_never_reason`) and `gap`.
- **Tier backfill.** `tools/backfill.py tier` proposes tiers for untiered facts (heuristics in `tools/classify.py`, fail-safe toward higher tiers); writes only with `--apply`, line-preserving; skips proposals that would make a record invalid.
- **Weekly stale report.** `tools/stale_report.py` writes `data/reports/STALE.md` (ids and counts only): past `review_by`, past the age limit for the memory class (`stale_after_days`, default 365), live facts whose `valid_to` has passed, graph records past `review_by`, untiered count. Workflow template `templates/workflows/stale-report.yml`.
- **Sensitive-category policy.** `docs/SENSITIVE-CATEGORIES.md`, template `templates/data/SENSITIVE_POLICY.json` (health, children, finances, estate, beliefs, location: extracted, tier, readers, expiry, proactive_use) and validator `tools/sensitive_policy.py check|show`, which enforces framework floors (estate never extracted; health and children tier 3, index-only at most; no proactive use at tier 3). Missing file = note, exit 0.
- **Memory class.** Optional `memory_class` (`episodic` | `semantic` | `rule`) with read-time defaults from `tools/classify.py`; `backfill.py class` proposes values. No data moves. (Named `memory_class` because `kind` is already a required field with other values.)
- **Search layer.** `tools/search.py query|build|status`: a derived SQLite FTS5 index (stdlib only) at `.memory-index/search.sqlite`, self-ignoring and in `.gitignore`, auto-rebuilt on any change to the fact store or edges. Honours valid time (`--as-of`), hides superseded facts outside their window and returns the replacement instead, never indexes tombstoned or revoked records, `--max-tier` (untiered = tier 3), `--category`, `--class`, `--entity [--expand]` through graph edges, flags for conflict-pending, non-authoritative, past review_by. Optional local embeddings hook (off by default, no network), fused by reciprocal rank fusion. `docs/SEARCH.md`.
- **Memory eval harness.** `tools/memeval.py`: questions from the data layer (`files.eval_questions`, default `eval/QUESTIONS.jsonl`); categories single-fact, temporal, multi-hop, superseded, should-refuse; metrics recall, hit rate, stale-answer rate, leak count; thresholds; in-memory index (writes nothing). Ten synthetic example questions plus their invented fact store in `templates/eval/`; CI job template `templates/workflows/memeval.yml`; `docs/MEMEVAL.md`.

#### Changed
- `SCHEMA.md`: new optional fields, Valid time and Memory class sections, supersession rule. `HARNESS_CONTRACT.md`: commands 6-8, invariants I8 (index never committed, dead records never indexed) and I9 (supersession closes, never deletes), schema_version 1.0 -> 1.1.
- `config.py` defaults and both config files: `files.sensitive_policy`, `files.eval_questions`, `search_index`, `search.embeddings`, `stale_after_days`.
- `AGENTS.md` / `AGENTS-BASE.md` load order: look facts up through search instead of loading the store whole.
- CI: the root workflow's personal-memory job adds a sensitive-policy check and `memeval.py --max-leaks 0` (both pass with a note until the data files exist).
- `test_templates.py`: maps `SENSITIVE_POLICY.json`; ignores the owner's private `eval/` directory.

#### Not included
- No per-agent scoped access. No review panel.
- `framework/README.md`: the export scan is a net, not a proof; a person reviews the export before it is shared.
- `tools/safefs.py` (new): no-follow, descriptor-based (openat-style) reads and writes. The search index is built in memory and read and written only through no-follow descriptors held on its folder; `search_index` must be `<folder>/<name>.sqlite` in a folder dedicated to the index (only the index and its own `.gitignore`), never a file at the root, a `.git*` path, or a folder shared with the data directory. The stale report is written the same way, and only when the data directory is inside the repository. The search tier ceiling now applies to the matching record before supersession is followed, so a record above the ceiling never routes to its replacement or appears in a flag.

### Overlay settings (project-template and harness)
- project-template `tools/model-guard`: local skips for folders as well as files. `MODEL_GUARD_SKIP_DIRS` (new) and `MODEL_GUARD_SKIP_FILES`, comma-separated, or a JSON config file (`{"skip_dirs": [...], "skip_files": [...]}`) at `--config FILE`, `$MODEL_GUARD_CONFIG` or `./.model-guard.json`. A name matches anywhere, an entry with `/` matches one path; a missing or malformed config exits 2 without repeating its values. Ships with no local names.
- harness `tools/runstatus` and `tools/ledger-guard`: every default can come from a shared harness config file (`$HARNESS_CONFIG`, else `~/.harness/config.json`; keys `runs_dir`, `ledger`, `tz`, `tz_label`, `ledger_guard_state`); environment variables still win. runstatus gains `HARNESS_TZ_LABEL` / `tz_label` for the label printed after times. A malformed config is ignored with one warning.
- harness `AGENTS.base.md`: load `AGENTS.local.md` (the installation's own additions, never shipped or replaced by an update) right after the rulebook. `README.md` documents the overlay files (`AGENTS.local.md`, `README.local.md`, `<name>.local.md` notes, live `routing.yaml` or `$HARNESS_ROUTING`) and the config keys; `examples/routing.example.yaml` says where live rules go.
- `tools/upstream`: a release never ships a `*.local.*` file (the manifest build refuses one), so overlay files never collide with an update.
- Copier commands in the READMEs pin v0.3.0.

### Orchestrator lease (harness)
- `docs/orchestrator-lease.md` (new) and a line in `AGENTS.base.md`: the holder renews the lease by heartbeat until the owner calls a handoff; handoff or takeover only on the owner's explicit word; no admin or forced takeover on a missing-holder or stale-job alert (alert the owner); handoff runbook: flush memory to the personal memory store, verify (covered, superseded or missing; missing must be empty), then wipe the outgoing orchestrator's local memory.

### Kit fixes (from a consuming repo's independent review)
- project-template `tools/deploy`: `--emergency-rollback` now accepts only `wrangler rollback <version>` plus `--message TEXT`, `--name WORKER` and `--yes`/`-y`, each at most once; `--config`, `--env` and every other flag are refused (77), and so is a set `CLOUDFLARE_ENV` (88), as for deploys.
- project-template `tools/model-guard`: symbolic links (files or folders, including a linked folder anywhere on a path named on the command line, top-level folder included) are never followed or read; folders are walked and files read through no-follow descriptors, and a named path with a `..` segment is refused.
- project-template `.github/workflows/model-guard.yml`: `actions/checkout` pinned to the v4.2.2 commit SHA.
- `tools/upstream/update.py`: every write, delete and restore of an update walks the path from the repository root with `O_NOFOLLOW`, so a symbolic link that appears after the plan's path check is refused instead of written through.
- `tools/upstream`: optional `overlay` list in `.upstream.json` (or `update.sh ... --overlay PATH`): release paths the consumer owns (its own `AGENTS.md`, `CLAUDE.md`, `docs/STATUS.md`, `AGENTS.base.md`, `README.md`, ...). Updates never write or remove them, the drift check skips them, and they need no expiring exception.
- The project-template kind now ships `tools/upstream/tests/test_upstream.py` (pytest), so every consuming repo tests its own copy of the update and drift tools.

<!-- arch-impact:start (generated by the publisher from the release diff; do not edit) -->
### Architecture impact

Material paths changed from v0.2.0 to v0.3.0 (framework, rules and AGENTS files, schedules and orchestrator, routing, privacy gate, workflows):

- **schedules and orchestrator** (1): added `harness/docs/orchestrator-lease.md`
- **routing** (1): modified `harness/examples/routing.example.yaml`
- **rules and AGENTS files** (3): modified `harness/AGENTS.base.md`; modified `personal-memory/AGENTS.md`; modified `personal-memory/framework/AGENTS-BASE.md`
- **workflows** (4): modified `.github/workflows/ci.yml`; modified `.github/workflows/upstream-drift.yml`; modified `project-template/.github/workflows/model-guard.yml`; modified `project-template/template/.github/workflows/model-guard.yml`
- **framework** (33): added `personal-memory/framework/.gitignore`; modified `personal-memory/framework/HARNESS_CONTRACT.md`; modified `personal-memory/framework/README.md`; modified `personal-memory/framework/SCHEMA.md`; modified `personal-memory/framework/docs/EXTRACTION-SPEC.md`; added `personal-memory/framework/docs/MEMEVAL.md`; added `personal-memory/framework/docs/SEARCH.md`; added `personal-memory/framework/docs/SENSITIVE-CATEGORIES.md`; added `personal-memory/framework/templates/data/SENSITIVE_POLICY.json`; modified `personal-memory/framework/templates/data/reports/README.md`; added `personal-memory/framework/templates/eval/FACTS.example.jsonl`; added `personal-memory/framework/templates/eval/QUESTIONS.example.jsonl`; modified `personal-memory/framework/templates/memory.config.example.json`; added `personal-memory/framework/templates/workflows/memeval.yml`; added `personal-memory/framework/templates/workflows/stale-report.yml`; added `personal-memory/framework/tests/test_classify.py`; added `personal-memory/framework/tests/test_freshness.py`; added `personal-memory/framework/tests/test_memeval.py`; added `personal-memory/framework/tests/test_search.py`; added `personal-memory/framework/tests/test_sensitive_policy.py`; modified `personal-memory/framework/tests/test_templates.py`; added `personal-memory/framework/tests/test_validtime.py`; added `personal-memory/framework/tools/backfill.py`; added `personal-memory/framework/tools/classify.py`; modified `personal-memory/framework/tools/config.py`; modified `personal-memory/framework/tools/factcheck.py`; modified `personal-memory/framework/tools/intake.py`; added `personal-memory/framework/tools/memeval.py`; modified `personal-memory/framework/tools/memlib.py`; added `personal-memory/framework/tools/safefs.py`; added `personal-memory/framework/tools/search.py`; added `personal-memory/framework/tools/sensitive_policy.py`; added `personal-memory/framework/tools/stale_report.py`
<!-- arch-impact:end -->

## v0.2.0
Adoption tooling: consume this kit by tag and keep your private parts as an overlay.
- `UPSTREAM-MANIFEST.json` (new, at the root of every release): SHA-256 of every upstream-owned file per kind, at the path a consumer keeps it (personal-memory: `framework/**`; project-template: `template/**`, `tools/**`; harness: its files at their own paths). Generated and checked by `tools/upstream/manifest.py`.
- `tools/upstream/update.sh vX.Y.Z` (copy `tools/upstream/` into your repo's overlay): clean tree required, works on branch `upstream/vX.Y.Z`, verifies the tag's commit and re-derives the manifest from the tagged files, vendors files byte for byte or runs `python3 -m copier recopy --vcs-ref`, rewrites `.upstream.json` (`repo`, `tag`, `commit`, `manifest_sha256`, `paths`, `exceptions`), runs your `tools/upstream/post-update` hook, all or nothing (paths confined to the repo, no symbolic links followed, every touched file journaled, Copier rendered from the verified snapshot). First adoption: `--init KIND`. v0.1.0 has no manifest, so the first pinnable release is v0.2.0.
- `tools/upstream/drift_check.py` and the reusable workflow `.github/workflows/upstream-drift.yml`: vendored files byte-equal to the pinned manifest, Copier files equal to a fresh recopy (`git diff --exit-code`), `.rej` files, conflict markers and expired exceptions fail; `--verify-remote` catches a moved tag.
- Emergency fixes: scoped exceptions in `.upstream.json` (`path`, `sha256`, `expires` in UTC, `reason`); kept across updates until upstream carries the fix or they expire.
- `tools/upstream/workflows/upstream-upgrade.yml` (template): weekly on Mondays and on demand; picks the highest stable tag, does nothing if it equals the pin or the open upgrade PR, else opens one draft PR "upgrade to vX.Y.Z" with a GitHub App token (`ARCH_REFRESH_APP_ID`, `ARCH_REFRESH_APP_PRIVATE_KEY`); the update and tests run in a job with no secrets; conflicts get the `needs-conflict-resolution` label and fail CI.
- Every release entry now carries a generated Architecture impact section.
- personal-memory: the export test runs in a copy that is not a git checkout; the subdirectory workflow that never ran in this repo is removed and its export check now runs in the root CI (a repo created with `kind=personal-memory` no longer gets `.github/workflows/ci.yml`; copy the steps from this repo's CI if you want them).

<!-- arch-impact:start (generated by the publisher from the release diff; do not edit) -->
### Architecture impact

Material paths changed from v0.1.0 to v0.2.0 (framework, rules and AGENTS files, schedules and orchestrator, routing, privacy gate, workflows):

- **rules and AGENTS files** (1): modified `AGENTS.md`
- **workflows** (4): modified `.github/workflows/ci.yml`; added `.github/workflows/upstream-drift.yml`; removed `personal-memory/.github/workflows/ci.yml`; added `tools/upstream/workflows/upstream-upgrade.yml`
- **framework** (1): modified `personal-memory/framework/tests/test_export.py`
<!-- arch-impact:end -->

## v0.1.0
- personal-memory: framework (schema, intake, merge, takeout, triage, privacy gate, graph checks, 258 tests) with a synthetic example data set; guidance on what to capture and what never to capture.
- project-template: Copier template with the harness rules, agent entry files (AGENTS.md, CLAUDE.md, Gemini settings), setup skill, guarded deploy and model-guard tools.
- harness: provider-neutral rulebook (orchestrator, cross-vendor review, gates, cost), lifecycle, trust and cost docs, adapters for Claude Code, Codex, Gemini CLI and any AGENTS.md agent; runstatus and ledger-guard helpers.
- One root `copier.yml` creates either a project or a personal-memory repo.
