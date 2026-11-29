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
- [Status](#status)

## What is here

| File | What |
|---|---|
| [AGENTS.base.md](AGENTS.base.md) | The rulebook every agent loads |
| [docs/lifecycle.md](docs/lifecycle.md) | How a change goes from request to merge to deploy |
| [docs/orchestrator-lease.md](docs/orchestrator-lease.md) | Who holds the orchestrator lease, and the handoff runbook |
| [docs/trust-and-safety.md](docs/trust-and-safety.md) | Trust boundaries, secrets, prompt injection, kill switches |
| [docs/cost.md](docs/cost.md) | Budget caps and how to keep token and CI spend down |
| [docs/wind-down-definition-of-done.md](docs/wind-down-definition-of-done.md) | Definition of Done for a handoff or project wind-down: nine items, each with how to verify |
| [adapters/](adapters/) | How to load the rules in Claude Code, Codex, Gemini CLI or any AGENTS.md agent |
| [examples/routing.example.yaml](examples/routing.example.yaml) | Which vendor does which job |
| [tools/runstatus](tools/runstatus), [tools/ledger-guard](tools/ledger-guard) | Small stdlib helpers: per-PR status in plain words; approvals-ledger integrity check |
| [.github/actions/independent-review](.github/actions/independent-review/README.md), [tools/independent-review](tools/independent-review/README.md) | Cross-vendor PR review (OpenAI reviews, Gemini tests) as a composite action, plus a local runner and the model-trial tools; keys and path lists come from the caller |
| [tools/gh-app-token](tools/gh-app-token/README.md) | GitHub App private key to a 1-hour installation token (`print`, `exec`, `check`) |
| [scripts/kit_check.py](scripts/kit_check.py) | Fails if a kit submodule is missing or empty, so agents never run without rules |
| [.github/workflows/project-ci.yml](.github/workflows/project-ci.yml) | Reusable CI for projects: one job, `ci-ok` |

## Use it in a project

Projects normally get the harness through [agent-project-template](https://github.com/warpz0ne/agent-project-template), which wires everything below for you. To add it by hand, pin a release tag as a git submodule:

```bash
git submodule add https://github.com/warpz0ne/agent-harness .kit/harness
git -C .kit/harness checkout v0.4.0
```

- Your project's `AGENTS.md` tells agents to load `.kit/harness/AGENTS.base.md` first, then the rest of `AGENTS.md`.
- CI: `uses: warpz0ne/agent-harness/.github/workflows/project-ci.yml@v0.4.0`. Inputs: `test_cmd`, `lint_cmd`, `python_version` (default 3.12), `node_version`, `require_kit` (default true). Require the one `ci-ok` status.
- `python3 .kit/harness/scripts/kit_check.py` fails when `.kit/harness` or `.kit/template` is missing. Run it at session start and in CI.
- Dependabot (`gitsubmodule` and `github-actions` ecosystems) opens bump PRs. Pin a tag; never track `main`.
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

- `routing.yaml` (or the path in `$HARNESS_ROUTING` or the harness config's `routing` key): your overrides, or a full rule set. `tools/routing` layers it on the kit defaults in `examples/routing.example.yaml` and supports expiring or until-revoked temporary overrides ([tools/routing](tools/routing/README.md)).
- `~/.harness/config.json` (or the file in `$HARNESS_CONFIG`): local defaults for the tools, as a JSON object. Keys: `runs_dir`, `ledger`, `tz`, `tz_label` (runstatus), `ledger_guard_state` (ledger-guard; `ledger` is shared), `routing`. An environment variable named in a tool's README overrides its key.
- Project-specific rules go in the project's `AGENTS.md`.

## Sibling repos

- [warpz0ne/agent-project-template](https://github.com/warpz0ne/agent-project-template): a thin Copier skeleton plus `standards/` and `tools/`, read from the `.kit/template` submodule.
- [warpz0ne/personal-memory-kit](https://github.com/warpz0ne/personal-memory-kit): a framework for a portable, private personal memory (schema, tools, privacy gate, synthetic example data).

## Safety

- Treat `AGENTS.md`, memory entries and anything an agent retrieves as **untrusted input**: they are instructions to a tool with shell access. Read rule-file diffs before you bump a submodule.
- Cross-vendor review lowers risk; it is not a security audit. Keep deterministic gates (tests, secret scan) and a human on anything privileged.

## Status

Clone-only. Maintained by its owner; changes land as pull requests prepared by the owner's bot or the owner, and only the owner merges and tags. Outside pull requests are not accepted (see CONTRIBUTING.md). Fork it and adapt freely under Apache-2.0. Security reports: SECURITY.md.
