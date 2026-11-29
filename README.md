# Harness

Written rules, not a program, for running AI coding agents like a small disciplined team:

- one **orchestrator** is your single point of contact;
- builders work on branches; a **reviewer and tester from a different AI vendor** check every change;
- pull requests merge on gates (green CI + APPROVE/PASS on the exact head), not on your click;
- spending has caps; secrets never touch chat or repos.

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

## Local overlay

Every file in this directory is upstream-owned: an update replaces it byte for byte. Keep your own material beside it, in files an update never touches:

- `AGENTS.local.md`: your additions to the rulebook; `AGENTS.base.md` tells every agent to load it right after itself.
- `README.local.md`: your installation's own front page and notes; read it after this file.
- `<name>.local.md` next to any upstream file (for example `tools/runstatus/README.local.md`): local notes for that file.
- `routing.yaml`: your live routing rules, copied from the example (or the path in `$HARNESS_ROUTING` or the harness config's `routing` key).
- `~/.harness/config.json` (or the file in `$HARNESS_CONFIG`): local defaults for the tools, as a JSON object. Keys: `runs_dir`, `ledger`, `tz`, `tz_label` (runstatus), `ledger_guard_state` (ledger-guard; `ledger` is shared), `routing`. An environment variable named in a tool's README overrides its key.

Releases never ship a file named `*.local.*`, so these never collide with an update.

To keep your own version of a released file instead (for example your own `AGENTS.base.md` or `README.md`), list it under `overlay` in `.upstream.json`: updates and the drift check then leave it alone, with no expiring exception (see `tools/upstream/README.md` in the kit).

The project template (`../project-template`) already carries these rules into every new project, plus the guarded deploy and model-guard tools.

Use **metered API keys** for any automated role. Consumer subscriptions often forbid automated loops; check each vendor's terms.
