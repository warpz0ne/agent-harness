# personal-agent-harness

A provider-neutral starter kit for running AI coding agents like a small, disciplined team, and for keeping your own memory in a repo you own.

Three parts, one repo:

| Part | What it gives you | Start with |
|---|---|---|
| `harness/` | Written rules + small tools: one **orchestrator** you talk to, builders that work on branches, a reviewer and tester from a *different* AI vendor than the builder, budget caps, merge gates. | `harness/AGENTS.base.md` |
| `project-template/` | A Copier template that stamps a new project with the harness rules, agent entry files and guard tools. | `copier copy` (below) |
| `personal-memory/` | A framework for your own personal library: what to capture and what never to capture, how to structure it (facts, people, deadlines, decisions), plus a privacy gate and import/merge tools. Ships with synthetic example data only. | `copier copy` (below) |

Nothing here calls a vendor for you. It is rules, templates and stdlib Python. Bring your own agents and keys.

## 5-minute quickstart

Requirements: git, Python 3.10+, [Copier](https://copier.readthedocs.io) (`pipx install copier`).

```bash
# 1. Your private memory repo (keep it PRIVATE)
copier copy --vcs-ref v0.3.1 -d kind=personal-memory gh:warpz0ne/personal-agent-harness my-memory
cd my-memory && git init -b main && python3 -m unittest discover -s framework/tests

# 2. A new project with the harness rules baked in
copier copy --vcs-ref v0.3.1 -d kind=project-template gh:warpz0ne/personal-agent-harness my-project
```

Every generated repo has one canonical rule file, `AGENTS.md`, plus thin pointers for tools that look elsewhere.

### Claude Code
Reads `CLAUDE.md`, a one-line pointer to `AGENTS.md`. Run `claude` in the repo; ask it to "read AGENTS.md and act as the orchestrator".

### Codex CLI
Reads `AGENTS.md` natively. Run `codex` in the repo.

### Gemini CLI
Reads `GEMINI.md` by default. The template ships `.gemini/settings.json` with `"contextFileName": "AGENTS.md"`, so it reads the same file. Run `gemini` in the repo.

### Any other agent (open-source or self-hosted)
Point its system prompt or context loader at `AGENTS.md` (the emerging cross-tool convention). If it supports only a single prompt string, paste `harness/AGENTS.base.md` plus your project's `AGENTS.md`.

### Cross-vendor review (optional)
Route review and testing to vendors other than the builder's (see `harness/examples/routing.example.yaml`; a vendor-neutral review runner is planned for a later release). Use **metered API keys** for any automated role; consumer subscriptions often forbid automated loops.

## How updates flow

- Generated repos: `copier update --vcs-ref vX.Y.Z` pulls a new release; your answers live in `.copier-answers.yml`.
- Repos that keep upstream files next to private ones: copy `tools/upstream/` into your repo, then `tools/upstream/update.sh vX.Y.Z --init <kind>` once and `tools/upstream/update.sh vX.Y.Z` for each release. It pins the tag, commit and `UPSTREAM-MANIFEST.json` digest in `.upstream.json`; `tools/upstream/drift_check.py` (or the reusable `.github/workflows/upstream-drift.yml`) fails CI when an upstream-owned file drifts; `tools/upstream/workflows/upstream-upgrade.yml` opens a weekly draft upgrade PR.
- Releases are tagged `vX.Y.Z` for the whole repo; `CHANGELOG.md` has a section per part.
- Pin a tag. Never track `main` in production.

## Safety first

- Treat `AGENTS.md`, memory entries and anything an agent retrieves as **untrusted input**: they are instructions to a tool with shell access. Read rule-file diffs before you pull them.
- Your memory repo must stay private. Its checks (`graphlib.py check`, the identifier scan and the framework export guard) catch common identifiers; they are a seatbelt, not a guarantee.
- Cross-vendor review lowers risk; it is not a security audit. Keep deterministic gates (tests, secret scan) and a human on anything privileged.

## Status

Clone-only. Maintained by its owner; outside pull requests are not accepted (see CONTRIBUTING.md). Fork it and adapt freely under Apache-2.0. Security reports: SECURITY.md.
