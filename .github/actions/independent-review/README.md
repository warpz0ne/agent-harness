# independent-review: cross-vendor PR review in GitHub Actions

A composite action, [`action.yml`](action.yml), that runs the trusted review script
[`../../scripts/independent_review.py`](../../scripts/independent_review.py) on a pull request. Who reviews and who
tests comes from the calling repository's routing file (`review-routing.json`, read from the base branch; see
[Routing file](#routing-file-review-routingjson)): each role walks its own ordered list of models. Without that file
the earlier behaviour applies unchanged: OpenAI reviews, Gemini tests, a missing key or a rate limit is a BLOCKED
failure, and the one exception is the credit fallback: with the optional `op-xai-ref`, a lane that runs out of credit
or quota moves to xAI, the next lane, as long as xAI is neither the builder's company nor the other role's vendor.
Details, cost controls and the local runner:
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
4. Passes the exit code through: 0 PASS, 1 FAIL, 3 BLOCKED (a role has no lane or routing entry left that can run, for
   example every entry is missing its key or has failed, or the routing file is invalid). Any non-zero fails the job.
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
| `routing-file` | no | `review-routing.json` | Path of the routing file in the calling repository (`REVIEW_ROUTING_FILE`), read at the pull request's BASE commit through the REST contents API, never from the PR head. Missing (HTTP 404): the inputs below decide, as before. Present: it must be valid, or the run is BLOCKED (exit 3); it then replaces `review-order`, `openai-model`, `gemini-model`, `xai-model` and the credit fallback. `none` skips the lookup. See [Routing file](#routing-file-review-routingjson). |
| `vendor-timeout` | no | `"600"` | Seconds one vendor call may take in all, from connect to the last byte of the reply (`REVIEW_VENDOR_TIMEOUT`, 30 to 3600). Used only with a routing file: a call past it is a timeout, never retried, and the role moves to the next entry. Without a routing file there is no wall-clock bound and a socket timeout (600 s) is retried up to three times (backoff 5 s, 15 s), as before. |
| `review-order` | no | `openai-first` | `openai-first` (reviewer OpenAI, tester Gemini) or `gemini-first` (reviewer Gemini, tester OpenAI). Ignored when a routing file is in use. |
| `block-on` | no | `major` | What blocks (`REVIEW_BLOCK_ON`). `major`: a blocker or major finding, a missing or malformed verdict, or a reviewer or tester error (a vendor limit that no lane or routing entry takes stays BLOCKED, exit 3). A negative verdict (`REQUEST CHANGES` / `FAIL`) whose findings are all rated minor counts as a pass: exit 0, the sign-offs say `Review-verdict: APPROVE` / `Test-verdict: PASS` for the exact head, and the minors are listed in the comment under "Minor findings, follow up, not blocking". A negative verdict with no rated finding, or with a finding line that has no rating, still blocks. `any`: every negative verdict blocks too (the rule before this input). |
| `openai-model`, `gemini-model` | no | empty | Passed on as `REVIEW_OPENAI_MODEL` / `REVIEW_GEMINI_MODEL` only when set. Empty keeps the script default: `gpt-5.5` / `gemini-4-carbon`. Ignored by the review when a routing file is in use (the shadow still uses them). |
| `summary-globs` | no | empty | Newline-separated exact paths or globs of generated data files (`.json`, `.lock`, or one exact `.toml` path) sent as a one-line summary instead of in full (`REVIEW_SUMMARY_GLOBS`). `*` never crosses a `/`; `**/` matches any number of directories. Code, config, migrations, workflows and `.github/` are never summarized. |
| `never-send-globs` | no | empty | Newline-separated directory prefixes, each ending in `/` (for example `data/`), whose files are never sent to an outside model (`REVIEW_NEVER_SEND_GLOBS`). The models get a one-line entry (path, status, size, blob sha) and are told the repository's own privacy gate reviews the files. A prefix that is a glob, `..`, absolute, `.github/`, a workflows or a migrations folder fails the run before anything is sent. |
| `shadow` | no | `"0"` | `"1"` also runs the never-blocking side-by-side shadow of a candidate model pair after the review; it posts nothing and leaves a labels-and-numbers `review-shadow-*` artifact. |
| `shadow-openai-model`, `shadow-gemini-model` | no | `gpt-6.2-sol`, `gemini-4-carbon` | Candidate models for the shadow. |
| `shadow-until` | no | empty | Last day (ET, `YYYY-MM-DD`, inclusive) the shadow runs. Empty means the shadow is off even when `shadow` is `"1"`. |
| `arch-scope` | no | empty | Repositories (newline- or comma-separated `owner/name`, or `none`) whose pull requests the reviewer also checks for an undocumented architecture change. Empty uses the public repositories bundled in `arch-scope.json` next to the action; a non-empty value replaces it, so a private repository passes its own list here. One extra section in the reviewer prompt, no extra call, nothing fetched at run time. |
| `followup-on-merged` | no | `"0"` | `"1"` opens one `override-followup` issue when the review FAILs (exit 1) on a PR that is already merged when it finishes, e.g. one an owner merged past review with a ruleset bypass. One issue per head; never changes the result. Needs `issues: write`. |

The script's other settings (`REVIEW_*` environment variables) keep their defaults; they are listed at the top of
[`independent_review.py`](../../scripts/independent_review.py) and in the tool README.

## Routing file (`review-routing.json`)

The reviewer and the tester can be changed without editing the workflow: put a routing file at the calling
repository's root (or wherever `routing-file` points; outside `.github` is fine). The action reads it through the REST
contents API at the pull request's **BASE** commit, so a pull request can never change its own judges; a change to the
file takes effect only once it is merged to the base branch. Make it owner-only with one CODEOWNERS line if you want
(for example `/review-routing.json @<owner>`); that is the consuming repository's choice.

**The lists are a default order, not a state machine.** Fallback is automatic, per run and never saved:

- The action never writes the routing file, and nothing (the action, a dispatcher or a person) is expected to edit it
  because a model failed. There is no stored "current model" anywhere.
- Every run (each push, each re-run, each new head) starts again at the first entry of each list. A fallback lasts for
  that one run and that one head only; if the first entry works again on the next run, it signs again.
- Only runtime failures trigger a fallback (see the table below), including a timeout. No human step and no config
  edit is needed.
- A kept result from an earlier run is built on (reused, re-reviewed incrementally, resumed) only when it was signed
  by the entry this run picks first for that role (its first entry with an API key). A result a fallback model signed
  is never carried to a later run: that role gets a fresh full review, starting on its first entry.
- Every review comment has a short **Routing** section: one line per event (which model failed or was skipped, why,
  and which model took over), then who signed; or, when nothing happened, one line "no fallback was needed" naming
  the signing models. The sign-offs name the model that actually signed. The detailed per-entry `ROUTING:` lines go
  to the job log.

The same holds without a routing file: the xAI credit lane is used for that run only, and a kept result produced on
it is not carried to the next run.

Worked example:

```json
{
  "version": 1,
  "reviewer": [
    {"vendor": "openai", "model": "gpt-5.5"},
    {"vendor": "openai", "model": "gpt-6.2-sol"},
    {"vendor": "google", "model": "gemini-4-carbon"}
  ],
  "tester": [
    {"vendor": "google", "model": "gemini-4-carbon", "max_output_tokens": 16384},
    {"vendor": "xai", "model": "grok-4.7"}
  ],
  "tester_areas": true,
  "tester_terse": true,
  "reviewer_context": "The two majors of the previous review on the cache key were checked and are false positives; judge them yourself."
}
```

With a builder of `anthropic`, this run tries `gpt-5.5` as reviewer. If it signs, the tester is `gemini-4-carbon`. If
`gpt-5.5` and `gpt-6.2-sol` both fail and `gemini-4-carbon` signs the review, the tester list skips every Google
entry (same company as the reviewer) and `grok-4.7` tests; without an xAI key the run is BLOCKED.

Format (strict: anything else BLOCKS the run, nothing is silently defaulted):

| Key | Required | Meaning |
|---|---|---|
| `version` | yes | Must be `1`. |
| `reviewer`, `tester` | yes | Ordered lists of 1 to 8 entries, tried first to last. Each entry: `vendor` (`openai`, `google` or `gemini` (the same company), `xai`), `model` (letters, digits, `.`, `_`, `-`; up to 80 characters), optional `max_output_tokens` (a whole number, 2000 to 128000 for OpenAI and xAI, to 65536 for Gemini; replaces the action's own cap for that entry). No other keys; no entry twice in a list. |
| `tester_areas` | no | `true`: the tester's files are grouped by area (server/src, browser JS, tests, e2e, docs, config, other) before they are split by size, so each part is one kind of change and smaller. The reviewer's parts are unchanged. |
| `tester_terse` | no | `true`: the tester is asked for the verdict line and one terse line per blocker, major or minor finding, nothing else (no restating), which cuts output tokens. |
| `reviewer_context` | no | Up to 1500 characters of advice from the owner, added to the reviewer's input inside the fenced untrusted-data block, labelled as owner context and not an instruction. The reviewer still judges every point itself. No control or invisible characters. |

The file is also refused when it is larger than 8192 bytes, is not UTF-8 JSON, repeats a key, names the builder's
company (`builder-vendor`) in either list, or has no reviewer entry and tester entry on two different companies. A
read error other than "not found" also BLOCKS (fail closed).

How a routed run works:

1. **Reviewer first.** Entries are tried in order; one without an API key (the action loads OpenAI, Gemini and, with
   `op-xai-ref`, xAI) is skipped and noted. An entry signs only when it completes every part of the diff.
2. **Then the tester**, from the tester list minus every entry on the reviewer's actual company (`google` and `gemini`
   count as one), so the two roles are always two different companies, neither the builder's.
3. **One model per role.** When an entry cannot complete, the whole role moves to the next entry, which starts again
   from the first part: a sign-off never mixes two models' parts. The `Reviewed-by-agent` / `Tested-by-agent`
   sign-offs and the comment name the model that actually signed (for example `openai-gpt-6.2-sol`), and the comment's
   Routing section lists each entry that was skipped or failed, why, and which entry took over.
4. **Kept state.** The review state records the signing model of each role. A kept result is built on only when its
   signer is the role's first entry this run (the first one with a key); one signed by a fallback entry, by an entry
   no longer listed, or by the builder's company is not reused (full review). A fallback entry never builds on a kept
   result: it reviews every file again.
5. **Never a pass by default.** If no entry can complete a role, the run is BLOCKED (exit 3) with no sign-off; the
   owner override does not apply to BLOCKED. A BLOCKED reviewer means the tester is not run.

What moves a role to the next entry, and what does not:

| What happened with an entry | Result |
|---|---|
| Vendor limit: quota, credit, or a rate limit still failing after the retries | next entry |
| HTTP error or crash (dropped connection, 5xx) after the existing retries | next entry |
| Timeout: a socket timeout, or the call running past `vendor-timeout` seconds (a hung or trickling reply) | next entry (not retried) |
| Incomplete reply (`MAX_TOKENS`, truncated, safety stop) | the part is retried once as two halves (split by file) on the same model; still incomplete, or a one-file part: next entry |
| Missing or malformed verdict line (or the other role's verdict words) | next entry |
| No API key for the entry | skipped, noted, next entry |
| Same company as the reviewer (tester list only) | skipped, noted, next entry |
| `VERDICT: REQUEST CHANGES` / `VERDICT: FAIL` with a blocker or major finding | **no fallback**: the review worked; the run FAILs (exit 1), the owner override applies as before |
| Negative verdict with minor findings only (`block-on: major`) | no fallback; PASS with listed follow-ups, as before |
| No entry left for a role | BLOCKED (exit 3), no sign-off |
| Routing file invalid, unreadable (other than 404) or naming the builder's company | BLOCKED (exit 3) before any model call |

**How the routing file and the older inputs interact.** With no routing file (404), `review-order`, `openai-model`,
`gemini-model`, `xai-model` and `op-xai-ref` work exactly as before, including the xAI credit fallback. With a routing
file, those role and model inputs are not used by the review: the lists decide, and xAI is simply one more possible
entry (its key still comes from `op-xai-ref`; without that key, xAI entries are skipped). `op-openai-ref` and
`op-gemini-ref` stay required. `block-on`, the override, `gov06-signoff`, the never-send and summary lists, the
architecture check and the shadow work the same either way; the shadow keeps using `shadow-*-model`.

A pull request that fixes a broken routing file is itself BLOCKED by the broken copy on its base branch; it has to be
merged by the owner past the check (or the file removed the same way).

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
- **The routing file:** it is read from the base commit, so a pull request cannot change who judges it; whoever can
  merge to the base branch can. Protect it with CODEOWNERS if that matters. The read needs `contents: read`; a token
  that cannot see the file gets "not found", which means the default lanes, so keep that permission.
- **A same-name check:** a required check is matched by its name and the app that posts it, so a same-repo PR could
  add its own `pull_request` job with the same name that passes. The review script's PR comment
  (`<!-- independent-review -->`, posted by `github-actions[bot]`) still shows the real verdicts.
- Production deploy secrets must stay out of this path.
