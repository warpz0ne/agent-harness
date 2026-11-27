# tools/upstream: consume this kit by tag

For a repo that keeps files from a personal-agent-harness release next to its own private files (the overlay).
Copy this directory into your repo at `tools/upstream/`. It is overlay: an update never replaces it.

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
  "repo": "warpz0ne/personal-agent-harness", "tag": "v0.2.0", "commit": "<40-char sha>",
  "manifest_sha256": "<sha256 of the release's UPSTREAM-MANIFEST.json>",
  "kind": "personal-memory", "mechanism": "vendor", "paths": ["framework/..."],
  "exceptions": [{"path": "framework/tools/x.py", "sha256": "<sha256 of your fixed file>",
                  "expires": "2026-12-04T00:00:00Z", "reason": "emergency fix; upstream within 7 days"}]
}
```

An exception covers exactly one file with exactly those bytes until `expires` (UTC). Updates keep it while the
release still differs from your fix and drop it once the release carries the same bytes. The drift check fails as
soon as it expires. `.upstream-manifest.json` is the pinned release's manifest, kept so the check runs offline.

CI: call the reusable workflow, or run `python3 tools/upstream/drift_check.py --verify-remote` yourself.

```yaml
jobs:
  upstream-drift:
    uses: warpz0ne/personal-agent-harness/.github/workflows/upstream-drift.yml@v0.2.0
```
