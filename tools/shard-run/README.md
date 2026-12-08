# shard-run

Runs one share of a test list for CI's parallel jobs, with one retry and a flaky flag. Python standard library only.

```bash
python3 shard_run.py [--shard N] [--of M] [--list] e2e/tests.txt
```

- The list file has one test command per line (run with `bash -c`). Blank lines and `#` comments are ignored; a duplicate line is an error, so every test is in exactly one share.
- Share N of M gets every M-th test starting at test N. `--shard` and `--of` default to `$E2E_SHARD` and `$E2E_SHARDS`, which the reusable `project-ci.yml` sets for each `e2e` job.
- Every test in the share runs, even after one fails, so one run reports every failure.
- A failed test runs once more. If it then passes, it counts as a pass and is flagged with a `::warning::` line, so a flaky test is seen and fixed instead of hidden. A test that fails twice is an `::error::`.
- Exit 0 when all passed, 1 when any failed twice, 2 on a usage error. `--list` prints the share without running it.

With the reusable workflow:

```yaml
jobs:
  ci:
    uses: warpz0ne/agent-harness/.github/workflows/project-ci.yml@vX.Y.Z
    with:
      test_cmd: "python3 -m pytest -q tests/unit"
      e2e_shards: 4
      e2e_cmd: "npm ci && npx playwright install --with-deps chromium && python3 .kit/harness/tools/shard-run/shard_run.py e2e/tests.txt"
```

When one share fails, use "Re-run failed jobs": only that share runs again. Reproduce the failing test locally first.
Suites with their own sharding (for example `playwright test --shard=$E2E_SHARD/$E2E_SHARDS`) can use those variables directly instead.
