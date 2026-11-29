# Orchestrator lease and handoff

One orchestrator holds the lease at a time. These rules hold for any orchestrator, from any provider.

## Lease

- The holder renews the lease by heartbeat, indefinitely, until the owner says it is time for a handoff.
- A handoff or takeover happens only on the owner's explicit word.
- No admin or forced takeover on a missing-holder or stale-job alert. Alert the owner instead, and wait.

## Handoff runbook (only after the owner's word)

Steps 1 to 3 apply only when the project's `agents.yml` has `harness.memory_rules` set to true. When memory rules are off, the outgoing orchestrator still commits its durable project knowledge to the project's repos before the handoff, and then continues at step 4. The details are in [owner-memory-contract.md](owner-memory-contract.md).

1. **Flush.** The outgoing orchestrator writes every durable fact, rule and decision from its local memory to the memory store named in `agents.yml`, through a pull request that follows the store's merge rule.
2. **Verify.** Run `tools/memory-flush-check` against the store with the outgoing orchestrator's notes. It sorts every item into covered or missing by searching the store through its `memory-store.yml`. Missing must be zero; if it is not, flush again and re-verify.
3. **Wipe.** Only then wipe the outgoing orchestrator's local memory. Nothing is wiped while anything is missing.
4. **Hand over.** The incoming orchestrator takes the lease and starts from the repos and the memory store alone.
