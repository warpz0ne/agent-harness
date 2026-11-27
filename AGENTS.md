# AGENTS.md (this repository)

This repo is the public source of the kit. It holds framework only: no personal data, names or private values, ever.

- Rules for agents working here: [harness/AGENTS.base.md](harness/AGENTS.base.md).
- Each part has its own tests: `python3 -m unittest discover -s personal-memory/framework/tests` (run inside `personal-memory/`), `python3 -m pytest -q` (inside `project-template/`), `python3 -m unittest discover -s harness/tests`, `python3 -m pytest -q tests`.
- Example data is synthetic. Never add real names, emails, phone numbers, addresses, account numbers or secrets.
- Changes land through the owner's private publisher; outside pull requests are closed automatically.
