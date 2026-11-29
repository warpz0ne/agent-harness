# memory-flush-check

Before a handoff, this tool checks that an agent's local notes are all in the memory store. It uses the Python standard library only. It applies when the project's memory rules are on (see [docs/owner-memory-contract.md](../../docs/owner-memory-contract.md)).

```bash
python3 memory_flush_check.py --store PATH --notes FILE [--json]
```

## Inputs

- `--store` is a checkout of the memory store. The facts file is found through `PATH/memory.config.json`: the folder is its `data_dir` key (default `data`) and the file is its `files.facts` key when present, otherwise `FACTS.jsonl`. Without a config file the tool reads `PATH/data/FACTS.jsonl`. The facts file must stay inside the store.
- `--notes` is the agent's local notes, either JSONL with one object per line (`subject_key`, `text` and `date` are all optional), or Markdown where each bullet line (starting with `-`, `*` or `+`) is one note. Other Markdown lines are ignored.

## How notes are sorted

Text is normalized before comparing: whitespace is collapsed, letters are lowercased, and trailing punctuation is removed.

- A note is **covered** when an active record has the same normalized text. A record is active unless its status is `tombstoned`, `revoked` or `superseded`.
- A note is **superseded** when it has a `subject_key` that exists in the store and any of these holds: a record with that key is superseded and names a `superseded_by`; an active record with that key is dated on or after the note's date; or the note has no date.
- Every other note is **missing**.

## Output and exit codes

The tool prints the counts and, for each missing note, only its line number and `subject_key`. It never prints note text, so the output is safe to paste into a report. The exit code is 0 when nothing is missing, 1 when any note is missing, and 2 on bad input such as an unreadable file or invalid JSON.
