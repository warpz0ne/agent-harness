# Grok Adapter for a personal-memory repository

This is a thin adapter. All substantive rules are in [AGENTS-BASE.md](../AGENTS-BASE.md) and the data layer's `OWNER.md`; the repository's root `AGENTS.md` carries the load order with real paths. `<data>` below is the data directory named in `memory.config.json`.

## Activation (Grok assistant / xAI API)

Whether a store was first seeded from a Grok assistant's memory, and when, is recorded in the data layer (`OWNER.md`, `COVERAGE.md`). Where it was, Grok is the **source** of that export and the repository is the **canonical destination**. When Grok loads the repository:

1. Read the root `AGENTS.md`, then `AGENTS-BASE.md` and `<data>/OWNER.md`, in full first.
2. Read `<data>/PROFILE.md` and `<data>/PROCESSES.md` for every session.
3. Read `<data>/CONFLICTS.md` before any action that may touch a known uncertainty.
4. Load `<data>/FACTS.jsonl` only for tasks requiring granular fact lookup.
5. Load `<data>/FAMILY.md` only when the task explicitly requires family or household data.
6. Load `<data>/HEALTH_INDEX.md` only when the task is about health, insurance or benefits.
7. Adopt the "Close the gap" ethos on load: rule 9 and the "Ethos: close the gap" section of `AGENTS-BASE.md`. It is not restated here.
8. Keep framework and data separate (rule 10): nothing personal is written under `framework/`.
9. Write through (rule 12): write every durable fact, preference, rule or decision learned in the session to the store in that session and push it; the assistant's own memory is only a cache. Check at handoff that it holds nothing the store lacks.

## Grok-specific notes

- The repository is the source of truth (rule 12); the assistant's live memory store is a cache. Anything durable in that store that the repository lacks is written to the repository (intake, or the re-export below).
- API credentials for the provider are metadata only (an open item in `<data>/CONFLICTS.md` may refer to them); no key values are stored in the repository.
- Which agent is the owner's front door, and how other agents route to it, is in `<data>/PROCESSES.md`. The repository provides portable context for every provider.
- When the assistant's memory is updated, run a new memory-search harvest, turn the raw output into fact-store JSONL with an export parser, and merge it with `tools/memlib.py`. An export parser is specific to one assistant's output format and one harvest, so it is kept in the data layer (`<data>/tools/`), not in the framework.

## Re-export from the assistant

To update the store with new memories:

```bash
# 1. Run memory-search queries in the assistant (save raw output to files outside the repository)
# 2. Build JSONL from the raw files with the data layer's export parser, e.g.:
python3 <data>/tools/build_facts.py new_facts.jsonl raw_recall_*.txt
# 3. Merge into the existing store (located through memory.config.json):
python3 framework/tools/memlib.py merge new_facts.jsonl grok-YYYY-MM-DD
# 4. python3 -m unittest discover -s framework/tests
# 5. python3 framework/tools/update_manifest.py
# 6. Open PR; do not merge to main without independent privacy review (checklists/PRIVACY-REVIEW.md)
```

## What this adapter must never do

- Treat the repository's rules as an override of the assistant's live memory policies.
- Promote historical approval records to live authority grants.
- Promote truncated records to authoritative facts.
- Store raw memory-search output files (unprocessed transcript logs) in the repository's tracked set.
