# Orchestrator lease and handoff

One orchestrator holds the lease at a time. These rules hold for any orchestrator, from any provider.

## Lease

- The holder renews the lease by heartbeat, indefinitely, until the owner says it is time for a handoff.
- A handoff or takeover happens only on the owner's explicit word.
- No admin or forced takeover on a missing-holder or stale-job alert. Alert the owner instead, and wait.

## Handoff runbook (only after the owner's word)

1. **Flush.** The outgoing orchestrator writes every durable fact, rule and decision from its local memory to the owner's personal memory store.
2. **Verify.** Diff its local memory against the store and sort every item into covered, superseded or missing. Missing must be empty; if it is not, flush again and re-verify.
3. **Wipe.** Only then wipe the outgoing orchestrator's local memory. Nothing is wiped while anything is missing.
4. **Hand over.** The incoming orchestrator takes the lease and starts from the repos and the memory store alone.
