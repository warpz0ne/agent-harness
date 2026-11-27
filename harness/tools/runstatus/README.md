# runstatus

One small status file per pull request, so "where is #42?" has a plain-words answer. Stdlib only.

```bash
python3 runstatus.py emit OWNER/REPO 42 built --head <sha40>     # scripts report each stage
python3 runstatus.py show OWNER/REPO 42                          # read-only answer in plain words
python3 runstatus.py --open                                      # everything not yet merged or deployed
```
Stages: built reviewed tested carded ledgered merged deployed stopped. Files are mode 600 in 700 folders. `emit` is fail-open; every value is pattern-checked so no secret or free text lands in a file.

| Setting | Environment | Harness config key | Default |
|---|---|---|---|
| Status root | `RUNSTATUS_DIR` | `runs_dir` | `~/.harness/runs` |
| Approvals ledger (read only) | `RUNSTATUS_LEDGER` | `ledger` | `~/.harness/approvals/ledger.jsonl` |
| Time zone (IANA name) | `HARNESS_TZ` | `tz` | `UTC` |
| Label printed after times | `HARNESS_TZ_LABEL` | `tz_label` | the zone's abbreviation |

The harness config is `$HARNESS_CONFIG`, else `~/.harness/config.json` if it exists (a JSON object; a malformed file is ignored with one warning). Local notes for your installation go in `README.local.md` beside this file.
