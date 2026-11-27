# EXTRACTION-SPEC — how any agent turns a source into candidate records

Status: in use. Applies to every extractor, from any provider. It works inside rules 1 to 10 of AGENTS-BASE.md and the owner's own decisions recorded in the data layer (`OWNER.md`, `PROCESSES.md`); it never loosens them. Nothing here grants authority.

This file is part of the framework: it names no person and no account. "The owner" is the person the memory is about; "the household" is the owner's spouse or partner and children. Data file names are relative to the data directory named in `memory.config.json`.

## 1. Output: three candidate files per run, outside the repo

Write to the run's scratch folder (never into the repo, never to any other service):

| File | One JSON object per line | Validated by |
|---|---|---|
| `<source>-facts.jsonl` | candidate facts | `python3 framework/tools/intake.py check <file>` |
| `<source>-decisions.jsonl` | candidate decision records | `graphlib.validate_decisions` |
| `<source>-deadlines.jsonl` | candidate deadlines | `graphlib.validate_deadlines` |
| `<source>-report.md` | counts, what was skipped and why, questions for the owner | read by the lead |

The lead validates, de-duplicates, merges and opens the pull request. Extractors never edit repo files, never push, never message sessions.

### Candidate fact (see `tools/intake.py` docstring)

```json
{"text": "...", "date": "YYYY-MM-DD", "category": "...", "subject_key": "domain.entity.attribute",
 "src": "source:mail:<message id>", "tier": 1, "learned_by": "<run label>", "kind": "reported-fact",
 "entities": ["per-<slug>"], "note": "optional"}
```

- One atomic statement per record. The text says how it is known: "per a 2026-02-03 notice from the insurer", "in the owner's own words in a 2025-01-20 email", "per the event title in the family calendar".
- `date` is the date of the source item (message date, file modified date, event date), not today.
- `src` uses the connector's opaque id: `source:<system>:<opaque id>`, where `<system>` is a short lowercase label for the connector (for example `mail`, `drive`, `calendar`, `meetings`). Use one label per connector and keep it stable. Opaque ids are allowed only in `src`.
- `subject_key`: reuse an existing key when the fact is about the same thing (list the keys of the configured fact store with `python3 -c "import sys,json;sys.path.insert(0,'framework');import tools.config as c;print(sorted({json.loads(l).get('subject_key') for l in open(c.path('facts'))} - {None}))"`). Same key and different text becomes a conflict for the owner, so do not invent a second key for the same attribute, and do not reuse a key for a different attribute.
- `entities`: graph node ids from the nodes file when the fact is about one of them. Do not invent node ids.
- Optional (v0.3.0, `SCHEMA.md`): `valid_from` / `valid_to` when the source says when the fact was true (`YYYY`, `YYYY-MM` or `YYYY-MM-DD`; `valid_to` exclusive); `observed_at` when the source observed it on a different day than `date`; `confidence` (`document`, `portal`, `owner-statement`, `derived`, or `inferred` with a `gap`); `review_by`; `memory_class` (`episodic`, `semantic`, `rule`); `supersedes: <pm- id>` when the source explicitly replaces a stored fact (the old one is closed, not left as a conflict). Leave out what the source does not say.
- Labels (`learned_by`, origin) must not contain a run of 5+ digits: write dates in them as `2026-01-15`.

### Candidate decision (nodes of type `decision`, docs/GRAPH-DESIGN.md 2.1)

```json
{"id": "dec-2025-01-20-<slug>", "type": "decision", "label": "...", "status": "active", "tier": 1,
 "attrs": {"domain": "...", "decided_on": "YYYY-MM-DD", "situation": "...", "options": ["...", "..."],
           "chosen": "...", "stated_reason": "... or null", "reason_source": "stated | inferred",
           "recommended_by_agent": null, "stakes": "low | medium | high", "reversible": true, "outcome": null},
 "provenance": [{"src": "source:mail:<id>", "date": "YYYY-MM-DD"}], "confidence": "owner-statement",
 "last_verified": "<today>", "review_by": null,
 "review_never_reason": "a past decision does not change; its outcome is reviewed separately",
 "grants_authority": false}
```

- Domains: money, insurance, benefits, health, kids-education, travel, home, vehicles, career, work, software-product, software-architecture, agents-process, privacy-security, social, shopping. (Estate decisions are not extracted: rule 6.)
- Only decisions **the owner** made. A decision is a choice between options with a visible outcome: the owner booked, bought, enrolled, declined, chose a vendor, set a rule, approved a design. Not every email is a decision.
- `stated_reason` is the owner's own reason, in the owner's words or a close paraphrase. If none was given, `reason_source: inferred`, `stated_reason: null`, and a `gap` `{"missing": "the owner's reason", "who": "owner question", "where": "daily cards"}`.
- `confidence`: `owner-statement` when the owner's own words show the choice; `document` when a confirmation or receipt shows it; `derived` otherwise.

### Candidate deadline (deadlines-file shape, docs/GRAPH-DESIGN.md 3.2)

Only dated obligations: renewals, premiums, filings, expiries, enrolment windows, school dates that need an action. `id` `ddl-<slug>`; `recurrence` `{"freq": "yearly", "month": M, "day": D}` for yearly items; `action` is a reminder for the owner in plain words, never an instruction to an agent.

## 2. What to record and what never to record

**Record:** facts about the owner and the household: what the owner does, owns (by institution and type), pays for, is enrolled in, plans, decided and why; where things are (document X is in drive folder Y); dated obligations; the owner's preferences and principles in the owner's own words; relationships to other people (name, relationship, context) only as far as needed.

**Never record (skip the item, count it in the report):**

- Email addresses, phone numbers, street addresses, ZIP codes, account / policy / member / group / loan / ID / card numbers (last 4 only where SCHEMA.md allows), passwords, codes, PINs, links, subject lines verbatim, file names that contain any of those.
- Message bodies or document text copied wholesale. Paraphrase the fact in one sentence.
- Credentials, one-time codes, password resets, security alerts: do not open (skip by sender type or subject pattern).
- Estate content (trusts, wills, powers of attorney, beneficiaries of estate documents, estate attorneys): skip entirely; count it. Rule 6.
- Third parties' private matters (their health, money, family, work problems), even when they appear in the owner's mail. Other people appear only as a relationship and the context of the owner's decision.
- Health and children's records: name-only by default — who, kind of record, year, provider type. No conditions, results, medications, body parts, procedures. Tier 3. (Reading contents needs a purpose the owner approved; the owner's decision on this is recorded in the data layer.)
- Children: school, grade, activity, schedule pattern and "a form is on file" facts only, tier 3, plus sports results (meet times, bests, placings) where the owner's decision in the data layer allows them. No grades/marks, no behaviour, no health.
- Balances and salary figures: only if the fact's purpose needs it, with an as-of date, tier 2. Otherwise skip.
- Anything from a shared document that belongs to someone else (a community organisation ledger, another family's data).

## 3. Tiers

| Tier | Use for |
|---|---|
| 0 | agent rules, tooling, project process |
| 1 | identity basics, relationships, education, work, preferences, travel, hobbies |
| 2 | accounts by institution and type, policies, tax, property, vehicles, immigration, business entities, amounts |
| 3 | anything about health, and anything about the children |

## 4. Report (`<source>-report.md`)

Counts: items listed, opened, skipped by reason (noise, credential, estate, third-party, health contents, children's records, duplicate); candidates written per file; tool calls; errors verbatim. Then up to 5 precise owner questions that the source raised and only the owner can answer, each with 2-4 options, ★ on the most likely, and "I want to add something (type below)". No personal identifiers in the report either.

## 5. Hygiene

Large connector results may be saved automatically to temporary files outside the repo. At the end of the run, delete every temporary file the run created or caused, except the four output files. Say in the report that you did.

## 6. Framework and data (rule 10)

Candidates, reports and anything else that names a person or carries a personal value go to the data layer only. If an extraction run shows that a tool, a validator or this spec needs to change, that change is written generically (synthetic examples) under `framework/`, in its own commit.
