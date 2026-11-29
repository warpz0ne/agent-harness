#!/bin/bash
# Review-model trial check (a candidate reviewer/tester pair against the current pair). Run by hand, on a box with 1Password.
# Usage: tools/independent-review/trial.sh [check|replay|compare]   (default: check = replay, then compare)
#   replay : planted-bug replay of both pairs (replay_trial.py, cap $5 unless REPLAY_MAX_USD is set)
#            needs REPLAY_REPO (owner/name) and REPLAY_CASES (path of the cases JSON); no defaults
#   compare: side-by-side tally from the review-shadow-* artifacts of each TRIAL_REPOS repo, plus the last replay
#            needs TRIAL_REPOS (space-separated owner/name list); no default
# Keys: REVIEW_OP_VAULT, REVIEW_OP_ITEM_OPENAI and REVIEW_OP_ITEM_GEMINI name the 1Password items (as run.sh); no
# defaults. Keys are read at run time and never printed; trusted copies come from origin/main.
set +x
set -euo pipefail
MODE="${1:-check}"
HARNESS="$(cd "$(dirname "$0")/../.." && pwd)"
OUT="${TRIAL_OUT:-/tmp/review-trial}"
case "$MODE" in (check|replay|compare) ;; (*) echo "usage: trial.sh [check|replay|compare]" >&2; exit 2;; esac
need() {  # need VARNAME: print the value if it is a plain name; exit 2 when unset or bad
  local v="${!1:-}"
  if [ -z "$v" ]; then echo "$1 is not set (no default; see README)" >&2; exit 2; fi
  case "$v" in (*[!A-Za-z0-9._-]*) echo "bad $1" >&2; exit 2;; esac
  printf '%s' "$v"
}
valid_repo() {  # owner/name, any owner: both parts plain names that do not start with a dot
  local owner="${1%%/*}" name="${1#*/}"
  [ "$1" = "$owner/$name" ] && [ -n "$owner" ] && [ -n "$name" ] && [[ "$name" != */* ]] &&
    [[ "$owner" != *[!A-Za-z0-9._-]* ]] && [[ "$name" != *[!A-Za-z0-9._-]* ]] && [[ "$owner" != .* ]] && [[ "$name" != .* ]]
}
if [ "$MODE" != "compare" ]; then
  VAULT="$(need REVIEW_OP_VAULT)"; ITEM_OPENAI="$(need REVIEW_OP_ITEM_OPENAI)"; ITEM_GEMINI="$(need REVIEW_OP_ITEM_GEMINI)"
  [ -n "${REPLAY_REPO:-}" ] || { echo "REPLAY_REPO is not set (owner/name; no default)" >&2; exit 2; }
  [ -n "${REPLAY_CASES:-}" ] || { echo "REPLAY_CASES is not set (path of the cases JSON; no default)" >&2; exit 2; }
  valid_repo "$REPLAY_REPO" || { echo "bad REPLAY_REPO" >&2; exit 2; }
fi
if [ "$MODE" != "replay" ]; then
  [ -n "${TRIAL_REPOS:-}" ] || { echo "TRIAL_REPOS is not set (space-separated owner/name list; no default)" >&2; exit 2; }
  read -r -a repos <<< "$TRIAL_REPOS"   # word split, no globbing
  for repo in "${repos[@]}"; do   # validate every entry before any fetch
    valid_repo "$repo" || { echo "bad TRIAL_REPOS entry" >&2; exit 2; }
  done
fi
mkdir -p "$OUT"
git -C "$HARNESS" fetch -q origin main
TOOL="$(mktemp -d)"; trap 'rm -rf "$TOOL"' EXIT
mkdir -p "$TOOL/.github/scripts" "$TOOL/tools/independent-review"
for f in .github/scripts/independent_review.py .github/scripts/review_shadow.py tools/independent-review/replay_trial.py \
         tools/independent-review/compare_trial.py; do
  git -C "$HARNESS" show "origin/main:$f" > "$TOOL/$f"
done
if [ "$MODE" != "compare" ]; then
  OPENAI_API_KEY="$(op read "op://$VAULT/$ITEM_OPENAI/credential")"
  GEMINI_API_KEY="$(op read "op://$VAULT/$ITEM_GEMINI/credential")"
  export OPENAI_API_KEY GEMINI_API_KEY
  python3 -I "$TOOL/tools/independent-review/replay_trial.py" --repo-dir "$HARNESS" \
    --repo "$REPLAY_REPO" --cases "$REPLAY_CASES" \
    --max-usd "${REPLAY_MAX_USD:-5}" --out "$OUT/replay"
  unset OPENAI_API_KEY GEMINI_API_KEY
fi
if [ "$MODE" != "replay" ]; then
  GITHUB_TOKEN="${GITHUB_TOKEN:-$(gh auth token)}"; export GITHUB_TOKEN
  replay=(); [ -f "$OUT/replay/summary.json" ] && replay=(--replay "$OUT/replay/summary.json")
  for repo in "${repos[@]}"; do
    echo "== $repo"
    python3 -I "$TOOL/tools/independent-review/compare_trial.py" --fetch "$repo" --cache "$OUT/shadow-${repo//\//-}" "${replay[@]}"
  done
fi
