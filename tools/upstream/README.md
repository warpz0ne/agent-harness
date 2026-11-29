# tools/upstream: consume this kit by tag

For a repo that keeps files from a personal-agent-harness release next to its own private files (the overlay).
Copy this directory into your repo at `tools/upstream/`. It is overlay: an update never replaces it (only
`tools/upstream/tests/`, shipped by the project-template kind, is upstream-owned).

| File | What it does |
|---|---|
| `update.sh vX.Y.Z` | Moves the pin to a release on branch `upstream/vX.Y.Z`, all or nothing (see its header). First time: `--init KIND`. |
| `drift_check.py` | CI check: upstream-owned files equal the pinned release; exceptions valid and unexpired; no `.rej` or conflict markers. |
| `upstream.py` | Shared code. `manifest.py` regenerates `UPSTREAM-MANIFEST.json` in this repo (`--write`, `--check`). |
| `workflows/upstream-upgrade.yml` | Copy to `.github/workflows/`: weekly draft upgrade PR, opened with a GitHub App token. |
| `post-update` (yours, optional) | Executable hook run after files are replaced: regenerate derived files, run your tests. Non-zero exit undoes the update. |

Kinds (the upstream-owned files, at these paths in your repo):

| Kind | Files | Mechanism |
|---|---|---|
| `personal-memory` | `framework/**` | vendored byte for byte |
| `project-template` | `template/**`, `tools/**` | vendored byte for byte |
| `harness` | every file under `harness/`, at its own path | vendored byte for byte |
| `copier` | whatever the release renders with your answers (`.copier-answers.pah.yml`) | `python3 -m copier recopy --vcs-ref` |

`.upstream.json` (written by `update.sh`; edit only `exceptions` by hand):

```json
{
  "repo": "warpz0ne/personal-agent-harness", "tag": "v0.3.5", "commit": "<40-char sha>",
  "manifest_sha256": "<sha256 of the release's UPSTREAM-MANIFEST.json>",
  "kind": "personal-memory", "mechanism": "vendor", "paths": ["framework/..."],
  "exceptions": [{"path": "framework/tools/x.py", "sha256": "<sha256 of your fixed file>",
                  "expires": "2026-12-04T00:00:00Z", "reason": "emergency fix; upstream within 7 days"}]
}
```

`"overlay"` (optional, edit by hand or pass `update.sh ... --overlay PATH`): release paths that are yours instead,
for example a product's own `AGENTS.md`, `CLAUDE.md` or `docs/STATUS.md`, or a harness repo's own `AGENTS.base.md`
and `README.md`. An update never writes or removes them, the drift check skips them, and they need no exception.
A path is either in `paths` or in `overlay`, never both: to take one over, move it from `paths` to `overlay`.
You no longer receive upstream changes to an overlay path, so read the release notes for it.

```json
  "overlay": ["AGENTS.md", "CLAUDE.md", "docs/STATUS.md"]
```

Tests: the project-template kind ships `tools/upstream/tests/test_upstream.py` (pytest; upstream-owned), which
tests your copy of these tools. Every read, write and restore walks each path from the repository root with
`O_NOFOLLOW` and accepts only regular files (lstat, then fstat of the opened file: same file, no check-then-use gap),
so neither the update nor the drift check ever reads, writes, removes or restores through a symbolic link, and a
FIFO or device at a pinned path is refused instead of blocking. That covers every pinned file, `.upstream.json`,
`.upstream-manifest.json`, the Copier answers file (read once; that one reading is checked, rendered and written
back) and the `post-update` hook (a link there is refused, never run; the checked file is run from its open
descriptor, so swapping the path afterwards changes nothing, and `$0` in the hook is `/dev/fd/N`: use
`$UPSTREAM_HOOK` or the working directory, which is the repository root). Empty folders are cleaned up through the
same no-follow descriptors, and a file with other hard links is replaced, never written through.

Overlay files named `*.local.*` (for example `AGENTS.local.md`, `README.local.md`) are yours: a release never ships
one (the manifest build refuses it), so an update never replaces or collides with them.

Every pinned file is committed with exactly the verified bytes: before staging, each pinned file, the pin, its
manifest copy and the answers file must be a regular file (not a link, not under one) holding the bytes the update
decided on; the update stages them with `git add -f` (literal paths, so your `.gitignore` never keeps an
upstream-owned file out); then each index entry must be mode 100644 or 100755 (never a 120000 symlink or a gitlink)
with the blob id `git hash-object --no-filters` gives for those bytes. Any miss (a missing or untracked file, a link
planted by a hook, a hook that edited a pinned file, a `.gitattributes` filter that changes content) fails the
update and restores everything.

An exception covers exactly one file with exactly those bytes until `expires` (UTC). Updates keep it while the
release still differs from your fix and drop it once the release carries the same bytes. The drift check fails as
soon as it expires. `.upstream-manifest.json` is the pinned release's manifest, kept so the check runs offline.

CI: call the reusable workflow, or run `python3 tools/upstream/drift_check.py --verify-remote` yourself.

```yaml
jobs:
  upstream-drift:
    uses: warpz0ne/personal-agent-harness/.github/workflows/upstream-drift.yml@v0.3.5
```
