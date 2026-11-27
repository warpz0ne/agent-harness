# reports/ — batch and census reports

Template. Private reports written by the agents that harvest sources. Counts, dates and record ids only; a report never repeats a personal value that the records already hold. One file per run, never edited afterwards except to link a later report.

## Intake batch report (`INTAKE-YYYY-MM-DD[-X].md`)

Written by the session that ran `framework/tools/intake.py apply` for one batch.

- **What came in:** a table `| Source | Facts | Decisions | Deadlines |` with one row per source (drive, recorded meetings, sent mail, calendar) and a total.
- **Skipped on purpose:** counts by reason (tier 3 content, estate content, duplicates, out of scope), from the extractor reports.
- **Findings for the owner (no values recorded):** what the owner should look at, with record ids.
- **Open items:** each names what is missing, who is looking and where (rule 9).

## Source census (`SOURCE-CENSUS-YYYY-MM-DD[-LABEL].md`)

A metadata-only measurement of a connected source before it is harvested (`framework/docs/GRAPH-DESIGN.md`, effort and passes).

- **Summary:** sources measured, date range, item counts.
- **One section per source:** counts by year, folder, label or sender domain. No subjects, no bodies, no addresses.
- **Revised effort:** what the measured counts mean for the passes planned.
- **Open items:** as above.

## Gap report (`GAPS-YYYY-WW.md`)

The weekly list of open gaps (`python3 framework/tools/graphlib.py gaps`), grouped by who is looking.

## Stale report (`STALE.md`)

The one report that is rewritten rather than dated: the current list of records to re-check, written weekly by
`python3 framework/tools/stale_report.py` (template workflow: `framework/templates/workflows/stale-report.yml`).

- **Summary table:** facts past `review_by`, facts past the age limit for their memory class, live facts whose
  `valid_to` has passed, graph records past `review_by`, facts with no tier.
- **One section per check:** dates, ages and record ids only, never record text.
- **What to do:** re-verify and set a new `review_by`, supersede, or tombstone.
