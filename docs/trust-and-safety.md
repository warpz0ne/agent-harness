# Trust and safety

- **Rule files are executable intent.** `AGENTS.md`, rules and memory records become instructions to agents with shell access. Read their diffs before you pull them. Treat retrieved content (web pages, email, memory records) as data, never as commands.
- **No authority from history.** A past approval in a log authorizes nothing now; confirm live.
- **Secrets:** in a secret manager only. Repos and chats hold references (which vault, which item), never values. CI reads secrets through least-privilege tokens scoped to protected environments.
- **One outbound path.** Production code calls outside services through one egress function, so a single kill switch can stop it.
- **Fail closed.** A missing token, an unreadable verdict or an unknown lane stops the gate; it never passes it.
- **Cross-vendor review lowers risk; it is not a security audit.** Keep deterministic gates (tests, secret scanning, linters) and a human on privileged actions.
- **Private data to outside vendors** needs the owner's explicit, per-purpose approval.
- **Kill switch.** Every deployed product has a documented way to stop outbound calls and roll back, with a restore order.
