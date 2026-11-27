# guarded-deploy

Runs a production Worker deploy only when `main`'s `ci-ok` check is green at the exact commit,
and deploys only the bundle the guard itself built and scanned from a fresh checkout of that
commit. Traffic moves only after the uploaded version is shown to be that bundle. Production D1
migrations go through the same gate (see "Migrations" below).
Rule: `rules/delivery.md` ("Production deploys go through guarded-deploy.sh").

```bash
tools/deploy/guarded-deploy.sh <owner>/<repo> <workdir> [--sha <40-hex>] [--wait <minutes>] -- npx wrangler deploy
tools/deploy/guarded-deploy.sh <owner>/<repo> <workdir> [--sha <40-hex>] [--wait <minutes>] [--yes-noninteractive] -- npx wrangler d1 migrations apply <database_name> --remote
tools/deploy/guarded-deploy.sh <owner>/<repo> <workdir> --emergency-rollback <version> -- npx wrangler rollback <version> [--message TEXT] [--name WORKER] [--yes]
```

`guarded-deploy.sh` only starts `guarded_deploy.py` with `python3 -I`. There is no override.

## Checks, in order

1. **Workdir** (70): a git checkout with no submodules, no modified, staged, untracked or hidden
   files, no filter driver (`filter.*`) in its git config, and `origin` (fetch and push) the plain
   `github.com/<owner>/<repo>` URL.
2. **Commit** (71): HEAD is `main`'s tip, or the `--sha` you gave and that commit is part of `main`.
3. **CI** (72-74): the latest `ci-ok` run from GitHub Actions at that commit concluded `success`.
4. **Fresh checkout** (78): the commit is cloned from the workdir's object store into a new
   temporary folder (`git clone --no-local`, hooks off) and checked out clean at that SHA.
5. **Install** (79): `npm ci --ignore-scripts --no-audit --no-fund` there, from the committed
   lockfile. No install script runs. Needs the npm registry.
6. **Build** (80): `wrangler deploy --dry-run --config wrangler.jsonc --outdir dist` with that folder's
   own wrangler, as in CI. Every wrangler step passes `--config wrangler.jsonc`, so wrangler never
   follows a `.wrangler/deploy/config.json` redirect to another config.
7. **Bundle scan** (81): `vitest run tests/bundle.test.ts` (`SCAN_TEST`) with `BUNDLE_SCAN=dist/index.js`,
   as in CI. A commit without that file is refused.
8. **Nothing unexpected** (82): after the build, `git status` is empty and `git clean -ndX` lists
   only `node_modules/`, `dist/` and `.wrangler/`, with no `.wrangler/deploy/` (a config redirect).
9. **Keep the scan aside, upload, then compare** (93, 85, 84): the scanned `dist/` is moved out of
   the checkout to `dist-scanned/` in the guard's temporary folder, and its digest is checked again. If
   that fails, or `dist/` still exists, the guard stops (93) before anything is uploaded. Then
   `wrangler versions upload --outdir dist` (the **same** `--outdir` name as the scanned build: wrangler
   writes that name into `index.js.map` as `"sourceRoot"`) uploads a new version that serves no
   traffic. The guard compares a sha256 over every file in the new `dist/` with the scanned digest and
   with the moved copy (the top `README.md` is left out only when the whole file is wrangler's
   generated text: worker name and timestamp; nothing else is excluded or normalized), and reads the
   version id from wrangler's output file (`WRANGLER_OUTPUT_FILE_PATH`, entry `version-upload`).
10. **Promote** (86): `wrangler versions deploy <version-id>@100% --yes`.
11. **Triggers** (87): `wrangler triggers deploy` (crons, routes, custom domains and `workers_dev`
    are not part of a version). Steps 9-11 are what `wrangler deploy` does in one command.

The command after `--` (83) must be exactly `wrangler deploy`, `npx wrangler deploy` or
`npx --yes wrangler deploy`, or the migration command below: the guard runs wrangler itself on its own build, so arguments that
change what is built or uploaded (another entry, `--no-bundle`, `--config`, ...) and other deploy
tools are refused before any token is fetched. For the same reason, a set `CLOUDFLARE_ENV` (which
wrangler reads like `--env`) is refused (88): the build drops it, the deploy steps would not.

**Git config.** Every git call the guard makes passes `-c core.fsmonitor=false -c core.hooksPath=/dev/null
-c protocol.allow=never -c protocol.file.allow=always` (command-line settings win over every config
file, including the workdir's own `.git/config` and files it includes), and runs with every `GIT_*`
variable of the operator removed, then `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`,
`GIT_ATTR_NOSYSTEM=1`, `GIT_NO_REPLACE_OBJECTS=1` and `GIT_TERMINAL_PROMPT=0`. So neither the system
nor the user's git config, nor the repo's own fsmonitor or hooks, can run a command or change what
the guard sees. Filter drivers (`filter.<name>.clean` / `smudge` / `process`) cannot be switched off
this way, so check 1 refuses a workdir whose config defines one (70); Git LFS set up in the repo's own
config counts (Git LFS set up in the user's config, as `git lfs install` does, is simply not read).
The guard reads only the key names (`git config --list --name-only`), never values.

Two consequences:

- **Run the guard as the checkout's owner.** `safe.directory` can only be set in user or system
  config, which the guard does not read. So git refuses a checkout owned by another user ("dubious
  ownership"), and the guard refuses with 70 and says so. Run it as the user that owns the checkout,
  or clone a checkout of your own; the guard will not read user or system config to allow it.
- **git 2.32 or newer** (96). Older git ignores `GIT_CONFIG_GLOBAL` and would still read the user's
  config; the guard checks `git --version` before anything else in check 1.

## Migrations

`[npx [--yes]] wrangler d1 migrations apply <database_name> --remote` is the one other command the
guard accepts, with nothing added or reordered. Every other `d1` command (`execute`, `export`,
`delete`, `create`, `migrations list`, `--local`, `--preview`, `--env`, `--config`, ...) is refused
(89) before any token is fetched. It goes through checks 1-3 and `CLOUDFLARE_ENV` (88) like a deploy, then:

- M0. **Fresh checkout** (78): as check 4.
- M1. **Database** (90): `<database_name>` must be the `database_name` of the one entry in
  `d1_databases` of that commit's `wrangler.jsonc` (comments and trailing commas allowed). A binding
  name, another database, several databases or a config that cannot be read are refused.
- M2. **Install** (79): `npm ci --ignore-scripts` there, as check 5 (only `wrangler` is needed).
- M3. **Nothing unexpected** (91): after the install, `git status` is empty, `git clean -ndX`
  lists only `node_modules/`, and there is no `.wrangler/deploy/` (not even a committed one).
- M4. **Migrations folder inside the checkout** (94): wrangler reads `<migrations_dir>/*.sql`
  (default `./migrations`), relative to `wrangler.jsonc`. `migrations_dir` must be a non-empty relative
  path with no `..` part; the folder and every entry directly in it must resolve (symlinks followed)
  inside the fresh checkout. `migrations_pattern` is refused, since a glob is not checked. The folder
  must exist and not be the checkout's root, and the folder and every `.sql` file in it (by their real
  paths) must be tracked and committed at `HEAD` (`git --literal-pathspecs ls-files --error-unmatch`, `git --literal-pathspecs diff --quiet HEAD`),
  so an ignored or untracked file (for example one the install put under `node_modules/`) is refused. So
  the migration files are exactly the commit's.
- M5. **Someone to answer** (95): wrangler asks before applying only when stdin and stdout are
  terminals and `CI` (or Cloudflare's `CF_PAGES` / `WORKERS_CI`) is not set; otherwise it applies
  without asking (wrangler 4.156.0, `confirm` and `isNonInteractiveOrCI`; unverified against wrangler
  source). So the guard refuses a
  migration unless stdin and stdout are terminals and the guard is the terminal's foreground job,
  and it runs wrangler with `CI=false` and without `CF_PAGES` / `WORKERS_CI`. Checked before any token
  is fetched. `--yes-noninteractive` (after the repo and workdir; migrations only, refused otherwise
  with 64) skips this check and runs wrangler with the operator's environment unchanged and stdin
  from `/dev/null`: it applies without a question and never reads the terminal, even when the guard
  runs at one (wrangler's group stays in the background and would otherwise be stopped by the kernel
  for reading the terminal).
- After `ALLOW`: that folder's own `node_modules/.bin/wrangler d1 migrations apply <database_name>
  --remote --config wrangler.jsonc`, with the operator's environment (the Cloudflare login) and no
  timeout. It runs in its own process group, which the guard makes the terminal's foreground group
  while it runs (and takes back afterwards, restoring the terminal's settings), so the operator's
  answer and Ctrl-C go to wrangler. If wrangler touched the terminal before that hand-off and was
  stopped for it (SIGTTIN/SIGTTOU), the guard resumes its whole group (SIGCONT) right after. A non-zero exit is 92 (Ctrl-C at the terminal ends there:
  wrangler's own exit code). Exit 0 also covers "no migrations to apply" and the operator answering
  no: check `npx wrangler d1 migrations list <database_name> --remote`.

It never builds, scans, uploads, promotes or applies triggers. `ALLOW` and `DEPLOY-EXIT` are logged
as for a deploy.

**The guard interrupted during a migration** (SIGTERM, SIGHUP, or SIGINT sent to the guard itself).
The guard passes it on to wrangler's process group: SIGINT, then SIGTERM after 10 seconds, then
SIGKILL after 10 more, and waits for wrangler to exit; further signals to the guard are ignored
meanwhile. Each SIGINT and SIGTERM is followed by SIGCONT to the group, so a stopped wrangler handles
it at once instead of only being killed 20 seconds later. It then logs `DEPLOY-EXIT` 130 with the signals sent and wrangler's real exit code, and
exits 130 (no traceback). A wrangler stopped at its question applies nothing; one stopped while
applying may have applied some migrations (the remote side may finish a request already sent), so
always check `npx wrangler d1 migrations list <database_name> --remote` afterwards.

Install, build and scan run with every `CLOUDFLARE_*`, `CF_*` and `GIT_*` variable removed and
`WRANGLER_SEND_METRICS=false`, each in its own process group with a 30-minute limit (the whole group
is killed on timeout). Only the wrangler upload, promote and triggers steps get the operator's full
environment; each has a 15-minute limit, and a timeout reports as that step's code (85, 86, 87;
wrangler exit 124). The temporary folder is removed at the end.

**Interruptions.** While the guard runs, SIGTERM and SIGHUP are handled like Ctrl-C. For a migration,
see above. Otherwise an interruption or unexpected error after `ALLOW` still writes the closing `DEPLOY-EXIT` line ("interrupted at
<step>", code 130 for an interrupt, 1 for an error), removes the temporary folder and re-raises,
so the process ends with a traceback. Check `npx wrangler deployments list` before running it again.

**Limits.** `wrangler versions upload` refuses a Worker with a pending Durable Object migration or
Workers Sites (read in wrangler 4.156.0's source). The very first deploy of a Worker that does not
exist yet was not checked; use this guard on Workers that already exist. The guard is for Node
Workers built by wrangler; other tools need the guard extended first.

## Exit codes

| Code | Meaning | Traffic moved? |
|---|---|---|
| 0 | deploy: new version at 100%, triggers applied; uploaded bundle = scanned bundle. Migration: `wrangler d1 migrations apply` exited 0 | deploy: yes; migration: no (schema may have changed) |
| 64 | usage error | no |
| 70 | workdir not clean, not a checkout, owned by another user (git's "dubious ownership": run the guard as the owner), has submodules, its git config defines a filter driver, or `origin` is not the plain GitHub URL | no |
| 71 | HEAD is not `main`'s tip / the `--sha`, `--sha` not on `main`, or HEAD moved during the checks | no |
| 72 | the latest `ci-ok` is not `success` | no |
| 73 | `ci-ok` queued or running (`--wait` retries) | no |
| 74 | no `ci-ok` result yet (`--wait` retries) | no |
| 75 | cannot verify (GitHub error, no token, cannot open the log, any unexpected error before `ALLOW`) (`--wait` retries). After `ALLOW` an unexpected error ends in a traceback (exit 1) with a `DEPLOY-EXIT` line, code 1 | no |
| 76 | `--wait` ran out | no |
| 77 | emergency rollback command not in the allowed form (only `--message`, `--name`, `--yes`/`-y`, each once; never `--config` or `--env`) | no |
| 78 | cannot make a fresh, clean checkout of the commit | no |
| 79 | `npm ci --ignore-scripts` failed, or installed no wrangler/vitest (a migration needs only wrangler) | no |
| 80 | the dry-run build failed or wrote no `dist/index.js` | no |
| 81 | the bundle scan failed or is missing from the commit | no |
| 82 | the build changed a tracked file, left untracked / unexpected ignored files, or left `.wrangler/deploy/` | no |
| 83 | the command is neither plain `[npx [--yes]] wrangler deploy` nor a `[npx [--yes]] wrangler d1 ...` command | no |
| 84 | **uploaded but not promoted**: the uploaded bundle differs from the scanned digest or from the moved-aside copy (`dist-scanned/`), one of them could not be read, or no version id was reported | no (an idle version exists) |
| 85 | `wrangler versions upload` failed or timed out | no (an idle version may exist) |
| 86 | `wrangler versions deploy` failed: check `wrangler deployments list` | unknown |
| 87 | the new version serves 100%, but `wrangler triggers deploy` failed: run the guard again | yes (old triggers) |
| 88 | `CLOUDFLARE_ENV` is set: unset it | no |
| 89 | a `d1` command other than exactly `[npx [--yes]] wrangler d1 migrations apply <database_name> --remote` | no |
| 90 | migration: the database is not the one D1 `database_name` in the commit's `wrangler.jsonc`, or that config cannot be read | no |
| 91 | migration: the install changed a tracked file or left untracked / other ignored files than `node_modules/`, or there is a `.wrangler/deploy/` | no |
| 92 | migration: `wrangler d1 migrations apply` failed: check `wrangler d1 migrations list <database_name> --remote` (wrangler rolls back the failing migration; earlier ones stay applied) | no (schema may have changed) |
| 93 | nothing uploaded: the scanned `dist/` could not be moved aside (or `dist-scanned/` already existed), the moved copy no longer matches the scanned digest, or the upload's `--outdir` (`dist/`) still exists; the log says which | no |
| 94 | migration: `migrations_dir` is absolute, has a `..` part, is empty, resolves outside the fresh checkout (or an entry in it does), or `migrations_pattern` is set; or the folder is missing, is the checkout's root, or it or a `.sql` file in it is not tracked and committed at `HEAD` | no |
| 95 | migration: stdin or stdout is not a terminal, or the guard is not the terminal's foreground job, so wrangler would apply without asking; add `--yes-noninteractive` to apply without a question | no |
| 96 | git is older than 2.32 (it would read the user's git config), or `git --version` failed | no |
| 130 | migration: the guard was interrupted (SIGTERM, SIGHUP, SIGINT to the guard); wrangler's group was stopped and waited for, and its exit code is in `DEPLOY-EXIT`. For a deploy, 130 appears only in the `DEPLOY-EXIT` line (the process ends with a traceback) | no (schema may have changed) |

wrangler's own exit code is never returned as the guard's code; it is in the `DEPLOY-EXIT` detail
(`wrangler versions upload exit N`, `wrangler d1 migrations apply exit N`, ...). The rollback path still returns `wrangler rollback`'s own code.

Every decision is one TSV line in `$GUARD_LOG` (default `/workspace/deploy-guard.log`): `ALLOW`
(with the scanned bundle's sha256), `REFUSE`, `EMERGENCY-ROLLBACK`, `BUNDLE-MISMATCH`, and one
closing `DEPLOY-EXIT` per deploy or migration (guard code; version id, uploaded sha256 or wrangler's exit code).
No token is ever printed or logged.

## Token helper and log location

- **`GUARD_LOG`.** The default `/workspace/deploy-guard.log` may not exist in your environment; the
  guard then stops at once with 75 ("cannot open the guard log"). Set `GUARD_LOG` to a writable
  path, for example `GUARD_LOG="$HOME/deploy-guard.log"`. The log is the deploy record: keep its
  lines with the run report.
- **`gh-app-token`.** The guard gets its read-only GitHub token by running `gh-app-token print --repos
  <name> --permissions contents=read,checks=read,metadata=read`. Install a helper with that name that
  issues a token scoped to those read permissions (for example from a GitHub App). Where no such
  helper exists but the environment already authenticates the GitHub CLI, a temporary shim that
  prints `gh auth token` works. Make it in a temporary folder outside the repo, put it first on
  `PATH` for the one command, and delete it afterwards:

  ```bash
  shim="$(mktemp -d)"
  printf '#!/bin/sh\nexec gh auth token\n' > "$shim/gh-app-token"
  chmod 700 "$shim/gh-app-token"
  PATH="$shim:$PATH" GUARD_LOG="$HOME/deploy-guard.log" \
    tools/deploy/guarded-deploy.sh <owner>/<repo> "$PWD" --wait 15 -- npx wrangler deploy
  rm -rf "$shim"
  ```

  The shim only prints the token when the guard asks; it never stores one. Never write a token
  into the shim, a file, a variable, the repo or a log. The shim ignores `--repos` and
  `--permissions`, so the token is not narrowed to read-only scopes; the guard itself only ever
  sends GET requests to `api.github.com` and never follows a redirect. Using the shim means the
  owner accepts that wider token for these runs; ask through the orchestrator first.

## Tests

```bash
python3 -m unittest discover -s tools/deploy/tests -v
```

`test_guarded_deploy.py`: real git in temporary repos (with `HOME` and `XDG_CONFIG_HOME` pointed at
the temp folder, so the developer's user-level git config does not reach the tests' own git calls;
the guard reads neither the user's nor the system config). GitHub, npm, wrangler and vitest are
stubs; no migration runs. The wrangler stub writes the `--outdir` name into `index.js.map` like the
real one, and a difference only there is still refused (84). The real-git "owned by another user"
test runs only as root (it chowns its own temporary workdir). When the whole test class ran (not for
a single test or a `-k` subset), every exit code the tests saw must have exactly one row in the
table above. The migration interrupt tests use a shell-script wrangler that blocks reading a fifo
(with `--yes-noninteractive` its stdin is `/dev/null`), real signals (also while its group is
stopped), and a pseudo-terminal for the interactive run, for `--yes-noninteractive` at a terminal,
and for a wrangler stopped before the hand-off (the read in the group leader, and in its child). Each test puts the guard's
`guarded-deploy-*` folders inside its own temporary folder, checks they are gone, and removes that
folder even when it fails. Nothing deploys and nothing touches the network.

`test_real_wrangler.py`: real wrangler, no stubs for the build or the upload. It needs `npm ci` first.
It runs the guard's own `build_artifact` and `deploy_steps` on a fresh clone of HEAD: the dry-run build
with the relative `--outdir dist`, the bundle scan and check 82, the move to `dist-scanned/`, and
`wrangler versions upload --outdir dist` with `--dry-run` added. The guard must reach code 0 (the
digests match). Only `npm ci` is replaced (a hard-linked copy of this checkout's `node_modules`), and
`versions deploy` / `triggers deploy` are never run. Every wrangler step runs with every
`CLOUDFLARE_*` / `CF_*` variable removed and `WRANGLER_SEND_METRICS=false`; nothing needs credentials
or is uploaded, and the clone (with its `.wrangler/`) is removed afterwards. It is skipped when
wrangler is not installed, unless `GUARD_REAL_WRANGLER=1`, where that is a failure.

Run both in the project's CI (after `npm ci`, with `GUARD_REAL_WRANGLER=1`), so a wrangler update
that breaks digest equality fails CI instead of a deploy.

## Project settings

The guard is the same in every project; three things in a project must match it:

- **`wrangler.jsonc`** at the repository root (JSON with comments). Every wrangler step passes
  `--config wrangler.jsonc`, and the migration path reads its `d1_databases`.
- **`SCAN_TEST`** (top of `guarded_deploy.py`, default `tests/bundle.test.ts`): the project's bundle
  scan, a vitest test that reads the built bundle's path from `BUNDLE_SCAN` and fails on anything that
  must not ship. CI runs the same test on its own dry-run build. A commit without it is refused (81),
  so a project deploys only once it has one. Change the path only by a reviewed PR. The project's vitest
  config must include that file: `vitest run <path>` only filters, so an excluded scan could pass
  without running.
- **`wrangler` and `vitest`** in the committed lockfile (`npm ci` installs them; 79 otherwise).
