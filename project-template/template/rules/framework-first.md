# Rules: framework first, data on the side

Keep reusable framework files separate from owner- and project-specific data, so the framework
can be lifted out and reused. This builds on close-the-gap.md rule 4.

"Framework" means reusable files: tools, tests, schemas, rules, prompts, checklists, design
docs. "Data" means owner- or project-specific content: personal facts, names, decisions, logs,
accounts, config values.

## 1. Keep framework and data apart

Every repo keeps framework files separate from data files. Say which folders are which.

## 2. Framework files are generic

Framework files carry no personal names or values and no owner-specific examples. Use
synthetic fixtures only. Anything specific comes from one data-side config file.

## 3. No mixing, and a guard test

Data never goes into framework files. Framework never hard-codes data. A guard test fails the
build when it does.

## 4. A framework folder can be lifted out

Any framework folder can be split out (for example with `git subtree split`) and used by
someone else as is.

## 5. Retroactive where cheap

When a file mixes both, split it the next time it is touched. Don't start a big rewrite just
for this.

## 6. What does not change

No secrets in repos, on either side (terms-and-secrets.md). Personal facts about the owner stay
in the owner's private data store and its privacy rules.
