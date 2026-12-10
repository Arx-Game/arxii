#!/usr/bin/env bash
# R2 backup retention rules (#3152). Called by standup.sh after `tofu apply`,
# with the provisioning CLOUDFLARE_API_TOKEN still in the environment. That
# token created the R2 bucket, so it has the "Workers R2 Storage" write
# permission Cloudflare's lifecycle API needs. No other token is involved.
#
#   r2_backup_lifecycle.sh --validate-only
#       Check infra/r2/backup-lifecycle.json offline. No network. (acceptance.sh)
#   r2_backup_lifecycle.sh <enabled:true|false> <account_id> <bucket>
#       Always: validate the file, then READ the bucket's current rules and log
#       them. Only when <enabled> is true: replace the bucket's rules with the
#       file, read them back, and fail unless they match the file.
#
# Why this is not in Terraform: the pinned Cloudflare provider (4.x) has no R2
# lifecycle resource. Why it is not in the dashboard: one mistyped prefix there
# can wipe the monthly/ archive, and R2 has no versioning to undo it.
#
# A PUT REPLACES the whole rule set, which is why the file also carries R2's
# default multipart-abort rule. Never echo the token; never `set -x` here.
set -euo pipefail
set +x

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; readonly SCRIPT_DIR
readonly RULES_FILE="${SCRIPT_DIR}/../r2/backup-lifecycle.json"
readonly API="https://api.cloudflare.com/client/v4"
readonly MIN_EXPIRY_SECONDS=$(( 14 * 86400 ))

log()  { printf '[r2-lifecycle] %s\n' "$*"; }
fail() { printf '[r2-lifecycle] REFUSING: %s\n' "$*" >&2; exit 1; }

# The only shape of rule set this script will ever send:
#  - a delete rule names exactly db/ or weekly/ and is at least 14 days;
#  - monthly/ and the empty prefix are never expired;
#  - the empty prefix only ever aborts unfinished multipart uploads.
validate_rules_file() {
  [[ -f "${RULES_FILE}" ]] || fail "missing ${RULES_FILE}"
  jq -e --argjson min "${MIN_EXPIRY_SECONDS}" '
    (.rules | type == "array" and length > 0)
    and all(.rules[];
      (.id | type == "string" and length > 0)
      and (.enabled == true)
      and (.conditions.prefix | type == "string")
      and (if has("deleteObjectsTransition") then
             (.conditions.prefix == "db/" or .conditions.prefix == "weekly/")
             and .deleteObjectsTransition.condition.type == "Age"
             and .deleteObjectsTransition.condition.maxAge >= $min
           else true end)
      and (if .conditions.prefix == "" then
             (has("deleteObjectsTransition") | not)
             and (has("storageClassTransitions") | not)
           else true end)
      and ((.conditions.prefix | startswith("monthly")) | not))
    and ([.rules[].id] | length == (unique | length))
  ' "${RULES_FILE}" >/dev/null \
    || fail "${RULES_FILE} breaks the retention rules (see the comment above validate_rules_file)"
}

# Normalized form for comparing what we sent with what R2 reports back.
normalize() {
  jq -S '[.[] | {
      id, enabled, prefix: .conditions.prefix,
      delete: (.deleteObjectsTransition.condition // null),
      abort: (.abortMultipartUploadsTransition.condition // null)
    }] | sort_by(.id)'
}

# cf_api <method> <url> [body-file] -> prints the response body; returns the
# HTTP status as the last line. The token goes in through a curl config on a
# file descriptor, never on the command line.
cf_api() {
  local method="$1" url="$2" body="${3:-}"
  local -a args=(-sS -X "${method}" -H "Content-Type: application/json" -w '\n%{http_code}')
  [[ -n "${body}" ]] && args+=(--data-binary "@${body}")
  curl "${args[@]}" -K <(printf 'header = "Authorization: Bearer %s"\n' "${CLOUDFLARE_API_TOKEN}") "${url}"
}

read_rules() {
  local response status
  response="$(cf_api GET "$1")" || return 1
  status="$(tail -n1 <<<"${response}")"
  [[ "${status}" == "200" ]] || { log "GET lifecycle answered HTTP ${status}"; return 1; }
  sed '$d' <<<"${response}" | jq -e '.result.rules // []'
}

describe() {
  jq -r '.[] | "  \(.id): prefix \"\(.conditions.prefix)\" "
    + (if .deleteObjectsTransition then "deletes after \(.deleteObjectsTransition.condition.maxAge / 86400) days"
       elif .abortMultipartUploadsTransition then "aborts unfinished uploads after \(.abortMultipartUploadsTransition.condition.maxAge / 86400) days"
       else "other" end)'
}

main() {
  command -v jq >/dev/null 2>&1 || fail "jq not found"
  if [[ "${1:-}" == "--validate-only" ]]; then
    validate_rules_file
    log "${RULES_FILE} passes the retention rules"
    exit 0
  fi
  [[ $# -eq 3 ]] || fail "usage: $0 --validate-only | <true|false> <account_id> <bucket>"
  local enabled="$1" account_id="$2" bucket="$3"
  case "${enabled}" in true|false) ;; *) fail "enabled must be true or false (got: ${enabled})" ;; esac
  [[ -n "${account_id}" && -n "${bucket}" ]] || fail "account id and bucket must be non-empty"
  [[ -n "${CLOUDFLARE_API_TOKEN:-}" ]] || fail "CLOUDFLARE_API_TOKEN not set"
  validate_rules_file

  local url="${API}/accounts/${account_id}/r2/buckets/${bucket}/lifecycle"
  local current
  if ! current="$(read_rules "${url}")"; then
    if [[ "${enabled}" == "true" ]]; then
      fail "cannot read R2 lifecycle rules for ${bucket}; does CLOUDFLARE_API_TOKEN have Workers R2 Storage: Edit?"
    fi
    log "WARNING: cannot read R2 lifecycle rules for ${bucket} (the token may lack Workers R2 Storage: Edit)."
    log "Retention on R2 is off, so nothing depends on this yet; fix it before switching R2 retention on."
    return 0
  fi
  log "current R2 lifecycle rules on ${bucket}:"
  describe <<<"${current}"

  if [[ "${enabled}" != "true" ]]; then
    log "backup_retention_r2_enabled is false: not changing R2 rules."
    return 0
  fi

  local wanted
  wanted="$(jq '.rules' "${RULES_FILE}")"
  if [[ "$(normalize <<<"${current}")" == "$(normalize <<<"${wanted}")" ]]; then
    log "R2 rules already match ${RULES_FILE}; nothing to change."
    return 0
  fi

  log "replacing R2 lifecycle rules on ${bucket} with ${RULES_FILE}:"
  describe <<<"${wanted}"
  local response status
  response="$(cf_api PUT "${url}" "${RULES_FILE}")"
  status="$(tail -n1 <<<"${response}")"
  [[ "${status}" == "200" ]] || fail "PUT lifecycle answered HTTP ${status}: $(sed '$d' <<<"${response}" | jq -c '.errors // .' 2>/dev/null)"

  local after
  after="$(read_rules "${url}")" || fail "could not read the rules back after applying them"
  if [[ "$(normalize <<<"${after}")" != "$(normalize <<<"${wanted}")" ]]; then
    log "R2 now reports:"
    describe <<<"${after}"
    fail "R2 lifecycle rules read back do NOT match ${RULES_FILE}; check the bucket by hand now"
  fi
  log "R2 lifecycle rules applied and read back: they match ${RULES_FILE}."
}

main "$@"
