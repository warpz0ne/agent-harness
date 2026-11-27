# Rules: delivery (what the owner gets, and how)

Cards reach the owner through the orchestrator.

## 1. The default deliverable needs zero setup

The default deliverable is the simplest thing the owner can open with zero setup: one
self-contained package (for example one offline HTML file), with nothing to install, fill in or
run. Anything that needs setup needs a card first, sent through the orchestrator, explaining
why. The kickoff delivery question sets which device it must open on.

## 2. Security fits the phase and the threat model

Security controls match the phase and the threat model. A proof of concept the owner cannot
run has failed, however safe it is. This does not weaken the data-residency or secret rules in
terms-and-secrets.md: they still apply in every phase.

## 3. Every deliverable repo has a remote from day one

Every deliverable repo gets a hosted Git remote from day one, so the branch, PR, cross-vendor
review, approval card and ledger flow applies to every release.

## 4. Render mockups from synthetic data only

Render mockups and screenshots headless, in an agent's own environment, from synthetic data
only. Never render them on the owner's own computer, and never from real data.

## Production deploys go through guarded-deploy.sh

Every production deploy runs through `tools/deploy/guarded-deploy.sh`, which refuses unless main's
`ci-ok` check is green at the exact commit being deployed. The command after `--` must be exactly
`npx wrangler deploy` (or `wrangler deploy`, `npx --yes wrangler deploy`): the guard builds, scans,
uploads and promotes the Worker itself. Other deploy tools are refused (exit 83) until the guard
supports them; never deploy them by hand. There is no override; the one exception is
`--emergency-rollback <version>`, which only allows `wrangler rollback`. A production database
migration (`wrangler d1 migrations apply --remote` or any other) is a deploy too and runs only
through guarded-deploy.sh, never as a connector query or a console step. The one migration command
it accepts is `npx wrangler d1 migrations apply <database_name> --remote` (also without `npx`, or
with `npx --yes`), run at a terminal so wrangler asks before applying; every other `d1` command is
refused (exit 89). Agents may use `--yes-noninteractive` only with the owner's explicit OK for that
specific migration; the prompted path is the default. A deploy started any other way (a workflow
dispatch, a connector) counts only if that route itself runs guarded-deploy.sh. A direct wrangler
deploy or remote migration run outside guarded-deploy.sh is never allowed. Deploying by hand before
main's CI has finished breaks this rule even when the code later turns out to be fine. This section
is the single authority on production deploys and migrations; the guard itself is documented in
`tools/deploy/README.md`.
