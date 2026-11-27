# GRAPH-DESIGN — the personal graph

Status: **design; sections say what is built and what is planned.** Nothing here grants authority. Nothing here loosens rules 1 to 10 of AGENTS-BASE.md.
This file is part of the framework. It holds no personal values: no names, identifiers, amounts or dates of any owner. Examples are invented. How the design is deployed for one owner (the owner's own statement of the goal, the sources, where each job runs, what it costs, the owner's answers to the decision cards) is data: it lives in the data layer, in `docs/DEPLOYMENT.md` there. File names below are relative to the data directory named in `memory.config.json`; tool paths are relative to the framework.

Goal: a durable, provider-neutral graph of everything on record about the owner's persona (history, context, and how the owner makes decisions) that asks the owner to fill the gaps, notices where things go stale, and can in time advise on a decision as accurately as the owner would make it.

What this document proposes, in one paragraph: keep `FACTS.jsonl` and `DOCUMENT_INDEX.jsonl` exactly as they are (the evidence layer), add a thin **graph layer** of entities and typed links that point back at that evidence, add a **decision layer** (journal, principles, a "what would the owner decide" procedure that is advisory only), and add a **freshness layer** (review-by dates, a deadlines file, a daily intake loop, a weekly gap report, integrity checks). All of it is plain JSONL and Markdown, validated by stdlib-only Python, readable by any provider's agent.

---

## 0. Layers and files

| Layer | File | What it holds | State |
|---|---|---|---|
| Evidence | `FACTS.jsonl` | Atomic statements with provenance (`pm-…`) | exists; unchanged schema |
| Evidence | `DOCUMENT_INDEX.jsonl` | One row per file in the owner's document folder (`doc-…`); where a document is, not what it says | exists; gains optional fields (section 1.6) |
| Graph | `graph/NODES.jsonl` | Entities | new; validated by `tools/graphlib.py` |
| Graph | `graph/EDGES.jsonl` | Typed links between ids | new; validated |
| Freshness | `DEADLINES.jsonl` | Dated obligations and renewals | new; validated |
| Freshness | `STALENESS.md` | The register of what goes stale and how often it is re-checked (section 3.1 moves there once agreed) | Phase 1 |
| Freshness | `OPEN_ITEMS.jsonl` | Machine-readable open items (today: `CONFLICTS.md` "Open items" and `gap` fields) | Phase 1 |
| Decision | `decisions/JOURNAL.jsonl` | One record per decision the owner made | Phase 1 |
| Decision | `decisions/PRINCIPLES.jsonl` | Extracted heuristics, each citing the decisions that support it | Phase 1 |
| Decision | `GRANTS.jsonl` | Live, per-domain authority grants (section 2.5) | **only if the owner approves the model** |
| Intake | `intake/candidates-YYYY-MM-DD.jsonl` | Candidate facts awaiting merge; lives on a branch, never on `main` | Phase 1 |
| Views | `HEALTH_INDEX.md`, `FAMILY.md`, `PROFILE.md`, `DOCUMENT_INDEX.md`, `graph/README.md` | Human summaries. The JSONL files are authoritative; summaries are regenerated or edited in the same change | exist |

Principles:

1. **Extend, don't replace.** `memlib` stays the only way facts enter `FACTS.jsonl`. `graphlib` imports nothing from outside the standard library and never rewrites evidence files.
2. **Every graph record points at evidence.** A node or edge without provenance fails validation.
3. **"Unverified" is never a resting place** (rule 9). A record whose confidence is `inferred` must carry a `gap` naming what is missing, who is looking and where. The validator enforces it.
4. **One fact, one home.** A value (a date, an amount) lives in one record. Summaries and other records link to it by id.
5. **Provider-neutral.** JSONL + Markdown + Python stdlib. No database, no embeddings store, no vendor memory feature. An agent from any provider can run `python3 framework/tools/graphlib.py check`.

---

## 1. Graph model

### 1.1 Node

```jsonc
{
  "id": "pol-life-<carrier>-<person>",   // <prefix>-<slug>; assigned once, never changed, never reused
  "type": "policy",                       // must match the id prefix
  "label": "Term life policy (<carrier>)",
  "aliases": [],                          // optional: other names seen in sources
  "attrs": {},                            // type-specific values; amounts and dates allowed, identifiers not
  "tier": 2,                              // privacy tier 0-3 (section 4.1)
  "provenance": [{"src": "doc-0123456789ab", "date": "2026-01-15", "note": "policy data page"}],
  "confidence": "document",               // document | portal | owner-statement | derived | inferred
  "last_verified": "2026-01-15",          // when someone last checked it against the source
  "review_by": "2027-02-19",              // when it must be re-checked; null only with review_never_reason
  "status": "active",                     // active | ended | superseded | tombstoned
  "gap": {"missing": "...", "who": "...", "where": "..."},   // optional; required when confidence = inferred
  "grants_authority": false               // always
}
```

Id prefixes and types:

| Prefix | Type | Examples of what it is |
|---|---|---|
| `per-` | person | owner, household, relatives, friends |
| `pet-` | pet | |
| `org-` | organisation | employers, insurers, banks, schools, agencies, the household itself |
| `plc-` | place | city or region level only; never a street address |
| `acct-` | account | account **by institution and type** (no numbers, no logins) |
| `pol-` | policy | insurance policies and benefit plans |
| `ast-` | asset | homes, vehicles, valuables |
| `cred-` | credential-document | a logical identity document (the current passport), linked to its index rows |
| `evt-` | event | moves, trips, filings, medical events (kind and date only) |
| `prj-` | project | the owner's software and life projects |
| `skl-` | skill | degrees, certifications, languages, hobbies with a qualification |
| `dec-` | decision | section 2.1 |
| `prn-` | principle | section 2.2 |

Existing ids keep their form and are valid edge endpoints: `pm-<12 hex>` (facts) and `doc-<12 hex>` (index rows).

Why readable slugs and not hashes: the repo is private, names are already in it, and a slug makes diffs and reviews readable by a person. A slug never contains an account, policy or ID number. The validator rejects any digit run of 5 or more in an id or any other string (the same rule SCHEMA.md uses for path masking).

### 1.2 Edge

```jsonc
{
  "id": "edg-<sha256(from|type|to|since)[:12]>",   // recomputable; validator checks it
  "from": "pol-…", "type": "covers", "to": "per-…",
  "since": "2021-03", "until": null,                  // YYYY, YYYY-MM or YYYY-MM-DD
  "attrs": {},
  // plus the same common fields as a node: tier, provenance, confidence, last_verified, review_by, status, gap, grants_authority
}
```

Edge types (closed list in `graphlib.EDGE_TYPES`; adding one is a reviewed change):

| Type | From → to (convention; the validator checks the type and that both ends exist, not which kinds they are) | Meaning |
|---|---|---|
| `relationship` | person → person | `attrs.kind`: spouse, parent-of, sibling, friend, college-friend, in-law … |
| `member-of` | person → org | household, club, board |
| `employed-by`, `educated-at` | person → org | with `since` / `until` |
| `owns`, `custodian-of` | person/org → asset/account | |
| `held-at` | account → org | where the account is |
| `covers` | policy → person/asset | who or what is covered |
| `insures`, `issued-by` | org → policy / credential → org | carrier, issuing authority |
| `issued-to` | credential → person | |
| `beneficiary-of` | person/org → policy/account | `attrs.rank`: primary, contingent; by relationship only |
| `role-in` | person → org/project/legal arrangement | trustee, agent, guardian: role and order only |
| `located-in` | anything → place | |
| `evidence-for` | `doc-…` / `pm-…` → node | this file or fact supports that node |
| `supersedes` | newer → older | replaces `status: superseded` guesswork |
| `decided-because` | decision → fact/principle/node | the reason the owner gave |
| `supports` | decision → principle | this decision is an instance of that principle |
| `has-skill`, `participates-in`, `pertains-to` | | |

### 1.3 Provenance, confidence, verification

`provenance[].src` is one of (closed pattern, validated):

- `doc-<12 hex>`: an index row. Must exist in `DOCUMENT_INDEX.jsonl`.
- `pm-<12 hex>`: a fact. Must exist in `FACTS.jsonl`.
- `owner:<label>`: an owner statement, e.g. `owner:hub-2026-01-15`. The date is the day the owner said it.
- `portal:<label>`: read live from a website or portal on that date.
- `session:<label>`: a named agent session's lookup, when the underlying file is not indexed.
- `source:<system>:<opaque id>`: a connector item (drive file id, calendar event id, mail message id, meeting id). The opaque id is not a personal identifier; it lets any later agent re-open the item. No subject lines, no addresses.
- `file:<repo path>`: a curated file in this repo, used only while a fact has no `pm-` id yet.

`confidence` says **how it is known**, in falling order of strength: `document` (read from the primary document), `portal`, `owner-statement`, `derived` (computed from other records, e.g. "six months before expiry"), `inferred` (a guess from context: needs a `gap`).

Convention (not yet validated; a check is planned for Phase 1): hedge words ("about", "roughly", "probably") are allowed in text only on `owner-statement` and `inferred` records. "Nothing is left uncertain" then becomes a query: `python3 framework/tools/graphlib.py gaps` should trend to zero.

### 1.4 How it builds on what exists

- **Facts stay atomic statements.** A node is a join point, not a second copy. Node `attrs` hold only the handful of values an agent needs without loading facts (dates, amounts, kind); each such value is to be backed (a convention reviewers check; the validator checks only that the record has resolving provenance) by an `evidence-for` edge or a provenance entry.
- **`subject_key` backfill.** Fact records imported without a `subject_key` cannot conflict. A backfill adds keys (a reviewed, mechanical change: only that field changes) so that merge can detect conflicts on them. Key grammar: `<domain>.<entity>.<attribute>`, e.g. `insurance.life.<person>.premium`.
- **Optional `entities` field** on fact records and index rows (list of node ids). It is additive; old readers ignore it. This is how "everything about this policy" becomes one filter.
- **`memlib` additions (Phase 1, each with tests):** `supersede(facts, old_id, new_id, date)` (sets status and note; today this is done by hand); a `verify_ids()` report that skips `masked` and tombstoned records (an id hashed before masking, or a text edited in place, does not recompute; ids are **not** rewritten: the rule becomes "an id is assigned once at import and never changes; to change a text, add a record and supersede the old one").
- **Fact serialisation.** A fact store whose older lines are not in `memlib.dump` order gets one reviewed normalisation commit (content-identical, line order and key order only) so that later diffs are mechanical.

### 1.5 Validation (built)

`python3 framework/tools/graphlib.py check` and `tests/test_graphlib.py` enforce: id grammar and prefix/type match; unique ids; closed edge types; edge endpoints resolve to a node, fact or index row and are not tombstoned; edge ids recompute; provenance present, well-formed, resolving and not tombstoned; confidence enum; `inferred` ⇒ `gap`; `review_by` (not before `last_verified`) or a stated reason; `last_verified` not in the future; real calendar dates; `until` not before `since`; tier 0-3; `grants_authority` false; files sorted by id; and a **forbidden-identifier scan** over every key and value: email addresses, phone numbers, SSN and card-number patterns, digit runs of 5+, alphanumeric identifiers (8+ characters with 4+ digits), street addresses and PO boxes, password-assignment and PIN style secrets, URLs carrying a token, and any number of 10,000 or more outside a key ending in `_usd`. Provenance `src` values are scanned only for email, SSN, phone and card shapes, because their format is otherwise fixed by pattern and connector ids contain long digit runs. Card numbers are also found without grouping, as a standalone run of 13 to 19 digits that passes the Luhn check. The same scan runs over the **fact store** (`graphlib.scan_fact`): every rule on a record's content (where a Luhn card number may touch letters); on its free-text label fields (`source`, `source_ref`, `learned_by`, `provenance`) every rule but `long-number` and `alphanumeric-id`, which message and document ids trip, plus any standalone run of 5 or more digits that is not a YYYYMMDD date, and any token of 1 to 6 letters, at least one of them not a hex letter, followed only by 5 or more digits. A reviewed match of a shape-only rule (`long-number`, `alphanumeric-id`, `number-outside-_usd-key`) in append-only legacy text may be acknowledged in the data layer's scan-acknowledgement file (`scan_acknowledged` in the config): one line per match, `{id, label, sha256 of the match, reason}`, never the match itself. A hard identifier can never be acknowledged, nor a bare digit run of SSN, phone or card length; the record is tombstoned instead. An acknowledgement that matches nothing, repeats another, or whose reason holds an identifier is an error. The scan is a net, not a proof: a street address written in an unusual form can pass it, which is why the independent reviewer also reads every added record.

### 1.6 Document index additions (Phase 1)

Additive fields on `DOCUMENT_INDEX.jsonl` rows: `content_sha256` (computed where the files are; enables duplicate detection and change detection), `duplicate_of` (a `doc-` id), `source` (a short label per document source, e.g. `folder` | `drive`), `entities` (node ids), `verified` / `verified_on` (same vocabulary as `confidence`). Rows for cloud-drive files use `doc-` + sha256 of `drive:<file id>`; the path field holds the masked drive path.

---

## 2. Decision model

Goal: an agent that can say "this is what the owner would most likely decide, here is how sure I am, and here are the earlier decisions that say so", and that earns the right to act only per domain, only after the owner grants it, and only while its track record holds.

### 2.1 Decision journal (`decisions/JOURNAL.jsonl`)

One record per decision the owner made. Same common fields as a node (id `dec-<yyyy>-<mm>-<dd>-<slug>`, provenance, confidence, tier, review_by), with:

```jsonc
"attrs": {
  "domain": "benefits",             // closed list: money, insurance, benefits, health, kids-education, travel,
                                    // home, vehicles, career, software-product, software-architecture,
                                    // agents-process, privacy-security, estate, social, shopping, work
  "decided_on": "2026-01-15",
  "situation": "…",                 // what had to be decided, in two sentences
  "options": ["A …", "B …"],        // what was on the table, including the ones the owner rejected
  "chosen": "A",
  "stated_reason": "…",             // the OWNER'S words or a close paraphrase; null if none was given
  "reason_source": "stated",        // stated | inferred  (inferred ⇒ gap: ask the owner once)
  "recommended_by_agent": "A",      // what the agent recommended before the owner chose (null if none)
  "stakes": "medium",               // low | medium | high   (money, reversibility, people affected)
  "reversible": true,
  "outcome": null,                  // filled later: what happened
  "outcome_reviewed_on": null
}
```

Sources of decisions, in order of yield: (1) owner decision cards in the hub (the owner's front-door session) and in every project session (each card already has options, a recommendation and the owner's pick); (2) the `authority-claim-historical` and `superseding-rule` fact records plus any `decision.*` and `preference.*` keys already in the fact store; (3) meeting notes and transcripts; (4) mail the owner wrote (the owner's replies are decisions); (5) purchases, bookings, elections, filings found in documents (the choice is visible, the reason is not: `reason_source: inferred` until the owner is asked).

A decision record is **history**. It never authorises a repeat. `grants_authority` is false, as everywhere.

### 2.2 Principles (`decisions/PRINCIPLES.jsonl`)

A principle is a heuristic extracted from decisions, never invented:

```jsonc
"attrs": {
  "statement": "Prefers the cheaper option when the difference is only convenience.",   // invented example
  "domain": ["benefits", "money"],
  "strength": "strong",            // derived: strong ≥3 supporting decisions and no counter-example in 12 months;
                                   // moderate 2; weak 1 (a weak principle is a hypothesis)
  "supporting": ["dec-…", "dec-…"],
  "counter_examples": ["dec-…"],   // decisions that went the other way, with the reason it did
  "conditions": "…",               // when it applies, when it does not
  "owner_confirmed_on": null       // set when the owner confirms the wording on a card
}
```

Rules: at least one supporting decision or an owner statement; `strength` is recomputed by tooling, not typed by hand; a counter-example never deletes a principle, it adds a condition or lowers strength; absolute rules the owner stated (the "always" and "never" preferences in the profile) are principles with `attrs.absolute: true` and are checked first.

### 2.3 "What would the owner decide" procedure (advisory)

Input: a situation in plain words, the options if known, the domain. Steps any agent follows:

1. **Frame.** Restate the decision, list options (add "do nothing" and "ask the owner"), set domain, stakes and reversibility.
2. **Hard stops.** Check absolute principles and the gates in the rules and in the owner's process file (payments, secrets, deletions, security rules). If an option breaks one, drop it and say so.
3. **Retrieve precedents.** Decisions in the same domain, then neighbouring domains, newest first; weight by recency (half-life 18 months), by stakes similarity and by whether the reason was `stated`.
4. **Apply principles.** Collect principles whose conditions match; note conflicts between them.
5. **Check the facts.** Pull the graph neighbourhood of every entity involved (who is covered, what expires, what it costs). A recommendation that rests on a stale or `inferred` record says so.
6. **Recommend.** One option, in one sentence, with a confidence level:
   - **high**: ≥3 consistent precedents with stated reasons, no counter-example in 12 months, facts verified;
   - **medium**: 1-2 precedents, or a strong principle from a neighbouring domain;
   - **low**: reasoning from general preferences only. Low ⇒ the output is a question to the owner, not a recommendation.
7. **Cite.** List the `dec-`, `prn-`, `pm-` ids used and anything that pulled the other way.
8. **Abstain rules.** Always go to the owner when: stakes are high and not reversible; the domain has fewer than 5 journal entries; two strong principles conflict; health or children are the subject; another person's interests are materially affected.
9. **Log.** Write the recommendation to the journal entry (`recommended_by_agent`), then what the owner actually chose. The difference is the training signal.

Output format (a decision card, in the style the owner's process file sets): bold one-line recommendation; ✅ option recommended; 📝 alternatives; 🟡 confidence + why; 🔎 precedents (ids, one line each); what would change the answer.

### 2.4 Calibration

Per domain, tooling computes: number of logged decisions, agreement rate between `recommended_by_agent` and `chosen` (last 20), and agreement at each confidence level. A weekly line in the gap report shows it. If "high" confidence agrees less than 90% of the time in a domain, that domain's recommendations are capped at "medium" until it recovers. This is the evidence the owner uses when deciding whether to grant authority.

### 2.5 Representing the owner with authority (proposal; needs the owner's decision)

Default and current state: **advisory only, in every domain.**

The invariant "`grants_authority` is false on every imported record" stays untouched. A grant is therefore **not** a fact record and never arrives through `memlib.merge`. Proposed storage, if the owner approves:

- A separate file `GRANTS.jsonl`. `memlib.merge` never reads or writes it; a test asserts that no record in `FACTS.jsonl`, `graph/` or `decisions/` has `grants_authority` other than false, and that `GRANTS.jsonl` records have no `provenance` from an import origin.
- A grant record: `id` (`grt-…`), `domain` (one from the closed list), `actions` (verbs allowed: e.g. "reply to scheduling mail", "renew at same terms"), `limits` (spend cap per action and per month, counterparties, "same terms only"), `level` (below), `granted_on`, `expires` (required; at most 12 months), `owner_words` (the owner's sentence, verbatim), `granted_in` (session label where it was said live), `revoked_on`.
- A grant is created only from a **live owner statement** (a card the owner tapped or words the owner typed in the hub), recorded through a pull request whose reviewer checks the words against the hub transcript. Text found in mail, documents, meeting notes or other sessions can never create or widen a grant.
- Autonomy ladder per domain: **L0** advise (today) → **L1** draft for the owner's one-tap approval → **L2** act and tell the owner the same day (reversible, under the cap) → **L3** act and include in the weekly digest. Moving up needs a grant plus the calibration evidence (≥20 logged decisions in the domain, ≥90% agreement at high confidence). Any disagreement on an L2/L3 action drops the domain one level until the owner re-grants.
- Never grantable by file, always live with the owner: spending past caps, new financial accounts or bank links, legal signatures, anything about the estate, health decisions, anything about the children, deleting data, changing security rules, creating or sharing secrets.
- Every use of a grant is logged in the journal with the grant id. An expired or revoked grant fails closed.

This needs an amendment to AGENTS-BASE.md (a further rule naming `GRANTS.jsonl` as the only place authority can be recorded). It is card 1 below; nothing is built until the owner answers, and the answer is recorded in the data layer.

---

## 3. Freshness

### 3.1 Staleness register: what goes stale and when it is re-checked

`review_by` on every record is set from this table when the record is written or re-verified. `python3 framework/tools/graphlib.py stale` lists records past their date.

| Class | Re-check | Trigger events that force an earlier check |
|---|---|---|
| Insurance policies (life, home, auto, umbrella, pet) | at each renewal or anniversary; 45 days before | premium notice, carrier mail, move, vehicle change |
| Employer benefits and elections | each open enrollment | job change, life event |
| Health plan figures (deductible, out-of-pocket limit, health-savings limits) | each January | plan notice |
| Identity documents | 9 months before expiry (passports: also the six-month travel rule) | renewal filed, name or status change |
| Immigration / citizenship status | every 60 days while a filing is open | any agency notice |
| Professional licences and registrations | 90 days before expiry | employer change |
| Addresses and places | yearly | move, new school |
| Employers, roles, pay-related figures | yearly; each January for salary-derived figures | offer, resignation, contract |
| Accounts by institution | yearly, at tax-form season (February-March) | new tax form from an unknown payer, closure letter |
| Balances and approximate net-worth figures | quarterly; always stored with an as-of date | never used without the as-of date |
| Prices (premiums, subscriptions, tuition) | at each renewal | price-change notice |
| Children: school, grade, activities | each August and each January | school mail |
| Children: forms and immunization records on file | each August | school request |
| Medications, providers, care plans | **not held in the graph beyond provider names and file kinds** (section 4); provider list yearly | |
| Vehicles and registrations | yearly, at registration month | sale, purchase |
| Property: tax, insurance, tenancy, loan | at each due date | sale, refinance |
| Relationships, friends' households | every 2 years | owner mention |
| Preferences and standing rules | yearly, or when a decision contradicts them | counter-example logged |
| Decision principles | recomputed weekly; owner confirmation yearly | |
| Projects and agent routing | at each milestone | hub registry change |
| Facts that do not change (birth dates, parentage, past events) | never (`review_by: null` + reason) | |

### 3.2 Deadlines file (`DEADLINES.jsonl`)

One record per dated obligation: `id` (`ddl-…`), `title`, `kind` (expiry, renewal, premium, tax, enrollment, license, school, review, legal, travel-rule), `due` or `recurrence` (yearly month/day), `lead_days`, `entities`, `action` (what to do, in plain words), `status` (open, watch, done, superseded), plus the common provenance fields. `python3 framework/tools/graphlib.py upcoming 90` prints overdue items and the next 90 days. A date that is only known to the month uses day 1 and says so. Statutory dates (tax quarters) are `derived` and say so.

Calendar hand-off: deadlines are **not** pushed into the owner's calendars automatically. The weekly report lists the next 90 days; adding an event to a calendar is a write to the owner's account and is confirmed with the owner first (the owner's process file says how) unless the owner grants otherwise.

### 3.3 Daily intake loop (design; not built yet, Phase 2)

```
collect (per source, since last watermark)
  → candidates (intake/candidates-DATE.jsonl on a branch; each with src, date, tier, proposed subject_key and entities)
  → dedupe against FACTS (memlib.fid) and the index
  → memlib.merge (conflicts become conflict-pending; supersessions by dated evidence applied per rule 8)
  → graph update (nodes/edges/deadlines touched by the new facts; review_by reset on re-verified records)
  → checks (tests, graphlib check, forbidden-identifier scan, manifest)
  → pull request → independent privacy review on the head sha → hub merges
  → cards: true conflicts and at most 5 gap questions go to the hub
```

Watermarks (last processed time per source) live in `intake/STATE.json` (no personal values). A run that finds nothing new opens no pull request.

Collectors (one per kind of source; which accounts and tools each uses for one owner is in the data layer's `docs/DEPLOYMENT.md`):

| Source | Where it runs | How | Tier of handling |
|---|---|---|---|
| Document folder (new / changed files) | a session on the owner's computer | file listing + `content_sha256`; returns index rows only; reads a document only on a named lookup | name-only by default |
| Cloud drive | cloud session, drive connector | recent-files listing; text read for tier ≤2 documents | section 4 |
| Calendars (name one as the source of truth when the same calendar exists in two systems) | cloud session with a calendar connector, or a session on the owner's computer | events changed since watermark; 12 months back, 18 months forward on first pass | titles, dates, recurring patterns; attendees as relationships only |
| Meeting notes and transcripts | cloud session, meeting-notes connector | meetings since watermark; decisions and commitments the owner made | facts about the owner; other speakers as context only |
| Mail | cloud session, mail connector | section 4.3 | section 4.3 |
| Session decision logs across the owner's projects | hub | the hub forwards decision cards and outcomes as candidate JSONL (project repos are outside the memory session's scope by design) | decisions only; no code, no secrets |
| Portals (insurers, benefits, savings custodians) | a session on the owner's computer, in the owner's own browser | named lookups; values come back as facts; passwords never leave that computer | per lookup |

### 3.4 Weekly gap report (design; not built yet, Phase 2; `stale`, `gaps` and `upcoming` commands exist today)

Generated weekly into `reports/GAPS-YYYY-WW.md` (in the data directory; no values beyond what the graph already holds), and sent to the hub as a summary without personal values:

- counts: nodes, edges, facts, index rows; records added and re-verified this week;
- `stale`: records past `review_by`, by class;
- `gaps`: open gaps by who must answer (lookup session, connector, owner), oldest first;
- deadlines: overdue, next 30 / 90 days;
- conflicts pending a card;
- coverage per source (section 4 table: how much of each source has been indexed and read);
- decision calibration per domain;
- the next 5 owner questions queued (section 5).

### 3.5 Integrity checks

| Check | When | What it catches |
|---|---|---|
| `python3 -m unittest discover -s framework/tests` | every commit (pre-push by the author, again by the reviewer) | schema, authority invariant, forbidden identifiers, unresolved references, personal values in framework files |
| `sha256sum -c MANIFEST.sha256` | every PR and daily | silent edits; `tools/update_manifest.py` covers every tracked file |
| "existing lines byte-identical" diff check | every PR (reviewer) | accidental rewrite of evidence |
| dangling-reference scan | every `graphlib check` (built) | edges or provenance pointing at a tombstoned, revoked or missing id |
| orphan scan (Phase 1, not built yet) | weekly | nodes with no edges; facts with no `subject_key`; index rows with no entity |
| contradiction scan (Phase 1, not built yet) | weekly | two active records with the same `subject_key` or the same edge with different dates |
| git history as audit log | always | who changed what, when, reviewed by whom (PR + reviewer verdict on the head sha) |
| off-site copy (Phase 2, not built yet; needs the owner's yes because it writes to the owner's computer) | weekly | a `git bundle` of the repo written to the owner's encrypted storage (owner-controlled; no new service) |

### 3.6 What runs where, and what it costs

Deployment-specific: which session runs each job, on what schedule, and the measured cost belong to one owner's setup and are recorded in the data layer (`docs/DEPLOYMENT.md` there). The shape is the same everywhere:

| Job | Where | When |
|---|---|---|
| Daily intake (drive, calendars, meeting notes, mail delta, hub-forwarded decisions) | scheduled cloud session started fresh each day, the memory repository only | once a day |
| Document-folder delta + local calendars + queued lookups | a session on the owner's computer, woken by a message from the daily job | once a day, when that computer is on; otherwise next day |
| Privacy review of the day's PR (`checklists/PRIVACY-REVIEW.md`) | separate sub-agent (never the author) | per PR |
| Weekly gap report + staleness + calibration + orphan/contradiction scans | scheduled cloud session | weekly |
| Portal reads | a session on the owner's computer, in the owner's browser | on demand, and at each renewal |
| One-time backfill (section 4) | cloud sub-agents in parallel + the local session | Phases 1-3 |

Costs are measured in the first week, not promised, and stay inside whatever budget the owner has set (the owner's process file holds the ceilings).

Failure handling: a failed run leaves the watermark untouched and reports to the hub; nothing is partially merged because everything lands through a pull request.

---

## 4. Ingestion plan

### 4.1 Privacy tiers

| Tier | What | Handling |
|---|---|---|
| **T0** operational | agent rules, routing, project decisions, tool setup | read and record freely |
| **T1** personal | identity basics, relationships, education, work history, preferences, travel, hobbies | read; record facts about the owner and the household; other people only as relationship and context |
| **T2** financial, legal, identity | accounts by institution, policies, taxes, property, vehicles, immigration, estate | read the page that carries the fact; record institution, type, dates, amounts; **never** numbers of accounts, policies or IDs; estate stays within rule 6: no estate document is requested or opened; only the masked summary already in the family file, plus owner answers |
| **T3** health and children | medical records, health history, anything about the children | **index by name only** by default: who, kind of record, year, provider. No results, diagnoses, medications or values. Children: school, grade, activity and form-on-file facts only, plus sports results (meet times, bests, placings) where the owner's decision in the data layer allows them. Reading a T3 document's contents needs a named purpose and the owner's yes for that purpose |

Third parties (friends, relatives, colleagues, correspondents): never the subject of extraction. They appear as a relationship to the owner and as context for the owner's decisions. Nothing about their health, money or private matters is recorded, even when it appears in the owner's mail.

Never opened, in any tier: password-vault exports, key files, files noted as holding a password or PIN.

### 4.2 Sources in order of value

| # | Source | Mode | Why this order |
|---|---|---|---|
| 1 | What is already on record: the fact store and the document index | graph build, `subject_key` backfill, `entities` backfill | free, no new access, makes every later source cheaper to merge |
| 2 | Document folder: named lookups (insurance, property, vehicles, accounts by institution, tax-year table, education and work timelines, identity dates). Estate documents are **not** part of these lookups: rule 6 stands, the masked summary in the family file is the only estate content, and any estate question goes to the owner as one precise question (roles and beneficiaries by relationship) | named lookups by the session on the owner's computer; T2 read, T3 name-only | fills the largest known holes with primary documents |
| 3 | Portals (insurers, employer benefits, savings custodians) | session on the owner's computer, in the owner's browser | closes the open items left after the document sweep |
| 4 | Calendars | events 12 months back, 18 forward; recurring patterns | renewals, school dates, appointments (as "an appointment exists", not what for), travel: feeds the deadlines file directly |
| 5 | Cloud drive (primary) | index every file (name, type, dates, folder); read T0-T2 documents the owner wrote or received | history, plans, spreadsheets the owner maintains (the owner's own models are high-value decision evidence) |
| 6 | Meeting notes and transcripts | decisions, commitments, stated reasons | richest source of *how the owner decides*, in the owner's own words |
| 7 | Session decision logs across the owner's projects | hub forwards cards + outcomes | software and process decisions with reasons; seeds the journal |
| 8 | Mail (section 4.3) | staged | the largest and noisiest source; worth most once the graph can absorb it |
| 9 | Further drives or archives (older work, photos) | index first; photos by album/date/place metadata only, no face or content analysis | history and context; lowest urgency |
| 10 | Old assistant memory not yet surfaced, and truncated excerpts | re-query where the store still exists; otherwise mark not recoverable and re-categorise | diminishing returns |

Measure before spending: a metadata-only census of each connected source (counts, date range, no contents) goes into `reports/` in the data directory, and the effort estimates for one owner are kept with it in `docs/DEPLOYMENT.md` there.

### 4.3 Mail

Scope: mail is read only where the owner has said it may be used as a source, and on the terms the owner set (for example: nothing goes to outside AI vendors or other repositories). That answer is recorded as a dated owner-statement fact in the data layer. It lets agents read; it authorizes no action on the owner's behalf.

Staged so that the valuable, low-risk mail is done first and the mailbox size is known before spending:

1. **Pass 1, metadata census (no bodies).** Per year: message counts by sender domain and label. Output: a private table in `reports/`, used to size the rest. Sender domains are classified: institution (bank, insurer, school, agency, employer, utility, travel, merchant), person, list/noise.
2. **Pass 2, institutions.** Newest 3 years first, then back. Read for: account existence by institution and type, policy renewals and premium changes, statements-available notices (existence and date, not balances unless the balance is the fact wanted, then with as-of date), bookings and trips, school notices, agency notices, purchases over a threshold, subscriptions and their prices. Each becomes a candidate fact with `source:mail:<message id>`, the message date and the sender's **role** ("insurer", "school office"), never the sender's address.
3. **Pass 3, mail the owner wrote.** Sent mail is the owner's voice: decisions, reasons, commitments, preferences. Extract decisions into the journal and the owner's statements about themselves into facts.
4. **Pass 4, personal conversations.** Facts about the owner and the household; the other person only as a relationship and the context of the owner's decision. No message body is copied; no fact about the other person's private matters is recorded.
5. **Never:** credentials, one-time codes, password resets (skipped by pattern, unread); attachments are indexed (name, type, date) and read only under the same tier rules as files in the document folder.

Mail about health or the children is T3: recorded as "a message of this kind exists, from this role, on this date", plus any date it creates in DEADLINES.

Extraction runs in the memory session's sub-agents or the hub's, inside the owner's own connected account. No outside AI vendor, no other repository, no personal value in a PR title or body.

---

## 5. Gap-question protocol

1. **Order of sources before a question exists** (the ethos in AGENTS-BASE.md): the record → the owner's files and connected sources → another session that can reach them → only then the owner.
2. **A question is a record.** Each open gap (`gap` field or `CONFLICTS.md` open item) that only the owner can close becomes one question with: the exact wording, why it matters (what it unblocks), what was already tried, and the answer format.
3. **Batches of at most 5 a day**, sent to the hub, which shows them as tap-to-select cards: one question per card, 2-4 options, ★ on the recommended or most likely answer, and always an "I want to add something (type below)" option. If the daily batch has fewer than 3 worthwhile questions, it waits and merges with the next day's.
4. **Ranking.** Score = value × urgency ÷ effort for the owner. Value: how many records the answer unblocks or verifies (graph fan-out). Urgency: a deadline within 90 days outranks everything. Effort: a tap beats typing; a "where is it?" question (so an agent can fetch it) beats a "what is the value?" question.
5. **Precise, never open-ended.** "Is the previous home sold? ★ Yes, sold · No, still owned · Rented out · I want to add something" and not "tell me about your properties".
6. **One ask per fact.** A question that was asked is marked `asked_on`; it is not asked again for 14 days, and never in a second wording. "Skip" or no answer after two batches parks it in the weekly report.
7. **Answers are recorded the same day** as an owner-statement fact (`owner:<hub label>`, the owner's words), merged through `memlib`, the gap is closed, dependants are re-verified, and the question record is closed with the fact id.
8. **Questions never carry authority.** An answer is a fact. "Yes, renew it" on a gap card is a decision record and still needs the normal gated path to act.

---

## 6. Phases

Where one owner's store stands in these phases is recorded in the data layer (`docs/DEPLOYMENT.md`).

| Phase | Content | Gate |
|---|---|---|
| 0 | this design; `graphlib` + tests; first entity index and deadlines from what is on record | privacy review, hub merge |
| 1 | `subject_key` and `entities` backfill; `memlib.supersede` / `verify_ids`; `OPEN_ITEMS.jsonl`; decision journal seeded from cards and existing decision facts; named document lookups; portals | owner answers to the cards below |
| 2 | calendars, drive, meeting notes, project decision logs; daily intake and weekly report scheduled | cost measured in Phase 1 |
| 3 | mail passes 1-4; further drives | mail census reviewed |
| 4 | calibration running; first per-domain L1 proposals, if the owner approved the grants model | the owner's grant, per domain |

## 7. Decisions asked of the owner (at most 4 cards, sent through the hub)

The owner's answers are data: each is recorded as a dated owner-statement fact and summarised in the owner's process file. The cards:


1. **Acting for you.** ★ Advisory only everywhere for now; store per-domain, expiring grants in a separate `GRANTS.jsonl` when you later say so live (section 2.5) · Advisory only, and never store grants: every action is confirmed live · Start one low-stakes domain at "draft for one-tap approval" now · I want to add something.
2. **Logging your decisions.** ★ Log every decision card and its outcome from all sessions automatically; you see a weekly digest and correct anything wrong · Log only decisions you confirm one by one · Do not keep a decision journal · I want to add something.
3. **Health and children's records.** ★ Index by name only (who, kind, year, provider); contents read only for a purpose you approve · Also read adults' records into a private health timeline; children name-only · Read everything into a private health timeline · I want to add something.
4. **Daily rhythm.** ★ Intake every day; up to 5 questions a day as cards · Intake every day; questions twice a week (up to 10) · Intake and questions weekly · I want to add something.
