#!/usr/bin/env bash
#
# restore.sh — DISASTER RECOVERY. OVERWRITES the live DB from a backup copy.
#
# DELIBERATELY SEPARATE from the button (never invoked by standup.sh / the CI
# workflow). Running this against a healthy prod is the real "obliterate
# prod" path — hence the explicit gate. Supports BOTH 3-2-1 copies (linode
# primary OR r2 offsite). Operator-run, out-of-band. set +x, no secret echo.
#
# Required env (operator-supplied; read-capable creds, never the button's):
#   RESTORE_DB, RESTORE_DB_USER
#   linode: RESTORE_S3_ENDPOINT RESTORE_S3_REGION RESTORE_BUCKET
#           RESTORE_S3_ACCESS_KEY RESTORE_S3_SECRET_KEY   (a READ key)
#   r2:     RESTORE_R2_ENDPOINT RESTORE_R2_BUCKET
#           RESTORE_R2_ACCESS_KEY RESTORE_R2_SECRET_KEY
# Optional env:
#   RESTORE_TARGET_HOST   Postgres host to restore into (default 127.0.0.1).
#                         127.0.0.1/localhost means "the host this script is
#                         actually running ON" — for the prod box that's
#                         prod itself; restore-rehearsal.sh runs this script
#                         ON the ephemeral stage box over SSH so its own
#                         127.0.0.1 means the STAGE box, never the operator's
#                         local machine.
# pg_hba.conf requires scram on any TCP connection (see roles/postgres/
# templates/pg_hba.conf.j2 — no `trust` anywhere), so RESTORE_DB_USER needs
# a password reachable via the standard libpq PGPASSWORD env var or
# ~/.pgpass — this script does not manage or default that credential.
# RESTORE_DB_USER also needs privileges beyond the app's normal runtime role
# for the drop/recreate below: CREATEDB, plus either superuser or enough to
# terminate other backends on RESTORE_DB (pg_signal_backend / superuser).
set -euo pipefail
set +x

CONFIRMED=0
SOURCE="linode"
KEY=""
VERSION_ID=""
# With no --key, the newest dump must have at least this much of the size of the
# largest one under db/ and recent/.
readonly MIN_NEWEST_PERCENT=50

usage() {
  cat <<'EOF'
Usage: restore.sh --i-understand-this-overwrites [--source linode|r2] [--key KEY]
  --i-understand-this-overwrites   REQUIRED — restoring OVERWRITES live data.
  --source linode|r2               Which 3-2-1 copy (default: linode primary).
  --key KEY                        Restore this object instead of the newest dump
                                   (db/ or recent/): db/, recent/,
                                   weekly/<GGGG-Www>/ or monthly/<YYYY-MM>/ +
                                   arxii-<ts>.sql.gz (#3152, #2236).
                                   Without it, a newest dump smaller than half
                                   of the largest one under db/ and recent/ is
                                   refused, before anything is stopped or
                                   dropped: it can be the empty game of a server
                                   that was built again. A named key is always
                                   taken. After a loss, name the last dump from
                                   before it.
  --version-id ID                  With --key on the linode source: restore this
                                   old version of the key (a dump that expiry or
                                   a delete hid behind a delete marker). Read-only.
Without the explicit flag this refuses and changes nothing.
EOF
}

log()  { printf '[restore] %s\n' "$*"; }
fail() { printf '[restore] REFUSING: %s\n' "$*" >&2; exit 1; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --i-understand-this-overwrites) CONFIRMED=1; shift ;;
    --source) SOURCE="${2:-}"; shift 2 ;;
    --key) KEY="${2:-}"; [[ -n "${KEY}" ]] || fail "--key needs a dump key"; shift 2 ;;
    --version-id) VERSION_ID="${2:-}"; [[ -n "${VERSION_ID}" ]] || fail "--version-id needs an id"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) usage; fail "unknown argument: $1" ;;
  esac
done

[[ "${CONFIRMED}" -eq 1 ]] \
  || { usage; fail "explicit --i-understand-this-overwrites required (OVERWRITES live data)"; }
[[ "${SOURCE}" == "linode" || "${SOURCE}" == "r2" ]] \
  || fail "--source must be 'linode' or 'r2' (got: ${SOURCE})"
# A named key is checked here, before anything is stopped or dropped.
if [[ -n "${KEY}" ]]; then
  [[ "${KEY}" =~ ^(db/|recent/|weekly/[0-9]{4}-W[0-9]{2}/|monthly/[0-9]{4}-[0-9]{2}/)arxii-[0-9]{8}T[0-9]{6}Z\.sql\.gz$ ]] \
    || fail "--key '${KEY}' is not a dump key (db/, recent/, weekly/<GGGG-Www>/ or monthly/<YYYY-MM>/ + arxii-<ts>.sql.gz)"
fi
if [[ -n "${VERSION_ID}" ]]; then
  [[ -n "${KEY}" ]] || fail "--version-id needs --key"
  [[ "${SOURCE}" == "linode" ]] || fail "--version-id is for the linode source (R2 has no versions)"
  [[ "${VERSION_ID}" =~ ^[A-Za-z0-9._+=/-]+$ ]] || fail "--version-id '${VERSION_ID}' has unexpected characters"
fi

# This standalone script is also copied onto an Ubuntu 24.04 rehearsal host
# without lib.sh. Do not confuse a readable CA file with a patched package.
ca_version="$(dpkg-query -W -f='${Version}' ca-certificates 2>/dev/null)" \
  || fail "ca-certificates package unavailable; run on the updated Ubuntu host"
dpkg --compare-versions "${ca_version}" ge 20260816ubuntu0.24.04.1 \
  || fail "ca-certificates ${ca_version} is below the Ubuntu 24.04 incident fix; update first"

: "${RESTORE_DB:?set RESTORE_DB}"
: "${RESTORE_DB_USER:?set RESTORE_DB_USER}"
RESTORE_TARGET_HOST="${RESTORE_TARGET_HOST:-127.0.0.1}"

if [[ "${SOURCE}" == "linode" ]]; then
  ep="${RESTORE_S3_ENDPOINT:?}"; region="${RESTORE_S3_REGION:?}"; bucket="${RESTORE_BUCKET:?}"
  ak="${RESTORE_S3_ACCESS_KEY:?}"; sk="${RESTORE_S3_SECRET_KEY:?}"
else
  ep="${RESTORE_R2_ENDPOINT:?}"; region="auto"; bucket="${RESTORE_R2_BUCKET:?}"
  ak="${RESTORE_R2_ACCESS_KEY:?}"; sk="${RESTORE_R2_SECRET_KEY:?}"
fi

if [[ -n "${KEY}" ]]; then
  object_key="${KEY}"
else
  # The newest dump is under db/ (the first of a day) or recent/ (a later one,
  # #2236). Both are listed before anything is chosen, and a listing that fails
  # stops here: it must not quietly restore an older dump. An empty prefix is
  # not a failure. The newest is the highest file name, arxii-<UTC ts>.sql.gz.
  listing=""
  for prefix in db/ recent/; do
    listed="$(AWS_ACCESS_KEY_ID="${ak}" AWS_SECRET_ACCESS_KEY="${sk}" \
      aws --ca-bundle /etc/ssl/certs/ca-certificates.crt --endpoint-url "${ep}" --region "${region}" \
      s3api list-objects-v2 --bucket "${bucket}" --prefix "${prefix}arxii-" \
      --query 'Contents[].[Key,Size]' --output text)" \
      || fail "could not list s3://${bucket}/${prefix}; nothing was stopped or dropped"
    listing+="${listed}"$'\n'
  done
  # One "<file name> <key> <bytes>" line per dump, oldest first.
  dumps="$(awk '{n = split($1, part, "/")}
    n == 2 && part[2] ~ /^arxii-[0-9]+T[0-9]+Z\.sql\.gz$/ {print part[2], $1, $2}' <<<"${listing}" | sort)"
  [[ -n "${dumps}" ]] \
    || fail "no backup object found under db/ or recent/ in s3://${bucket}/ (name an older copy with --key)"
  read -r _ object_key newest_size <<<"$(tail -n 1 <<<"${dumps}")"
  read -r _ largest_key largest_size <<<"$(sort -k3,3n -s <<<"${dumps}" | tail -n 1)"
  # A server that was built again dumps its new, empty game into this same
  # bucket within hours, and that dump would pass every check below. A real dump
  # is close in size to the ones before it, so a much smaller one is not taken
  # without a person naming it.
  if (( newest_size * 100 < largest_size * MIN_NEWEST_PERCENT )); then
    fail "the newest dump is less than ${MIN_NEWEST_PERCENT}% of the size of the largest one," \
      "so it can be the empty game of a server that was built again." \
      "Newest: ${object_key} (${newest_size} bytes). Largest: ${largest_key} (${largest_size} bytes)." \
      "Nothing was stopped or dropped. Name the dump to restore with --key:" \
      "after a loss, the last one from before it"
  fi
fi

log "!!! OVERWRITING live DB '${RESTORE_DB}' on ${RESTORE_TARGET_HOST}" \
  "from the ${SOURCE} backup copy !!!"

tmp="$(mktemp -d)"
# Only stop/restart the game service when we're actually restoring into the
# host this script runs on (127.0.0.1/localhost) — restoring into a remote
# target (or a target without systemd, e.g. a bare Postgres test box) has no
# local arxii.service to touch. `service_was_active` starts false and is
# only ever flipped to true right before we actually stop it below, so the
# trap is a no-op unless we really did stop something.
service_was_active=0
cleanup() {
  rm -rf "${tmp}"
  if [[ "${service_was_active}" -eq 1 ]]; then
    log "restarting arxii.service (trap — runs even if the restore failed)…"
    systemctl start arxii.service \
      || printf '[restore] WARNING: failed to restart arxii.service — start it manually!\n' >&2
  fi
}
trap cleanup EXIT

if [[ "${RESTORE_TARGET_HOST}" == "127.0.0.1" || "${RESTORE_TARGET_HOST}" == "localhost" ]] \
    && command -v systemctl >/dev/null 2>&1 \
    && systemctl is-active --quiet arxii.service 2>/dev/null; then
  log "stopping arxii.service before restore (restoring into the live target —" \
    "stale connections/writes must not race the restore)…"
  systemctl stop arxii.service
  service_was_active=1
fi

if [[ -n "${VERSION_ID}" ]]; then
  log "restoring object: ${object_key} (version ${VERSION_ID})"
  # AWS CLI v2 validates a response checksum by default, and S3-compatible
  # stores do not all return the right one for an OLD version (a local S3
  # stand-in returned the current version's). gzip -t below proves the file
  # before anything is dropped, so validate only when the store requires it.
  AWS_RESPONSE_CHECKSUM_VALIDATION=when_required \
  AWS_ACCESS_KEY_ID="${ak}" AWS_SECRET_ACCESS_KEY="${sk}" \
    aws --ca-bundle /etc/ssl/certs/ca-certificates.crt --endpoint-url "${ep}" --region "${region}" \
    s3api get-object --bucket "${bucket}" --key "${object_key}" --version-id "${VERSION_ID}" \
    "${tmp}/dump.sql.gz" >/dev/null
else
  log "restoring object: ${object_key}"
  AWS_ACCESS_KEY_ID="${ak}" AWS_SECRET_ACCESS_KEY="${sk}" \
    aws --ca-bundle /etc/ssl/certs/ca-certificates.crt --endpoint-url "${ep}" --region "${region}" \
    s3 cp "s3://${bucket}/${object_key}" "${tmp}/dump.sql.gz"
fi

# Prove the download is a whole gzip stream BEFORE the live database is
# dropped: a truncated or corrupt copy must leave the current data in place.
gzip -t "${tmp}/dump.sql.gz" || fail "${object_key} fails gzip -t; nothing was dropped"

# The dump is plain-SQL (pg_dump default format — kept, NOT switched to
# -Fc/custom format: the offsite chain and .sql.gz naming depend on it).
# Piping plain SQL straight into an EXISTING schema aborts on the first
# object collision (ON_ERROR_STOP catches that), but a HALF-applied dump
# can still leave enough tables behind that a bare ">0 tables" check
# reports PASSED on a broken restore. Terminate + drop + recreate the
# target DB first so the dump always applies against a clean schema.
log "terminating existing connections to '${RESTORE_DB}' on ${RESTORE_TARGET_HOST}…"
psql -v ON_ERROR_STOP=1 -h "${RESTORE_TARGET_HOST}" -U "${RESTORE_DB_USER}" \
  -d postgres -c \
  "select pg_terminate_backend(pid) from pg_stat_activity
     where datname = '${RESTORE_DB}' and pid <> pg_backend_pid();" \
  >/dev/null

log "dropping + recreating '${RESTORE_DB}' (owner: ${RESTORE_DB_USER})…"
dropdb --if-exists -h "${RESTORE_TARGET_HOST}" -U "${RESTORE_DB_USER}" "${RESTORE_DB}"
createdb -h "${RESTORE_TARGET_HOST}" -U "${RESTORE_DB_USER}" -O "${RESTORE_DB_USER}" "${RESTORE_DB}"

gunzip -c "${tmp}/dump.sql.gz" \
  | psql -v ON_ERROR_STOP=1 -h "${RESTORE_TARGET_HOST}" -U "${RESTORE_DB_USER}" "${RESTORE_DB}"

# Verify: not just "has tables" (a partial/broken restore can still leave a
# handful of tables behind and pass a bare `>0` check) — assert BOTH that
# Django's own migration ledger actually has rows (the schema is really
# Django's, not some stray leftover) AND that the public schema has at
# least a sane floor of tables. This app has HUNDREDS of tables (Evennia +
# every game app); 50 is comfortably below the real count but high enough
# that a near-empty/partial restore fails loudly instead of reporting a
# false PASSED. This exact check is DUPLICATED, not shared via lib.sh's
# verify_restored_db() (used by pull_prod_db.sh, the other caller) —
# restore.sh deploys standalone to the prod box over SSH, where lib.sh is
# never shipped, so it cannot source it. Three total call sites for this
# shape: here, lib.sh's verify_restored_db(), and (via that) pull_prod_db.sh.
MIN_PUBLIC_TABLES=50

log "verifying restore…"
# One query, one round trip — psql -tA -F' ' (unaligned, tuples-only, space
# field separator) renders a 2-column result as one space-separated line,
# read directly into both vars below instead of two separate psql calls.
counts="$(psql -tA -F' ' -v ON_ERROR_STOP=1 -h "${RESTORE_TARGET_HOST}" \
  -U "${RESTORE_DB_USER}" "${RESTORE_DB}" \
  -c "select (select count(*) from django_migrations),
             (select count(*) from information_schema.tables where table_schema='public');")"
read -r migrations_n tables_n <<<"${counts}"

[[ "${migrations_n}" -gt 0 ]] \
  || fail "post-restore verification FAILED:" \
     "django_migrations has 0 rows (schema not really restored)"
[[ "${tables_n}" -ge "${MIN_PUBLIC_TABLES}" ]] \
  || fail "post-restore verification FAILED:" \
     "only ${tables_n} public tables (< floor ${MIN_PUBLIC_TABLES})"

log "restore complete and verified (${tables_n} public tables," \
  "django_migrations has ${migrations_n} rows)."
