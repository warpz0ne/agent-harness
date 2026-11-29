# AGENTS.md (this repository)

This repo is the public source of the agent harness. It holds rules, adapters, docs, small stdlib tools and reusable workflows only: no personal data, names or private values, ever.

- Rules for agents working here: [AGENTS.base.md](AGENTS.base.md).
- Tests: `python3 -m unittest discover -s tests` and `python3 -m pytest -q tests`. Also run `python3 scripts/scrub_check.py`.
- Example data is synthetic. Never add real names, emails, phone numbers, addresses, account numbers or secrets.
- No overlays: local settings live in the consuming repo, never in this one.
- Changes land as pull requests prepared by the owner's bot or the owner. Only the owner merges and tags. Outside pull requests are closed automatically.
