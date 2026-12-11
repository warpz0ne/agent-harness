# independent-review

Every PR gets an independent review: **OpenAI as reviewer, Gemini as tester** (vendors independent of the authoring
agent). Default models are `gpt-5.5` (`REVIEW_OPENAI_MODEL`) and `gemini-4-carbon` (`REVIEW_GEMINI_MODEL`).
The caller merges only on PASS. Apart from the credit fallback below, nothing switches vendor: when a vendor key is missing, when the
builder's own company holds a lane, or when a vendor hits a limit, the run is BLOCKED (exit 3) and says which (see
[Vendors and limits](#vendors-and-limits)).

> **Preferred path: GitHub Actions.** A repository's `independent-review` workflow runs this same script through the
> composite action [`.github/actions/independent-review`](../../.github/actions/independent-review/action.yml)
> ([its README](../../.github/actions/independent-review/README.md) documents the inputs), with the vendor keys loaded
> from 1Password at job time. `run.sh` below is the local runner: fork PRs, the PR that first adds a caller, a
> repository not set up yet, or the Actions path being down.

```bash
export REVIEW_OP_VAULT=<vault> REVIEW_OP_ITEM_OPENAI=<item> REVIEW_OP_ITEM_GEMINI=<item>   # required, no defaults
tools/independent-review/run.sh <owner>/<repo> 123   # exit 0 = PASS, 1 = FAIL, 3 = BLOCKED: a vendor is missing or limited
REVIEW_MAX_CHUNKS=12 tools/independent-review/run.sh <owner>/<repo> 123   # large release PRs
GOV06_SIGNOFF=1 tools/independent-review/run.sh <owner>/<repo> 123     # repos with a GOV-06 guard: also post sign-offs
```

**Where the keys come from.** `run.sh` reads them with `op read "op://$REVIEW_OP_VAULT/<item>/credential"`. The vault
and item names are not in this repository: set `REVIEW_OP_VAULT`, `REVIEW_OP_ITEM_OPENAI` and
`REVIEW_OP_ITEM_GEMINI` (all required; the run stops with a clear message when one is unset). A failed key read stops
the run with the password manager's own error text (never a key value). There is no xAI path: `run.sh` refuses to run
when `REVIEW_OP_ITEM_XAI` is set. Keys are never copied into GitHub.

**Exit codes** (run.sh passes them through unchanged):

| Code | Meaning | What the caller does |
|---|---|---|
| 0 | PASS (or a recorded override) on the exact head | may merge (with green CI) |
| 1 | FAIL: a blocker/major finding, malformed verdict, vendor error, unreadable file or oversize PR (with `REVIEW_BLOCK_ON=major`, the default, a negative verdict whose findings are all minor is a PASS with listed follow-ups; `any` blocks on every negative verdict) | fix, or re-run after a vendor error (only the failed parts are sent) |
| 3 | BLOCKED. A vendor key is missing or empty, the builder's own company holds a lane (both are reported on stderr before any model call, with no PR comment), or a vendor hit a limit mid-run (the LIMIT line says which and ends `— BLOCKED, nothing switched to another vendor`; no other part was tried). No GOV-06 sign-off is posted and nothing takes the lane's place | fix the key or the builder setting, or re-run after the limit clears; do not retry in a loop |

In short: exit 0 = PASS, 1 = FAIL, 3 = BLOCKED.

- The runner executes a trusted copy of the script from `origin/main` (or a pinned `REVIEW_TOOL_REF` commit), never from the current worktree, and disables shell tracing before loading keys.
- The script reads the PR diff through the REST API and never runs PR code. Untrusted PR content is fenced
  with a random per-run marker. Large and deleted files are read in full (up to 1 MB per file, the contents API's ceiling); a file diff longer than one review chunk is split on line boundaries into `[part k/n]` pieces, so every line is reviewed and a model call exceeds the chunk size only for a diff that is one line longer than a chunk (left whole). Malformed verdicts, API errors,
  unreadable files and oversize PRs fail.
- **Every file in the list is tagged** with how the run handled it: `full diff sent this run`, `not re-sent: full diff
  reviewed at head <sha>; unchanged since` (incremental or resumed runs), `summarized: <kind>` or `unreadable`. The
  fixed rules tell the models that only a file tagged `summarized` was summarized, and that being in another part, not
  re-sent or summarized is not a finding in itself.
- Result: one updatable PR comment (`<!-- independent-review -->`) naming the full 40-character head sha.

## Cost controls

The rule: efficiency comes from not repeating or padding work, never from reading less of what matters. Code, config,
migrations, workflows, `.github/` and anything security-relevant are always sent in full (a text file whose path
matches the script's `SECURITY` pattern is never summarized by the generic media/fixture rules; only an explicit
caller-supplied summary entry can summarize it).

1. **Summarized files.** Every list below lives only in the trusted copy of the script and in the caller's own
   inputs (run.sh takes the script from `origin/main` or a pinned `REVIEW_TOOL_REF`; the action takes it from its own
   checkout); nothing in the PR can add to it. A summarized file is still named to
   both models with its status, +/- lines, size, its git blob sha (from the PR files API), a patch hash and the note
   "skipped as pinned-generated data", and the
   fixed rules tell them to raise a major finding if it should have been reviewed in full. A rename is summarized only
   when both names qualify.
   - **Pinned generated data** (`REVIEW_SUMMARY_GLOBS`, set by the caller; newline-separated exact paths or globs where
     `*` never crosses `/` and `**/` spans directories; empty by default): files the repository's own tests pin byte
     for byte, such as generated reports or manifests. Only data files qualify (`.json`, `.lock`, or one exact
     `.toml` path named in the list); generated code stays reviewed, as do generators. The action input is
     `summary-globs`.
   - **Lockfiles** (`uv.lock`, `package-lock.json`, every repository) go as a **digest**: changed lines with package
     names, versions and sources; each artifact URL as host + file stem (one line per version, not per wheel); the
     hash/integrity/size lines are dropped but counted, and the URL hosts on added lines are listed. An unreadable
     lockfile diff fails closed (unreadable file).
   - **Binary and media files** (images, audio, video, fonts, archives, PDFs) and the non-code files in `media/`,
     `fixtures/` and `/vendor/` folders: name and size. SVGs are checked for active content (script, event handler,
     `javascript:`, embeds) and flagged if any is added.
   - **Never summarized, whatever a list says** (`never_skip`): `.py .js .ts .mjs .cjs .jsx .tsx .sql .sh .html .css`
     and other code, `.yml .yaml .toml` (except an exact `.toml` path the caller listed) and other config,
     `package.json`, `wrangler.json`, `tsconfig*`, `pyproject.toml`, files without an extension, `migrations/`,
     `.github/` and workflows. The script refuses list patterns that would match them (`pattern_allowed`), and the
     run-time match checks again. `never_skip` is
     checked before any other rule (only the digested lockfiles are exempt), so a binary on such a path (e.g.
     `.github/x.zip`, `migrations/seed.gz`) is never summarized: it cannot be reviewed as text, its bytes are not
     fetched, and the review FAILs with a reason naming it.
   - **Content identity.** The blob sha is part of the summary and so of the state's patch hash: a same-size,
     same-line-count content change re-sends the summary. A summarized file without a blob sha forces a full review
     and records the run as incomplete (the next run is full too). Code inside `media/`, `fixtures/` and `/vendor/`
     folders is reviewed.
1a. **Privacy-review-only paths.** `REVIEW_NEVER_SEND_GLOBS` (action input `never-send-globs`), set by the caller and
   empty by default, names directory prefixes that hold personal data, one per line, each ending in `/` (for example
   `data/`). A file there is **never sent to an outside model**, whatever its
   extension: this rule comes before `never_skip` and every other rule. Only its metadata goes out (path, status,
   +/- lines, size, blob sha); nothing from its patch is read into the prompt (no URL hosts, no patch hash), and a
   code or config file name inside such a folder (judged on the basename only) is flagged in its entry, which the
   models may note as a minor item, never as a blocker or major. The file list tags it `privacy-review only`
   and the fixed rules tell both models that it exists, that the repository's privacy gate reviews it, and that it
   must not be reported as missing, unreviewed or unverifiable: **their verdict covers only the files shown**. The
   PR's other files (tools, tests, config, CI) get the full review as before. A rename across the boundary (into or
   out of such a folder) sends nothing and fails the review as an unreadable file. Inside such a folder the rule
   also comes before the unreviewable-binary check. A prefix must be a plain relative
   directory ending in `/` (no glob, no `..`, never `.github/`, a workflows or a migrations folder:
   `privacy_prefix_allowed`; an entry that fails this is ignored).
   - **The privacy gate's format.** A repository with such paths is assumed to have a privacy gate (a required check,
     run from its default branch) that reads every comment that names the head: any non-privacy field whose name ends
     in `verdict` blocks unless its value is exactly `APPROVE`, so the tester's raw `VERDICT: PASS` would block even a
     clean PASS. In such a repository the comment therefore carries one tool line in the gate's format,
     `Reviewed-by-agent: independent-review @ <head>` and `Review-verdict: APPROVE` for a clean `PASS` only, and
     `Review-verdict: REQUEST_CHANGES` for anything else (FAIL, BLOCKED, an override or a shared vendor). The models'
     replies (and the blocking reasons copied from them) are shown there normalised the way the gate normalises
     (NFKC, format characters dropped), and every place the gate would read as a `...verdict` or
     `...reviewed-by-agent` field gets ` (model reply)` before its separator (`gate_safe`), so a reply can neither
     block nor approve on the tool's behalf; the decision is still made on the raw replies. A failing code review still
     blocks the gate, and the gate still needs its own privacy APPROVE (this line holds no privacy field). Repositories
     with an empty `never-send-globs` list get comments unchanged.
2. **Incremental re-review.** Line 2 of the bot's marker comment is a signed record
   (`<!-- independent-review-state:v2 <base64 JSON> <HMAC> -->`): reviewed head sha, verdict, whether the run covered
   the whole diff, a hash of each file's PR patch against base (hunk line numbers dropped, so a rebase that only
   moves a patch keeps its hash), the previous findings, how many incremental runs in a row led here, per-role
   completion after a vendor error, and the run's token usage. On a re-run:
   - only files whose patch hash changed, or that are new, are sent, plus the previous findings as context;
   - after a FAIL, the files its blocker/major findings name are always re-sent (none named: full review);
   - no patch changed (a pure rebase) after a PASS: the result is reused without model calls, and a fresh marker
     and GOV-06 sign-offs name the new head;
   - **resume after a vendor error**: when the previous run's only failures were vendor errors (HTTP error, timeout,
     unparsable or truncated reply, quota stop) and every other reply was a positive verdict with no blocker/major
     finding, the record keeps, per role, the files that role completed (all parts of the file answered) and its
     replies. The next run sends each role only the files it has not completed, plus any file changed since; the
     other role's completed verdicts are kept for unchanged files. A real finding, malformed verdict, unreadable file
     or oversize PR is not a vendor error: then the rules above apply as before;
   - **full review** when: `REVIEW_FULL=1`; no valid record; the HMAC, repo, PR or tool configuration (script hash,
     models, caps, effort levels) does not match; the record does not parse; the previous run did not cover the whole
     diff for any reason other than vendor errors; a resume would have nothing to send or no kept verdict; or
     `REVIEW_MAX_INCREMENTAL` (default 3, 0..10; 0 = always full) incremental, resumed or reused runs came in a row.
   - Only marker comments authored by `BOT_LOGIN` are read. Because every agent posts as the same GitHub account,
     the record is also signed: the key is `REVIEW_STATE_KEY` if set, otherwise derived from the two vendor keys,
     which only the runner holds. No key, no state: every run is full. Nothing in the PR (title, description, files,
     look-alike comments) is read to decide what to skip.
   - Accepted limit: someone with the bot account can delete the marker comment (full review next time) or paste
     back an older record the tool signed for the same PR; that can only skip files whose patches are identical to
     ones an earlier run of this PR reviewed.
3. **A limit blocks the run, except a lack of credit that a fallback lane can take.** See
   [Vendors and limits](#vendors-and-limits). When a vendor hits a limit that no fallback lane takes, nothing
   further is tried for either role, the comment says `BLOCKED: vendor quota`, no
   GOV-06 sign-off is posted, and the exit code is 3. An override does not apply. A later re-run, once the limit has
   cleared, resumes only the missing parts on the same two vendors. 5xx and dropped connections keep the bounded
   backoff (3 attempts, 5 s then 15 s).
4. **Cacheable prompts.** Each request is: system prompt, role brief, fixed rules (the model's instructions /
   `systemInstruction`, byte-identical for every chunk and run of a role, no per-run data), then the input: the
   per-run fence marker, the PR header and the full file list (the same for every chunk of a role in a run), then the part
   number and the diff. OpenAI caches a repeated prompt prefix of 1,024 tokens or more automatically, and Gemini 2.5+
   models cache implicitly (both unverified for `gpt-5.5` and `gemini-4-carbon`; the usage line shows the
   cached tokens either way). Explicit Gemini `cachedContent` is not used: the fixed prefix is far below its minimum
   size and it bills storage by the hour.
5. **Right-size effort.** When every changed file (old and new names) is documentation (`*.md`, or text and images
   under `docs/`) and none is security-relevant (`.github/`, `AGENTS*.md`, `CLAUDE.md`, `COMMS.md`, `SECURITY.md`,
   ADRs, `docs/ops/`, `docs/agents/`, and any path naming authentication, access, cryptography, secrets,
   tokens, credentials, payments, shutdown controls, egress, governance, privacy, content security policy,
   permissions or budget), both vendors use the docs levels.
   Everything else keeps the normal levels.
6. **Usage report.** Each run reads OpenAI `usage` (input, cached input, output incl. reasoning), Gemini
   `usageMetadata` (prompt, cached content, candidates + thoughts), puts one part per role and vendor used with an estimated USD cost in the PR
   comment and the signed state, and prints it to stderr. The cost is an **estimate** from the price table.
7. **Model spend caps and levels** (unknown values fall back to the default):

   | Variable | Default | Allowed | Sent as |
   |---|---|---|---|
   | `REVIEW_OPENAI_MODEL` | `gpt-5.5` | model id | reviewer model (OpenAI Responses API) |
   | `REVIEW_GEMINI_MODEL` | `gemini-4-carbon` | model id | tester model |
   | `REVIEW_OPENAI_EFFORT` | `medium` | none, low, medium, high, xhigh | Responses API `reasoning.effort` |
   | `REVIEW_OPENAI_MAX_OUTPUT_TOKENS` | 16000 | 2000..128000 | `max_output_tokens` (includes reasoning tokens) |
   | `REVIEW_GEMINI_THINKING_LEVEL` | `medium` | low, medium, high | `generationConfig.thinkingConfig.thinkingLevel` |
   | `REVIEW_GEMINI_MAX_OUTPUT_TOKENS` | 16000 | 2000..65536 | `generationConfig.maxOutputTokens` |
   | `REVIEW_DOCS_OPENAI_EFFORT` | `low` | as `REVIEW_OPENAI_EFFORT` | effort for docs-only PRs |
   | `REVIEW_DOCS_GEMINI_THINKING_LEVEL` | `low` | low, medium, high | thinking level for docs-only PRs |
   | `REVIEW_OPENAI_PRICES` | by model: `gpt-5.5` `5,0.5,30`, `gpt-6.1-sol` `2,0.1,10`, `gpt-6.2-sol` `2,0.2,10`; unlisted `5,0.5,30` | `in,cached,out` USD per 1M tokens | estimate only (cached assumed 10% of input, except `gpt-6.1-sol` at `0.1`) |
   | `REVIEW_GEMINI_PRICES` | by model: `gemini-3.1-pro-preview` `2,0.2,12`, `gemini-4-carbon` `4,0.4,20`, `gemini-4-argon` `4,0.4,20`; unlisted `2,0.2,12` | `in,cached,out` USD per 1M tokens | estimate only (cached assumed 10% of input) |
   | `REVIEW_BUILDER_VENDOR` | `anthropic` | anthropic, openai, xai, gemini (or google) | the authoring agent's company; other values fail the run. `openai` or `gemini` here blocks the run, because that company holds a lane |
   | `REVIEW_MAX_INCREMENTAL` | 3 | 0..10 | incremental/resumed/reused runs in a row before a full review |
   | `REVIEW_MAX_CHUNKS` | 6 | 1..16 | review chunks per role; more fails (split the PR) |
   | `REVIEW_SUMMARY_GLOBS` | empty | newline-separated paths/globs | extra summarized data files (see above) |
   | `REVIEW_NEVER_SEND_GLOBS` | empty | newline-separated directory prefixes ending in `/` | files never sent to a model (see 1a) |

   Gemini 3.x models take `thinkingLevel` (default `high`); the legacy `thinkingBudget` is not sent (the two cannot be
   combined). A reply that stops early fails closed: OpenAI `status` other than `completed` (e.g. `incomplete`,
   reason `max_output_tokens`), or a Gemini candidate whose `finishReason` is not `STOP` (e.g. `MAX_TOKENS`, `SAFETY`),
   is recorded as `ERROR: incomplete reply` and the run FAILs; an empty reply has no verdict and FAILs.

```bash
REVIEW_FULL=1 tools/independent-review/run.sh <owner>/<repo> 123   # force a full review
```

## Model trial

A trial moves the review job to newer models only if the candidate pair is no worse: run a planted-bug replay and a
period of side-by-side reviews; **switch only if the catch rate is no lower and the false alarms no higher.** The
blocking models do not change during the trial; switching is a separate decision after it.

- **Side-by-side shadow** ([`.github/scripts/review_shadow.py`](../../.github/scripts/review_shadow.py)): a caller
  sets the composite action's `shadow: "1"` and a `shadow-until` date. After the blocking review, whatever its result,
  the same job runs the candidate pair (`shadow-openai-model`, `shadow-gemini-model`) as a full review of the same PR,
  through the same script's prompt and vendor calls, with no other vendor tried. It **never blocks** (continue-on-error,
  always exit 0), never changes the verdict and **posts nothing** to the PR. The current pair's verdict, finding
  counts, tokens and cost are read from the blocking comment's signed state line (HMAC-checked). One JSON line per
  run (labels and numbers only: verdicts, finding counts by severity, tokens, estimated cost; no diff or finding text)
  is kept as a `review-shadow-pr<N>-<run>-<attempt>` artifact for 30 days. It stops by itself after `shadow-until`
  (ET); with no `shadow-until` it is off. It skips PRs over `REVIEW_SHADOW_MAX_CHUNKS` parts (default 3) to keep spend
  light, and never runs when the builder's company is OpenAI or Google.
- **Planted-bug replay** ([`replay_trial.py`](replay_trial.py)): the cases of a JSON file the consuming repository
  supplies (`--cases` or `REPLAY_CASES`; format in the script's docstring; the repository name comes from `--repo`
  or `REPLAY_REPO`, no default), plus one untouched control per PR, built from local git history and sent to both pairs
  exactly as a CI full review. Caught = the gate blocks and a blocker/major line names the planted file; false alarm =
  the gate blocks a control. A vendor error counts against the pair (a miss on a planted case, a false alarm on a
  control). The answer key is never in a prompt. Cap `--max-usd` (default $5): over the estimate nothing runs.
  `--dry-run` writes the prompts and the estimate and calls nothing.
- **Compare** ([`compare_trial.py`](compare_trial.py)): one judgement per (PR, head), the latest run counts; merged
  PRs only. A *confirmed problem* is a head that at least one pair blocked and that got more commits before the
  merge; catch rate = confirmed heads the pair blocked / confirmed heads. A *false alarm* is a block on the final
  merged head (the PR merged unchanged; for the current pair that means an override). Cost per PR counts every run.
  Known biases: the current pair blocks merges, so its flags are always followed by a change; and it often runs
  incremental re-reviews while the shadow always runs a full one, so the shadow's cost per PR reads high. Read the
  side-by-side with the replay, which has neither bias. The script prints both and whether the switch rule is met;
  a rate that could not be measured (for either pair) reads "too few data", never "met".
- **The check:** `tools/independent-review/trial.sh` (replay, then compare; keys from 1Password like `run.sh`,
  trusted copies from `origin/main`). It needs `TRIAL_REPOS` (space-separated `owner/name` list whose shadow
  artifacts to compare), and for the replay `REPLAY_REPO` and `REPLAY_CASES`; none has a default.
  `trial.sh replay` or `trial.sh compare` runs one half. Tests: `python3 -m pytest tests/test_review_trial.py`.

## Vendors and limits

Each lane has one fixed vendor: with the default `REVIEW_ORDER=openai-first` the reviewer is OpenAI and the tester is
Gemini; `gemini-first` only swaps the two roles. A lane that cannot run makes the whole run BLOCKED (exit 3), and the
cause is named plainly. The one exception is the **credit fallback** (owner rule 2026-12-10, which replaces the
2026-11-29 rule that nothing ever moves, for credit failures only): when a lane's vendor runs out of credit or quota
(`credit` or `quota`, never `rate-limit`), the lane moves to the next lane in `FALLBACK_LANES` (today only xAI,
`XAI_API_KEY`, model `REVIEW_XAI_MODEL`, default `grok-4.7`) and the same part is asked again. A fallback lane is
used only when it has a key, is not the builder's company, has not hit a limit this run, and is not the other
role's vendor in this run or in the kept state of an earlier run, so the reviewer and the tester always stay two
different companies, neither of them the builder's. Later parts stay on the fallback lane. The comment records the
move as `LIMIT: <vendor> <role> <quota|credit> — moved to xai, the next lane (credit fallback)`, and the sign-off
names the lane that answered (`Tested-by-agent: xai-<model> @ <head>`). Without an xAI key the behaviour is exactly
as before.

- **Before any model call:** the run stops, with one stderr line per problem and no PR comment, when a lane's vendor
  key is missing or empty (`BLOCKED: the reviewer lane needs openai and its API key is missing or empty`) or when
  a lane's vendor is the builder's own company (`REVIEW_BUILDER_VENDOR`; `BLOCKED: the tester lane needs gemini,
  which is the builder's own company`). Nothing is replaced and nothing is sent.
- **During the run:** a vendor limit that the credit fallback cannot take stops the run at once, for both roles, and
  the PR comment says `BLOCKED: vendor quota` with one line, `LIMIT: <vendor> <role> <quota|credit|rate-limit> —
  BLOCKED, nothing switched to another vendor` (or `— BLOCKED, no other lane left` when the lane had already moved
  and the fallback ran out too). It is also printed on stderr and kept in the signed state. A resumed run keeps the
  earlier runs' LIMIT lines (at most 20, in the signed state) and shows them under "Earlier runs". The usual cause is
  a payment that has not gone through, or a rate limit that needs waiting; either way a person fixes it and re-runs.
- **Classification** (`limit_kind`; fixed words only, a raw error body is never stored or printed), in this order:
  - **not a limit:** a 413, or a 429 whose body says the request is too large (e.g. "Request too large"): an
    ordinary error, raised at once; the run FAILs as before. A 500 or any other code is never a limit either.
  - `credit`: HTTP 402; a 403 only when the body names credits, billing, prepayment or payment.
  - for a 429, in this exact order (first match wins):
    1. per-day wording (`per day`, `PerDay`, `RPD`, `TPD`) → `quota`. A body with both per-day and per-minute
       wording counts as `quota`;
    2. per-minute wording (`per minute`, `PerMinute`, `TPM`, `RPM`) → `rate-limit`;
    3. OpenAI `insufficient_quota` → `quota` (even though its message mentions billing);
    4. credits, billing, prepayment or payment (e.g. Gemini depleted prepayment credits) → `credit`;
    5. a spend cap (`spend cap`, `spending limit`) → `quota`;
    6. a Gemini `RESOURCE_EXHAUSTED` with none of the details above → `rate-limit`, even when it says "check quota"
       (Gemini's standard "Resource has been exhausted (e.g. check quota)");
    7. any other `quota` word → `quota`;
    8. anything else, or no body → `rate-limit`.
  - `rate-limit` is a limit only when it still fails after the bounded backoff (3 attempts, 5 s then 15 s); a 429
    that recovers on retry is not a limit. Quota and credit errors are never retried. All three kinds block the run.
- **Identity follows the real vendor:** the comment headings, the usage line, the GOV-06 sign-offs
  (`Reviewed-by-agent:` / `Tested-by-agent:`, each naming the full 40-character head sha) and the state name the
  vendor whose replies make up each role's verdict. A role that produced no verdict is named `none` and gets no GOV-06
  sign-off comment (the main comment says FAIL or BLOCKED). The usage line lists only vendors with at least one
  successful call.
- **Model replies are fenced:** each reply sits in the comment inside its own fenced code block whose backtick fence
  is longer than any backtick run in the reply (at least 3, the CommonMark rule), so a forged `LIMIT:`,
  `SHARED VENDOR:`, `Reviewed-by-agent:` or `VERDICT:` line in a reply renders as code, never as the tool's own line.
  The tool's own lines stay outside fences. Inside a fence `<!--` is literal and kept as it is; outside fences
  (e.g. finding lines copied into "Blocking reasons") it is still escaped.
- **Independence guard:** with one fixed vendor per lane the two roles cannot share a vendor. If a recorded state
  nevertheless showed one vendor on both roles, no GOV-06 sign-off would be posted and the comment would say
  `SHARED VENDOR`. A state that names a vendor other than OpenAI or Gemini is refused (full review).
- **Builder vendor across runs:** `REVIEW_BUILDER_VENDOR`, the vendor list and the order are part of the tool
  configuration hash, so changing any of them forces a full review. The state HMAC key is derived from the OpenAI and
  Gemini keys or `REVIEW_STATE_KEY`.
- Fails on any blocker/major finding, a malformed verdict or a reviewer or tester error. With `REVIEW_BLOCK_ON=major`
  (the default; action input `block-on`) a negative verdict whose findings are all rated minor passes: the sign-off
  is `APPROVE` / `PASS` for the exact head and the minors are listed under "Minor findings, follow up, not blocking";
  a negative verdict with no rated finding, or a finding line without a rating, still fails. `any` restores the
  older rule (every negative verdict fails). Override (rare judgment call, owner or maintainer only): label `review-override`
  plus a NEW, dedicated PR conversation comment by a trusted person (`OWNER`/`MEMBER`/`COLLABORATOR`, a user account,
  never an app or bot) whose FIRST line is `Override reason: <full 40-character head sha> <why>` (nothing later in a
  comment counts). Valid for that commit only, and only while the comment is
  unedited by GitHub's own edit record (anyone with write access, bots included, can edit other people's comments).
  The PR description no longer counts, for the same reason. So a PR opened by a bot (such as the harness GitHub App,
  `author_association` `NONE`) can be overridden by the owner but never by itself. A push's first run removes the
  label; re-running that run after adding the label and the comment keeps it.
- Merge: merge **only after PASS (or a recorded override) on the exact head being merged**, plus green CI where the
  repository has CI.
- Tests: `python3 -m pytest tests/test_independent_review.py`.
