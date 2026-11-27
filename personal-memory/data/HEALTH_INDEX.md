# HEALTH & BENEFITS INDEX (personal values; private)

Template. Loaded only for health, insurance or benefits tasks (load-order step 7). Health and children are tier 3: index by name only (kind of record, year, provider type), never what a record says.

How each section is known: [D] read from a document, [P] read from a portal, [O] the owner's statement. Each section gives the date it was read.

## Household and employer

- Who is covered, through which employer plan type. No member or group numbers.

## Insurance cards on file (read 2026-01-15) [D]

| Person | Plan type | Carrier | Card in the document index |
|---|---|---|---|
| the owner | medical | Example Insurer | `doc-…` |

## Elections for the coming plan year [P]

- Plan chosen per coverage line, effective date, who is covered.

## Price list [P]

| Plan | Coverage level | Cost per pay period |
|---|---|---|
| [plan] | [level] | [amount] |

## Other plan facts [P]

- Deductibles, out-of-pocket limits, account contributions, as read.

## Preferences and decisions [O]

- Link each to its decision record (`dec-…`) in `decisions/JOURNAL.jsonl`.

## Medical file index [D]

- Kind of record, year, provider type only (tier 3).

## Open items

- Each names what is missing, who is looking and where (rule 9); mirrored in [CONFLICTS.md](CONFLICTS.md).

## Related documents

- `doc-…` ids from the document index.
