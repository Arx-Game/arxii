#!/usr/bin/env bash
# start-work.sh <issue-number> [--resume]
#
# Fresh pickup claims the issue and creates its worktree. --resume runs the
# read-only selector first, preserving workflow state while claiming an
# unassigned issue and reusing its branch and registered worktree.
#
# Emits JSON on stdout (pickup-issue.sh's output plus worktree_path).
#
# Exits:
#   0  success
#   1  usage / generic error
#   3  issue assigned to a different user (the duplicate-work guard)
set -euo pipefail

usage() { echo "Usage: $0 <issue-number> [--resume]" >&2; exit 1; }
[[ $# -eq 1 || ( $# -eq 2 && "$2" == --resume ) ]] || usage
ISSUE="$1"
[[ "$ISSUE" =~ ^[0-9]+$ ]] || usage
RESUME=0
[[ $# -eq 1 ]] || RESUME=1

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

# 1. Claim: delegate to pickup-issue.sh (assigns + status:spec-draft + branch).
#    pickup-issue.sh exits 3 if the issue is assigned to a different user,
#    which is the duplicate-work guard.
if [[ "$RESUME" -eq 1 ]]; then
  PICKUP_OUTPUT=$(bash "$SCRIPT_DIR/issue-workflow-state.sh" "$ISSUE")
  if [[ $(jq -r '.action' <<<"$PICKUP_OUTPUT") == stop ]]; then
    jq -c '. + {worktree_path: null}' <<<"$PICKUP_OUTPUT"
    exit 0
  fi
  CURRENT_USER=$(jq -r '.login' <<<"$PICKUP_OUTPUT")
  BEFORE_CLAIM=$(gh issue view "$ISSUE" --json number,title,state,body,labels,assignees)
  jq -e --argjson selected "$PICKUP_OUTPUT" \
    '.number == $selected.issue and .title == $selected.title and .state == "OPEN"' <<<"$BEFORE_CLAIM" >/dev/null || {
    echo "ERROR: issue identity or open state changed after selection" >&2; exit 3;
  }
  if ! jq -e --arg login "$CURRENT_USER" 'all(.assignees[]; .login == $login)' <<<"$BEFORE_CLAIM" >/dev/null; then
    echo "ERROR: issue claim changed after selection" >&2; exit 3
  fi
  if [[ $(jq -r '.claim' <<<"$PICKUP_OUTPUT") == unclaimed ]]; then
    gh issue edit "$ISSUE" --add-assignee "$CURRENT_USER" >/dev/null
  fi
  AFTER_CLAIM=$(gh issue view "$ISSUE" --json number,title,state,body,labels,assignees)
  SNAPSHOT_FILTER='{number,title,state,body,labels:([.labels[].name] | sort)}'
  if [[ "$(jq -Sc "$SNAPSHOT_FILTER" <<<"$BEFORE_CLAIM")" != "$(jq -Sc "$SNAPSHOT_FILTER" <<<"$AFTER_CLAIM")" ]]; then
    echo "ERROR: issue body, labels, or identity changed while claiming; select again" >&2
    exit 3
  fi
else
  PICKUP_OUTPUT=$(bash "$SCRIPT_DIR/pickup-issue.sh" "$ISSUE")
fi
# pickup-issue.sh emits its JSON contract as the final stdout line. Guard against
# any stray stdout leaking ahead of it (the #2060 crash was git's "set up to
# track 'origin/main'." notice landing on stdout): take the last line and
# validate it before parsing, so a leak fails with a readable error + the raw
# output instead of a cryptic `jq: parse error: Invalid numeric literal`.
PICKUP_JSON=$(printf '%s\n' "$PICKUP_OUTPUT" | tail -n 1)
if ! jq -e . >/dev/null 2>&1 <<<"$PICKUP_JSON"; then
  echo "ERROR: pickup-issue.sh did not emit valid JSON on its final stdout line." >&2
  echo "Raw pickup output was:" >&2
  printf '%s\n' "$PICKUP_OUTPUT" >&2
  exit 1
fi
BRANCH=$(jq -r '.branch' <<<"$PICKUP_JSON")

# 1b. Re-verify assignment after claiming (closes the gap where pickup's
#     pre-check passed but a concurrent session assigned between the check
#     and the add-assignee). Refuse if the issue is now NOT assigned to us.
CURRENT_USER=$(gh api user --jq '.login')
ASSIGNEES=$(gh issue view "$ISSUE" --json assignees --jq '.assignees[].login')
if [[ -z "$ASSIGNEES" ]]; then
  echo "ERROR: issue #$ISSUE is unassigned — the claim did not take." >&2
  echo "(pickup's gh issue edit --add-assignee may have no-op'd, e.g. lacking triage permission). Re-run start-work.sh." >&2
  exit 3
fi
if [[ "$ASSIGNEES" != "$CURRENT_USER" ]]; then
  echo "ERROR: issue #$ISSUE is assigned to someone else ($ASSIGNEES), not you ($CURRENT_USER)." >&2
  echo "Claim was lost (likely a concurrent session). Re-run start-work.sh." >&2
  exit 3
fi

if [[ "$RESUME" -eq 1 ]]; then
  if [[ "$BRANCH" == null || -z "$BRANCH" ]]; then
    ISSUE_JSON=$(gh issue view "$ISSUE" --json number,title,labels,state,assignees,url,body)
    # shellcheck disable=SC1091 # The sibling helper is installed with this script.
    source "$SCRIPT_DIR/_issue-branch.sh"
    issue_branch_name "$ISSUE_JSON" "$ISSUE"
    PICKUP_JSON=$(jq -c --arg branch "$BRANCH" '.branch = $branch' <<<"$PICKUP_JSON")
  fi
  if ! git show-ref --verify --quiet "refs/heads/$BRANCH"; then
    if [[ -n $(git ls-remote --heads origin "refs/heads/$BRANCH") ]]; then
      git fetch origin "refs/heads/$BRANCH:refs/remotes/origin/$BRANCH" --quiet
      git branch "$BRANCH" "origin/$BRANCH" >&2
    else
      # Never replace a missing PR head with an unrelated main-based branch.
      if [[ $(jq -r '.pr' <<<"$PICKUP_JSON") != null ]]; then
        echo "ERROR: PR head $BRANCH is unavailable locally and on origin." >&2
        exit 1
      fi
      git fetch origin main --quiet
      git branch "$BRANCH" origin/main >&2
    fi
  fi
  PICKUP_JSON=$(jq -c '.claim = "self"' <<<"$PICKUP_JSON")
fi

# 2. Check the branch out. The branch already exists (pickup created it
#    unchecked-out), so never -b.
#    Workstation: a linked worktree at .claude/worktrees/<branch>
#    (using-git-worktrees Step 1b).
#    Solo machine (wt_branch_in_place: under 8 GiB of visible memory, or
#    ARXII_BRANCH_IN_PLACE=1): the branch is checked out in the main working
#    tree, which must be clean, and worktree_path IS that tree. CLAUDE.md
#    "Tool & Subagent Sequencing" scopes the worktree rule by machine;
#    post-merge-cleanup.sh knows not to remove the main tree afterwards.
# shellcheck disable=SC1091
source "$SCRIPT_DIR/_wt-helpers.sh"
EXISTING_WORKTREE=""
if [[ "$RESUME" -eq 1 ]]; then
  EXISTING_WORKTREE=$(git worktree list --porcelain | awk -v branch="refs/heads/$BRANCH" '
    /^worktree / { path = substr($0, 10) }
    /^branch / && substr($0, 8) == branch { print path }
  ')
  if [[ $(grep -c . <<<"$EXISTING_WORKTREE" || true) -gt 1 ]]; then
    echo "ERROR: multiple worktrees use $BRANCH" >&2
    exit 1
  fi
fi
if [[ -n "$EXISTING_WORKTREE" ]]; then
  WORKTREE_PATH="$EXISTING_WORKTREE"
  [[ -d "$WORKTREE_PATH" ]] || { echo "ERROR: registered worktree is missing: $WORKTREE_PATH" >&2; exit 1; }
elif wt_branch_in_place; then
  MAIN_WT=$(wt_main_path)
  if ! git -C "$MAIN_WT" diff --quiet || ! git -C "$MAIN_WT" diff --cached --quiet; then
    echo "ERROR: main working tree at $MAIN_WT has uncommitted changes; commit or discard them" >&2
    echo "before checking out $BRANCH in place (solo-machine mode)." >&2
    git -C "$MAIN_WT" status --short >&2
    exit 1
  fi
  git -C "$MAIN_WT" checkout --quiet "$BRANCH"
  WORKTREE_PATH="$MAIN_WT"
  echo "NOTE: solo machine: checked out $BRANCH in the main working tree ($MAIN_WT); no worktree created." >&2
else
  # From the main checkout, wherever this runs: a relative path nests the new worktree
  # inside the one it was started from (#5642).
  MAIN_WT=$(wt_main_path)
  LOCATION="$MAIN_WT/.claude/worktrees"
  mkdir -p "$LOCATION"
  # Verify ignored (worktree skill mandates this). .claude is in .gitignore:87.
  git -C "$MAIN_WT" check-ignore -q "$LOCATION" || {
    echo "ERROR: $LOCATION is not gitignored — refusing to create a worktree there." >&2
    echo "Add it to .gitignore first." >&2
    exit 1
  }
  WORKTREE_PATH="$LOCATION/$BRANCH"
  if [[ "$RESUME" -eq 1 && -e "$WORKTREE_PATH" ]]; then
    echo "ERROR: $WORKTREE_PATH exists but is not the registered worktree for $BRANCH" >&2
    exit 1
  fi
  if [ -d "$WORKTREE_PATH" ]; then
    echo "NOTE: worktree already exists at $WORKTREE_PATH (idempotent)." >&2
  else
    if [[ "$RESUME" -eq 1 ]]; then
      git worktree add "$WORKTREE_PATH" "$BRANCH" >&2
    else
      git worktree add "$WORKTREE_PATH" "$BRANCH"
    fi
  fi
fi

if [[ "$RESUME" -eq 1 ]]; then
  WORKTREE_PATH=$(cd "$WORKTREE_PATH" && pwd)
fi

# 3. Emit JSON: pickup fields + worktree_path.
jq -c --arg wt "$WORKTREE_PATH" '. + {worktree_path: $wt}' <<<"$PICKUP_JSON"
