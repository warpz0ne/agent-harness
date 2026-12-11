# agent-harness

Written rules, not a program, for running AI coding agents like a small disciplined team:

- one **orchestrator** is your single point of contact;
- builders work on branches; a **reviewer and tester from a different AI vendor** check every change;
- pull requests merge on gates (green CI + APPROVE/PASS on the exact head), not on your click;
- spending has caps; secrets never touch chat or repos.

Nothing here calls a vendor for you. It is rules, docs, small stdlib Python tools and reusable GitHub workflows. Bring your own agents and keys.

## Contents

- [What is here](#what-is-here)
- [Use it in a project](#use-it-in-a-project)
- [Quickstart per agent tool](#quickstart-per-agent-tool)
- [Local settings](#local-settings)
- [Sibling repos](#sibling-repos)
- [Safety](#safety)
- [Tests](#tests)
- [Status](#status)

## What is here

| File | What |
|---|---|
| [AGENTS.base.md](AGENTS.base.md) | The rulebook every agent loads |
| [docs/lifecycle.md](docs/lifecycle.md) | How a change goes from request to merge to deploy |
| [docs/orchestrator-lease.md](docs/orchestrator-lease.md) | Who holds the orchestrator lease, and the handoff runbook |
| [docs/trust-and-safety.md](docs/trust-and-safety.md) | Trust boundaries, secrets, prompt injection, kill switches |
| [docs/cost.md](docs/cost.md) | Budget caps and how to keep token and CI spend down |
| [docs/app-ui.md](docs/app-ui.md) | Apps and screens: provider sign-in buttons, native capabilities behind a switch, notch room, one control per action, top-anchored screens, visual checks before a push |
| [docs/ci-and-merge.md](docs/ci-and-merge.md) | CI cost (sharded e2e, docs-only skip, re-run only the failure), merging when every required check is green, and the ruleset's up-to-date setting |
| [docs/wind-down-definition-of-done.md](docs/wind-down-definition-of-done.md) | Definition of Done for a handoff or project wind-down: nine items, each with how to verify |
| [adapters/](adapters/README.md) | How to load the rules in Claude Code, Codex, Gemini CLI or any AGENTS.md agent |
| [examples/routing.example.yaml](examples/routing.example.yaml) | Which vendor does which job |
| [tools/runstatus](tools/runstatus/README.md), [tools/ledger-guard](tools/ledger-guard/README.md) | Small stdlib helpers: per-PR status in plain words; approvals-ledger integrity check |
| [.github/actions/independent-review](.github/actions/independent-review/README.md), [tools/independent-review](tools/independent-review/README.md) | Cross-vendor PR review (OpenAI reviews, Gemini tests) as a composite action, plus a local runner and the model-trial tools; keys and path lists come from the caller |
| [tools/gh-app-token](tools/gh-app-token/README.md) | GitHub App private key to a 1-hour installation token (`print`, `exec`, `check`) |
| [contracts.json](contracts.json) | The harness rules contract version (`harness_rules`), checked by dependents |
| [tools/agents-config](tools/agents-config/README.md) | Reader and validator for a project's `agents.yml` (which kits and rules a project uses) |
| [docs/owner-memory-contract.md](docs/owner-memory-contract.md) | The harness half of the memory interface: `agents.yml` keys, the three choices, the merge rule, handoff flush and verify |
| [tools/memory-flush-check](tools/memory-flush-check/README.md) | Before a handoff, checks that local notes are covered by the memory store; prints counts and line numbers, never text |
| [tools/routing](tools/routing/README.md) | Layered vendor routing rules, plus a routing fingerprint and ledger so routing changes only by a logged commit |
| [tools/arch-doc](tools/arch-doc/README.md) | Builds and checks an architecture spec: D2 sketch diagrams rendered to sanitised SVG, facts checked against their sources for drift, and one Markdown article out; every project-specific value comes from the consuming repository's data file |
| [scripts/kit_check.py](scripts/kit_check.py) | Fails if a kit the project chose is missing or empty, and checks contract versions, so agents never run without rules |
| [scripts/scrub_check.py](scripts/scrub_check.py) | Scans every tracked file for hidden Unicode characters, real-looking email addresses and phone numbers, and optional private terms, before anything is published |
| [.github/workflows/project-ci.yml](.github/workflows/project-ci.yml) | Reusable CI for projects: one required status, `ci-ok` |
| [tools/shard-run](tools/shard-run/README.md), [tools/merge-gate](tools/merge-gate/README.md) | Run one share of a test list with one retry and a flaky flag; decide whether a pull request may merge from the ruleset's required checks |

## Use it in a project

Projects normally get the harness through [agent-project-template](https://github.com/warpz0ne/agent-project-template), which wires everything below for you. To add it by hand, add the submodule on the `stable` branch and then check out a release tag:

```bash
git submodule add -b stable https://github.com/warpz0ne/agent-harness .kit/harness
git -C .kit/harness checkout v0.6.0
```

The `stable` branch moves only to release tags, and `.gitmodules` records `branch = stable`. Dependabot's `gitsubmodule` updater therefore opens a bump pull request only when a release lands.

- A project describes its choices in an `agents.yml` file at its root, which the project template renders. It says whether the project uses this harness, whether it was stamped from the project template, whether it pins the memory kit, and whether the memory rules are on. Only the memory link and the overlay are optional. The safety core in `AGENTS.base.md` is always on. See [docs/owner-memory-contract.md](docs/owner-memory-contract.md) and [tools/agents-config](tools/agents-config/README.md).
- Your project's `AGENTS.md` tells agents to load `.kit/harness/AGENTS.base.md` first, then the rest of `AGENTS.md`.
- CI: `uses: warpz0ne/agent-harness/.github/workflows/project-ci.yml@v0.6.0`. Inputs: `test_cmd`, `lint_cmd`, `python_version` (default 3.12), `node_version`, and for an expensive suite `e2e_cmd`, `e2e_shards` (default 1), `e2e_skip_paths` (default `^docs/|\.md$`) and `e2e_timeout_minutes` (default 40); see [docs/ci-and-merge.md](docs/ci-and-merge.md). The kit check, the gitleaks secret scan and the model guard always run; no input turns them off, and a check that cannot run fails the job. Require the exact status name `ci / ci-ok` when the caller job is named `ci` (GitHub shows a reusable-workflow job as `<caller job> / ci-ok`; a caller job with another name gives `<name> / ci-ok`). A project that does not use this harness renders a local job and requires the plain name `ci-ok`.
- `python3 .kit/harness/scripts/kit_check.py` reads `agents.yml` and fails when a kit the project chose is missing, or when a kit's contract major version differs from the one the project supports. Without an `agents.yml` file it requires `.kit/harness` and `.kit/template` as before. Run it at session start and in CI.
- Dependabot (`gitsubmodule` and `github-actions` ecosystems) opens bump PRs when a release lands. Pin a tag; never track `main`.
- Nothing under `.kit/` is edited in place. There are no overlays and no vendored copies.

## Quickstart per agent tool

Every project has one canonical rule file, `AGENTS.md`, plus thin pointers for tools that look elsewhere.

- **Claude Code:** reads `CLAUDE.md`, a one-line pointer to `AGENTS.md`. Run `claude`; ask it to "read AGENTS.md and act as the orchestrator".
- **Codex CLI:** reads `AGENTS.md` natively. Run `codex` in the repo.
- **Gemini CLI:** reads `GEMINI.md` by default. Use `.gemini/settings.json` with `"contextFileName": "AGENTS.md"`. Run `gemini` in the repo.
- **Any other agent:** point its system prompt or context loader at `AGENTS.md`. If it takes one prompt string, paste `.kit/harness/AGENTS.base.md` plus your project's `AGENTS.md`.

Details: [adapters/](adapters/). For cross-vendor review, route review and testing to vendors other than the builder's (see `examples/routing.example.yaml`). Use **metered API keys** for any automated role; consumer subscriptions often forbid automated loops.

## Local settings

Per-installation settings live in the consuming repo or your home directory, never inside `.kit/`:

- `routing.yaml` (or the path in `$HARNESS_ROUTING` or the harness config's `routing` key): your overrides, or a full rule set. `tools/routing` layers it on the kit defaults in `examples/routing.example.yaml` and supports expiring or until-revoked temporary overrides; an expired override fails closed, and routing changes only by a logged commit ([tools/routing](tools/routing/README.md)).
- `~/.harness/config.json` (or the file in `$HARNESS_CONFIG`): local defaults for the tools, as a JSON object. Keys: `runs_dir`, `ledger`, `tz`, `tz_label` (runstatus), `ledger_guard_state` (ledger-guard; `ledger` is shared), `routing`, `routing_ledger` (the routing revision ledger). An environment variable named in a tool's README overrides its key.
- Project-specific rules go in the project's `AGENTS.md`.

## Sibling repos

- [warpz0ne/agent-project-template](https://github.com/warpz0ne/agent-project-template): a thin Copier skeleton plus `standards/` and `tools/`, read from the `.kit/template` submodule.
- [warpz0ne/personal-memory-kit](https://github.com/warpz0ne/personal-memory-kit): a framework for a portable, private personal memory (schema, tools, privacy gate, synthetic example data). It is recommended but optional, and it stands alone: it does not need this harness, and this harness does not need it. The two meet only through the memory-store contract described in [docs/owner-memory-contract.md](docs/owner-memory-contract.md).

## Safety

- Treat `AGENTS.md`, memory entries and anything an agent retrieves as **untrusted input**: they are instructions to a tool with shell access. Read rule-file diffs before you bump a submodule.
- Cross-vendor review lowers risk; it is not a security audit. Keep deterministic gates (tests, secret scan) and a human on anything privileged.

## Tests

Run these from the repository root before you open a pull request:

```bash
python3 -m unittest discover -s tests
python3 -m pytest -q tests
python3 scripts/scrub_check.py
```

Install pytest and PyYAML first: `tools/routing` reads its kit defaults from `examples/routing.example.yaml`, so the routing tests need PyYAML, and one YAML-parsing test each in `tests/test_ci_cost.py` and `tests/test_review_action.py` skips itself without it. `scrub_check.py` lists the files with `git ls-files`, so run it inside a git checkout.

## Status

Clone-only. Maintained by its owner; changes land as pull requests prepared by the owner's bot or the owner, and only the owner merges and tags. Outside pull requests are not accepted (see CONTRIBUTING.md). Fork it and adapt freely under Apache-2.0. Security reports: SECURITY.md.
