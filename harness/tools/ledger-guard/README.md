# ledger-guard

Warn-only integrity check of an append-only approvals ledger (JSONL). Never blocks, never writes the ledger.

```bash
python3 ledger_guard.py check [--ledger PATH] [--state PATH]
```
The first run records a baseline. Later runs warn when lines disappear or change, or a new grant reuses an earlier card name. Output carries line numbers and card names only, never values. Defaults: `~/.harness/approvals/ledger.jsonl`, `~/.harness/ledger-guard/state.json`.
