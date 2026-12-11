# Adapters

Every project keeps one canonical rule file, `AGENTS.md`. The project's `AGENTS.md` tells the agent to load `.kit/harness/AGENTS.base.md` first. Each adapter below says how one agent tool finds that file.

| File | Agent tool | What to do |
|---|---|---|
| [claude-code.md](claude-code.md) | Claude Code | Keep `CLAUDE.md` to one line, `@AGENTS.md`. |
| [codex.md](codex.md) | Codex CLI | Nothing to configure; Codex reads `AGENTS.md` natively. |
| [gemini-cli.md](gemini-cli.md) | Gemini CLI | Set `"contextFileName": "AGENTS.md"` in `.gemini/settings.json`. |
| [generic.md](generic.md) | Any other agent | Point it at `AGENTS.md`, or concatenate `.kit/harness/AGENTS.base.md` and the project's `AGENTS.md` into one prompt. |

Projects stamped from [agent-project-template](https://github.com/warpz0ne/agent-project-template) already ship the Gemini CLI settings file. Back to the [README](../README.md#quickstart-per-agent-tool).
