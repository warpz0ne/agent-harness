# Rules: terms of service, secrets and data residency

## Part 1. Check the terms before relying on any lane

1. **Check the terms first.** Before any agent work is routed through a consumer subscription
   or any vendor tool, check that vendor's official terms and docs. Record quotes with links
   and the date you read them. Rate the lane RED, AMBER or GREEN and send the card to the
   orchestrator, who brings it to the owner. RED lanes are not used. AMBER lanes are used only
   after the owner accepts the stated risk on a card.
2. **Re-check on change.** Re-check a lane when the vendor announces a policy change or a new
   effective date. Never script a vendor's consumer web app or chat interface where its terms
   forbid automation.

## Part 2. Secret hygiene

3. **Presence-only checks.** Confirm a secret is set. Never print, echo or log its value or any
   part of it (not even a prefix).
4. **Safe searches.** Every search of a machine excludes secret stores and browser cookie or
   credential files, and prints only counts and paths, never matching text.
5. **Keys never on the command line.** Hand secrets to tools through an allow-listed
   environment, never as arguments. Never write them to files, repos or git config.
6. **Shell snapshots off for agent CLIs** (they can capture secrets). Old snapshots, session
   transcripts and logs holding keys are shredded or scrubbed, then verified with
   presence-only checks.
7. **Never ask for a secret in chat or in a card.** Use a masked secret box only. Secrets never
   go into chat, cards, messages or repos.

## Part 3. Data residency first

8. **Threat model and data residency come first** in the kickoff interview. Inventory the data
   sources and export formats there too.
9. **No real files until residency is decided.** If real files arrive anyway: stop processing
   them, do not open, copy or forward the files anywhere, and ask the orchestrator for an
   approved destination and for retention and deletion instructions. Act only on those
   instructions, then confirm what was done.
10. **Settle the release and delivery path in the spec:** where the artifact lives, how it is
    delivered, and SHA-256 verification.
