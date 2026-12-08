# CI cost and merging on green

Lessons from a consuming project (2026-12-08). Its browser suite of 45 tests ran one after another in a single 15–50 minute job, a docs-only pull request ran all of it, and one flaky test forced a re-run of everything. The fixes below cut that cost without dropping a check. Quality and security are never traded for cost: every check still runs on every push to the default branch and before every deploy.

## Before a push

- Every push starts a CI run. Batch related changes into one pull request and push once; run the tests locally first.
- Say what a step will cost before taking it: which jobs run and about how many minutes or tokens.
- When a check fails, reproduce only that check locally, fix it, then use **Re-run failed jobs** once. Never re-run the whole workflow for one failure, and never close and reopen a pull request or push an empty commit to retrigger CI.

## The reusable workflow (`project-ci.yml`)

The required status is still the one gate, `ci / ci-ok`. It runs after the jobs below and passes only when they did.

- `checks`: the kit check, the gitleaks secret scan, the model guard, `lint_cmd` and `test_cmd`. They run on every event; no input turns them off. Keep `test_cmd` to the quick suites.
- `e2e` (optional, `e2e_cmd`): the expensive browser or end-to-end suite, run as `e2e_shards` parallel jobs. Each job gets `E2E_SHARD` (1-based) and `E2E_SHARDS`. When one share fails, "Re-run failed jobs" runs only that share. [tools/shard-run](../tools/shard-run/README.md) runs one share of a test list, runs every test in it even after a failure, retries a failed test once and flags it with a `::warning::` if it then passes, so a flaky test is seen and fixed instead of hidden.
- `plan` (only with `e2e_cmd`): on a pull request whose changed files all match `e2e_skip_paths` (an extended regular expression; default `^docs/|\.md$`; empty turns the skip off), `e2e` does not run. The gate accepts a skipped `e2e` only on a `pull_request` event that `plan` cleared. Pushes, merge-queue runs and manual runs always run everything. Widen the pattern only for paths the suite can never see.
- `e2e_timeout_minutes` (default 40) is the limit for each share.

## Merging when the checks pass

- **The base rule:** never merge your own pull request. The owner may opt in to agents merging by setting `harness.agents_merge_on_green: true` in the project's `agents.yml` (default false; see [tools/agents-config](../tools/agents-config/README.md)). With it on, an agent may merge a pull request that is ready (not a draft), has no conflicts and no owner hold, once every required check is SUCCESS on the exact head commit. The safety core does not change: the required checks, cross-vendor review included, are the gate.
- **Read the required checks from the ruleset, and wait for every one.** A gate job such as `ci-ok` appears only late in a run, after the jobs it waits on. A script that looks at the checks already reported on the commit sees them all green and merges before the gate has run. [tools/merge-gate](../tools/merge-gate/README.md) reads the required checks from the base branch's rulesets and waits until each has a SUCCESS conclusion on the head commit; a check that has not reported counts as pending.
- Merge exactly the commit that was checked (`gh pr merge --match-head-commit <sha>`). Never use `--admin` or any ruleset bypass; only the owner bypasses, by hand.

## The GitHub ruleset for the default branch

- Require exactly the gate statuses (for example `ci / ci-ok` and `independent-review`), not the individual jobs behind them, so a skipped `e2e` on a docs-only pull request cannot leave a required check waiting forever.
- **"Require branches to be up to date before merging" has a cost.** With it on, every merge makes every other open pull request out of date, and each must update its branch and run CI again before it can merge. With several open pull requests that multiplies CI minutes and review tokens. Cheaper options:
  - a **merge queue**, which tests each pull request on top of the ones ahead of it and merges in order, with one run per pull request in the queue; the workflow then also needs the `merge_group` event (on `merge_group`, everything runs, as on a push);
  - or **turning the setting off**, relying on the full run on every push to the default branch to catch a bad combination after the merge.
  Which one fits is the owner's choice; this harness does not set it.
