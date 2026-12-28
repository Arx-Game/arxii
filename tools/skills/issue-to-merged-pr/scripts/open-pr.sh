#!/usr/bin/env bash
# open-pr.sh [--dry-run] <branch> <issue-number> [followup-issue-numbers...]
#
# Pushes the branch (--force-with-lease if it was rebased) and opens a PR
# whose body is composed from templates/pr-body.md with substitutions:
#   {{issue_number}}, {{spec_gate_status}}, {{summary}}, {{followup_list}},
#   {{ran_or_skipped}}, {{discovery_lane}}, {{brainstorm_demo_summary}},
#   {{quality_review_summary}}, {{sync_summary}}, {{verification}}
#
# Env vars (substitution sources; PR_VERIFICATION, PR_BRAINSTORM_DEMO and
# PR_QUALITY_REVIEW are required, the rest are optional):
#   PR_SUMMARY              - replaces {{summary}} (default: "(no summary provided)")
#   PR_VERIFICATION         - required plain real-testing report: what was done,
#                             expected, seen, and where the evidence is (#4246)
#   PR_RAN_OR_SKIPPED       - replaces {{ran_or_skipped}} (default: "ran")
#   PR_DISCOVERY_LANE       - optional rationale note; lane is derived and checked
#   PR_BRAINSTORM_DEMO      - required concise PRD/demo decision note
#   PR_QUALITY_REVIEW       - required selected/skipped lane disposition note
#   PR_SYNC_SUMMARY         - replaces {{sync_summary}} (default: "(no rebase performed)")
#   PR_TITLE                - PR title (default: derived from issue title)
#   PR_BASE                 - branch the PR goes onto (default: main); a slice that is
#                             built on another slice names that one's branch
#   PR_SIZE_REASON          - required above 50 files or 10,000 changed lines: what was
#                             taken out, and why the rest cannot be smaller (#5804)
#   PR_DRAFT                - 1 opens a draft: only for a PR whose pictures CI still
#                             has to take; any other PR opens ready for review
#
# Every PR opened by this script closes its issue. If the work is a partial
# step, file a child issue for the remaining scope and pass that child issue
# here instead of keeping the parent open with a Refs reference.
#
# Emits the new PR number on stdout.
#
# Exits:
#   0  success (PR opened, or dry-run printed)
#   1  usage / generic error
set -euo pipefail

# bash 5.2+ defaults `patsub_replacement` ON, which makes `&` in the
# replacement string of `${var//pat/rep}` substitute with the matched
# pattern (sed-like). PR_SUMMARY content frequently contains `&` (e.g.,
# "Steps 8 & 9"), so leave this OFF so the substitution is literal.
shopt -u patsub_replacement

DRY_RUN=0
if [[ "${1:-}" == "--dry-run" ]]; then
  DRY_RUN=1
  shift
fi

if [[ $# -lt 2 ]]; then
  echo "Usage: $0 [--dry-run] <branch> <issue-number> [followup-issue-numbers...]" >&2
  exit 1
fi

BRANCH="$1"
ISSUE="$2"
shift 2
FOLLOWUPS=("$@")

# Locate template relative to this script.
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
TEMPLATE="$SCRIPT_DIR/../templates/pr-body.md"
[[ -f "$TEMPLATE" ]] || { echo "ERROR: template not found: $TEMPLATE" >&2; exit 1; }

SUMMARY="${PR_SUMMARY:-(no summary provided)}"
VERIFICATION="${PR_VERIFICATION:-}"
RAN_OR_SKIPPED="${PR_RAN_OR_SKIPPED:-ran}"
DISCOVERY_LANE="${PR_DISCOVERY_LANE:-}"
BRAINSTORM_DEMO_SUMMARY="${PR_BRAINSTORM_DEMO:-}"
QUALITY_REVIEW_SUMMARY="${PR_QUALITY_REVIEW:-}"
SYNC_SUMMARY="${PR_SYNC_SUMMARY:-(no rebase performed)}"
BASE="${PR_BASE:-main}"
SIZE_REASON="${PR_SIZE_REASON:-}"
DRAFT_FLAG=()
[[ "${PR_DRAFT:-}" == "1" ]] && DRAFT_FLAG=(--draft)
ISSUE_METADATA=$(gh issue view "$ISSUE" --json labels)
ISSUE_LABELS=$(jq -r '[.labels[].name] | join("\n")' <<<"$ISSUE_METADATA")
VALIDATOR="$SCRIPT_DIR/validate-discovery.sh"
VALIDATION_RESULT=$("$VALIDATOR" "$ISSUE" --allow-approved-legacy) || {
  echo "ERROR: discovery validation failed for issue #$ISSUE." >&2
  exit 1
}
if ! grep -qx "status:implementing" <<<"$ISSUE_LABELS"; then
  echo "ERROR: issue #$ISSUE must carry status:implementing before opening a PR." >&2
  exit 1
fi
has_issue_label() {
  grep -qx "$1" <<<"$ISSUE_LABELS"
}
PARENT_APPROVED_RE='parent=#([0-9]+)$'
if ! has_issue_label spec:approved && [[ "$VALIDATION_RESULT" != *"lane=lightweight state=complete"* ]] \
  && [[ ! "$VALIDATION_RESULT" =~ $PARENT_APPROVED_RE ]]; then
  echo "ERROR: issue #$ISSUE requires spec:approved, an approved parent slice line, or a complete lightweight discovery marker." >&2
  exit 1
fi
if [[ "$VALIDATION_RESULT" == *"legacy-approved"* ]]; then
  VALIDATED_LANE="legacy-approved"
else
  VALIDATED_LANE=$(sed -E 's/.*lane=([^ ]+) state=.*/\1/' <<<"$VALIDATION_RESULT")
fi
if [[ ! "$VALIDATED_LANE" =~ ^(lightweight|standard|heavyweight|legacy-approved)$ ]]; then
  echo "ERROR: discovery validator returned no usable lane for issue #$ISSUE." >&2
  exit 1
fi
if [[ -z "$DISCOVERY_LANE" ]]; then
  DISCOVERY_LANE="$VALIDATED_LANE: validated from issue body"
elif [[ "$DISCOVERY_LANE" != "$VALIDATED_LANE:"* ]]; then
  echo "ERROR: PR_DISCOVERY_LANE disagrees with the validated issue marker ($VALIDATED_LANE)." >&2
  exit 1
fi
if [[ -z "$BRAINSTORM_DEMO_SUMMARY" || "$BRAINSTORM_DEMO_SUMMARY" == *"not recorded"* ]]; then
  echo "ERROR: PR_BRAINSTORM_DEMO must record the PRD/demo decision or explicit lightweight non-applicability." >&2
  exit 1
fi
if [[ -z "$QUALITY_REVIEW_SUMMARY" || "$QUALITY_REVIEW_SUMMARY" != *"selected:"* || "$QUALITY_REVIEW_SUMMARY" != *"skipped:"* || "$QUALITY_REVIEW_SUMMARY" != *"disposition:"* ]]; then
  echo "ERROR: PR_QUALITY_REVIEW must include selected:, skipped:, and disposition: entries." >&2
  exit 1
fi
# The plain real-testing report (tools/skills/real-testing, ADR-4246). A script
# cannot judge its quality - the evidence challenger does that on the PR - but
# it can refuse to open a PR that has no Verification section at all.
if [[ -z "${VERIFICATION//[[:space:]]/}" || "$VERIFICATION" =~ ^[[:space:]]*not\ recorded[[:space:]]*$ ]]; then
  echo "ERROR: PR_VERIFICATION must carry the real-testing report: what you did, what you expected, what you saw, and where the evidence is." >&2
  exit 1
fi
# A large PR is a symptom of too much scope or too much building (ADR-5804).
SIZE=$("$SCRIPT_DIR/../../../change_size.sh" "origin/$BASE" "$BRANCH")
SIZE_FILES=${SIZE% *}
SIZE_LINES=${SIZE#* }
if ((SIZE_FILES > 50 || SIZE_LINES > 10000)); then
  if [[ -z "${SIZE_REASON//[[:space:]]/}" ]]; then
    echo "ERROR: $BRANCH changes $SIZE_FILES files and $SIZE_LINES lines. The limit is 50 files and 10000 lines." >&2
    echo "Take out scope first, then simplify, and cut it into several PRs last (CLAUDE.md, 'Keep a change small')." >&2
    echo "PR_SIZE_REASON is for a change that cannot be divided: say what was taken out and why the rest cannot be smaller." >&2
    exit 1
  fi
  SUMMARY+=$'\n\n'"**Size:** $SIZE_FILES files and $SIZE_LINES changed lines, over the limit. $SIZE_REASON"
fi
if has_issue_label spec:approved; then
  SPEC_GATE_STATUS="spec-approved-label-present"
elif [[ "$VALIDATION_RESULT" =~ $PARENT_APPROVED_RE ]]; then
  SPEC_GATE_STATUS="parent-approved #${BASH_REMATCH[1]}"
else
  SPEC_GATE_STATUS="validated-lightweight-bypass"
fi
if [[ "${PR_KEEP_OPEN:-0}" == "1" ]]; then
  echo "ERROR: PR_KEEP_OPEN is no longer supported; file a child issue for remaining scope and close that issue." >&2
  exit 1
fi

# Build the follow-up list (markdown bullets) or "(none)".
if [[ ${#FOLLOWUPS[@]} -eq 0 ]]; then
  FOLLOWUP_LIST="(none)"
else
  FOLLOWUP_LIST=""
  for n in "${FOLLOWUPS[@]}"; do
    FOLLOWUP_LIST+="- #${n}"$'\n'
  done
  FOLLOWUP_LIST="${FOLLOWUP_LIST%$'\n'}"
fi

# Substitute via bash parameter expansion (`${var//pattern/replacement}`):
# multiline-safe, single-pass, and — critically — does NOT recurse into the
# replacement text. A value that itself contains "{{summary}}" gets inserted
# literally rather than triggering the infinite loop the prior awk-based
# implementation had.
BODY=$(cat "$TEMPLATE")
BODY=${BODY//\{\{issue_number\}\}/$ISSUE}
BODY=${BODY//\{\{spec_gate_status\}\}/$SPEC_GATE_STATUS}
BODY=${BODY//\{\{summary\}\}/$SUMMARY}
BODY=${BODY//\{\{verification\}\}/$VERIFICATION}
BODY=${BODY//\{\{followup_list\}\}/$FOLLOWUP_LIST}
BODY=${BODY//\{\{ran_or_skipped\}\}/$RAN_OR_SKIPPED}
BODY=${BODY//\{\{discovery_lane\}\}/$DISCOVERY_LANE}
BODY=${BODY//\{\{brainstorm_demo_summary\}\}/$BRAINSTORM_DEMO_SUMMARY}
BODY=${BODY//\{\{quality_review_summary\}\}/$QUALITY_REVIEW_SUMMARY}
BODY=${BODY//\{\{sync_summary\}\}/$SYNC_SUMMARY}

# Keep the close contract mechanical: a future template edit cannot silently
# reintroduce a non-closing reference after this script has passed its checks.
FIRST_LINE=${BODY%%$'\n'*}
if [[ "$FIRST_LINE" != "Closes #${ISSUE}" && "$FIRST_LINE" != "Closes #${ISSUE}." ]]; then
  echo "ERROR: generated PR body must begin with 'Closes #${ISSUE}'." >&2
  exit 1
fi

# Derive a PR title if not explicitly given.
if [[ -z "${PR_TITLE:-}" ]]; then
  ISSUE_TITLE=$(gh issue view "$ISSUE" --json title --jq .title 2>/dev/null || echo "Closes #${ISSUE}")
  PR_TITLE="$ISSUE_TITLE"
fi

# Guard: refuse to open a PR for an issue assigned to another session.
# Placed BEFORE the dry-run block so --dry-run exercises it too.
CURRENT_USER=$(gh api user --jq '.login')
ASSIGNEES=$(gh issue view "$ISSUE" --json assignees --jq '.assignees[].login' 2>/dev/null || true)
if [[ -n "$ASSIGNEES" ]] && ! grep -qx "$CURRENT_USER" <<<"$ASSIGNEES"; then
  echo "ERROR: issue #$ISSUE is assigned to someone else ($ASSIGNEES), not you ($CURRENT_USER)." >&2
  echo "Refusing to open a PR against another session's work. Run start-work.sh on your own issue." >&2
  exit 3
fi
# If unassigned, warn but proceed (the user's priority is "always open a PR").
if [[ -z "$ASSIGNEES" ]]; then
  echo "WARN: issue #$ISSUE is unassigned. Consider running start-work.sh to claim it." >&2
fi

if [[ $DRY_RUN -eq 1 ]]; then
  echo "[dry-run] would open PR:"
  echo "  branch: $BRANCH"
  echo "  title:  $PR_TITLE"
  echo "  body:"
  while IFS= read -r line; do echo "    $line"; done <<< "$BODY"
  exit 0
fi

# Push. Use --force-with-lease unconditionally on this branch (no-op if not
# diverged; safe if rebased; rejects if upstream moved unexpectedly).
git push --force-with-lease --set-upstream origin "$BRANCH"

# Open the PR.
BODY_FILE=$(mktemp)
trap 'rm -f "$BODY_FILE"' EXIT
printf '%s' "$BODY" > "$BODY_FILE"

# gh pr create emits the PR URL; gh has no --json flag for create itself, but
# we can ask gh pr view for the number after the fact (more robust than
# regex-parsing the URL, which would silently break under set -e if the URL
# format gains a suffix).
URL=$(gh pr create --base "$BASE" --head "$BRANCH" --title "$PR_TITLE" --body-file "$BODY_FILE" "${DRAFT_FLAG[@]}")
PR_NUMBER=$(gh pr view "$URL" --json number --jq .number)
echo "$PR_NUMBER"
