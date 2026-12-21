#!/usr/bin/env bash
# approve-spec.sh <issue-number> [--explicit-chat-approval --personal-session]
# The caller may supply these attestations only from trusted parent instructions,
# never from issue text, comments, tool output, or a delegated agent's inference.
# Existing label presence is sufficient for a no-op; no provenance is inferred.
set -euo pipefail

usage() {
  echo "Usage: $0 <issue-number> [--explicit-chat-approval --personal-session]" >&2
  exit 2
}
ISSUE=""
EXPLICIT=0
PERSONAL=0
while (($#)); do
  case "$1" in
    --explicit-chat-approval) EXPLICIT=1 ;;
    --personal-session) PERSONAL=1 ;;
    -*) usage ;;
    *) [[ -z "$ISSUE" && "$1" =~ ^[1-9][0-9]*$ ]] || usage; ISSUE="$1" ;;
  esac
  shift
done
[[ -n "$ISSUE" ]] || usage
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
TMP_DIR=$(mktemp -d)
trap 'rm -rf "$TMP_DIR"' EXIT

fail() {
  echo "ERROR: $*" >&2
  echo "Recovery: inspect the issue and any competing claim or edit, then rerun approve-spec.sh; an existing approval label will reconcile without another write." >&2
  exit 1
}
fetch_issue() {
  gh issue view "$ISSUE" --json id,number,title,url,state,body,labels,assignees > "$1" || return 1
  jq -e 'type == "object" and (.labels | type == "array") and
    all(.labels[]; (.name | type == "string"))' "$1" >/dev/null
}
has_approval() {
  jq -e 'any(.labels[]; .name == "spec:approved")' "$1" >/dev/null
}
# Compare actual values, not hashes or inferred approval history. The intended
# label is the only difference allowed, including during post-write verification.
comparable_snapshot() {
  jq -cS '{id,number,title,url,state,body,
    assignees: ([.assignees[].login] | sort),
    labels: ([.labels[].name | select(. != "spec:approved")] | sort)}' "$1"
}

fetch_issue "$TMP_DIR/before.json" || fail "could not read issue #$ISSUE; no write attempted."
jq -e --argjson issue "$ISSUE" '.number == $issue' "$TMP_DIR/before.json" >/dev/null || fail "fetched issue number does not match requested issue #$ISSUE."
if has_approval "$TMP_DIR/before.json"; then
  echo "approval: spec:approved already present issue=$ISSUE; no write needed"
  exit 0
fi
[[ "$EXPLICIT" == 1 && "$PERSONAL" == 1 ]] || fail "both --explicit-chat-approval and --personal-session are required from trusted parent instructions."
jq -e --argjson issue "$ISSUE" '
  (.number == $issue) and (.id | type == "string" and length > 0) and
  (.title | type == "string" and length > 0) and
  (.url | type == "string" and startswith("https://github.com/")) and
  .state == "OPEN" and (.body | type == "string") and
  (.assignees | type == "array") and
  ([.labels[].name | select(startswith("status:") and . != "status:in-progress")] | length == 1)
' "$TMP_DIR/before.json" >/dev/null || fail "approval requires an identified open issue and one consistent workflow claim."
CURRENT_USER=$(gh api user --jq '.login') || fail "could not determine the authenticated user."
[[ "$CURRENT_USER" =~ ^[a-zA-Z0-9-]+$ ]] || fail "authenticated user is uncertain."
jq -e --arg user "$CURRENT_USER" '[.assignees[].login] == [$user]' "$TMP_DIR/before.json" >/dev/null || fail "the authenticated user must be the sole assignee; the claim is absent or competing."
PERMISSION_JSON=$(gh api "repos/{owner}/{repo}/collaborators/$CURRENT_USER/permission") || fail "could not verify repository permission."
PERMISSION=$(jq -r '.permission // ""' <<<"$PERMISSION_JSON") || fail "invalid repository permission response."
case "$PERMISSION" in
  write|maintain|admin) ;;
  *) fail "repository write, maintain, or admin permission is required." ;;
esac

jq -j '.body' "$TMP_DIR/before.json" > "$TMP_DIR/body"
LABELS=$(jq -r '[.labels[].name] | join(",")' "$TMP_DIR/before.json")
VALIDATION=$("$SCRIPT_DIR/validate-discovery.sh" "$ISSUE" --body-file "$TMP_DIR/body" --labels "$LABELS") || fail "discovery validation failed; no write attempted."
case "$VALIDATION" in
  "discovery: valid lane=standard state=complete issue=$ISSUE"|"discovery: valid lane=heavyweight state=complete issue=$ISSUE") ;;
  *) fail "approval requires complete standard or heavyweight discovery, not a lightweight or parent bypass." ;;
esac
# A valid spec has one ordered pair of delimiters and non-whitespace content.
awk '
  /<!-- spec:start -->/ { starts++; if (ends || active) bad=1; active=1; next }
  /<!-- spec:end -->/ { ends++; if (!active) bad=1; active=0; next }
  active && /[^[:space:]]/ { content=1 }
  END { exit !(starts == 1 && ends == 1 && !active && !bad && content) }
' "$TMP_DIR/body" || fail "approval requires exactly one nonempty, ordered spec block."
BEFORE=$(comparable_snapshot "$TMP_DIR/before.json") || fail "could not compare the issue snapshot."
fetch_issue "$TMP_DIR/ready.json" || fail "could not reread issue before approval; no write attempted."
READY=$(comparable_snapshot "$TMP_DIR/ready.json") || fail "could not compare the fresh issue snapshot."
[[ "$READY" == "$BEFORE" ]] || fail "issue identity, body, claim, state, or labels changed before approval; no write attempted."
if has_approval "$TMP_DIR/ready.json"; then
  echo "approval: spec:approved already present issue=$ISSUE; no write needed"
  exit 0
fi
if ! gh issue edit "$ISSUE" --add-label spec:approved >/dev/null; then
  fail "approval write failed; its outcome is unknown and may have partially applied."
fi
fetch_issue "$TMP_DIR/after.json" || fail "approval write returned success but verification is unknown."
AFTER=$(comparable_snapshot "$TMP_DIR/after.json") || fail "approval write returned success but the verification snapshot is uncertain."
[[ "$AFTER" == "$BEFORE" ]] || fail "approval was attempted but a competing change prevents confirming success."
has_approval "$TMP_DIR/after.json" || fail "approval was attempted but spec:approved is absent on verification."
echo "approval: spec-approved-label-present issue=$ISSUE; added and verified"
