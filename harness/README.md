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
| [docs/trust-and-safety.md](docs/trust-and-safety.md) | Trust boundaries, secrets, prompt injection, kill switches |
| [docs/cost.md](docs/cost.md) | Budget caps and how to keep token and CI spend down |
| [adapters/](adapters/) | How to load the rules in Claude Code, Codex, Gemini CLI or any AGENTS.md agent |
| [examples/routing.example.yaml](examples/routing.example.yaml) | Which vendor does which job |
| [tools/runstatus](tools/runstatus), [tools/ledger-guard](tools/ledger-guard) | Small stdlib helpers: per-PR status in plain words; approvals-ledger integrity check |

The project template (`../project-template`) already carries these rules into every new project, plus the guarded deploy and model-guard tools.

Use **metered API keys** for any automated role. Consumer subscriptions often forbid automated loops; check each vendor's terms.
