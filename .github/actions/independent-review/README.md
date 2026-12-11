# independent-review: cross-vendor PR review in GitHub Actions

A composite action, [`action.yml`](action.yml), that runs the trusted review script
[`../../scripts/independent_review.py`](../../scripts/independent_review.py) on a pull request: OpenAI reviews,
Gemini tests. A missing key or a rate limit is a BLOCKED failure. The one exception is the credit fallback: with the
optional `op-xai-ref`, a lane that runs out of credit or quota moves to xAI, the next lane, as long as xAI is neither
the builder's company nor the other role's vendor. Details, cost controls and the local runner:
[`tools/independent-review/README.md`](../../../tools/independent-review/README.md).

The rule it serves: every PR gets a reviewer and a tester from AI companies other than the builder's, and both PASS on
the exact head. The consuming repository owns that rule; this action is the mechanism.

The action never checks out or runs PR code. It reads the PR through the REST API and posts one comment (plus, if you
ask, the GOV-06 sign-off comments).

## What the action does, step by step

1. Checks its inputs (fails before any 1Password read on a bad value, an empty required reference or a non-PR event).
2. Loads the OpenAI and Gemini keys with `1password/load-secrets-action` (pinned by commit SHA), from the secret
   references you pass, as masked step outputs, never as job environment variables.
3. Runs `python3 -I "$GITHUB_ACTION_PATH/../../scripts/independent_review.py"` with `set +x`. The runner downloads the
   whole repository at the action's ref, so the script is the one at that same ref.
4. Passes the exit code through: 0 PASS, 1 FAIL, 3 BLOCKED (a vendor is missing or limited). Any non-zero fails the job.
   With `block-on: major` (the default) a negative verdict whose findings are all minor is a PASS; the minors are
   listed as follow-ups. The owner-only override is unchanged, and a bot can never override.
5. Optional, never blocking: the review-model trial shadow (see `shadow` below).

## Inputs

| Input | Required | Default | Meaning |
|---|---|---|---|
| `op-service-account-token` | yes | | Token of a 1Password service account that can read the key items. Use a read-only account scoped to these items. |
| `op-openai-ref` | yes | | 1Password secret reference of the OpenAI key, e.g. `op://<vault>/<item>/credential`. |
| `op-gemini-ref` | yes | | 1Password secret reference of the Gemini key. |
| `op-xai-ref` | no | `""` | Optional 1Password secret reference of an xAI key. When set, xAI is the next lane for a reviewer or tester that runs out of credit or quota (`REVIEW_XAI_MODEL`, default `grok-4.7`). Loaded in its own step; a failed read only means no fallback. Empty: a lane out of credit is BLOCKED, as before. Use a CI-only key with a spending cap. |
| `xai-model` | no | `""` | Optional `REVIEW_XAI_MODEL` for the fallback lane; empty keeps the script's default. |
| `github-token` | yes | | Token the script uses to read the PR and post its comment (`secrets.GITHUB_TOKEN`). |
| `gov06-signoff` | no | `"0"` | `"1"` also posts the `Reviewed-by-agent` / `Tested-by-agent` sign-off comments, each naming the full 40-character head sha. |
| `builder-vendor` | no | `anthropic` | The authoring agent's company, never used for either role (`anthropic`, `openai`, `xai`, `gemini`, `google`). |
| `review-order` | no | `openai-first` | `openai-first` (reviewer OpenAI, tester Gemini) or `gemini-first` (reviewer Gemini, tester OpenAI). |
| `block-on` | no | `major` | What blocks (`REVIEW_BLOCK_ON`). `major`: a blocker or major finding, a missing or malformed verdict, or a reviewer or tester error (a vendor limit stays BLOCKED, exit 3). A negative verdict (`REQUEST CHANGES` / `FAIL`) whose findings are all rated minor counts as a pass: exit 0, the sign-offs say `Review-verdict: APPROVE` / `Test-verdict: PASS` for the exact head, and the minors are listed in the comment under "Minor findings, follow up, not blocking". A negative verdict with no rated finding, or with a finding line that has no rating, still blocks. `any`: every negative verdict blocks too (the rule before this input). |
| `openai-model`, `gemini-model` | no | empty | Passed on as `REVIEW_OPENAI_MODEL` / `REVIEW_GEMINI_MODEL` only when set. Empty keeps the script default: `gpt-5.5` / `gemini-4-carbon`. |
| `summary-globs` | no | empty | Newline-separated exact paths or globs of generated data files (`.json`, `.lock`, or one exact `.toml` path) sent as a one-line summary instead of in full (`REVIEW_SUMMARY_GLOBS`). `*` never crosses a `/`; `**/` matches any number of directories. Code, config, migrations, workflows and `.github/` are never summarized. |
| `never-send-globs` | no | empty | Newline-separated directory prefixes, each ending in `/` (for example `data/`), whose files are never sent to an outside model (`REVIEW_NEVER_SEND_GLOBS`). The models get a one-line entry (path, status, size, blob sha) and are told the repository's own privacy gate reviews the files. A prefix that is a glob, `..`, absolute, `.github/`, a workflows or a migrations folder fails the run before anything is sent. |
| `shadow` | no | `"0"` | `"1"` also runs the never-blocking side-by-side shadow of a candidate model pair after the review; it posts nothing and leaves a labels-and-numbers `review-shadow-*` artifact. |
| `shadow-openai-model`, `shadow-gemini-model` | no | `gpt-6.2-sol`, `gemini-4-carbon` | Candidate models for the shadow. |
| `shadow-until` | no | empty | Last day (ET, `YYYY-MM-DD`, inclusive) the shadow runs. Empty means the shadow is off even when `shadow` is `"1"`. |
| `arch-scope` | no | empty | Repositories (newline- or comma-separated `owner/name`, or `none`) whose pull requests the reviewer also checks for an undocumented architecture change. Empty uses the public repositories bundled in `arch-scope.json` next to the action; a non-empty value replaces it, so a private repository passes its own list here. One extra section in the reviewer prompt, no extra call, nothing fetched at run time. |
| `followup-on-merged` | no | `"0"` | `"1"` opens one `override-followup` issue when the review FAILs (exit 1) on a PR that is already merged when it finishes, e.g. one an owner merged past review with a ruleset bypass. One issue per head; never changes the result. Needs `issues: write`. |

The script's other settings (`REVIEW_*` environment variables) keep their defaults; they are listed at the top of
[`independent_review.py`](../../scripts/independent_review.py) and in the tool README.

## Calling it from a repository

Pin the action by the full commit SHA of a harness commit on its default branch (never a branch or tag). Use
`pull_request_target`, so GitHub runs the workflow file from the **base** branch and a PR cannot edit the job that
judges it (with `pull_request`, a same-repo PR could change the job to pass, or read the token, before anything else
runs). Because `pull_request_target` would hand secrets to a fork PR, the first step refuses forks, and nothing in the
job checks out, installs or runs PR code:

```yaml
name: independent-review
on:
  pull_request_target:
    types: [opened, synchronize, reopened, ready_for_review]
permissions: {}
concurrency:
  group: independent-review-${{ github.event.pull_request.number }}
  cancel-in-progress: true
jobs:
  independent-review:                 # job id AND name: this is the required check's name
    name: independent-review
    if: github.event.pull_request.draft == false
    runs-on: ubuntu-latest
    timeout-minutes: 45
    permissions:
      contents: read
      pull-requests: write
      issues: write
    steps:
      - name: Refuse fork PRs, fail when the reader token is missing
        env:
          HAS_TOKEN: ${{ secrets.OP_REVIEW_SERVICE_ACCOUNT_TOKEN != '' }}
          SAME_REPO: ${{ github.event.pull_request.head.repo.full_name == github.repository }}
        run: |
          if [ "$SAME_REPO" != "true" ]; then echo "::error::fork PRs are not reviewed in Actions"; exit 1; fi
          if [ "$HAS_TOKEN" != "true" ]; then echo "::error::OP_REVIEW_SERVICE_ACCOUNT_TOKEN is not set"; exit 1; fi
      - uses: <owner>/agent-harness/.github/actions/independent-review@<full 40-character commit sha>
        with:
          op-service-account-token: ${{ secrets.OP_REVIEW_SERVICE_ACCOUNT_TOKEN }}
          op-openai-ref: op://<vault>/<openai-item>/credential
          op-gemini-ref: op://<vault>/<gemini-item>/credential
          github-token: ${{ secrets.GITHUB_TOKEN }}
          gov06-signoff: "1"          # only for repositories that use the GOV-06 sign-off guard
          summary-globs: |
            docs/generated/report-*.json
            data/manifest.toml
          never-send-globs: |
            private-data/
```

Never add a checkout of the PR head, `github.head_ref` or a build step to this job: under `pull_request_target` that
would run PR code with the token. A `pull_request_target` workflow runs only once it is on the default branch, so the
PR that first adds it to a repository is not reviewed by it.

No checkout is needed in the caller: the action fetches nothing from the PR. A caller inside this repository can use
the local path `./.github/actions/independent-review`, which needs a checkout of the **base** commit first (not the PR).

Never add a `pull_request` trigger to a caller, and never read the reader token from any `pull_request` workflow: a
`pull_request` run uses the PR's own copy of the workflow, so a same-repo PR could edit it to leak the token, and a
skipped `independent-review` job in such a run would satisfy the required check.

## One-time set-up (the repository owner)

1. **1Password:** put CI-only, spend-capped review keys in a vault as items with a `credential` field, one each for
   OpenAI and Gemini. Not personal keys. Create a read-only service account that can read only
   that vault.
2. **GitHub secrets:** add the service account's token as an **Actions** secret in each calling repository, and as a
   **Dependabot** secret too (Dependabot PRs see only Dependabot secrets).
3. **Private harness copy:** if your copy of the harness is private, other repositories can use its action only after
   the repository's Actions access setting allows it.
4. **Required check:** once a repository has its secret and one green run, make `independent-review` from GitHub
   Actions its required status check. Do this only after the secret is set: a skipped job counts as passing for a
   required check, so a missing secret must fail the job (the first step above does), not skip it.

## Risk

- **The judging job:** the required job runs on `pull_request_target`, so its workflow file, action and script all
  come from the base branch. A PR cannot change them for its own run. Fork PRs fail on the first step, before any
  secret or checkout.
- **Same-repo PRs can still read the token another way:** the token is a repository secret, and any same-repo PR can
  add its own `pull_request` workflow that receives it, and with it every item the service account can read. That is
  why the vault should hold only low-privilege, spend-capped items. Worst case: a PR author spends review credit up
  to the vendor caps, or replays the keys elsewhere until they are rotated. The incremental-review state is signed
  with a key derived from the two vendor keys, so the same holder could forge it; that only skips files an earlier run
  of the same PR already reviewed.
- **A same-name check:** a required check is matched by its name and the app that posts it, so a same-repo PR could
  add its own `pull_request` job with the same name that passes. The review script's PR comment
  (`<!-- independent-review -->`, posted by `github-actions[bot]`) still shows the real verdicts.
- Production deploy secrets must stay out of this path.
