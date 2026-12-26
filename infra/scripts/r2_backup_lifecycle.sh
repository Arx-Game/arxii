#!/usr/bin/env bash
# R2 backup retention rules (#3152). Called by standup.sh after `tofu apply`,
# with the provisioning CLOUDFLARE_API_TOKEN still in the environment. That
# token created the R2 bucket, so it has the "Workers R2 Storage" write
# permission Cloudflare's lifecycle API needs. No other token is involved.
#
#   r2_backup_lifecycle.sh --validate-only
#       Check infra/r2/backup-lifecycle.json offline. No network. (acceptance.sh)
#   r2_backup_lifecycle.sh --wanted <enabled:true|false>
#       Print the rules a deploy wants on the bucket. No network. (acceptance.sh)
#   r2_backup_lifecycle.sh <enabled:true|false> <account_id> <bucket>
#       Validate the file, read and log the bucket's current rules, and replace
#       them when they are not the wanted ones. Then read them back.
#
# The wanted rules. <enabled> governs db/ and weekly/ only:
#   true:  every rule in the file.
#   false: the file without its delete rules for db/ and weekly/ (also the
#          emergency stop). The rule for recent/ stays: it holds only later
#          dumps of a day whose first dump is in db/ (#2236), and without a rule
#          three full dumps a day would be kept forever.
# A delete rule for any other prefix is not in the file, so it is removed.
#
# When Cloudflare refuses: with <enabled> true the deploy fails. With it false a
# missing recent/ rule is a warning, because the bucket then only keeps too much
# (the offsite job reports old recent/ dumps, so it is noticed). A delete rule
# that may be left on any other prefix still fails the deploy. That includes
# rules nobody could read: with <enabled> false the wanted rules are then sent
# all the same, because they can only make the bucket keep more, and the deploy
# goes on if they can be read back.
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
# recent/ holds the extra dumps of a day whose first dump is kept in db/ (#2236).
readonly MIN_RECENT_EXPIRY_SECONDS=$(( 3 * 86400 ))
# Stands for the bucket's rules when they could not be read.
readonly UNREAD="unread"

log()  { printf '[r2-lifecycle] %s\n' "$*"; }
fail() { printf '[r2-lifecycle] REFUSING: %s\n' "$*" >&2; exit 1; }

# The only shape of rule set this script will ever send:
#  - only the keys below exist (a misspelt or unknown key is refused, so R2
#    can never be handed a rule this check did not read);
#  - each rule either deletes (deleteObjectsTransition) or aborts unfinished
#    uploads (abortMultipartUploadsTransition), never both, never neither;
#  - a delete rule names exactly db/, weekly/ or recent/ and its age is a NUMBER
#    of at least 14 days, or 3 days for recent/ (jq orders strings and arrays above numbers, so the type
#    test matters);
#  - monthly/ and the empty prefix are never expired;
#  - recent/ always has its delete rule.
# The body sent is jq's re-encoding of the file, so a duplicate JSON key cannot
# make R2 read a value other than the one validated here.
validate_rules_file() {
  [[ -f "${RULES_FILE}" ]] || fail "missing ${RULES_FILE}"
  jq -e --argjson min "${MIN_EXPIRY_SECONDS}" \
        --argjson min_recent "${MIN_RECENT_EXPIRY_SECONDS}" '
    def age_ok($floor): (keys == ["condition"])
      and (.condition | keys == ["maxAge", "type"])
      and (.condition.type == "Age")
      and (.condition.maxAge | type == "number" and . >= $floor);
    (keys == ["rules"])
    and (.rules | type == "array" and length > 0)
    and all(.rules[];
      (keys - ["id", "enabled", "conditions", "deleteObjectsTransition",
               "abortMultipartUploadsTransition"] | length == 0)
      and (.id | type == "string" and length > 0)
      and (.enabled == true)
      and (.conditions | type == "object" and keys == ["prefix"])
      and (.conditions.prefix | type == "string")
      and ([has("deleteObjectsTransition"), has("abortMultipartUploadsTransition")]
           | map(select(.)) | length == 1)
      and (if has("deleteObjectsTransition") then
             ((.conditions.prefix == "db/" or .conditions.prefix == "weekly/")
              and (.deleteObjectsTransition | age_ok($min)))
             or (.conditions.prefix == "recent/"
                 and (.deleteObjectsTransition | age_ok($min_recent)))
           else (.abortMultipartUploadsTransition | age_ok(86400)) end)
      and ((.conditions.prefix | startswith("monthly")) | not))
    and ([.rules[].id] | length == (unique | length))
    and ([.rules[] | select(has("deleteObjectsTransition") and .conditions.prefix == "recent/")]
         | length == 1)
  ' "${RULES_FILE}" >/dev/null \
    || fail "${RULES_FILE} breaks the retention rules (see the comment above validate_rules_file)"
}

# Normalized form for comparing what we sent with what R2 reports back.
normalize() {
  jq -S '[.[] | {
      id, enabled, prefix: (.conditions.prefix // ""),
      delete: (.deleteObjectsTransition.condition // null),
      abort: (.abortMultipartUploadsTransition.condition // null)
    }] | sort_by(.id)'
}

# cf_api <method> <url> [body-file] -> prints the response body; returns the
# HTTP status as the last line. The token goes in through a curl config on a
# file descriptor, never on the command line.
cf_api() {
  local method="$1" url="$2" body="${3:-}"
  local -a args=(-sS --max-time 60 -X "${method}" -H "Content-Type: application/json"
                 -w '\n%{http_code}')
  [[ -n "${body}" ]] && args+=(--data-binary "@${body}")
  curl "${args[@]}" -K <(printf 'header = "Authorization: Bearer %s"\n' "${CLOUDFLARE_API_TOKEN}") "${url}"
}

read_rules() {
  local response status
  response="$(cf_api GET "$1")" || return 1
  status="$(tail -n1 <<<"${response}")"
  [[ "${status}" == "200" ]] || { log "GET lifecycle answered HTTP ${status}" >&2; return 1; }
  sed '$d' <<<"${response}" | jq -e '.result.rules // []'
}

describe() {
  jq -r '.[] | "  \(.id): prefix \"\(.conditions.prefix // "")\" "
    + (if .deleteObjectsTransition then
         (.deleteObjectsTransition.condition as $c
          | if ($c.maxAge | type) == "number" then "deletes after \($c.maxAge / 86400) days"
            else "deletes on condition \($c | tojson)" end)
       elif .abortMultipartUploadsTransition then
         (.abortMultipartUploadsTransition.condition as $c
          | if ($c.maxAge | type) == "number" then "aborts unfinished uploads after \($c.maxAge / 86400) days"
            else "aborts on condition \($c | tojson)" end)
       else "other: \(tojson)" end)'
}

# wanted_rules <enabled>
wanted_rules() {
  jq -c --argjson enabled "$1" '[.rules[] | select(
      $enabled or (has("deleteObjectsTransition") | not) or .conditions.prefix == "recent/")]' "${RULES_FILE}"
}

# Prefixes other than recent/ that a rule deletes from, in the rules on stdin.
other_delete_prefixes() {
  jq -r '[.[] | select(has("deleteObjectsTransition")) | .conditions.prefix // ""
          | select(. != "recent/") | "\"\(.)\""] | join(", ")'
}

# not_applied <enabled> <rules last read from the bucket, or UNREAD> <what went wrong>
# Fails the deploy, or warns and returns, by the rule in the header.
not_applied() {
  local enabled="$1" on_bucket="$2" reason="$3" left
  local hint="CLOUDFLARE_API_TOKEN needs the permission 'Workers R2 Storage: Edit'"
  [[ "${enabled}" == "false" ]] || fail "${reason}. ${hint}."
  if [[ "${on_bucket}" == "${UNREAD}" ]]; then
    left='"db/" and "weekly/"'
  else
    left="$(other_delete_prefixes <<<"${on_bucket}")"
  fi
  [[ -z "${left}" ]] \
    || fail "${reason}. R2 may still delete from ${left}, which must be kept. ${hint}."
  local message="the R2 delete rule for recent/ is not confirmed, so extra dumps may add up there: ${reason}. ${hint}."
  log "WARNING: ${message}" >&2
  # An annotation on the run's own page, so that nobody has to read the log.
  [[ "${GITHUB_ACTIONS:-}" != "true" ]] || printf '::warning title=R2 backup rule not set::%s\n' "${message}"
}

main() {
  command -v jq >/dev/null 2>&1 || fail "jq not found"
  if [[ "${1:-}" == "--validate-only" ]]; then
    validate_rules_file
    log "${RULES_FILE} passes the retention rules"
    exit 0
  fi
  if [[ "${1:-}" == "--wanted" ]]; then
    case "${2:-}" in true|false) ;; *) fail "--wanted needs true or false" ;; esac
    validate_rules_file
    wanted_rules "$2"
    exit 0
  fi
  [[ $# -eq 3 ]] || fail "usage: $0 --validate-only | --wanted <true|false> | <true|false> <account_id> <bucket>"
  local enabled="$1" account_id="$2" bucket="$3"
  case "${enabled}" in true|false) ;; *) fail "enabled must be true or false (got: ${enabled})" ;; esac
  [[ -n "${account_id}" && -n "${bucket}" ]] || fail "account id and bucket must be non-empty"
  [[ -n "${CLOUDFLARE_API_TOKEN:-}" ]] || fail "CLOUDFLARE_API_TOKEN not set"
  validate_rules_file

  local url="${API}/accounts/${account_id}/r2/buckets/${bucket}/lifecycle"
  local current
  if current="$(read_rules "${url}")"; then
    log "current R2 lifecycle rules on ${bucket}:"
    describe <<<"${current}"
  else
    local unknown="cannot read the lifecycle rules of ${bucket}, so what R2 deletes is not known"
    [[ "${enabled}" == "false" ]] || not_applied "${enabled}" "${UNREAD}" "${unknown}"
    log "${unknown}. Sending the wanted rules all the same."
    current="${UNREAD}"
  fi

  local wanted
  wanted="$(wanted_rules "${enabled}")"
  if [[ "${current}" != "${UNREAD}" \
        && "$(normalize <<<"${current}")" == "$(normalize <<<"${wanted}")" ]]; then
    log "R2 rules already match; nothing to change."
    return 0
  fi

  log "replacing R2 lifecycle rules on ${bucket} with:"
  describe <<<"${wanted}"
  local response status
  response="$(cf_api PUT "${url}" <(jq -c '{rules: .}' <<<"${wanted}"))" || response="no answer"
  status="$(tail -n1 <<<"${response}")"
  if [[ "${status}" != "200" ]]; then
    not_applied "${enabled}" "${current}" \
      "PUT lifecycle answered HTTP ${status}: $(sed '$d' <<<"${response}" | jq -c '.errors // .' 2>/dev/null || true)"
    return 0
  fi

  local after
  if ! after="$(read_rules "${url}")"; then
    not_applied "${enabled}" "${current}" "could not read the rules back after applying them"
    return 0
  fi
  if [[ "$(normalize <<<"${after}")" != "$(normalize <<<"${wanted}")" ]]; then
    log "R2 now reports:"
    describe <<<"${after}"
    not_applied "${enabled}" "${after}" "the rules read back do NOT match what was sent"
    return 0
  fi
  log "R2 lifecycle rules applied and read back: they match."
}

main "$@"
