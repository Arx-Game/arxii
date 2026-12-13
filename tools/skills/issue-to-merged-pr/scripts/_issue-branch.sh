#!/usr/bin/env bash
# Shared branch naming: keep fresh pickup and missing-branch resume identical.
issue_branch_name() {
  local payload="$1" issue="$2" labels candidate
  labels=$(jq -r '.labels[].name' <<<"$payload")
  TYPE="feature"
  for candidate in feature fix chore refactor test tests docs perf performance tech-debt tooling; do
    if grep -qx "$candidate" <<<"$labels"; then
      TYPE="$candidate"
      break
    fi
  done
  case "$TYPE" in
    performance) TYPE=perf ;;
    tests) TYPE="test" ;;
    tech-debt|tooling) TYPE=chore ;;
  esac
  SLUG=$(jq -r '.title' <<<"$payload" | tr '[:upper:]' '[:lower:]' \
    | sed 's/[^a-z0-9]\+/-/g; s/^-//; s/-$//' | cut -c1-40 | sed 's/-$//')
  # shellcheck disable=SC2034 # Sourced callers consume the generated branch name.
  BRANCH="${TYPE}-${issue}-${SLUG}"
}
