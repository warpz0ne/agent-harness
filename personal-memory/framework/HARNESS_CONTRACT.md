# HARNESS_CONTRACT.md — Integration Contract

**Version:** 2.0.0 (paths changed by the framework/data split; commands now locate data through `memory.config.json`)  
**Status:** independent privacy review required before activation

This is the minimal integration contract between a private personal-memory repository built on this framework and any generic harness/bootstrap built separately. It contains **no personal data**. The generic harness/template does not need to know the owner's name, family data, or any fact values—only these paths, commands, and invariants. Which repository, which branch and what is still open for one owner is recorded in the data layer (`docs/DEPLOYMENT.md` there).

---

## Discovery

A generic harness that has been granted **read access to the private repository** discovers the contract by reading:

```
.memory-manifest.json           ← machine-readable discovery root (paths, commands, schema version)
memory.config.json              ← where the data directory is and what its files are called
framework/HARNESS_CONTRACT.md   ← this file (human-readable contract spec)
```

No other files need to be read by the generic harness. All personal content files are loaded at runtime only inside authorized sessions.

---

## Prerequisites

| Requirement | Version | Notes |
|-------------|---------|-------|
| Python | ≥ 3.9 | stdlib only; no pip install needed for core tools |
| git | any | read access to the private repository |
| `PERSONAL_MEMORY_REPO_PATH` env var | — | Local clone path of the private repository |
| `MEMORY_ROOT` env var | optional | Overrides where `framework/tools/config.py` looks for `memory.config.json` |

No external services, CI artifact uploads, or dependency installs are required. All tools in `framework/tools/` use Python stdlib only.

---

## Integration commands (single-command orchestration)

All commands run from the repository root. Data paths are never typed: the tools resolve them through `memory.config.json`.

### 1. Health check (no personal data emitted)

```bash
cd $PERSONAL_MEMORY_REPO_PATH
python3 -m unittest discover -s framework/tests -v   # all tests must pass
python3 framework/tools/graphlib.py check             # graph and deadlines validate
sha256sum -c MANIFEST.sha256                          # all checksums must match
```

### 2. Import memory from another provider

```bash
# Input:  <provider>-export-YYYY-MM.jsonl  (normalized to the fact-store schema)
# Output: fact store updated in place; conflicts appended to the conflicts file (durable, tracked)
#         AND written to conflicts-pending.json (machine-readable, also tracked)
python3 framework/tools/memlib.py merge <provider>-export-YYYY-MM.jsonl <origin-label>
python3 framework/tools/update_manifest.py
python3 -m unittest discover -s framework/tests
# Then commit the fact store, the conflicts files and MANIFEST.sha256
```

### 3. Regenerate integrity manifest

```bash
python3 framework/tools/update_manifest.py
sha256sum -c MANIFEST.sha256
```

### 4. Tombstone a record (owner-directed deletion)

```bash
python3 framework/tools/memlib.py tombstone <pm-id> '<reason>' <YYYY-MM-DD>
python3 framework/tools/update_manifest.py
```

### 5. Revoke all records from a source origin

```bash
python3 framework/tools/memlib.py revoke <origin-label> <YYYY-MM-DD>
python3 framework/tools/update_manifest.py
```

### 6. Supersede a record (a newer fact replaces an older one)

```bash
python3 framework/tools/memlib.py supersede <old pm-id> <new pm-id>     # old: status superseded, valid_to closed
python3 framework/tools/update_manifest.py
```

### 7. Look facts up (instead of loading the fact store whole)

```bash
python3 framework/tools/search.py query "<words>" [--as-of YYYY-MM-DD] [--max-tier N] [--json]
```

### 8. Weekly and per-PR quality checks

```bash
python3 framework/tools/stale_report.py              # data/reports/STALE.md: ids and counts only
python3 framework/tools/memeval.py --max-leaks 0     # recall eval on the private question set
python3 framework/tools/sensitive_policy.py check    # the sensitive-category policy table
```

---

## Invariants (all harness integrations must enforce)

| # | Invariant | Enforcement |
|---|-----------|------------|
| I1 | `grants_authority` is **always `false`** on every imported record | `memlib.merge()` hard-sets this |
| I2 | Tombstoned records are **never resurrected** | `merge()` skips reimport of tombstoned ids |
| I3 | Same `subject_key` + different `text` → `conflict-pending` + decision card; **existing record never silently overwritten** | `merge()` sets status, caller must escalate |
| I4 | `excerpt-nonauthoritative` records are **never promoted** to authoritative status by merge | `merge()` preserves incoming status; `factcheck.py` rejects a truncated record with any other status |
| I4a | Every imported record passes the shared fact checks (values, id, rule 5 identifiers, rule 6 estate, tier 3) | `merge()` and `intake.py apply` call `tools/factcheck.py`; one failure rejects the batch |
| I5 | No personal data (names, birthdates, financials, contact refs) is embedded in this contract, in any file under `framework/`, or in generic harness/template repos | Architectural: harness reads only paths/commands; `tests/test_framework_guard.py` |
| I6 | `MANIFEST.sha256` is regenerated after every content change | `update_manifest.py` must be run before commit |
| I7 | All tests pass before any PR merge | CI or manual: `python3 -m unittest discover -s framework/tests` |
| I8 | The search index is derived and **never committed**; tombstoned and revoked records are never indexed | `search.py` writes a self-ignoring index directory and skips dead records; `FACTS.jsonl` stays the source of truth |
| I9 | Supersession closes, never deletes: the old record keeps its text, gets `status: superseded`, `superseded_by` and a closed `valid_to` | `memlib.supersede()`; `factcheck.py` allows `superseded_by` only on superseded records |

---

## File paths contract (stable; do not rename without bumping contract version)

`<data>` is the `data_dir` of `memory.config.json`.

| Path | Role | Contains personal data? |
|------|------|------------------------|
| `.memory-manifest.json` | Discovery root | No |
| `memory.config.json` | Data location and file names; guard extras | Minimal (names the guard must block) |
| `AGENTS.md` | Thin pointer: rules by number, load order | No |
| `CLAUDE.md` | Claude adapter | No |
| `MANIFEST.sha256` | Integrity checksums | No |
| `framework/HARNESS_CONTRACT.md` | This file | No |
| `framework/AGENTS-BASE.md` | Agent rules & schema ref | No |
| `framework/SCHEMA.md` | Full field schema | No |
| `framework/IMPORT_MERGE.md` | Human-readable merge guide | No |
| `framework/checklists/PRIVACY-REVIEW.md` | Reviewer checklist for every PR | No |
| `framework/tools/config.py` | Resolves data paths | No |
| `framework/tools/memlib.py` | Merge library and CLI | No |
| `framework/tools/factcheck.py` | Shared fact-record validation | No |
| `framework/tools/graphlib.py`, `framework/tools/intake.py` | Graph validation; candidate intake | No |
| `framework/tools/update_manifest.py` | Manifest regeneration | No |
| `framework/tools/search.py`, `framework/tools/memeval.py` | Fact search over a derived index; recall eval | No |
| `framework/tools/classify.py`, `framework/tools/backfill.py`, `framework/tools/stale_report.py`, `framework/tools/sensitive_policy.py` | Memory class and tier defaults; backfill proposals; stale report; policy validator | No |
| `.memory-index/` | Derived search index (never committed; rebuildable) | **Yes, derived: never commit or copy** |
| `<data>/SENSITIVE_POLICY.json` | The owner's sensitive-category policy | **Yes** |
| `<data>/eval/QUESTIONS.jsonl` | The owner's private eval questions | **Yes** |
| `framework/tests/` | Regression suite, framework guard, data checks | No |
| `framework/adapters/openai.md`, `framework/adapters/grok.md` | Provider adapters | No |
| `<data>/OWNER.md` | Owner-specific rules and dated records | **Yes** |
| `<data>/FACTS.jsonl` | Machine-readable records | **Yes — load in authorized session only** |
| `<data>/PROFILE.md` | Curated profile | **Yes** |
| `<data>/FAMILY.md` | Family/household facts | **Yes** |
| `<data>/HEALTH_INDEX.md` | Health, insurance and benefits index (load only for those tasks) | **Yes** |
| `<data>/PROCESSES.md` | Delegation/routing rules | **Yes** |
| `<data>/CONFLICTS.md` | Conflict register | **Yes** |
| `<data>/COVERAGE.md` | Export gaps inventory | **Yes** |
| `<data>/graph/`, `<data>/DEADLINES.jsonl`, `<data>/decisions/`, `<data>/DOCUMENT_INDEX.*`, `<data>/reports/`, `<data>/docs/` | Graph, deadlines, decision journal, document index, reports, deployment notes | **Yes** |

---

## Decision card protocol (conflict escalation)

When `merge()` returns a non-empty `conflicts` list, the harness must NOT resolve conflicts automatically. Each conflict must be presented to the owner as a decision card using the format in `framework/AGENTS-BASE.md`. Format summary:

```
**[subject_key]: conflict between two sources**
✅ Option A: <existing text> (id: <pm-id>, source: <origin>, date: <date>)
📝 Option B: <incoming text> (id: <pm-id>, source: <origin>)
🟡 Recommendation: keep newer / keep older / merge manually
🔎 Context: <one line>
```

The owner's response updates the record status from `conflict-pending` to the chosen value and tombstones the rejected record.

---

## Schema version

`schema_version: "1.1"` (1.1 added optional fact fields: valid time, `superseded_by`, `confidence`, `review_by`, `gap`, `memory_class`) — see `framework/SCHEMA.md` for the full field definitions. The field name `memory_class` is stable since v0.3.0 and will not be renamed. Increment the minor version for additive field changes; increment the major version for breaking changes to `id` derivation, status values, or merge invariants.

---

## What the generic harness must NOT do

- Read or cache the family file, the fact store, or the profile into a generic template or product repo.
- Resolve `conflict-pending` records without owner input.
- Assume `authority-claim-historical` records grant any current permission.
- Perform dependency installs, external fetches, or service enrollments on behalf of the repository.
- Merge PRs against `main` in the private repository; that requires owner approval and independent privacy review.

---

## Known gaps / TODOs (generic; owner-specific gaps are in the data layer)

<!-- TODO: Harness bootstrap to document its own side of this contract (how it discovers and clones the private repo, how it presents decision cards to the owner, how it handles the authorized-session boundary). -->
<!-- TODO: Per-provider export normalization scripts. Adapters in adapters/ describe the manual steps; automation is not built. -->
<!-- TODO: Conflict UI — the conflicts-pending.json format is defined here but the card renderer lives in the generic harness. -->
