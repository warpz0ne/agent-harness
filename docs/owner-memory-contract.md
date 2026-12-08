# Owner memory contract (the harness half)

This document describes how the harness and a memory store work together. The memory kit's `framework/HARNESS_CONTRACT.md` is the other half of the same contract and describes what a store must provide. The memory link is optional. A project that turns it off still gets every safety rule in `AGENTS.base.md`.

## The agents.yml keys

A consuming project keeps an `agents.yml` file at its root. The agent-project-template renders it, and the tools in this repository read it with `tools/agents-config/agents_config.py`. The file uses a small YAML subset: nested mappings, scalar values and comments.

- `schema` is the file format version and must be 1.
- `harness.use_ours` says whether the project pins this repository at `.kit/harness`.
- `harness.contract` is the major version of the harness rules contract that the project supports.
- `harness.contract_minor_seen` is optional and records the newest minor version the project has read the release notes for.
- `harness.memory_rules` switches the memory rules on or off. When `harness.use_ours` is false, this key is ignored and counts as false.
- `harness.agents_merge_on_green` is the owner's opt-in, default false, that lets an agent merge a pull request once `tools/merge-gate` reports every required check SUCCESS on its exact head, never with `--admin`. It is not a memory setting; see [ci-and-merge.md](ci-and-merge.md). When `harness.use_ours` is false it counts as false.
- `template.use_ours` says whether the project was stamped from the project template and pins it at `.kit/template`.
- `memory.use_our_kit` says whether the project pins the personal memory kit at `.kit/memory` to get tools for its store.
- `memory.store` names the memory store repository as `owner/name`. It is required when the memory rules are on, and empty otherwise.
- `memory.contract` is the major version of the memory-store contract that the project supports, and `memory.contract_minor_seen` works like its harness counterpart.

## The three choices

Choice (a) is whether to use this harness at all, through `harness.use_ours`. Choice (b) is whether to use the memory kit as the tooling for the store, through `memory.use_our_kit`. Choice (c) is whether the harness memory rules are on, through `harness.memory_rules`. The combinations mean the following.

- Memory rules on with the kit on means the project follows the memory rules and keeps its store with the kit's tools. This is the recommended setup.
- Memory rules on with the kit off means the project follows the memory rules and brings its own store. The store is still held to the memory-store contract.
- Memory rules off means the memory parts of `AGENTS.base.md` are ignored. Durable project knowledge still goes to the project's repos, and the kit may still be pinned for other uses.
- Harness off means the project does not use this repository, so the memory rules are off whatever else `agents.yml` says.

The safety core never depends on these choices. Cross-vendor review on the exact head commit, secret scanning, the single required CI gate and merge on gates stay on in every combination.

## Bring your own store

A store that is not built with the kit must still pass the memory-store contract test. The kit publishes that test as a reusable workflow at https://github.com/warpz0ne/personal-memory-kit/blob/v1.1.0/.github/workflows/store-contract.yml, and the store runs it in its own repository with `uses: warpz0ne/personal-memory-kit/.github/workflows/store-contract.yml@v1.1.0`. The store describes itself in a `memory-store.yml` file at its root. That file names the search command, the write mode, the required checks, the merge setting and the gate paths. Agents in the consuming project reach the store only through that file.

## The merge rule

Memory changes always travel as pull requests. The public default for a store is that a memory pull request needs the owner's approval, a green `privacy-review` check on the exact head commit, and a green `ci` check. An owner may set `merge: auto_on_green` in the store's `memory-store.yml`, which is the owner's private overlay. Then GitHub auto-merge together with a ruleset that requires `ci` and `privacy-review` merges ordinary record changes. Even then, the files listed under `gate_paths` stay owned by the owner in CODEOWNERS, and the "require code owner review" setting keeps the owner's approval on any change to them. The builder of a memory pull request never merges it.

## Handoff: flush and verify

When memory rules are on, a handoff flushes first and wipes last. The outgoing orchestrator writes every durable fact from its local notes to the store through a pull request. It then runs the verifier against a checkout of the store, for example `python3 tools/memory-flush-check/memory_flush_check.py --store PATH --notes FILE`. The verifier reads the store's `memory-store.yml`, runs the search command declared there once per note, and sorts each note into covered (the search found something) or missing. It stops with an error when `memory-store.yml` is missing or invalid or when the search command fails. It prints only counts plus the line number and subject key of missing notes, and never prints note text. The number of missing notes must be zero before anything is wiped. The runbook is in [orchestrator-lease.md](orchestrator-lease.md), and the matching definition-of-done items are in [wind-down-definition-of-done.md](wind-down-definition-of-done.md).

## Contract versions and notifications

This repository publishes its contract version in `contracts.json` as `harness_rules`, and the memory kit publishes `memory_store` in its own `contracts.json`. A consumer declares the major version it supports. The kit check fails when the provider's major version differs, and prints a GitHub warning line when the provider's minor version is newer than `contract_minor_seen`.

Each public repository has a `stable` branch that moves only to release tags. Projects add the kits as submodules on that branch and check out a release tag, so Dependabot opens a bump pull request only when a release lands. Every release whose `contracts.json` changed carries a "Contract change" line in its release notes, which is how dependents learn that they need to act.
