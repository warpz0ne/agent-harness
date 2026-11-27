# Changelog

## v0.3.0
Memory upgrades (valid time, supersession, confidence, search, eval) and settings that let a consumer keep its local values and notes in an overlay instead of editing upstream files.

### personal-memory (framework; all changes additive and backward compatible)

#### Added
- **Valid time on facts.** Optional `valid_from` / `valid_to` (YYYY, YYYY-MM or YYYY-MM-DD; `valid_to` exclusive) and `observed_at`. `factcheck.holds_at()` is the shared "was it true on day X" test.
- **Supersession that closes, never deletes.** `memlib.supersede()` and `memlib.py supersede <old> <new>`: the old record becomes `superseded`, gets `superseded_by`, and its `valid_to` is closed at the new record's `valid_from` (or its `date`). Intake candidates may carry `supersedes: <pm-id>`; `merge(..., supersedes=)` then takes over the `subject_key` without a conflict.
- **Confidence and freshness on facts.** Optional `confidence` (the graph's enum; `inferred` needs `gap`), `review_by` (or null + `review_never_reason`) and `gap`.
- **Tier backfill.** `tools/backfill.py tier` proposes tiers for untiered facts (heuristics in `tools/classify.py`, fail-safe toward higher tiers); writes only with `--apply`, line-preserving; skips proposals that would make a record invalid.
- **Weekly stale report.** `tools/stale_report.py` writes `data/reports/STALE.md` (ids and counts only): past `review_by`, past the age limit for the memory class (`stale_after_days`, default 365), live facts whose `valid_to` has passed, graph records past `review_by`, untiered count. Workflow template `templates/workflows/stale-report.yml`.
- **Sensitive-category policy.** `docs/SENSITIVE-CATEGORIES.md`, template `templates/data/SENSITIVE_POLICY.json` (health, children, finances, estate, beliefs, location: extracted, tier, readers, expiry, proactive_use) and validator `tools/sensitive_policy.py check|show`, which enforces framework floors (estate never extracted; health and children tier 3, index-only at most; no proactive use at tier 3). Missing file = note, exit 0.
- **Memory class.** Optional `memory_class` (`episodic` | `semantic` | `rule`) with read-time defaults from `tools/classify.py`; `backfill.py class` proposes values. No data moves. (Named `memory_class` because `kind` is already a required field with other values.)
- **Search layer.** `tools/search.py query|build|status`: a derived SQLite FTS5 index (stdlib only) at `.memory-index/search.sqlite`, self-ignoring and in `.gitignore`, auto-rebuilt on any change to the fact store or edges. Honours valid time (`--as-of`), hides superseded facts outside their window and returns the replacement instead, never indexes tombstoned or revoked records, `--max-tier` (untiered = tier 3), `--category`, `--class`, `--entity [--expand]` through graph edges, flags for conflict-pending, non-authoritative, past review_by. Optional local embeddings hook (off by default, no network), fused by reciprocal rank fusion. `docs/SEARCH.md`.
- **Memory eval harness.** `tools/memeval.py`: questions from the data layer (`files.eval_questions`, default `eval/QUESTIONS.jsonl`); categories single-fact, temporal, multi-hop, superseded, should-refuse; metrics recall, hit rate, stale-answer rate, leak count; thresholds; in-memory index (writes nothing). Ten synthetic example questions plus their invented fact store in `templates/eval/`; CI job template `templates/workflows/memeval.yml`; `docs/MEMEVAL.md`.

#### Changed
- `SCHEMA.md`: new optional fields, Valid time and Memory class sections, supersession rule. `HARNESS_CONTRACT.md`: commands 6-8, invariants I8 (index never committed, dead records never indexed) and I9 (supersession closes, never deletes), schema_version 1.0 -> 1.1.
- `config.py` defaults and both config files: `files.sensitive_policy`, `files.eval_questions`, `search_index`, `search.embeddings`, `stale_after_days`.
- `AGENTS.md` / `AGENTS-BASE.md` load order: look facts up through search instead of loading the store whole.
- CI: the root workflow's personal-memory job adds a sensitive-policy check and `memeval.py --max-leaks 0` (both pass with a note until the data files exist).
- `test_templates.py`: maps `SENSITIVE_POLICY.json`; ignores the owner's private `eval/` directory.

#### Not included
- No per-agent scoped access. No review panel.
- `framework/README.md`: the export scan is a net, not a proof; a person reviews the export before it is shared.
- `tools/safefs.py` (new): no-follow, descriptor-based (openat-style) reads and writes. The search index is built in memory and read and written only through no-follow descriptors held on its folder; `search_index` must be `<folder>/<name>.sqlite` in a folder dedicated to the index (only the index and its own `.gitignore`), never a file at the root, a `.git*` path, or a folder shared with the data directory. The stale report is written the same way, and only when the data directory is inside the repository. The search tier ceiling now applies to the matching record before supersession is followed, so a record above the ceiling never routes to its replacement or appears in a flag.

### Overlay settings (project-template and harness)
- project-template `tools/model-guard`: local skips for folders as well as files. `MODEL_GUARD_SKIP_DIRS` (new) and `MODEL_GUARD_SKIP_FILES`, comma-separated, or a JSON config file (`{"skip_dirs": [...], "skip_files": [...]}`) at `--config FILE`, `$MODEL_GUARD_CONFIG` or `./.model-guard.json`. A name matches anywhere, an entry with `/` matches one path; a missing or malformed config exits 2 without repeating its values. Ships with no local names.
- harness `tools/runstatus` and `tools/ledger-guard`: every default can come from a shared harness config file (`$HARNESS_CONFIG`, else `~/.harness/config.json`; keys `runs_dir`, `ledger`, `tz`, `tz_label`, `ledger_guard_state`); environment variables still win. runstatus gains `HARNESS_TZ_LABEL` / `tz_label` for the label printed after times. A malformed config is ignored with one warning.
- harness `AGENTS.base.md`: load `AGENTS.local.md` (the installation's own additions, never shipped or replaced by an update) right after the rulebook. `README.md` documents the overlay files (`AGENTS.local.md`, `README.local.md`, `<name>.local.md` notes, live `routing.yaml` or `$HARNESS_ROUTING`) and the config keys; `examples/routing.example.yaml` says where live rules go.
- `tools/upstream`: a release never ships a `*.local.*` file (the manifest build refuses one), so overlay files never collide with an update.
- Copier commands in the READMEs pin v0.3.0.

### Orchestrator lease (harness)
- `docs/orchestrator-lease.md` (new) and a line in `AGENTS.base.md`: the holder renews the lease by heartbeat until the owner calls a handoff; handoff or takeover only on the owner's explicit word; no admin or forced takeover on a missing-holder or stale-job alert (alert the owner); handoff runbook: flush memory to the personal memory store, verify (covered, superseded or missing; missing must be empty), then wipe the outgoing orchestrator's local memory.

### Kit fixes (from a consuming repo's independent review)
- project-template `tools/deploy`: `--emergency-rollback` now accepts only `wrangler rollback <version>` plus `--message TEXT`, `--name WORKER` and `--yes`/`-y`, each at most once; `--config`, `--env` and every other flag are refused (77), and so is a set `CLOUDFLARE_ENV` (88), as for deploys.
- project-template `tools/model-guard`: symbolic links (files or folders, including a linked folder anywhere on a path named on the command line, top-level folder included) are never followed or read; folders are walked and files read through no-follow descriptors, and a named path with a `..` segment is refused.
- project-template `.github/workflows/model-guard.yml`: `actions/checkout` pinned to the v4.2.2 commit SHA.
- `tools/upstream/update.py`: every write, delete and restore of an update walks the path from the repository root with `O_NOFOLLOW`, so a symbolic link that appears after the plan's path check is refused instead of written through.
- `tools/upstream`: optional `overlay` list in `.upstream.json` (or `update.sh ... --overlay PATH`): release paths the consumer owns (its own `AGENTS.md`, `CLAUDE.md`, `docs/STATUS.md`, `AGENTS.base.md`, `README.md`, ...). Updates never write or remove them, the drift check skips them, and they need no expiring exception.
- The project-template kind now ships `tools/upstream/tests/test_upstream.py` (pytest), so every consuming repo tests its own copy of the update and drift tools.

<!-- arch-impact:start (generated by the publisher from the release diff; do not edit) -->
### Architecture impact

Material paths changed from v0.2.0 to v0.3.0 (framework, rules and AGENTS files, schedules and orchestrator, routing, privacy gate, workflows):

- **schedules and orchestrator** (1): added `harness/docs/orchestrator-lease.md`
- **routing** (1): modified `harness/examples/routing.example.yaml`
- **rules and AGENTS files** (3): modified `harness/AGENTS.base.md`; modified `personal-memory/AGENTS.md`; modified `personal-memory/framework/AGENTS-BASE.md`
- **workflows** (4): modified `.github/workflows/ci.yml`; modified `.github/workflows/upstream-drift.yml`; modified `project-template/.github/workflows/model-guard.yml`; modified `project-template/template/.github/workflows/model-guard.yml`
- **framework** (33): added `personal-memory/framework/.gitignore`; modified `personal-memory/framework/HARNESS_CONTRACT.md`; modified `personal-memory/framework/README.md`; modified `personal-memory/framework/SCHEMA.md`; modified `personal-memory/framework/docs/EXTRACTION-SPEC.md`; added `personal-memory/framework/docs/MEMEVAL.md`; added `personal-memory/framework/docs/SEARCH.md`; added `personal-memory/framework/docs/SENSITIVE-CATEGORIES.md`; added `personal-memory/framework/templates/data/SENSITIVE_POLICY.json`; modified `personal-memory/framework/templates/data/reports/README.md`; added `personal-memory/framework/templates/eval/FACTS.example.jsonl`; added `personal-memory/framework/templates/eval/QUESTIONS.example.jsonl`; modified `personal-memory/framework/templates/memory.config.example.json`; added `personal-memory/framework/templates/workflows/memeval.yml`; added `personal-memory/framework/templates/workflows/stale-report.yml`; added `personal-memory/framework/tests/test_classify.py`; added `personal-memory/framework/tests/test_freshness.py`; added `personal-memory/framework/tests/test_memeval.py`; added `personal-memory/framework/tests/test_search.py`; added `personal-memory/framework/tests/test_sensitive_policy.py`; modified `personal-memory/framework/tests/test_templates.py`; added `personal-memory/framework/tests/test_validtime.py`; added `personal-memory/framework/tools/backfill.py`; added `personal-memory/framework/tools/classify.py`; modified `personal-memory/framework/tools/config.py`; modified `personal-memory/framework/tools/factcheck.py`; modified `personal-memory/framework/tools/intake.py`; added `personal-memory/framework/tools/memeval.py`; modified `personal-memory/framework/tools/memlib.py`; added `personal-memory/framework/tools/safefs.py`; added `personal-memory/framework/tools/search.py`; added `personal-memory/framework/tools/sensitive_policy.py`; added `personal-memory/framework/tools/stale_report.py`
<!-- arch-impact:end -->

## v0.2.0
Adoption tooling: consume this kit by tag and keep your private parts as an overlay.
- `UPSTREAM-MANIFEST.json` (new, at the root of every release): SHA-256 of every upstream-owned file per kind, at the path a consumer keeps it (personal-memory: `framework/**`; project-template: `template/**`, `tools/**`; harness: its files at their own paths). Generated and checked by `tools/upstream/manifest.py`.
- `tools/upstream/update.sh vX.Y.Z` (copy `tools/upstream/` into your repo's overlay): clean tree required, works on branch `upstream/vX.Y.Z`, verifies the tag's commit and re-derives the manifest from the tagged files, vendors files byte for byte or runs `python3 -m copier recopy --vcs-ref`, rewrites `.upstream.json` (`repo`, `tag`, `commit`, `manifest_sha256`, `paths`, `exceptions`), runs your `tools/upstream/post-update` hook, all or nothing (paths confined to the repo, no symbolic links followed, every touched file journaled, Copier rendered from the verified snapshot). First adoption: `--init KIND`. v0.1.0 has no manifest, so the first pinnable release is v0.2.0.
- `tools/upstream/drift_check.py` and the reusable workflow `.github/workflows/upstream-drift.yml`: vendored files byte-equal to the pinned manifest, Copier files equal to a fresh recopy (`git diff --exit-code`), `.rej` files, conflict markers and expired exceptions fail; `--verify-remote` catches a moved tag.
- Emergency fixes: scoped exceptions in `.upstream.json` (`path`, `sha256`, `expires` in UTC, `reason`); kept across updates until upstream carries the fix or they expire.
- `tools/upstream/workflows/upstream-upgrade.yml` (template): weekly on Mondays and on demand; picks the highest stable tag, does nothing if it equals the pin or the open upgrade PR, else opens one draft PR "upgrade to vX.Y.Z" with a GitHub App token (`ARCH_REFRESH_APP_ID`, `ARCH_REFRESH_APP_PRIVATE_KEY`); the update and tests run in a job with no secrets; conflicts get the `needs-conflict-resolution` label and fail CI.
- Every release entry now carries a generated Architecture impact section.
- personal-memory: the export test runs in a copy that is not a git checkout; the subdirectory workflow that never ran in this repo is removed and its export check now runs in the root CI (a repo created with `kind=personal-memory` no longer gets `.github/workflows/ci.yml`; copy the steps from this repo's CI if you want them).

<!-- arch-impact:start (generated by the publisher from the release diff; do not edit) -->
### Architecture impact

Material paths changed from v0.1.0 to v0.2.0 (framework, rules and AGENTS files, schedules and orchestrator, routing, privacy gate, workflows):

- **rules and AGENTS files** (1): modified `AGENTS.md`
- **workflows** (4): modified `.github/workflows/ci.yml`; added `.github/workflows/upstream-drift.yml`; removed `personal-memory/.github/workflows/ci.yml`; added `tools/upstream/workflows/upstream-upgrade.yml`
- **framework** (1): modified `personal-memory/framework/tests/test_export.py`
<!-- arch-impact:end -->

## v0.1.0
- personal-memory: framework (schema, intake, merge, takeout, triage, privacy gate, graph checks, 258 tests) with a synthetic example data set; guidance on what to capture and what never to capture.
- project-template: Copier template with the harness rules, agent entry files (AGENTS.md, CLAUDE.md, Gemini settings), setup skill, guarded deploy and model-guard tools.
- harness: provider-neutral rulebook (orchestrator, cross-vendor review, gates, cost), lifecycle, trust and cost docs, adapters for Claude Code, Codex, Gemini CLI and any AGENTS.md agent; runstatus and ledger-guard helpers.
- One root `copier.yml` creates either a project or a personal-memory repo.
