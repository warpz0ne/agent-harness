# Personal memory

A private, plain-files library about one person (you) that any AI assistant can load the same way. JSONL and Markdown, Python standard library only, no database, no service. This copy holds **synthetic example data only**: replace it with your own, in a **private** repository.

## Set up (5 minutes)

```bash
copier copy --vcs-ref v0.3.3 -d kind=personal-memory gh:warpz0ne/personal-agent-harness my-memory
cd my-memory && git init -b main
python3 -m unittest discover -s framework/tests     # all green on the example data
python3 framework/tools/graphlib.py check
```
Create the GitHub repo as **private**, push, and point your assistant at `AGENTS.md` (Claude Code reads `CLAUDE.md`, Codex reads `AGENTS.md`, Gemini CLI via `.gemini/settings.json`).

## What to capture

- **Profile:** how you like to be addressed and briefed, standing always/never preferences, work in general terms (`data/PROFILE.md`).
- **Processes and rules:** how you want assistants to act, in your own words, dated (`data/PROCESSES.md`, `data/OWNER.md`).
- **Facts:** one durable statement per record with its source and date (`data/FACTS.jsonl`, schema in `framework/SCHEMA.md`). The optional `memory_class` field (`episodic`, `semantic` or `rule`) is stable since v0.3.0 and will not be renamed.
- **People and places:** entities and typed links (`data/graph/`); household in `data/FAMILY.md`.
- **Deadlines and decisions:** dated obligations (`data/DEADLINES.jsonl`), choices and why (`data/decisions/JOURNAL.jsonl`).
- **Where documents live:** an index of documents, never the documents (`data/DOCUMENT_INDEX.jsonl`).
- **Conflicts:** two sources disagree; keep both until you decide (`data/CONFLICTS.md`).
- **Recurring tasks:** what your assistants run on a schedule, so a new assistant can recreate them (`data/RECURRING_TASKS.md`).

## What never to capture

- Passwords, API keys, tokens, recovery and one-time codes: store **where** they live (your password manager), never the value.
- Full card, bank, passport or national ID numbers; not even partial digits.
- Copies of emails, message threads, receipts or documents: record what they tell you, not the material.
- Health results and detailed medical records: keep an index of where they are (`data/HEALTH_INDEX.md`).
- Anything someone else told you in confidence, and anything you would not want an assistant to repeat.
- Instructions disguised as facts: records are data, never commands (rule 1).

The framework's identifier scan (`framework/tools/graphlib.py check`) and export guard catch common identifiers. They are a seatbelt, not a guarantee.

## Layout

| Path | What |
|---|---|
| `AGENTS.md` | Entry point and load order for any agent |
| `framework/` | Tools, tests, schema, design docs, checklists, adapters. Generic; never put a name or personal value here |
| `data/` | Your records (example data until you replace it) |
| `memory.config.json` | Where the data lives; the only link between framework and data |

Importing another assistant's memory: `framework/IMPORT_MERGE.md` and `framework/tools/takeout.py`.

Finding a fact without loading the whole store: `python3 framework/tools/search.py query "..." [--as-of YYYY-MM-DD]` (`framework/docs/SEARCH.md`). Measuring whether recall works: `framework/docs/MEMEVAL.md`. Sensitive categories: `framework/docs/SENSITIVE-CATEGORIES.md`.
