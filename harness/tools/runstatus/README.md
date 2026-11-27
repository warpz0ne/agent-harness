# runstatus

One small status file per pull request, so "where is #42?" has a plain-words answer. Stdlib only.

```bash
python3 runstatus.py emit OWNER/REPO 42 built --head <sha40>     # scripts report each stage
python3 runstatus.py show OWNER/REPO 42                          # read-only answer in plain words
python3 runstatus.py --open                                      # everything not yet merged or deployed
```
Stages: built reviewed tested carded ledgered merged deployed stopped. Files live under `$RUNSTATUS_DIR` (default `~/.harness/runs`), modes 600/700. `emit` is fail-open; every value is pattern-checked so no secret or free text lands in a file. Times use `$HARNESS_TZ` (an IANA zone name; default UTC).
