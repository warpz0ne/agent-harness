# Cost model

- Set a **monthly ceiling** and a **daily pace** for model spend; agents stop and report at the cap instead of retrying.
- Prefer flat-rate tools for interactive work you drive yourself; use metered API keys for automated roles (review, test, schedules).
- Each outside review reports tokens and estimated cost; the orchestrator sums spend per day against the pace.
- CI minutes are a budget too: bundle PRs, push once, re-run only failed jobs, path-filter workflows, skip heavy jobs on drafts.
- A new paid service, a new cloud resource or spend beyond the ceiling is the owner's decision.
