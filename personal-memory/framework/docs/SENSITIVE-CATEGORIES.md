# SENSITIVE-CATEGORIES.md: one written policy for sensitive kinds of information

The framework already enforces several sensitive-data rules in code: estate content is never extracted (rule 6),
health and children are tier 3 and index-only (docs/GRAPH-DESIGN.md section 4.1, the tier 3 content check), and
identifiers are scanned (rule 5). This document puts the whole policy in one table the owner writes and a tool checks,
so an agent can look up, before using something proactively, what the owner allows.

## The table

The owner's table is data: `SENSITIVE_POLICY.json` in the data layer (`files.sensitive_policy` in
`memory.config.json`). Start from `templates/data/SENSITIVE_POLICY.json` (example values) and edit it. Until the file
exists the validator reports that and passes; readers then treat every sensitive category as tier 3, ask-first.

```json
{"version": 1, "categories": [
  {"category": "health", "extracted": "index-only", "tier": 3, "readers": ["owner", "front-door"],
   "expiry": "never", "proactive_use": "never", "notes": "kind, year, provider type only"}
]}
```

| Column | Values | Meaning |
|---|---|---|
| `category` | lowercase slug | Required rows: `health`, `children`, `finances`, `estate`, `beliefs`, `location`. Add others as needed |
| `extracted` | `yes`, `index-only`, `no` | May an extractor (intake, a sweep) record it? `index-only`: where a record is, its kind and year, never contents |
| `tier` | 0-3 | The privacy tier records of this category get |
| `readers` | list of labels | Which kinds of reader the owner expects to use it (`owner`, `front-door`, a role name). Declarative: the framework has no per-agent access control; a caller passes its tier ceiling to search |
| `expiry` | `never`, `until-superseded`, or a number with `d`, `m`, `y` | How long a record stays usable before it must be re-checked or removed: set `review_by` from it when the record is written |
| `proactive_use` | `allowed`, `ask-first`, `never` | May an agent bring it up unprompted (in the spirit of "no proactive assumptions about health")? |
| `notes` | text | The owner's words on what is in and out. No identifiers (scanned) |

## Framework floors (the validator enforces them; the owner may tighten, never loosen)

- `estate`: `extracted` is `no`, tier 2 or higher (rule 6).
- `health` and `children`: `extracted` is `index-only` or `no`, tier 3.
- A tier 3 category never has `proactive_use: allowed`.

## Check

```bash
python3 framework/tools/sensitive_policy.py check      # validate the owner's table (exit 1 on any error)
python3 framework/tools/sensitive_policy.py show       # print it as a Markdown table
```

CI runs the check on every pull request. `sensitive_policy.rule_for(policy, category)` gives an agent the row for a
category; no row means tier 3, ask-first.
