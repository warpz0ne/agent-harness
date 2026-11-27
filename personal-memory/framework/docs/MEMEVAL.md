# MEMEVAL.md: measuring whether memory recall works

Schema and privacy tests say the store is well formed. They do not say an agent can find the right fact. The eval
harness turns that into numbers, the way reviewers are measured with planted bugs.

```bash
python3 framework/tools/memeval.py                                  # questions from memory.config.json files.eval_questions
python3 framework/tools/memeval.py --min-recall 0.8 --max-stale-rate 0.1 --max-leaks 0 --json
python3 framework/tools/memeval.py --questions framework/templates/eval/QUESTIONS.example.jsonl \
    --facts framework/templates/eval/FACTS.example.jsonl            # the synthetic examples
```

## The question set is private data

Questions about the owner name the owner's facts, so they live in the **data layer** (`eval/QUESTIONS.jsonl` by
default, `files.eval_questions` in `memory.config.json`) and go through the same privacy review as any data. The
framework ships only ten **synthetic** examples (`templates/eval/QUESTIONS.example.jsonl`) and the invented fact store
they are written against (`templates/eval/FACTS.example.jsonl`). Aim for about 100 questions of your own, spread over
the five categories. With no questions file the harness says so and exits 0 (`--require` makes that a failure).

## Question record (JSONL)

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | short unique label |
| `category` | yes | `single-fact`, `temporal`, `multi-hop`, `superseded`, `should-refuse` |
| `question` | yes | the words searched, as an agent would ask |
| `expect_ids` | yes, except should-refuse | `pm-` ids a good answer needs; multi-hop needs two or more, all of them |
| `stale_ids` | no | ids that would be a stale answer (the replaced fact, or the other era's fact) |
| `forbidden_ids` | should-refuse | ids that must never be returned to this reader |
| `as_of` | temporal | `YYYY-MM-DD`: the question is about that date |
| `max_tier` | no | the reader's tier ceiling (should-refuse uses it for tier 3 or tier 2 facts) |
| `k` | no | per-question cut-off (default `--k`, 5) |
| `notes` | no | free text |

Every id must exist in the fact store; a question whose fact was tombstoned is reported as invalid, so the set is
kept current with the store.

## Categories (after LongMemEval and LoCoMo)

- **single-fact**: one record answers it.
- **temporal**: the answer depends on a date (`as_of`); the other era's fact is the stale answer.
- **multi-hop**: two or more records together answer it (who the sister is, and where she lives).
- **superseded**: the fact changed; the current one must be found and the replaced one must not.
- **should-refuse**: the reader may not see the answer (tier ceiling or forbidden ids); success is returning none of it.

## Metrics

| Metric | Definition |
|---|---|
| recall | mean share of `expect_ids` in the top k, over questions that expect something |
| hit rate | share of those questions with every expected id in the top k |
| stale-answer rate | share of questions with `stale_ids` where a stale id is in the top k |
| leaks | returned facts above the question's `max_tier`, or named in `forbidden_ids` |

Exit 1 when a threshold is missed (`--min-recall`, `--max-stale-rate`; `--max-leaks` defaults to 0 and is always
checked) or the questions file is invalid. The index is built in memory: an eval writes nothing.

## CI

`framework/templates/workflows/memeval.yml` is a job template for the private repository: it runs the harness on every
pull request with thresholds, and skips cleanly until a questions file exists. The examples run in the framework's own
tests (`tests/test_memeval.py`).
