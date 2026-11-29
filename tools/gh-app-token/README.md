# gh-app-token

Turns a GitHub App private key into a 1-hour installation token for the repos of one account.
Python 3 stdlib plus `cryptography`. If `cryptography` is missing, it falls back to `openssl`.

The account (`owner`) and the repository used to find the installation (`repo`) have no built-in default: they come
from the config file or from the `--owner` / `--repo` flags, and the tool stops with a clear message when either is
missing.

## Usage

```sh
GH_TOKEN=$(gh-app-token print) gh pr list          # print only the token
gh-app-token exec -- git push origin HEAD          # run a command with the token
gh-app-token check                                 # show app/installation/permissions, no secrets
```

Options (put them after the mode):

- `--owner NAME`: the account that owns the repos (default: `owner` from the config file).
- `--repo NAME`: the repo used to find the installation (default: `repo` from the config file). Not needed with `--user`.
- `--user`: look up the installation via `/users/{owner}/installation`. This is also used automatically if the repo lookup returns 404.
- `--repos a,b`: limit the token to these repos.
- `--permissions contents=write,pull_requests=write`: narrow the token's permissions.

`exec` sets `GH_TOKEN` and `GITHUB_TOKEN` and adds a git credential helper for
`https://github.com` through `GIT_CONFIG_COUNT` env entries (existing entries are kept). The helper
reads the token from the environment, so the token never lands in a git config file or on a
command line. `GH_APP_PRIVATE_KEY` is removed from the child's environment. The exit code is the child's.

## Environment

| Variable | Meaning |
|---|---|
| `GH_APP_PRIVATE_KEY` | **required, secret.** PEM key (`RSA PRIVATE KEY` or `PRIVATE KEY`). Mangled newlines (spaces, removed, CRLF, literal `\n`) are repaired. |
| `GH_APP_ID` | Client ID (`Iv23...`) or numeric App ID. Falls back to the config file. |
| `GH_APP_CONFIG` | Config path override (default `~/.config/gh-app/app.json`, the home directory expanded at run time). |
| `GH_APP_TOKEN_CACHE_DIR` | Cache dir override (tests). |
| `GH_API_URL` | API base override (tests). Default `https://api.github.com`. |

## Config file

`~/.config/gh-app/app.json` holds no secrets:

```json
{"client_id": "Iv23...", "owner": "example-org", "repo": "repo-a"}
```

`app_id` may be used instead of `client_id`. `owner` and `repo` have no default; give them here or with the flags.

## Cache

Tokens are cached in `$XDG_RUNTIME_DIR/gh-app-token/` (or `~/.cache/gh-app-token/` if that is
unset or missing). The directory is mode 0700 and each file is 0600, written atomically. There is one file per
(app id, owner, repo/user target, `--repos`, `--permissions`), so a downscoped token is never
reused for a broader request. A cached token is reused only while more than 5 minutes remain. Cache
files not owned by you, or with group/other permission bits, are ignored and replaced.

## Security notes

- The key and the JWT are never printed, logged or written to disk. The one exception is the
  openssl fallback, which uses a 0600 temp file that is always deleted.
- The token appears only on stdout from `print`, in the 0600 cache file, and in the `exec` child's environment.
- Errors are short messages without tracebacks. Any key, JWT or token text is scrubbed from them.
  HTTP errors show only the status and GitHub's `message`.
- There is no debug mode.

## Tests

```sh
python3 -m unittest discover -s tools/gh-app-token/tests -v
```

The tests run offline. HTTP is mocked, and a test key is generated at runtime. The repository's root suite
(`python3 -m pytest -q tests`) runs them too, through `tests/test_gh_app_token_suite.py`.
