# Personal-memory framework

A small, provider-neutral framework for keeping one person's memory (facts, documents index, entity graph, deadlines, decisions) in a private git repository that any AI agent can load safely. Plain JSONL and Markdown, Python standard library only, no database, no service.

This directory is the **framework**: tools, tests, schema, design docs, checklists and provider adapters. It names no person and holds no personal value. The person's records live in a separate **data** directory. One file, `memory.config.json`, tells the framework where that directory is. That is the only link between the two (rule 10 in [AGENTS-BASE.md](AGENTS-BASE.md)).

## What is in here

| Path | What |
|---|---|
| [AGENTS-BASE.md](AGENTS-BASE.md) | The rules every agent follows (1 to 12), the "close the gap" ethos, the decision-card format |
| [SCHEMA.md](SCHEMA.md) | Fact-store and document-index record schema |
| [IMPORT_MERGE.md](IMPORT_MERGE.md) | How to merge another assistant's memory export |
| [HARNESS_CONTRACT.md](HARNESS_CONTRACT.md) | Paths, commands and invariants for a harness that integrates the repository |
| [docs/GRAPH-DESIGN.md](docs/GRAPH-DESIGN.md) | Graph, decision and freshness design |
| [docs/EXTRACTION-SPEC.md](docs/EXTRACTION-SPEC.md) | How an agent turns a source (mail, drive, calendar) into candidate records |
| [docs/SEARCH.md](docs/SEARCH.md) | Searching the fact store: the derived FTS5 index, valid time, tiers, the optional local-embeddings hook |
| [docs/MEMEVAL.md](docs/MEMEVAL.md) | The memory eval harness: private question set, categories, metrics, CI |
| [docs/SENSITIVE-CATEGORIES.md](docs/SENSITIVE-CATEGORIES.md) | The sensitive-category policy table and its framework floors |
| [checklists/PRIVACY-REVIEW.md](checklists/PRIVACY-REVIEW.md) | The reviewer's checklist for every pull request |
| [adapters/](adapters/) | Thin per-provider loading notes |
| `templates/memory.config.example.json` | A starting config |
| `templates/eval/` | Ten synthetic eval questions and the invented fact store they are written against |
| `templates/workflows/` | Job templates for the private repository: the memory eval and the weekly stale report |
| `templates/data/` | A synthetic data directory: one invented record per JSONL file and a skeleton per Markdown file, in the layout the tools expect. Valid under every check (`tests/test_templates.py`) |
| `tools/config.py` | Finds `memory.config.json`, resolves every data path. The only place paths come from |
| `tools/memlib.py` | Merge, tombstone, revoke, supersede (library and CLI) |
| `tools/search.py` | Search the fact store through a derived, uncommitted SQLite FTS5 index; honours valid time, supersession and tier ceilings |
| `tools/memeval.py` | Score recall on a private question set: recall, stale-answer rate, leaks |
| `tools/classify.py`, `tools/backfill.py` | Default memory class and tier for a record; propose them for records lacking them (writes only with `--apply`) |
| `tools/stale_report.py` | Weekly stale-memory report (`reports/STALE.md` in the data directory): ids and counts only |
| `tools/safefs.py` | No-follow, descriptor-based (openat-style) reads and writes for derived outputs, confined to the repository |
| `tools/sensitive_policy.py` | Validate the owner's sensitive-category policy table |
| `tools/graphlib.py` | Validate and query nodes, edges, deadlines, decisions; the forbidden-identifier scan |
| `tools/intake.py` | Validate and apply candidate facts |
| `tools/takeout.py` | Sort another assistant's memory takeout against the store (covered, partial, new) before an owner interview |
| `tools/update_manifest.py` | Regenerate `MANIFEST.sha256` over every tracked file |
| `tools/stats.py`, `tools/graph_summary.py` | Rewrite the generated counts in the data layer's `STATS.md` and `graph/README.md` |
| `tools/privacy_tokens.py` | Builds the private tokens (names, full dates, amounts) from the data directory at run time, and scans text for them |
| `tools/export_framework.py` | Copies the git-tracked files of this directory alone into an empty directory, tests it there and scans it (see "How to extract and share") |
| `tests/` | Unit tests on synthetic fixtures; `test_data_bundle.py` (checks whatever data directory is configured); `test_framework_guard.py` (no data-layer name, date or amount in any framework file); `test_templates.py` (the template data set is valid and covers every data file); `test_export.py` (the export passes) |

## How to adopt this for your own memory

1. Create a **private** repository. Put this directory in it as `framework/` (copy it, or add it as a subtree).
2. Copy `framework/templates/memory.config.example.json` to the repository root as `memory.config.json`. Create the data directory it names (`data/` by default). It may start empty: every tool and test accepts an empty data directory. Copy the skeletons you need from `framework/templates/data/` and replace the invented example records.
3. Write a root `AGENTS.md` that tells an agent to load `framework/AGENTS-BASE.md` and then your `data/OWNER.md`, and that carries the load-order table with your real paths. Write `data/OWNER.md`: who the owner is, and any owner-specific rules or dated records. Add a root adapter for your provider if it needs one at the root (see `adapters/`).
4. Add data as you go, in the data directory only:
   - facts: `python3 framework/tools/memlib.py merge <export.jsonl> <origin-label>` for an assistant's memory export, or `python3 framework/tools/intake.py check|apply <candidates.jsonl> [origin]` for candidates an agent extracted (see `docs/EXTRACTION-SPEC.md`);
   - `graph/NODES.jsonl`, `graph/EDGES.jsonl`, `DEADLINES.jsonl`, `decisions/JOURNAL.jsonl` as described in `docs/GRAPH-DESIGN.md`.
5. List in `memory.config.json` → `private_tokens_extra` any name that must never appear in a framework file and is not a graph node (an agent's name, a product name, your account name).
6. Before every commit, from the repository root:

```bash
python3 -m unittest discover -s framework/tests     # unit tests, data checks, framework guard
python3 framework/tools/graphlib.py check           # graph and deadlines
python3 framework/tools/sensitive_policy.py check   # the sensitive-category policy, once you have one
python3 framework/tools/memeval.py                  # recall eval, once you have a question set
python3 framework/tools/update_manifest.py && sha256sum -c MANIFEST.sha256
```

7. Have every pull request reviewed by someone (or some agent) other than its author, against `checklists/PRIVACY-REVIEW.md`.

In a standalone checkout of this directory (no `framework/` prefix), the same commands are `python3 -m unittest discover -s tests`, `python3 tools/graphlib.py check`, and so on; `memory.config.json` then sits next to `tools/`. `python3 tools/config.py` prints what was resolved. The `MEMORY_ROOT` environment variable overrides where the config is looked for.

## Working rule

Anything written under this directory is generic: "the owner", "spouse", "child", "Example Insurer"; invented dates and amounts; synthetic test fixtures. If a change needs a real name or value to make sense, that part belongs in the data directory. The guard test builds its list of private words from the data directory at test time and fails on any hit in a framework file, with file, line and word.

## How to extract and share

```bash
python3 framework/tools/export_framework.py /path/to/empty-dir     # add --with-templates to configure the template data set
```

Before copying anything it checks two things and exits 2 if either fails: a data layer must be configured (without one the token scan has nothing to look for; pass `--allow-no-data` to export anyway, for example from a standalone checkout), and the files to copy are the ones git tracks under this directory (`git ls-files framework`), none of which may be a symbolic link or sit under one.

What it does and guarantees: it copies those tracked files alone (their paths relative to this directory at the top level of the target; no untracked file, no data directory, no root files, no version-control metadata; a tracked file is copied as it is in the working tree, so commit or discard local edits first), writes a minimal `memory.config.json` there pointing at an empty data directory, scans every copied file name and line for the source repository's private tokens (names, full dates and amounts built from the data layer by `tools/privacy_tokens.py`, plus the `graphlib.scan_forbidden` shapes outside `tests/`), and runs the copied test suite from the target. It exits non-zero, with file:line for every hit, if anything fails. Run it from the combined repository: the scan needs the data layer.

What it does not prove: the scan is a net, not a proof. It catches the tokens and shapes it knows about, nothing else, so a person (or an independent reviewer) still reads the export against `checklists/PRIVACY-REVIEW.md` before it is shared.

What it does not do: it exports no history. Publish a fresh repository from the exported directory (`git init` there, one commit). Never publish your private repository's history (no `git subtree split`, no fork): commits made before a file was cleaned can still carry personal data.

## Extracting the framework as its own repository

Use the export above. The exported directory runs on its own: with no data, the tests pass (data checks and the token part of the guard skip) and `python3 tools/graphlib.py check` reports zero records.

What is left before the export is a finished, publishable repository:

1. **Command prefixes.** Docs and tool help texts say `python3 framework/tools/…` (the combined layout). In a standalone checkout the prefix is dropped; the texts say so but are not rewritten.
2. **Starter files.** The config and the data directory have templates (`templates/`). Templates for the root `AGENTS.md` and a root provider adapter are not written yet.
3. **Leftovers from the first data set in the schema.** `memory_type` is the store type of the first assistant export (`intake` writes `profile`); the `category` list and the decision `domain` list are fixed in code; the open-item format checked by `test_data_bundle.py` (`- U<number> … Missing: / Who is looking: / Where:`) is a convention. None holds a personal value, but a new adopter may want them configurable.
4. **Export parsers.** A parser for a specific assistant's export format is owner- and harvest-specific and is kept in the data directory, so the framework ships none.
5. **Packaging.** No licence file, no CI configuration, no package metadata; `tools` is imported as a plain namespace package by adding this directory to `sys.path`.
