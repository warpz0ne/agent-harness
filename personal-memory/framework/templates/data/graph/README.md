# graph/ — entity index (generated summary)

Template. Files: `graph/NODES.jsonl` (entities), `graph/EDGES.jsonl` (typed links), `DEADLINES.jsonl` (dated obligations) and `decisions/JOURNAL.jsonl` (decisions), all in the data directory. Schema: `framework/docs/GRAPH-DESIGN.md`. This file holds counts and record ids only; personal values stay in the JSONL files.

`python3 framework/tools/graph_summary.py --write` regenerates the "Counts" and "Open gaps" sections and keeps every other section as written.

## Counts

2 nodes, 2 edges, 1 deadlines, 1 decisions; 1 records carry an open gap.

| Node type | Count |
|---|---|
| organisation | 1 |
| person | 1 |

| Edge type | Count |
|---|---|
| evidence-for | 1 |
| member-of | 1 |

| Deadline kind | Count |
|---|---|
| renewal | 1 |

| Deadline status | Count |
|---|---|
| open | 1 |

| Decision domain | Count |
|---|---|
| social | 1 |

| Tier (all records) | Count |
|---|---|
| 1 personal | 6 |

| Confidence (all records) | Count |
|---|---|
| owner-statement | 3 |
| derived | 2 |
| document | 1 |

## Conventions used in this data set

- [One line per convention this owner's records follow, e.g. which way relationship edges run.]

## Query

```bash
python3 framework/tools/graphlib.py check            # validate; exit 1 on any error
python3 framework/tools/graphlib.py upcoming 180     # deadlines due in the next 180 days (overdue first)
python3 framework/tools/graphlib.py stale            # records whose review_by has passed
python3 framework/tools/graphlib.py gaps             # every record that is inferred or has an open gap
```

## Open gaps (1)

Each gap names what is missing, who is looking and where (the agent rules, rule 9). Ids only here; run `python3 framework/tools/graphlib.py gaps` for the wording.

### Owner question (1)

- `org-example-club`
