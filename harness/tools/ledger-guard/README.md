# ledger-guard

Warn-only integrity check of an append-only approvals ledger (JSONL). Never blocks, never writes the ledger.

```bash
python3 ledger_guard.py check [--ledger PATH] [--state PATH]
```
The first run records a baseline. Later runs warn when lines disappear or change, or a new grant reuses an earlier card name. Output carries line numbers and card names only, never values.

| Setting | Flag | Environment | Harness config key | Default |
|---|---|---|---|---|
| Ledger | `--ledger` | `LEDGER_GUARD_LEDGER` | `ledger` | `~/.harness/approvals/ledger.jsonl` |
| State | `--state` | `LEDGER_GUARD_STATE` | `ledger_guard_state` | `~/.harness/ledger-guard/state.json` |

The harness config is `$HARNESS_CONFIG`, else `~/.harness/config.json` if it exists (a JSON object; a malformed file is ignored with one warning). Local notes (for example where your scripts call it) go in `README.local.md` beside this file.
