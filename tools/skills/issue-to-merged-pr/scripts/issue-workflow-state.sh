#!/usr/bin/env bash
# Read-only issue routing. PR gates belong to the existing PR workflow, not here.
set -euo pipefail
[[ $# -eq 1 && "$1" =~ ^[1-9][0-9]*$ ]] || {
  echo "Usage: $0 <positive-issue-number>" >&2; exit 1;
}
ISSUE="$1"
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
fail() { echo "ERROR: $*" >&2; exit 1; }
PAYLOAD=$(gh issue view "$ISSUE" --json number,title,state,labels,assignees,body,url)
LOGIN=$(gh api user --jq '.login')
[[ -n "$LOGIN" ]] || fail "could not identify authenticated user"
jq -e --argjson issue "$ISSUE" '.number == $issue' <<<"$PAYLOAD" >/dev/null \
  || fail "fetched issue identity does not match #$ISSUE"
STATE=$(jq -r '.state' <<<"$PAYLOAD")
[[ "$STATE" == OPEN || "$STATE" == CLOSED ]] || fail "unrecognized issue state: $STATE"
CLAIM=unclaimed
if [[ $(jq '.assignees | length' <<<"$PAYLOAD") -gt 0 ]]; then
  if ! jq -e --arg login "$LOGIN" 'all(.assignees[]; .login == $login)' <<<"$PAYLOAD" >/dev/null; then
    echo "ERROR: issue #$ISSUE has a conflicting claim" >&2
    exit 3
  fi
  CLAIM=self
fi
# Read refs without fetching: ls-remote observes remote-only branches without
# changing the repository. Local/remote copies of the same name count once.
LOCAL=$(git for-each-ref --format='%(refname:strip=2)' refs/heads)
REMOTE=$(git ls-remote --heads origin)
BRANCHES=$(printf '%s\n%s\n' "$LOCAL" "$(awk '{sub(/^refs\/heads\//,"",$2); print $2}' <<<"$REMOTE")" \
  | grep -E "^(feature|fix|chore|refactor|test|docs|perf)-${ISSUE}-" | sort -u || true)
[[ $(grep -c . <<<"$BRANCHES" || true) -le 1 ]] || fail "multiple branches match issue #$ISSUE"
# shellcheck disable=SC2034 # Sourced by callers that consume the selected branch.
BRANCH="$BRANCHES"
# Issue-scoped closing references include manually linked and historical PRs.
# Each query has one paginated connection, with no nested connection to truncate.
# GraphQL variables are intentionally literal in the query passed to gh.
# shellcheck disable=SC2016
ISSUE_QUERY='query($owner: String!, $name: String!, $number: Int!, $endCursor: String) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      closedByPullRequestsReferences(first: 100, after: $endCursor, includeClosedPrs: true) {
        nodes { number state headRefName }
        pageInfo { hasNextPage endCursor }
      }
    }
  }
}'
PAGES=$(gh api graphql --paginate -F owner='{owner}' -F name='{repo}' \
  -F number="$ISSUE" -f query="$ISSUE_QUERY" | jq -s '.')
# A missing issue, GraphQL errors, or an unfinished last page is not an empty result.
jq -e 'length > 0 and all(.[]; (.errors // [] | length) == 0 and
  .data.repository.issue.closedByPullRequestsReferences.nodes != null) and
  (.[-1].data.repository.issue.closedByPullRequestsReferences.pageInfo.hasNextPage == false)' \
  <<<"$PAGES" >/dev/null || fail "incomplete issue PR lookup"
PRS=$(jq '[.[].data.repository.issue.closedByPullRequestsReferences.nodes[]] | unique_by(.number)' <<<"$PAGES")
if [[ -n "$BRANCH" ]]; then
  # GraphQL variables are intentionally literal in the query passed to gh.
  # shellcheck disable=SC2016
  HEAD_QUERY='query($owner: String!, $name: String!, $head: String!, $endCursor: String) {
    repository(owner: $owner, name: $name) {
      pullRequests(first: 100, after: $endCursor, headRefName: $head, states: [OPEN, CLOSED, MERGED]) {
        nodes { number state headRefName }
        pageInfo { hasNextPage endCursor }
      }
    }
  }'
  HEAD_PAGES=$(gh api graphql --paginate -F owner='{owner}' -F name='{repo}' \
    -f head="$BRANCH" -f query="$HEAD_QUERY" | jq -s '.')
  jq -e 'length > 0 and all(.[]; (.errors // [] | length) == 0 and
    .data.repository.pullRequests.nodes != null) and
    (.[-1].data.repository.pullRequests.pageInfo.hasNextPage == false)' \
    <<<"$HEAD_PAGES" >/dev/null || fail "incomplete branch PR lookup"
  HEAD_PRS=$(jq --arg head "$BRANCH" '[.[].data.repository.pullRequests.nodes[] | select(.headRefName == $head)]' <<<"$HEAD_PAGES")
  PRS=$(jq -ns --argjson a "$PRS" --argjson b "$HEAD_PRS" '$a + $b | unique_by(.number)')
fi
[[ $(jq 'length' <<<"$PRS") -le 1 ]] || fail "multiple PRs match issue #$ISSUE"
PR=null
if [[ $(jq 'length' <<<"$PRS") -eq 1 ]]; then
  PR=$(jq '.[0].number' <<<"$PRS")
  HEAD=$(jq -r '.[0].headRefName' <<<"$PRS")
  [[ -z "$BRANCH" || "$BRANCH" == "$HEAD" ]] || fail "PR head conflicts with issue branch"
  BRANCH="$HEAD"
  PHASE=resume-pr
  ACTION=resume-pr
elif [[ "$STATE" == CLOSED ]]; then
  PHASE=closed
  ACTION=stop
else
  LABELS=$(jq -r '.labels[].name' <<<"$PAYLOAD")
  has_label() { grep -qx "$1" <<<"$LABELS"; }
  LANES=$(grep -E '^status:(spec-draft|spec-review|implementing)$' <<<"$LABELS" || true)
  [[ $(grep -c . <<<"$LANES" || true) -le 1 ]] || fail "conflicting workflow lanes"
  BODY=$(jq -r '.body // ""' <<<"$PAYLOAD")
  PREFIX=$(awk '/<!-- spec:start -->/{exit} {print}' <<<"$BODY")
  MARKERS=$(grep -Eo '<!-- discovery:lane=(lightweight|standard|heavyweight);state=(complete|awaiting-stakeholder) -->' <<<"$PREFIX" || true)
  # Existing approval is sufficient: discovery history is not another gate.
  if ! has_label spec:approved && [[ "$PREFIX" == *'<!-- discovery:'* ]]; then
    bash "$SCRIPT_DIR/validate-discovery.sh" "$ISSUE" >/dev/null
  fi
  PHASE=""
  if has_label spec:approved; then PHASE=implementation; fi
  if ! has_label spec:approved && [[ "$MARKERS" == *'lane=lightweight;state=complete'* ]]; then
    if has_label status:implementing; then PHASE=lightweight-implementation;
    elif has_label status:spec-draft; then PHASE=lightweight-handoff; fi
  fi
  if [[ -z "$PHASE" ]] && has_label status:spec-draft && [[ "$MARKERS" =~ lane=(standard|heavyweight) ]]; then
    if [[ "$MARKERS" == *'state=awaiting-stakeholder'* ]]; then PHASE=discovery-awaiting;
    else PHASE=technical-design; fi
  fi
  if [[ -z "$PHASE" ]]; then
    if has_label spec:approved; then PHASE=implementation;
    elif has_label status:spec-review; then PHASE=await-approval;
    elif has_label status:spec-draft; then PHASE=discovery-assessment;
    elif has_label status:implementing; then
      # Approved slices are validated by the existing discovery gate.
      bash "$SCRIPT_DIR/validate-discovery.sh" "$ISSUE" >/dev/null
      PHASE=implementation
    elif [[ -z "$LANES" ]]; then
      UNKNOWN_STATUS=$(grep '^status:' <<<"$LABELS" | grep -v '^status:in-progress$' || true)
      [[ -z "$UNKNOWN_STATUS" ]] || fail "unrecognized issue workflow status: $UNKNOWN_STATUS"
      PHASE=pickup;
    else fail "unrecognized issue workflow state"; fi
  fi
  ACTION=resume
  if [[ "$PHASE" == pickup && "$CLAIM" == unclaimed && -z "$BRANCH" ]]; then
    ACTION=pickup
  fi
fi
jq -nc --argjson issue "$ISSUE" --arg title "$(jq -r '.title' <<<"$PAYLOAD")" \
  --arg login "$LOGIN" --arg claim "$CLAIM" --arg phase "$PHASE" \
  --arg branch "$BRANCH" --argjson pr "$PR" --arg action "$ACTION" \
  '{issue:$issue,title:$title,login:$login,claim:$claim,phase:$phase,branch:(if $branch == "" then null else $branch end),pr:$pr,action:$action}'
