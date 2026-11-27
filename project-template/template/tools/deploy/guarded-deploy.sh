#!/usr/bin/env bash
# Runs a deploy only if main's ci-ok is green at that commit. All checks live in guarded_deploy.py next to this file.
set -euo pipefail
here="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
exec python3 -I "$here/guarded_deploy.py" "$@"
