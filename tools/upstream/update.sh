#!/usr/bin/env bash
# Move this repository's personal-agent-harness pin to a release tag, on a new branch, all or nothing.
#
#   tools/upstream/update.sh vX.Y.Z                 # upgrade (reads .upstream.json)
#   tools/upstream/update.sh vX.Y.Z --init KIND     # first adoption: personal-memory | project-template | harness | copier
#   tools/upstream/update.sh --latest               # print the highest stable upstream tag
#
# Copy tools/upstream/ (update.sh, update.py, upstream.py, drift_check.py) into your repo's overlay; an update never
# replaces it. What it does:
#   1. refuses a dirty working tree (untracked files included) or an existing branch upstream/vX.Y.Z;
#   2. fetches the tag, resolves it to a commit and re-derives UPSTREAM-MANIFEST.json from the tagged files
#      (a tag without a manifest, or a manifest that does not match its tree, is refused; --expect-commit pins it);
#   3. decides every change first (paths must stay inside the repo: no '..', no symbolic links; a local file,
#      git-ignored or not, at a new upstream path is a conflict), then on branch upstream/vX.Y.Z writes every
#      upstream-owned file byte for byte: vendored kinds from the release, kind copier from
#      `python3 -m copier recopy --vcs-ref vX.Y.Z` rendered in a scratch dir from the verified snapshot
#      (answers in .copier-answers.pah.yml, whose _src_path must be the pinned upstream);
#   4. rewrites .upstream.json {repo, tag, commit, manifest_sha256, paths, exceptions, kind, mechanism} and keeps
#      the release manifest as .upstream-manifest.json for the offline drift check;
#   5. runs tools/upstream/post-update if present and a regular file (your overlay hook: regenerate derived files,
#      run tests; it must not change pinned files; a link there is refused);
#   6. checks every pinned file is a regular file (no link followed) with the decided bytes, stages it with
#      `git add -f -- <path>` (a .gitignore match never keeps one out), checks each index entry is mode 100644/100755
#      with the blob of those exact bytes, and commits "upgrade to vX.Y.Z". Any failure: every touched file restored
#      from a journal (ignored files too), branch deleted, original branch checked out.
# Never run it with secrets in the environment; it needs none (public upstream, read only).
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
exec python3 "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/update.py" "$@"
