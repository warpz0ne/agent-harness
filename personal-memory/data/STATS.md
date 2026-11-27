# STATS — counts and store-specific schema values (owner data)

Template. Counts are data, so they live in the data directory, not in `framework/SCHEMA.md`. `python3 framework/tools/stats.py --write` rewrites the heading count and the count column of every table below whose header names a fact field; add a row by hand when the tool reports a value with no row. Graph counts are in [graph/README.md](graph/README.md); document-index counts in [DOCUMENT_INDEX.md](DOCUMENT_INDEX.md).

## FACTS.jsonl — 1 records as of 2026-01-15

| `memory_type` | Records | Note |
|---|---|---|
| `profile` | 1 | also every import through intake |
| `journal` | 0 | |
| `shared_profile` | 0 | |
| `shared_journal` | 0 | |

| `kind` | Records |
|---|---|
| `reported-fact` | 1 |
| `authority-claim-historical` | 0 |
| `excerpt-nonauthoritative` | 0 |
| `superseding-rule` | 0 |

| `status` | Records |
|---|---|
| `as-recorded` | 1 |
| `excerpt-nonauthoritative` | 0 |
| `superseded` | 0 |
| `conflict-pending` | 0 |
| `tombstoned` | 0 |
| `revoked` | 0 |

| `category` | Records |
|---|---|
| `family` | 0 |
| `friends` | 0 |
| `money_tax_edu_ins` | 0 |
| `interaction` | 0 |
| `process` | 0 |
| `preference` | 0 |
| `estate` | 0 |
| `other` | 1 |

## Store-specific schema values

- Person labels in use in the document index, and placeholder names used when masking.

## Known gaps

- See [COVERAGE.md](COVERAGE.md) and [CONFLICTS.md](CONFLICTS.md).
