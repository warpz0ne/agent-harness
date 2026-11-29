# SPEC: gh-app-token (the spec is the source of truth)

Context: a private GitHub App installed on one account lets agents act on that account's repositories. This tool turns the app's private key into 1-hour installation tokens. The account and repositories are supplied by the consuming setup (config file or flags), never built in. Nothing here may contact GitHub during tests.

## Files
- `gh-app-token` : a single executable Python 3 script (shebang `#!/usr/bin/env python3`), about 60-120 lines of code (aim for that; a little over is fine if needed for correctness, not for decoration).
- `tests/test_gh_app_token.py` : unittest-based tests (runnable with `python3 -m unittest discover -s tests -v`), no network.
- `README.md` : short (usage, env vars, config file, cache location, security notes).

## Dependencies
Python 3 stdlib only, plus `cryptography` for RS256 signing. PyJWT is NOT used, so build the JWT by hand (base64url header/payload, RS256 PKCS1v15 + SHA256). If `cryptography` is not importable, fall back to `openssl dgst -sha256 -sign` via subprocess with the key passed on stdin or via a 0600 temp file that is always deleted (never on the command line).

## Inputs
- Private key: env `GH_APP_PRIVATE_KEY` (required, secret).
- App identity: env `GH_APP_ID` (Client ID like `Iv23...` or numeric App ID). If unset, read `~/.config/gh-app/app.json` (home directory expanded at run time; non-secret; keys `client_id` or `app_id`, plus `owner` and `repo`). Path overridable by env `GH_APP_CONFIG` (for tests).
- `owner` and `repo` have NO default: they come from the config file or from the `--owner` and `--repo` flags (flags win). A missing owner, or a missing repo when `--user` is not given, is a clear error before any network call.
- API base `https://api.github.com` (overridable by env `GH_API_URL` for tests only is OK).

## Key normalisation (required)
The key will be pasted from a phone into a single-line masked box, so newlines may become spaces, vanish, or be CRLF. Rebuild a valid PEM: locate `-----BEGIN <LABEL>-----` and `-----END <LABEL>-----` where LABEL is `RSA PRIVATE KEY` or `PRIVATE KEY` (labels must match); take the body between them, strip ALL whitespace, validate it is base64, rewrap at 64 chars, output `BEGIN\nbody lines\nEND\n`. Must handle: newlines turned into spaces, all whitespace removed (markers glued to body), CRLF, leading/trailing junk whitespace, literal `\n` two-char sequences is a nice-to-have. Then confirm the key actually loads. On any failure exit non-zero with a clear message (e.g. "GH_APP_PRIVATE_KEY: no BEGIN/END PRIVATE KEY markers found") that NEVER contains any part of the key.

## JWT
Header `{"alg":"RS256","typ":"JWT"}`; claims `iat = now - 60`, `exp = now + 540` (9 minutes), `iss = GH_APP_ID` as a string. Never log or print the JWT.

## API flow
1. Find installation: GET `/repos/{owner}/{repo}/installation` (`--repo NAME` flag or the config's `repo`), or GET `/users/{owner}/installation` when `--user` is given (or as fallback if the repo lookup 404s). Headers: `Authorization: Bearer <JWT>`, `Accept: application/vnd.github+json`, `X-GitHub-Api-Version: 2022-11-28`, a User-Agent.
2. POST `/app/installations/{id}/access_tokens` with optional JSON body: `repositories` from `--repos a,b` and `permissions` from `--permissions contents=write,pull_requests=write`.
3. HTTP errors: clear message with status and GitHub's `message` field, never headers or the request body.

## Cache
Cache the token + expires_at (+ installation id, and the repos/permissions returned) in a 0600 file inside a 0700 dir: `$XDG_RUNTIME_DIR/gh-app-token/` if XDG_RUNTIME_DIR is set and exists (normally /run/user/<uid>), else `~/.cache/gh-app-token/`. Env `GH_APP_TOKEN_CACHE_DIR` overrides (for tests). Cache key must include app id, owner, repo/user target, --repos and --permissions, so a downscoped token is never reused for a broader request (and vice versa). Reuse only if more than 5 minutes remain before expiry. Write atomically (temp file created with 0600 via os.open, then rename). Refuse to use a cache file not owned by the user or with group/other permission bits.

## Modes
- `gh-app-token print` : prints ONLY the token + newline to stdout (for `GH_TOKEN=$(gh-app-token print) gh ...`).
- `gh-app-token exec -- <cmd> [args]` : runs cmd with `GH_TOKEN` and `GITHUB_TOKEN` set to the token, plus a git credential helper so `git push` over HTTPS to github.com works, without writing the token to any git config file or putting it on any command line. Recommended: set `GIT_CONFIG_COUNT/GIT_CONFIG_KEY_n/GIT_CONFIG_VALUE_n` env to add `credential.https://github.com.helper` = empty string (reset) then a shell helper that echoes `username=x-access-token` and `password=$GH_TOKEN` from the environment (e.g. `!f() { test "$1" = get && echo username=x-access-token && echo "password=${GH_TOKEN}"; }; f`). Preserve any existing GIT_CONFIG_COUNT entries. Exit with the child's exit code. Remove GH_APP_PRIVATE_KEY from the child's environment.
- `gh-app-token check` : prints app slug (GET `/app` with the JWT), installation id, account, repository selection and repos (GET `/installation/repositories` with the installation token, first page up to 100 is fine), the token's permissions and its expiry. NEVER the token, JWT or key.

## Hard security rules
- The key and JWT never appear in stdout, stderr, exceptions, tracebacks or files (other than the key being read from env). The token appears only on stdout from `print`, in the 0600 cache file, and in the child env for `exec`.
- Wrap main so unexpected exceptions print a short type/message without traceback and without secret content (e.g. scrub any occurrence of the key body, JWT or token from messages).
- No `--debug` that dumps secrets. No writing the key to disk except an always-deleted 0600 temp file in the openssl fallback.

## Tests (required, all offline)
Generate a test key in the tests at runtime (comment it as a "test key"; do not commit a key file). Mock the HTTP layer (e.g. patch a single `_request` function or urllib.request.urlopen). Use neutral example names (`example-org`, `example-bot`, `repo-a`). Cover:
1. Normalisation: newlines turned into spaces, all whitespace removed, CRLF, both `RSA PRIVATE KEY` (PKCS#1, TraditionalOpenSSL) and `PRIVATE KEY` (PKCS#8) labels; result loads with cryptography and equals the original key; bad inputs (no markers, mismatched labels, bad base64) fail with an error that does not contain any 20-char slice of the key body.
2. JWT: header alg RS256, iss, iat = now-60, exp = now+540 (patch time), signature verifies with the public key.
3. API flow: correct URLs/methods/headers, repo vs user installation lookup, `--repos` and `--permissions` body; owner and repo from the config or flags, and a clear error when missing.
4. Cache: second call within validity makes no POST; token with <=5 minutes left is refreshed; file mode 0600 and dir 0700; different --repos/--permissions use different cache entries; insecure-permission cache is ignored.
5. No-secret-in-output: run `check` and the error paths capturing stdout/stderr; assert key body chunks, the JWT and the token are absent; `print` outputs exactly the token.
6. exec: child sees GH_TOKEN/GITHUB_TOKEN, does not see GH_APP_PRIVATE_KEY, git credential helper config env present and `git credential fill` (if git exists) returns the token for https://github.com; exit code propagated.

## Out of scope
No installing to /usr/local/bin, no network calls, no git push, no gh usage.
