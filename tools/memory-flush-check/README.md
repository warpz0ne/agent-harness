# memory-flush-check

Before a handoff, this tool checks that an agent's local notes are all in the memory store. It uses the Python standard library only. It applies when the project's memory rules are on (see [docs/owner-memory-contract.md](../../docs/owner-memory-contract.md)).

```bash
python3 memory_flush_check.py --store PATH --notes FILE [--json]
```

## Inputs

- `--store` is a checkout of the memory store. The tool reaches the store only through `PATH/memory-store.yml` (memory-store contract, major 1). That file must exist and must hold the keys `contract` (1), `search`, `write` (`pull_request`), `required_checks` (a list that includes `ci` and `privacy-review`), `merge` (`cautious` or `auto_on_green`) and `gate_paths` (a list). Lists are written on one line, like `[ci, privacy-review]`. If the file is missing or invalid, the tool stops with exit 2; it has no fallback and never reads a store's data files directly, so a store that is not built with the kit works the same way.
- `--notes` is the agent's local notes, either JSONL with one object per line (`subject_key` and `text` are optional), or Markdown where each bullet line (starting with `-`, `*` or `+`) is one note. Other Markdown lines are ignored.

## How notes are sorted

For each note the tool runs the command from the store's `search` key, with the store as the working directory and the note text as one extra final argument. The command is split like a shell command line but is never run through a shell, so quotes and symbols in a note cannot run anything. A note with no `text` is searched by its `subject_key`.

- A note is **covered** when the search command exits 0 and prints something.
- A note is **missing** when the search command exits 0 and prints nothing, or when the note has neither text nor key.
- A search command that cannot run, exits non-zero or takes longer than 60 seconds is bad input (exit 2), not a missing note.

## Output and exit codes

The tool prints the counts and, for each missing note, only its line number and `subject_key`. It never prints note text or search output, so the output is safe to paste into a report. The exit code is 0 when nothing is missing, 1 when any note is missing, and 2 on bad input such as an unreadable file, invalid JSON, or a missing or invalid `memory-store.yml`.
