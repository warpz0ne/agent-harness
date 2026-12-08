# Cost model

- Set a **monthly ceiling** and a **daily pace** for model spend; the ceiling and pace are judgment calls, not hard stops: when spend nears or passes either, agents report it and use judgment instead of retrying blindly.
- Prefer flat-rate tools for interactive work you drive yourself; use metered API keys for automated roles (review, test, schedules).
- Each outside review reports tokens and estimated cost; the orchestrator sums spend per day against the pace.
- CI minutes are a budget too: bundle PRs, push once, re-run only failed jobs, path-filter workflows, skip heavy jobs on drafts. Split a long suite into parallel shares and let docs-only PRs skip it ([ci-and-merge.md](ci-and-merge.md)).
- A ruleset that requires branches to be up to date re-runs CI on every open PR after each merge; a merge queue or turning it off is cheaper, and the owner chooses ([ci-and-merge.md](ci-and-merge.md#the-github-ruleset-for-the-default-branch)).
- A new paid service, a new cloud resource or spend beyond the ceiling is reported to the owner, who decides.
