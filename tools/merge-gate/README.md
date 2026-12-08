# merge-gate

Tells an agent whether a pull request may merge: every required check of its base branch must have a SUCCESS conclusion on the exact head commit. Python standard library plus the `gh` CLI. It never merges.

```bash
python3 merge_gate.py check --pr 42 [--repo OWNER/NAME]
python3 merge_gate.py wait  --pr 42 [--repo OWNER/NAME] [--timeout 3600] [--interval 30]
```

- The required checks come from the base branch's rulesets (`GET /repos/{owner}/{repo}/rules/branches/{branch}`), plus classic branch protection where the token can read it. If none are found, the answer is no.
- Each required check is looked up on the head commit, by check-run name or commit-status context. The newest run of a name wins, so a "Re-run failed jobs" counts once it finishes. A check that has not reported yet is pending, never passed. This is the point of the tool: a gate job such as `ci / ci-ok` reports only near the end of a run, and a script that looks only at the checks already on the commit merges too early.
- A draft, a closed pull request or one with merge conflicts is blocked.
- Exit codes: 0 ready, 1 blocked (a required check failed, or the pull request cannot merge), 2 usage or API error, 3 still pending (`check`) or timed out (`wait`). `wait` returns 1 as soon as a required check fails, so the agent can reproduce that check locally and re-run only the failed job.

On `ready`, the last line names the head sha. Merge exactly that commit, and never with `--admin` or any bypass:

```bash
out=$(python3 .kit/harness/tools/merge-gate/merge_gate.py wait --pr 42) \
  && gh pr merge 42 --squash --match-head-commit "${out##*head=}"
```

An agent merges at all only where the base rules allow it: see `harness.agents_merge_on_green` in [docs/ci-and-merge.md](../../docs/ci-and-merge.md).
