#!/bin/bash
# Local runner for the independent review (the GitHub Actions path is the preferred one; see README).
# Keys are read from 1Password at run time and never stored in GitHub, files or logs.
# Usage: tools/independent-review/run.sh OWNER/REPO PR_NUMBER
#   REVIEW_OP_VAULT (required): 1Password vault holding the two key items. No default.
#   REVIEW_OP_ITEM_OPENAI, REVIEW_OP_ITEM_GEMINI (required): item names of the OpenAI and Gemini keys (field
#     "credential"). No defaults.
#   REVIEW_TOOL_REF (optional): harness commit/ref of the trusted review script; default origin/main.
#   REVIEW_BUILDER_VENDOR (optional): the authoring agent's company, never used to review; default anthropic.
#   REVIEW_FULL=1 (optional): skip incremental re-review and send the whole diff (see README, cost controls).
#   REVIEW_BLOCK_ON (optional): "major" (default; a negative verdict whose findings are all minor passes, the minors
#     are listed as follow-ups) or "any" (every negative verdict blocks). Any other value fails the run.
#   REVIEW_SUMMARY_GLOBS, REVIEW_NEVER_SEND_GLOBS (optional): newline-separated lists, passed to the script as they
#     are (see README, cost controls).
# Exit 0 = PASS, 1 = FAIL (fix, or override per your repository's rules),
#      3 = BLOCKED: a vendor key is missing, the builder holds a lane, or a vendor hit a limit. Nothing switches to
#          another vendor and no sign-off is posted; do not retry in a loop; a re-run after the limit clears sends
#          only the parts that were not completed.
set +x                      # never trace: keys are loaded below
set -euo pipefail
if [ "$#" -ne 2 ]; then echo "usage: run.sh OWNER/REPO PR_NUMBER" >&2; exit 2; fi
REPO="$1"; PR="$2"
HARNESS="$(cd "$(dirname "$0")/../.." && pwd)"
REF="${REVIEW_TOOL_REF:-origin/main}"
# Validate the vault and item names first: a bad or missing value fails fast, before any git, gh or op call.
need() {  # need VARNAME REQUIRED(1|0): print the value if it is a plain name; exit 2 on a bad or missing one
  local v="${!1:-}"
  if [ -z "$v" ]; then
    if [ "$2" = 1 ]; then echo "$1 is not set (no default; see README)" >&2; exit 2; fi
    return 0
  fi
  case "$v" in (*[!A-Za-z0-9._-]*) echo "bad $1" >&2; exit 2;; esac
  printf '%s' "$v"
}
VAULT="$(need REVIEW_OP_VAULT 1)"
ITEM_OPENAI="$(need REVIEW_OP_ITEM_OPENAI 1)"
ITEM_GEMINI="$(need REVIEW_OP_ITEM_GEMINI 1)"
if [ -n "${REVIEW_OP_ITEM_XAI:-}" ]; then
  echo "REVIEW_OP_ITEM_XAI is no longer supported: there is no xAI path and no fallback vendor; unset it" >&2; exit 2
fi

# Run a trusted copy of the script from REF, never from the current (possibly PR) worktree.
git -C "$HARNESS" fetch -q origin main
TOOL_DIR="$(mktemp -d)"; trap 'rm -rf "$TOOL_DIR"' EXIT
git -C "$HARNESS" show "$REF:.github/scripts/independent_review.py" > "$TOOL_DIR/independent_review.py"
echo "review tool: $REF ($(git -C "$HARNESS" rev-parse --short "$REF"))" >&2

export GITHUB_REPOSITORY="$REPO" PR_NUMBER="$PR"
GITHUB_TOKEN="${GITHUB_TOKEN:-$(gh auth token 2>/dev/null || echo "${GH_TOKEN:-}")}"
BOT_LOGIN="${BOT_LOGIN:-$(gh api user --jq .login 2>/dev/null || echo unknown)}"
OPENAI_API_KEY="$(op read "op://$VAULT/$ITEM_OPENAI/credential")"
GEMINI_API_KEY="$(op read "op://$VAULT/$ITEM_GEMINI/credential")"
# A failed read stops the script here (set -e), with op's own error text and never a key value.
export GITHUB_TOKEN BOT_LOGIN OPENAI_API_KEY GEMINI_API_KEY
# Pass the script's exit code through unchanged (0 PASS, 1 FAIL, 3 BLOCKED: a vendor is missing or limited).
rc=0; python3 -I "$TOOL_DIR/independent_review.py" || rc=$?
exit "$rc"
