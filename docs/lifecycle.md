# Change lifecycle

1. **Request.** The owner tells the orchestrator what they want. For a new feature, the orchestrator interviews the owner and writes a short spec and any decision cards; the owner approves them.
2. **Plan.** A lead splits the work into pull requests sized to be reviewable and testable, and orders them for the fewest CI runs.
3. **Build.** A builder works on a branch, runs tests locally, and opens a draft PR. The description names the builder (`Builder-agent: <id>`).
4. **Review and test.** A reviewer and a tester from vendors other than the builder's read the exact head commit. Each posts one verdict line: `Reviewed-by-agent: <id> @ <sha40>` + `Verdict: APPROVE|REQUEST-CHANGES`, and `Tested-by-agent: <id> @ <sha40>` + `Verdict: PASS|FAIL`.
5. **Fix.** Findings are fixed in one push; the re-review covers only the changed files.
6. **Merge.** When required CI is green and both verdicts match the head, the lead (never the builder) merges. Where the owner has set `harness.agents_merge_on_green`, an agent may merge once `tools/merge-gate` reports every required check SUCCESS on the head ([ci-and-merge.md](ci-and-merge.md)); never with `--admin`. Nobody pushes to the default branch.
7. **Deploy.** Bundled, through the guarded deploy script, then one live check and one report.
8. **Record.** Decisions, rules and status are committed to the repos as they happen, so any orchestrator can resume.

Gates the owner keeps: new specs and decisions, credentials, spend beyond the budget, production or real financial data, private data to outside vendors, replacing the orchestrator.
