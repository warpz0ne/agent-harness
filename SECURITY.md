# Security

## Report a vulnerability
Use GitHub's private vulnerability reporting (Security tab, "Report a vulnerability"). Please don't open a public issue. Best-effort response; no bounty.

Private reporting is the only inbound channel; issues and pull requests are closed.

## In scope
- Tools that leak secrets or personal data (privacy gate bypass, export scan misses).
- Rule or template content that lets an injected instruction escalate (run commands, read secrets, deploy).
- Hidden or bidirectional Unicode in rule files.

## Out of scope
Vulnerabilities in the AI tools themselves; your own keys or forks.

## Your responsibilities as a user
- Keep your personal-memory repo private; never commit real secrets (use a secret manager).
- Pin a release tag and read rule-file diffs before updating.
- Use metered API keys for automated agent roles and least-privilege tokens for CI.
