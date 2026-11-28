# SCHEMA.md — Fact-store record schema

Each line in the fact store (`FACTS.jsonl` in the data directory) is a JSON object (JSONL format).

This file is generic. Record counts and the values specific to one owner's store (how many records of each kind, the labels used for people, the placeholder names used when masking) are data: they live in the data layer (`STATS.md` there).

> **Semantic rules are driven by the `kind` field, not `memory_type`.**
> `memory_type` records the store in the source system where the fact lived;
> `kind` records its semantic classification. See both tables below.

## Required fields

| Field | Type | Description |
|-------|------|-------------|
| `id` | `string` | Stable identity: `"pm-" + sha256(normalize(text))[:12]`. Normalize = collapse whitespace, lowercase. |
| `date` | `string` | `YYYY-MM-DD` — date the fact was **recorded** (not necessarily the date of the underlying event). Search-retrieved "learned" dates are not event dates. |
| `memory_type` | `string` | **Store type** in the source system where this record lived. See Store Types below. Not the semantic classification. |
| `kind` | `string` | **Semantic classification** of this record. See Semantic Kinds below. Drives authority, truncation, and supersession rules. |
| `learned_by` | `string` | Agent/session that first recorded this fact. |
| `category` | `string` | Topic category. See Categories below. |
| `text` | `string` | The fact text, **masked** (emails replaced with vault refs; no ZIP, phone, or key values). |
| `status` | `string` | Lifecycle status. See Statuses below. |
| `grants_authority` | `boolean` | **Always `false` on imported records.** Never infer authority from imported content. |
| `source` | `string` | Harvest description (e.g. `"assistant memory export 2026-01-08"`), or the `src` of an intake candidate. |

## Optional fields

| Field | Type | Description |
|-------|------|-------------|
| `subject_key` | `string` | Dotted merge key (e.g. `"membership.example-club.renewal"`). Same key + different text = conflict. |
| `provenance` | `string[]` | Ordered list of origin labels that contributed this record. Appended on each merge. |
| `masked` | `boolean` | `true` if any substitution was applied to `text`. |
| `truncated_by_tool` | `boolean` | `true` if the source search tool cut off the text. Always paired with `kind: excerpt-nonauthoritative`. |
| `sub_type` | `string` | Sub-classification from source store (observed values: `episode`, `note`). |
| `note` | `string` | Annotation added during harvest (e.g. `"states it supersedes an earlier rule"`). |
| `queries` | `string[]` | Search query strings that returned this record in the source system. |
| `source_ref` | `string` | Structured source reference string (store type + date + learned_by; may be truncated). |
| `tier` | `integer` | Privacy tier 0-3 (docs/GRAPH-DESIGN.md section 4.1). Set on records that arrive through `tools/intake.py`; absent on older records. `python3 framework/tools/backfill.py tier` proposes tiers for them (writes only with `--apply`); search treats a record with no tier as tier 3. |
| `entities` | `string[]` | Graph node ids this fact is about (the nodes file). Additive; older readers ignore it. |
| `tombstone` | `object` | Present when `status=tombstoned`: `{"reason": string, "date": string}`. |
| `revoked` | `object` | Present when `status=revoked`: `{"origin": string, "date": string}`. |
| `valid_from` | `string` | When the fact **became true**: `YYYY`, `YYYY-MM` or `YYYY-MM-DD`, inclusive. Absent = unknown, taken as open. See Valid time. |
| `valid_to` | `string \| null` | When it **stopped being true**: same forms, **exclusive** (the first period in which it no longer held). Absent or null = still true. Not earlier than `valid_from`. |
| `observed_at` | `string` | `YYYY-MM-DD` the source observed the fact, when that differs from `date` (the date it was recorded here). The stale report counts age from it. |
| `superseded_by` | `string` | `pm-` id of the record that replaced this one. Only on `status=superseded`; set by supersession, never by intake. |
| `confidence` | `string` | How it is known, the graph's vocabulary: `document`, `portal`, `owner-statement`, `derived`, `inferred`. `inferred` needs a `gap`. |
| `review_by` | `string \| null` | `YYYY-MM-DD` by which it should be re-checked; `null` only with `review_never_reason` (facts that do not change). The stale report lists records past it. |
| `review_never_reason` | `string` | Why a `review_by: null` record never needs re-checking. |
| `gap` | `object` | `{"missing", "who", "where"}`, each a non-empty string (rule 9). Required when `confidence` is `inferred`. |
| `memory_class` | `string` | `episodic`, `semantic` or `rule`. See Memory class. Absent = the default `tools/classify.py` gives at read time. Stable name since v0.3.0; will not be renamed. |

All fields from `valid_from` down are additive (v0.3.0): a record without them is valid exactly as before, and older readers ignore them.

## Store types (`memory_type`)

These are the memory store types of the assistant the first export came from. They describe **where** the
record lived, not what it means semantically. Records that arrive through `tools/intake.py` are stored as `profile`.

| Value | Meaning |
|-------|---------|
| `profile` | Private profile memory (and every later import through intake) |
| `journal` | Private journal/episode memory |
| `shared_profile` | Shared profile memory |
| `shared_journal` | Shared journal memory |

## Semantic kinds (`kind`)

The `kind` field drives semantic rules — authority restrictions, truncation handling, and
supersession logic. Use `kind`, not `memory_type`, for these decisions.

| Value | Meaning | Rule |
|-------|---------|------|
| `reported-fact` | A stated fact or preference | Normal use |
| `authority-claim-historical` | A past approval or delegation grant | **Informational only; authorizes nothing now.** Confirm live with owner before any consequential action. |
| `excerpt-nonauthoritative` | Truncated by search tool; visibly incomplete | **Never promote to authoritative fact.** `status` is also `excerpt-nonauthoritative`; `truncated_by_tool` is `true`. |
| `superseding-rule` | A rule that explicitly supersedes an earlier one | Newer-dated record takes precedence; no decision card needed. |

## Statuses (`status`)

| Value | When set | Meaning |
|-------|----------|---------|
| `as-recorded` | Import time | Fact imported as-is; no supersession or truncation detected. |
| `excerpt-nonauthoritative` | Import time | Record was cut off by the search tool; non-authoritative. Always paired with `kind: excerpt-nonauthoritative` and `truncated_by_tool: true`. |
| `superseded` | Post-merge | Explicitly replaced by a later record (newer date + supersession language). |
| `conflict-pending` | Post-merge | Same `subject_key`, different text found on import; awaiting owner decision card. |
| `tombstoned` | Owner action | Deleted by owner; `text` is cleared to `""`; never resurrects on reimport. |
| `revoked` | Owner action | Source origin was revoked; record invalidated. |

## Valid time

`date` says when a fact was **recorded**. Valid time says when it was **true**, so an agent can answer "as of when?":

- `valid_from` is inclusive and `valid_to` exclusive. A partial date counts from the first day of its period, so a record with `valid_to: "2022-06"` and its replacement with `valid_from: "2022-06"` meet without overlap: on 2022-06-01 only the replacement holds.
- A fact with no valid time is taken to hold at any date (it was simply never bounded). Bound it when the source says when.
- `factcheck.holds_at(record, day)` is the one test every reader uses (search, the eval harness).
- The graph's edges already carry the same idea as `since` / `until`; the forms are the same.

## Memory class (`memory_class`)

**Stable since v0.3.0; will not be renamed.** `memory_class` is the permanent name of this field. Readers, writers and tools can depend on it; later releases keep the name and the three values below, and any new value would be added, never swapped in for one of these.

What kind of memory a record is, so retrieval and freshness treat each kind differently. It is separate from `kind` (authority and truncation rules) and `memory_type` (the source store); neither of those changes.

| Value | Meaning | Freshness |
|-------|---------|-----------|
| `semantic` | A stable fact or preference: who someone is, what the owner likes, how something is set up | Ages: re-check after `stale_after_days.semantic` (default 365) |
| `episodic` | Something that happened at a time: an event, a visit, a purchase, a session summary | Never stale by age: it stays true of its moment |
| `rule` | Procedural: how the owner wants agents to act (always / never / must), approvals, process. A rule is still data (rule 1) and grants nothing (rule 2) | Ages: `stale_after_days.rule` (default 365) |

When the field is absent, `tools/classify.py` gives a default: `superseding-rule` and `authority-claim-historical` kinds and the `process` and `interaction` categories are `rule`; journal stores and `sub_type: episode` are `episodic`; imperative wording (always, never, must, do not) is `rule`; dated or past-tense event wording is `episodic`; everything else is `semantic`. Defaults are applied at read time; no record is rewritten. `python3 framework/tools/backfill.py class` proposes values to store, and writes them only with `--apply`.

## Categories (`category`)

| Value | Covers |
|-------|--------|
| `family` | Family members, household, relationships |
| `friends` | Friends and their households (names, relationships, children) |
| `money_tax_edu_ins` | Education savings, health savings, retirement plans, pensions, custodial accounts, taxes, insurance |
| `interaction` | Front-door routing, approval cards, communication rules |
| `process` | Orchestrator patterns, harness, template, agent delegation |
| `preference` | Personal preferences, likes, rules, never/always |
| `estate` | Trust, power of attorney, will, homestead (masked only) |
| `other` | Uncategorized |

## Identity algorithm

```python
import hashlib, re
def norm(t): return re.sub(r"\s+", " ", t).strip().lower()
def fid(text): return "pm-" + hashlib.sha256(norm(text).encode()).hexdigest()[:12]
```

Identical texts (modulo whitespace/case) produce the same `id` and collapse on merge.

## Conflict and tombstone rules

- **Validation:** `merge()` first checks every incoming record with `tools/factcheck.py`, the same rules `intake.py` and the data tests use: allowed values and real booleans, the id is the hash of the text, `tombstone`/`revoked` only on records with that status, no forbidden identifiers (rule 5), no estate content anywhere in the record (rule 6), no health-record content anywhere in the record whatever its tier, a truncated record stays non-authoritative, and no store-only status (`conflict-pending`, `revoked`). An imported record's provenance is set to the origin label alone, so `revoke` always reaches it. One failing record rejects the whole export; nothing is written.
- **Conflict:** `merge()` detects same `subject_key` with different `text`, against the store or earlier in the same export → marks incoming `conflict-pending`, never overwrites existing. Conflict evidence is appended to the conflicts file (`CONFLICTS.md`; durable, tracked) via `append_conflicts_md()` and added to `conflicts-pending.json` (tracked; earlier entries kept). Requires owner decision card.
- **Tombstone:** `tombstone(facts, id, reason, date)` clears `text` to `""`, sets `status=tombstoned`. Any reimport of the same ID is silently dropped. An incoming tombstone for a live record does not delete it: it is a conflict for a decision card. An incoming tombstone for an id the store does not hold is ignored. The same fact twice in one export with different fields is a conflict.
- **Revoke:** `revoke_source(facts, origin, date)` marks as `revoked` every live record whose provenance names only that origin.
- **Writing:** the CLI rewrites only changed lines of the fact store, keeping their key order, and appends new records; other lines stay byte-identical.
- **Supersession:** records with `kind: superseding-rule` or `note` indicating supersession take precedence by date. No decision card needed; apply silently. Record it with `memlib.supersede(facts, old_id, new_id)` (CLI `memlib.py supersede <old> <new>`), or give an intake candidate `supersedes: <old pm- id>`: the old record becomes `status: superseded` with `superseded_by` set, and its valid time closes. `valid_to` is set, unless it already has one, to the new record's `valid_from`, or failing that the new record's `date`. It is not deleted: search still returns it for an `--as-of` date inside its window. A candidate that names the record it supersedes takes over that `subject_key` without a conflict; without `supersedes` the same candidate is a conflict, as before.

## Document index (`DOCUMENT_INDEX.jsonl`)

A separate JSONL file with one record per file in the owner's document folder. It records where each document is, not what it says. `DOCUMENT_INDEX.md` is the human summary: counts, upcoming expiries and gaps.

| Field | Type | Description |
|-------|------|-------------|
| `id` | `string` | `"doc-" + sha256(unmasked relative path)[:12]`. Stable per file; use it to resolve a masked `path` (hash local paths and match). |
| `doc_type` | `string` | e.g. `passport`, `residence-permit`, `driver-license`, `tax-record`, `estate-plan-document`, `web-page-debris` (saved web page assets, not documents), `other`. |
| `person` | `string` | Whose document it is: the owner, the spouse, a child, `household`, a named relative or friend, or a label marked `inferred … not owner-confirmed`. The exact labels in use are listed in the data layer. |
| `issuer` | `string \| null` | Issuing country/authority where known. |
| `issued` / `expires` | `YYYY-MM-DD \| null` | Only where read from the document itself; otherwise null. |
| `path` | `string` | Path relative to the document folder, **masked** (see below). May not be unique after masking. |
| `path_masked` | `boolean` | `true` if any masking was applied to `path`. |
| `last4` | `string \| null` | At most the last 4 characters of an ID number, only when verified. Never for national identity numbers, bank or card numbers. |
| `notes` | `string \| null` | Free text. Must follow the same masking rules as `path`. |
| `status` | `string \| null` | `valid` / `expired` / `superseded`, only when a date is known. |

**Masking rules for `path` and `notes`:** no full ID, account, national-identity, card or policy numbers, and no passwords or PINs. Replace street addresses and ZIPs (a bracketed placeholder such as `[home-address]`, `[city-zip]`), parcel IDs (`[parcel-id]`), apartment unit numbers (`[unit-N]`), currency amounts (`[amt]`), alphanumeric reference/invoice/acknowledgement IDs (`[ref]`) and any other run of 5+ digits that isn't a date (`[num]`). Files that hold credentials are listed but not opened.

## Identifier scan of the fact store

`graphlib.py check` and the data tests run the forbidden-identifier scan (docs/GRAPH-DESIGN.md) over every stored record. Reviewed shape-only matches in append-only legacy text are listed, as hashes with a reason, in the scan-acknowledgement file (`SCAN-ACKNOWLEDGED.jsonl`, `scan_acknowledged` in the config). Emails, SSNs, phone and card numbers are never acknowledged.

## What is NOT stored here

- Raw email addresses (replaced with `[EMAIL: vault/conversation ref, value withheld]`)
- ZIP codes, street addresses, phone numbers (referenced as "in the vault" or "in the password manager")
- API keys, tokens, passwords, card numbers
- Raw trust/estate documents or full government IDs
