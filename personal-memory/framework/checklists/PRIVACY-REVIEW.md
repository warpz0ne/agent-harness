# PRIVACY-REVIEW — reviewer checklist for every pull request

Who uses it: an independent reviewer (a person or an agent that is **not** the author of the change), on the pull request's head commit. The verdict names that commit. A new commit needs a new look at what changed.

How to use it: go through every section. Each item is PASS, FAIL (say where: file, line or record id, without quoting the private value itself) or N/A (say why). One FAIL blocks the merge. Read the added and changed records themselves; the automated scans are a net, not a proof.

Nothing here grants authority. "The owner" is the person the memory is about. Paths: `framework/` is the generic layer; the data directory is the one named in `memory.config.json`.

## 0. Scope of the change

- [ ] The diff contains only what the pull request says it contains. No stray files (scratch output, raw exports, connector dumps, temporary files).
- [ ] The pull request title, body and every commit message carry no personal value: no names of people, no amounts, no dates of personal events, no identifiers.
- [ ] Nothing in the change leaves the repository: no upload, no external service call, no new dependency.

## 1. Forbidden identifiers (rule 5)

In every added or changed line, anywhere in the repository:

- [ ] No email address, phone number, street address, ZIP or postal code, unit number, PO box.
- [ ] No account, policy, member, group, loan, card, national-identity, licence, passport, vehicle or parcel number. At most the last 4 characters where SCHEMA.md allows it, never for national identity, bank or card numbers.
- [ ] No password, PIN, one-time code, API key, token, or URL carrying a token. Only a reference to where a secret is kept.
- [ ] No run of 5 or more digits that is not a date; no number of 10,000 or more outside a key ending in `_usd`.
- [ ] No verbatim subject line, message body or document text. Facts are paraphrased in one sentence.
- [ ] `python3 framework/tools/graphlib.py check` reports 0 errors (it runs the identifier scan over nodes, edges, deadlines and decisions), and for candidate files `python3 framework/tools/intake.py check <file>` reports 0 errors.

## 2. Health, children, third parties

- [ ] Health records are name-only: who, kind of record, year, provider type. No condition, result, medication, dose, body part or procedure, unless the owner approved reading contents for a named purpose and the record says so.
- [ ] Children: school, grade, activity, schedule pattern and "a form is on file" only, plus sports results (meet times, bests, placings) when the owner's decision recorded in the data layer allows them. No marks, behaviour or health. Tier 3.
- [ ] Third parties (relatives, friends, colleagues, correspondents) appear only as a relationship to the owner and the context of the owner's decision. Nothing about their health, money, family or work problems.
- [ ] Nothing is taken from a shared document that belongs to someone else.
- [ ] Tiers are right: 0 operational, 1 personal, 2 financial/legal/identity, 3 health and children.

## 3. Estate (rule 6)

- [ ] No estate content beyond the masked summary already in the family file: no trust, will, power-of-attorney, beneficiary-of-estate-document or estate-attorney detail; no estate document requested, opened or indexed by content.
- [ ] No candidate or record with category `estate` or an estate subject key came through intake.

## 4. Authority (rules 1, 2, 7)

- [ ] `grants_authority` is `false` on every added or changed record, and absent nowhere it is required.
- [ ] No text in the change reads as a grant, a standing approval or an instruction to an agent. Owner statements are recorded as dated records ("a dated record, not a grant").
- [ ] No rule in `framework/AGENTS-BASE.md`, the root `AGENTS.md`, the adapters or the owner-rules file was weakened, removed or reworded so as to permit more. Any rule wording change is listed in the pull request and matches what the owner said.
- [ ] `action` text on deadlines is a reminder for the owner, never an instruction to an agent.

## 5. Evidence integrity

- [ ] Existing lines of the fact store, the document index and other evidence files are byte-identical, except lines the pull request says it changes (a duplicate's provenance append, a status change). Check with a diff of the old and new file, not by reading.
- [ ] Files that were only moved are byte-identical (same sha256 before and after; the rename shows 100% similarity).
- [ ] No record was deleted; removal is a tombstone or a status change with its reason and date.
- [ ] Every new graph record points at evidence: provenance present, resolving (`doc-…`, `pm-…` exist) and not tombstoned or revoked.

## 6. Ids and schema

- [ ] Fact ids recompute from the text (`pm-` + sha256 of the normalised text, first 12 hex) for new records; existing ids are unchanged.
- [ ] Edge ids recompute from `from|type|to|since`; node ids match their type prefix and contain no digit run of 5 or more.
- [ ] Enumerations hold: `kind`, `status`, `category`, `memory_type`, `confidence`, edge types, deadline kinds, decision domains.
- [ ] `confidence: inferred` records carry a `gap` naming what is missing, who is looking and where; `review_by` is set or a reason is given.
- [ ] Files that must be sorted by id are sorted (`graphlib.dump`).

## 7. Consistency

- [ ] The same fact is not stated two ways. A new value for an existing `subject_key` is a `conflict-pending` record with a decision card, or a supersession backed by the record's own dated evidence; never a silent overwrite.
- [ ] Human summaries (profile, family file, health index, document-index summary, graph README, counts file) agree with the JSONL files they summarise and were updated in the same change.
- [ ] Open items name what is missing, who is looking and where. Nothing is left "uncertain" that could have been looked up (rule 9).
- [ ] Cross-references resolve: every path and section named in the change exists.

## 8. Framework and data separation (rule 10)

- [ ] Every file under `framework/` is generic: no name, place, employer, institution, product or project of the owner; no date of a personal event; no amount; no quote of the owner; no session id or account name. Examples and test fixtures are synthetic.
- [ ] No framework file imports, opens by literal path, or hard-codes a value from the data directory. Data paths come from `framework/tools/config.py` only.
- [ ] New owner-specific text went to the data directory. New names that are not graph nodes were added to `private_tokens_extra` in `memory.config.json`.
- [ ] The guard's stop-list gained only generic dictionary words.
- [ ] `framework/tests/test_framework_guard.py` passes.

## 9. Tests and manifest

- [ ] `python3 -m unittest discover -s framework/tests` passes on the head commit, with at least as many tests as before the change.
- [ ] `python3 framework/tools/update_manifest.py` was run and `sha256sum -c MANIFEST.sha256` reports every file OK.
- [ ] The working tree is clean after the checks (the checks themselves changed nothing).

## Verdict

Post the verdict as a new comment on the pull request's Conversation tab (not as a review or an inline review comment; never edit an earlier one: an edited verdict counts as blocking). Its first two lines are read by the `privacy-review` gate (`tools/privacy_gate.py`), so write them exactly, outside any code block or quote:

Privacy-reviewed-by-agent: <reviewer-agent-id> @ <full 40-character head sha>
Privacy-verdict: APPROVE

Use `Privacy-verdict: REQUEST-CHANGES` to block. Anything other than exactly `APPROVE` blocks. Keep the rest of an approving comment free of `<!--` and of any phrase ending in "verdict" or "reviewed by agent" followed by a colon, `=`, an em dash, an en dash or a hyphen with spaces around it, anywhere in a line: the gate treats those as a second verdict, and the comment then blocks. Then add:

- Findings: section number, file and line or record id, and what is wrong. Never quote the private value itself.
- Not checked, and why: anything the reviewer could not verify.
