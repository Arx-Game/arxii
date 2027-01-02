#!/usr/bin/env bash
#
# standup.sh — "the button". Preflight, provision (tofu apply, APPLY-ONLY),
# converge (ansible-playbook site.yml), then check the live site (smoke.sh,
# read-only). Same script the CI
# workflow_dispatch button invokes (DRY — one source of truth).
#
# SAFETY CONTRACT (enforced here; see infra/README.md):
#   - APPLY-ONLY. NEVER runs `tofu destroy`, never restores data, never
#     re-inits an existing DB. Idempotent: safe to re-run (no-op if nothing
#     changed; prevent_destroy makes a ForceNew edit hard-fail, not replace).
#   - Restore is a SEPARATE human-gated tool: scripts/restore.sh. Unreachable
#     from here.
#   - Fail-closed: any missing prerequisite => refuse, exit 1, change nothing.
#   - Secrets: reach the host ONLY as env -> the secrets_vault role's 0600
#     EnvironmentFile. NEVER --extra-vars (process table). No secret echoed;
#     `set +x` around anything secret-adjacent. No secret in the (public) repo.
#   - Provisioning tokens (LINODE_TOKEN, CLOUDFLARE_API_TOKEN, TF_STATE_S3_*)
#     are unset from this process's env before ansible-playbook runs —
#     defense-in-depth so they can never leak onto the box even by accident;
#     secrets_vault asserts their absence from the controller env.
set -euo pipefail
set +x

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; readonly SCRIPT_DIR
INFRA_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"; readonly INFRA_DIR
readonly TF_DIR="${INFRA_DIR}/terraform/prod"
readonly ANSIBLE_DIR="${INFRA_DIR}/ansible"
# Load ansible.cfg EXPLICITLY. Ansible only auto-loads ./ansible.cfg from the
# process CWD, and both CI and local runs invoke this script from the repo
# root — so the cfg (SSH keepalives, ControlPersist=600s, pipelining) was
# silently never in effect on any button press. That is what killed the
# 2026-08-23 deploys: `systemctl reload` blocked >4 min with zero channel
# traffic, and the GitHub runner's Azure SNAT drops idle flows at ~4 min
# (both reload attempts died at ~260 s — the idle timeout, not a hiccup).
# The 2026-08-15 keepalive "fix" in ansible.cfg never actually applied in CI;
# the migrate task only survived because async/poll generates traffic.
export ANSIBLE_CONFIG="${ANSIBLE_DIR}/ansible.cfg"
readonly INVENTORY_DIR="${ANSIBLE_DIR}/inventory"
readonly INVENTORY="${INVENTORY_DIR}/hosts.yml"                       # generated, gitignored
readonly GROUP_VARS_FILE="${INVENTORY_DIR}/group_vars/arxii_prod.yml" # generated, gitignored

readonly SSH_WAIT_TIMEOUT_S=300
readonly SSH_WAIT_INTERVAL_S=5
# The site can need a moment after the converge (on a first deploy Caddy is
# still fetching its certificate), so a failed check is tried again.
readonly SMOKE_ATTEMPTS=3
readonly SMOKE_RETRY_S="${SMOKE_RETRY_S:-20}"

DRY_RUN=0
# What to deploy, from standup.yml's `ref` input: `latest` (the newest published
# release), a version tag, `main` or a commit SHA. resolve_latest_release turns
# `latest` into a tag; preflight has the shape rule.
APP_REF="${ARXII_APP_REF:-latest}"
APP_REF_IS_LATEST=false
readonly RELEASES_URL="https://github.com/Arx-Game/arxii/releases"

log()  { printf '[standup] %s\n' "$*"; }
fail() { printf '[standup] REFUSING: %s\n' "$*" >&2; exit 1; }

# shellcheck source=infra/scripts/lib.sh
# wait_for_tcp() below; depends on log()/fail() above being defined first.
. "${SCRIPT_DIR}/lib.sh"

# Runtime app secrets/vars that MUST be pre-supplied (operator env / gated
# GitHub Environment). This is NOT a 1:1 mirror of secrets_vault's
# secrets_map: the backup-writer keys are excluded here because they are
# produced by tofu and exported post-apply.
#
# #3153 (on-demand redesign): ARXII_CONTENT_REPO_TOKEN/ARXII_CONTENT_REPO are
# deliberately NOT in this list, even though the content_repo role still
# needs them when it runs. The role is on-demand now (site.yml's `never` tag
# — only runs when an operator explicitly passes `--tags content_repo`, via
# standup.yml's `run_content_refresh` input), so requiring a valid, non-expired
# PAT on EVERY ordinary deploy would be wrong: it would force every operator
# to keep that credential fresh just to do a routine app redeploy that never
# touches content_repo at all. The vars are still validated — fail-closed,
# with a diagnosable message — but only inside the role itself, at the
# moment it actually runs (see roles/content_repo/tasks/main.yml's own
# "Collect names of missing content-repo env vars" / "Fail-closed" tasks).
readonly REQUIRED_ARXII=(
  ARXII_PG_PASSWORD ARXII_DJANGO_SECRET_KEY ARXII_MFA_SECRETS_KEY
  ARXII_CLOUDINARY_CLOUD_NAME ARXII_CLOUDINARY_API_KEY ARXII_CLOUDINARY_API_SECRET
  ARXII_RESEND_API_KEY ARXII_R2_ACCESS_KEY_ID ARXII_R2_SECRET_ACCESS_KEY
  ARXII_OFFBOX_ALERT_TOKEN ARXII_CADDY_CF_DNS_TOKEN
  ARXII_DJANGO_SUPERUSER_PASSWORD
)
# ARXII_SENTRY_DSN (#2236 Phase 5) is deliberately NOT in REQUIRED_ARXII —
# it lives in secrets_vault's secrets_map_optional, not secrets_map, so it
# is optional in prod itself (missing => Sentry off, not a refused
# converge), unlike everything above which is fail-closed-required.
# ARXII_STAFF_NOTIFICATION_EMAILS (#5751) is optional the same way: missing
# means that staff get no mail about new applications. So is
# ARXII_STAFF_ALERT_DISCORD_WEBHOOK (#6242): missing means no Discord alerts.
# S3 backend config for the prod remote state (bootstrap output + the
# manually-created scoped state key). Operator/CI-only.
readonly REQUIRED_BACKEND=(
  TF_STATE_BUCKET TF_STATE_ENDPOINT TF_STATE_REGION TF_STATE_KEY
  TF_STATE_S3_ACCESS_KEY TF_STATE_S3_SECRET_KEY
)

usage() {
  cat <<'EOF'
Usage: standup.sh [--dry-run]
  --dry-run   Print the ordered steps and exit; perform no changes.

Required (missing any => refuse, change nothing):
  LINODE_TOKEN, CLOUDFLARE_API_TOKEN          provisioning (never on the box)
  TF_STATE_BOOTSTRAPPED=1                      one-time bootstrap done
  TF_STATE_*                                   prod S3 backend config
  TF_VAR_ssh_admin_cidrs                       JSON list, operator decision
  ARXII_*                                      runtime app secrets (env-only)
See infra/README.md for the full gated-Environment contract.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage; fail "unknown argument: $1" ;;
  esac
done

# `latest` -> the tag of the newest published release (#6241). GitHub redirects
# releases/latest to that release's page, and skips drafts and pre-releases. The
# redirect needs no token, and the API's hourly limit for shared runners does not
# apply to it. A repository with no release yet redirects to the list: deploy
# main, as before versions existed. Any other answer refuses.
resolve_latest_release() {
  [[ "${APP_REF}" == "latest" ]] || return 0
  local target
  target="$(curl -fsS --max-time 30 -o /dev/null -w '%{redirect_url}' "${RELEASES_URL}/latest")" \
      || fail "could not ask GitHub for the newest release; try again, or name a version"
  case "${target}" in
    "${RELEASES_URL}/tag/"?*)
      APP_REF="${target#"${RELEASES_URL}/tag/"}"; APP_REF_IS_LATEST=true; log "latest release: ${APP_REF}" ;;
    "${RELEASES_URL}") APP_REF=main; log "no release is published yet; deploying main" ;;
    *) fail "GitHub did not name the newest release (answered '${target}'); name a version instead" ;;
  esac
}

# Presence checks only — never print values; do not add `set -x` here.
preflight() {
  resolve_latest_release
  # jq parses the single `tofu output -json` read below (replacing ~15
  # individual `tofu output` invocations — #2236 review); python3 validates
  # the generated group_vars YAML further down. Both are local-toolchain
  # prerequisites now, not just tofu/ansible/ssh (see infra/README.md).
  command -v jq      >/dev/null 2>&1 || fail "jq not found (required to parse 'tofu output -json')"
  command -v python3 >/dev/null 2>&1 || fail "python3 not found (required to validate the generated group_vars YAML)"
  [[ -n "${LINODE_TOKEN:-}" ]]         || fail "LINODE_TOKEN not set (operator/CI-only; never on the box)"
  [[ -n "${CLOUDFLARE_API_TOKEN:-}" ]] || fail "CLOUDFLARE_API_TOKEN not set"
  [[ "${TF_STATE_BOOTSTRAPPED:-}" == "1" ]] \
      || fail "remote-state bootstrap not done (run terraform/bootstrap once; export TF_STATE_BOOTSTRAPPED=1)"
  # SSH admin CIDR allowlist is a conscious operator decision, not a silent
  # default — see infra/README.md "DECISION — SSH admin source CIDR
  # allowlist". An empty/unset value refuses rather than falling back to the
  # Terraform variable's open (0.0.0.0/0, ::/0) default.
  [[ -n "${TF_VAR_ssh_admin_cidrs:-}" && "${TF_VAR_ssh_admin_cidrs}" != "[]" ]] \
      || fail "TF_VAR_ssh_admin_cidrs not set — must be a JSON list of operator" \
              "CIDRs (e.g. '[\"203.0.113.10/32\"]'); a conscious decision, see README.md"
  local v
  for v in "${REQUIRED_BACKEND[@]}" "${REQUIRED_ARXII[@]}"; do
    [[ -n "${!v:-}" ]] || fail "required env '${v}' is missing/empty"
  done
  # #3152: the backups bucket carries lifecycle rules that EXPIRE objects. The
  # Terraform variable for it is confusingly named state_bucket_label; if it
  # ever named the remote-state bucket, those rules would land on the state.
  # The check must run BEFORE apply, so the label is read from where tofu will
  # read it (env, else terraform.tfvars); if neither has it, refuse.
  local backups_label="${TF_VAR_state_bucket_label:-}"
  if [[ -z "${backups_label}" && -f "${TF_DIR}/terraform.tfvars" ]]; then
    backups_label="$(sed -nE 's/^[[:space:]]*state_bucket_label[[:space:]]*=[[:space:]]*"([^"]*)".*/\1/p' \
      "${TF_DIR}/terraform.tfvars" | tail -1)"
  fi
  [[ -n "${backups_label}" ]] \
      || fail "cannot tell which bucket is the BACKUPS bucket: set TF_VAR_state_bucket_label" \
              "(or state_bucket_label in terraform.tfvars) so it can be checked against TF_STATE_BUCKET"
  [[ "${TF_STATE_BUCKET}" != "${backups_label}" ]] \
      || fail "state_bucket_label (the BACKUPS bucket) equals TF_STATE_BUCKET" \
              "(the Terraform state bucket); they must be different buckets"
  # The release ref (standup.yml's `ref` input -> app_deploy's app_ref). It
  # is what git fetches and a value in the generated YAML: no slash, no
  # whitespace, no leading dash. Deliberately unrestricted beyond shape:
  # a commit SHA is what recovering a guard-refused database needs
  # (ADR-0276), and a tag is what a rollback needs.
  [[ "${APP_REF}" =~ ^[A-Za-z0-9._][A-Za-z0-9._-]*$ ]] \
      || fail "ARXII_APP_REF='${APP_REF}' is not a plain branch/tag/SHA name" \
              "(one path segment: letters, digits, '.', '_', '-'; no slash)"
  # #3863: the full-restart opt-in (standup.yml's `full_restart` input) is
  # written into the generated group_vars as an unquoted YAML boolean, so only
  # the literal strings true/false may pass (empty = false, the `gh workflow
  # run` that omits the input).
  case "${ARXII_FULL_RESTART:-false}" in
    true|false) ;;
    *) fail "ARXII_FULL_RESTART='${ARXII_FULL_RESTART}' must be 'true' or 'false'" ;;
  esac
  # #3153: ARXII_CONTENT_REPO_TOKEN/ARXII_CONTENT_REPO are deliberately NOT in
  # REQUIRED_ARXII (see that array's own comment) — they're only needed when
  # the operator opts into the content_repo refresh. But when they opt in,
  # check here too, not just inside the role itself: the role's own assert
  # only fires after a full `tofu apply`, so surfacing a never-configured
  # credential at preflight instead saves an operator a wasted apply.
  if [[ "${ARXII_RUN_CONTENT_REFRESH:-false}" == "true" ]]; then
    [[ -n "${ARXII_CONTENT_REPO_TOKEN:-}" ]] \
        || fail "ARXII_RUN_CONTENT_REFRESH=true but ARXII_CONTENT_REPO_TOKEN is" \
                "missing/empty — set it as a gated Environment secret before" \
                "requesting a content-repo refresh, see infra/README.md" \
                "'Content-repo checkout credential'"
    [[ -n "${ARXII_CONTENT_REPO:-}" ]] \
        || fail "ARXII_RUN_CONTENT_REFRESH=true but ARXII_CONTENT_REPO is" \
                "missing/empty — set it as a gated Environment variable before" \
                "requesting a content-repo refresh, see infra/README.md" \
                "'Content-repo checkout credential'"
  fi
}

# jqr/jqc/TF_OUTPUT_JSON/tf_read_outputs/select_ssh_user/gen_inventory/
# validate_generated_yaml: shared with rehearse.sh — see lib.sh (#2236 Phase
# 3 P1 review; previously standup.sh-only copies).

# check_live_site <ip> <web_fqdn> <tls_telnet_port>
#
# Runs smoke.sh on the box after a converge and shows the result in the log and,
# in CI, on the run's own page. smoke.sh goes in on stdin, so nothing is left on
# the server. It runs there, not here, because the firewall lets nobody but
# Cloudflare reach the web ports (see smoke.sh). A failure turns the run red and
# undoes nothing: the new version is already live.
check_live_site() {
  local ip="$1" web_fqdn="$2" port="$3" attempt report result status
  local -a ssh_args=(-o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=30
                     -o StrictHostKeyChecking=accept-new -o LogLevel=ERROR)
  [[ -n "${ANSIBLE_PRIVATE_KEY_FILE:-}" ]] && ssh_args+=(-i "${ANSIBLE_PRIVATE_KEY_FILE}")
  for (( attempt = 1; attempt <= SMOKE_ATTEMPTS; attempt++ )); do
    log "Checking the live site (attempt ${attempt} of ${SMOKE_ATTEMPTS})…"
    status=0
    # arxadmin: the converge has disabled root login by now.
    # shellcheck disable=SC2029  # client-side expansion is intentional
    report="$(ssh "${ssh_args[@]}" "arxadmin@${ip}" \
      "TLS_TELNET_PORT='${port}' bash -s -- 127.0.0.1 '${web_fqdn}'" \
      < "${SCRIPT_DIR}/smoke.sh" 2>&1)" || status=$?
    printf '%s\n' "${report}"
    [[ "${status}" -eq 0 ]] && break
    [[ "${attempt}" -lt "${SMOKE_ATTEMPTS}" ]] && sleep "${SMOKE_RETRY_S}"
  done

  if [[ "${status}" -eq 0 ]]; then
    result="The deploy finished and the live site passed every check."
  elif grep -qE '^SMOKE: [0-9]+ FAILED' <<<"${report}"; then
    result="The deploy finished, but the live site failed $(grep -c '  FAIL  ' <<<"${report}") of its checks. The new version is live and nothing was undone."
  else
    result="The deploy finished, but the live site could not be checked. The new version is live and nothing was undone."
  fi
  if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
    # shellcheck disable=SC2016  # the backticks are a Markdown fence
    printf '## Live site check\n\n%s\n\n```text\n%s\n```\n' "${result}" "${report}" >> "${GITHUB_STEP_SUMMARY}"
  fi
  if [[ "${status}" -ne 0 ]]; then
    [[ -n "${GITHUB_ACTIONS:-}" ]] && printf '::error title=Live site check::%s\n' "${result}"
    printf '[standup] %s\n' "${result}" >&2
    return 1
  fi
  log "${result}"
}

main() {
  preflight

  # Brand-new host every run by design (no prior known_hosts entry can
  # exist) — CI already sets this; this makes the local fallback path
  # equivalent instead of hanging on a host-key prompt.
  export ANSIBLE_HOST_KEY_CHECKING="${ANSIBLE_HOST_KEY_CHECKING:-False}"

  if [[ "${DRY_RUN}" -eq 1 ]]; then
    log "DRY RUN — would run, in order (NO destroy, NO restore):"
    log "  1. tofu -chdir='${TF_DIR}' init  (S3 backend from TF_STATE_*, Linode-compatible flags)"
    log "  2. tofu -chdir='${TF_DIR}' apply -auto-approve   (APPLY-ONLY)"
    log "  3. one 'tofu output -json' read; jq-parse ip/fqdns/buckets/endpoints/ports/keys into shell vars"
    log "  3b. r2_backup_lifecycle.sh: set the R2 bucket's lifecycle rules from infra/r2/backup-lifecycle.json: recent/ always, db/ and weekly/ only if backup_retention_r2_enabled"
    log "  4. wait for SSH (port 22) on the new host, up to ${SSH_WAIT_TIMEOUT_S}s"
    log "  5. probe ssh as arxadmin, else root -> resolved ansible_user"
    log "  6. generate ${INVENTORY} (0600)"
    log "  7. generate ${GROUP_VARS_FILE} (0600) from tofu output + env (app_ref=${APP_REF}); validate it parses as YAML"
    log "  8. unset LINODE_TOKEN CLOUDFLARE_API_TOKEN TF_STATE_S3_ACCESS_KEY TF_STATE_S3_SECRET_KEY"
    log "  9. ansible-playbook -i '${INVENTORY}' '${ANSIBLE_DIR}/site.yml' (writer keys inline env)"
    log " 10. smoke.sh on the box over SSH: read-only checks of the live site; a failure turns the run red and undoes nothing"
    log "No changes made."
    # A green dry run deployed nothing, and its note says so (see the real one below).
    [[ -z "${GITHUB_ACTIONS:-}" ]] || printf '::notice title=Deployed version::none (dry run)\n'
    exit 0
  fi

  log "Provisioning (apply-only)…"
  # S3-backend creds via AWS_* env (NOT -backend-config args) so the secret
  # key never appears in any process argv. Non-secret backend config stays
  # as -backend-config. skip_requesting_account_id/skip_s3_checksum/
  # skip_metadata_api_check: this is a non-AWS S3-compatible store (Linode
  # Object Storage); the AWS SDK's account-id lookup and default checksum
  # headers aren't supported there and break the backend without these.
  AWS_ACCESS_KEY_ID="${TF_STATE_S3_ACCESS_KEY}" \
  AWS_SECRET_ACCESS_KEY="${TF_STATE_S3_SECRET_KEY}" \
  TF_VAR_linode_token="${LINODE_TOKEN}" \
  TF_VAR_cloudflare_api_token="${CLOUDFLARE_API_TOKEN}" \
  tofu -chdir="${TF_DIR}" init -input=false \
    -backend-config="bucket=${TF_STATE_BUCKET}" \
    -backend-config="key=${TF_STATE_KEY}" \
    -backend-config="region=${TF_STATE_REGION}" \
    -backend-config="endpoint=${TF_STATE_ENDPOINT}" \
    -backend-config="skip_credentials_validation=true" \
    -backend-config="skip_region_validation=true" \
    -backend-config="use_path_style=true" \
    -backend-config="skip_requesting_account_id=true" \
    -backend-config="skip_s3_checksum=true" \
    -backend-config="skip_metadata_api_check=true"

  # AWS_* again here (#2236 Phase 3 P1 finding): the S3 backend needs live
  # credentials on EVERY state-touching call, not just `init` — nothing
  # about them is cached to disk, and a `VAR=val` command prefix scopes to
  # that one command only. `apply` writes updated state back remotely at
  # the end of the run, so it needs this exactly like `init` does; a prior
  # version of this script omitted it here (and below, for the `tofu
  # output` read) — undiscovered because CI's tofu validate never runs a
  # real apply against a real backend. Found and fixed while building the
  # dress-rehearsal ladder this same change adds specifically to catch
  # exactly this class of bug before the first real prod run.
  AWS_ACCESS_KEY_ID="${TF_STATE_S3_ACCESS_KEY}" \
  AWS_SECRET_ACCESS_KEY="${TF_STATE_S3_SECRET_KEY}" \
  TF_VAR_linode_token="${LINODE_TOKEN}" \
  TF_VAR_cloudflare_api_token="${CLOUDFLARE_API_TOKEN}" \
  tofu -chdir="${TF_DIR}" apply -auto-approve -input=false   # APPLY-ONLY; no destroy path exists

  log "Reading tofu outputs (single 'tofu output -json' read)…"
  AWS_ACCESS_KEY_ID="${TF_STATE_S3_ACCESS_KEY}" \
  AWS_SECRET_ACCESS_KEY="${TF_STATE_S3_SECRET_KEY}" \
  tf_read_outputs "${TF_DIR}"   # lib.sh — caches into TF_OUTPUT_JSON; jqr/jqc read it

  # Non-sensitive scalars.
  local ip web_fqdn telnet_fqdn archive_fqdn backups_bucket backups_s3_endpoint backups_region
  local r2_offsite_bucket r2_s3_endpoint tls_telnet_port
  ip="$(jqr instance_ipv4)"
  web_fqdn="$(jqr web_fqdn)"
  telnet_fqdn="$(jqr telnet_fqdn)"
  archive_fqdn="$(jqr archive_fqdn)"
  backups_bucket="$(jqr backups_bucket)"
  backups_s3_endpoint="$(jqr backups_s3_endpoint)"
  backups_region="$(jqr region)"
  r2_offsite_bucket="$(jqr r2_offsite_bucket)"
  r2_s3_endpoint="$(jqr r2_s3_endpoint)"
  tls_telnet_port="$(jqr tls_telnet_port)"
  local r2_retention_enabled cloudflare_account_id
  r2_retention_enabled="$(jqr backup_retention_r2_enabled)"
  cloudflare_account_id="$(jqr cloudflare_account_id)"
  # Non-sensitive lists — already valid YAML flow sequences.
  local cf_ipv4_cidrs_json cf_ipv6_cidrs_json ssh_admin_cidrs_json authorized_keys_json
  cf_ipv4_cidrs_json="$(jqc cloudflare_ipv4_cidrs)"
  cf_ipv6_cidrs_json="$(jqc cloudflare_ipv6_cidrs)"
  ssh_admin_cidrs_json="$(jqc ssh_admin_cidrs)"
  authorized_keys_json="$(jqc authorized_keys)"
  # Sensitive — produced by tofu, handed to ansible via env in-memory only.
  local backup_writer_access_key backup_writer_secret_key
  backup_writer_access_key="$(jqr backup_writer_access_key)"
  backup_writer_secret_key="$(jqr backup_writer_secret_key)"
  # Only scalars/lists reached local shell vars above (never echoed); the
  # cached JSON blob itself also carries the same sensitive values — drop it
  # now rather than let it linger in memory for the rest of the run.
  TF_OUTPUT_JSON=""

  # #3152: R2 backup retention. Sets the checked-in rules: the one for recent/
  # always (#2236), the ones for db/ and weekly/ only when
  # backup_retention_r2_enabled is true in infra/terraform/prod. While that is
  # false, a refusal by Cloudflare is a warning and the deploy goes on, unless
  # db/ or weekly/ may still be expiring on the bucket.
  log "R2 backup retention rules (#3152)…"
  bash "${SCRIPT_DIR}/r2_backup_lifecycle.sh" "${r2_retention_enabled}" \
    "${cloudflare_account_id}" "${r2_offsite_bucket}"

  wait_for_tcp "${ip}" 22 "${SSH_WAIT_TIMEOUT_S}" "${SSH_WAIT_INTERVAL_S}"

  local ssh_user
  ssh_user="$(select_ssh_user "${ip}")"
  log "Connecting as '${ssh_user}'."

  log "Generating inventory + group_vars from tofu output…"
  install -d -m 0750 "${INVENTORY_DIR}" "${INVENTORY_DIR}/group_vars"
  umask 077

  # ansible_user: resolved by select_ssh_user above. First converge ever:
  # Linode injected the admin key into root (no arxadmin exists yet), so we
  # connect as root; the base role then creates arxadmin+key and
  # ssh_hardening disables root login, so every later run connects as
  # arxadmin instead.
  gen_inventory "${INVENTORY}" "${ip}" "${ssh_user}" prod   # lib.sh

  # dh_allowed_hosts includes both fqdns per django_hardening's own
  # defaults/main.yml contract ("= [web_fqdn, telnet_fqdn]").
  cat > "${GROUP_VARS_FILE}" <<EOF
---
# GENERATED by standup.sh from tofu output + env — gitignored, do not hand-
# edit; re-run the button to regenerate.

# host_firewall (roles/host_firewall/defaults/main.yml)
hostfw_ssh_admin_cidrs: ${ssh_admin_cidrs_json}
hostfw_cloudflare_ipv4_cidrs: ${cf_ipv4_cidrs_json}
hostfw_cloudflare_ipv6_cidrs: ${cf_ipv6_cidrs_json}
hostfw_tls_telnet_port: ${tls_telnet_port}

# caddy (roles/caddy/defaults/main.yml)
caddy_web_fqdn: "${web_fqdn}"
# The LEGACY Arx I archive fqdn. Since #3320/ADR-0232 the archive itself is
# served by the web vhost at /arxmush-archive behind an Arx II login; wiring
# this only turns archive.<domain> into a 301 onto that path, so links already
# handed out keep working. Empty = never rolled out = no redirect vhost. See
# docs/operations/arx1-archival.md.
caddy_archive_fqdn: "${archive_fqdn}"
caddy_acme_email: "${ARXII_ACME_EMAIL:-admin@${TF_VAR_domain}}"

# tls_telnet_cert (roles/tls_telnet_cert/defaults/main.yml)
ttc_web_fqdn: "${web_fqdn}"

# django_hardening (roles/django_hardening/defaults/main.yml)
dh_allowed_hosts: ["${web_fqdn}", "${telnet_fqdn}"]
dh_web_fqdn: "${web_fqdn}"
dh_tls_telnet_port: ${tls_telnet_port}

# secrets_vault (roles/secrets_vault/defaults/main.yml)
vault_default_from_email: "noreply@${TF_VAR_domain}"

# backups (roles/backups/defaults/main.yml)
backups_bucket: "${backups_bucket}"
backups_s3_endpoint: "${backups_s3_endpoint}"
backups_region: "${backups_region}"

# offsite_replication (roles/offsite_replication/defaults/main.yml)
offsite_r2_bucket: "${r2_offsite_bucket}"
offsite_r2_endpoint: "${r2_s3_endpoint}"

# base — NEW var; authorized_keys are public, not sensitive. Consumed by a
# base-role task (Task B) that provisions the arxadmin login user.
admin_authorized_keys: ${authorized_keys_json}

# app_deploy (roles/app_deploy/defaults/main.yml). The release ref, from
# standup.yml's "ref" input; the newest release on every ordinary press.
# Shape-checked in preflight.
app_ref: "${APP_REF}"
# True when nobody typed it: the role then refuses to go back to older code.
app_ref_is_latest: ${APP_REF_IS_LATEST}
# #3863: restart both Evennia daemons instead of reloading, from standup.yml's
# "full_restart" input; false on every ordinary press. Validated in preflight
# to the literal true/false (an unquoted YAML boolean here, on purpose).
app_full_restart: ${ARXII_FULL_RESTART:-false}
EOF

  validate_generated_yaml "${GROUP_VARS_FILE}"   # lib.sh

  # Defense-in-depth: secrets_vault asserts these are absent from the
  # controller env. Captured into shell vars above (they need backend/
  # provisioning creds via `tofu output`); nothing after this point may call
  # `tofu output` again.
  unset LINODE_TOKEN CLOUDFLARE_API_TOKEN TF_STATE_S3_ACCESS_KEY TF_STATE_S3_SECRET_KEY

  log "Converging host (idempotent; app_ref=${APP_REF})…"
  # #3153: on-demand content-repo refresh. The content_repo role carries
  # site.yml's `never` tag, so it's skipped by default on every run; only
  # append `--tags all,content_repo` when the operator explicitly opted in
  # via standup.yml's "Also refresh the private lore-repo checkout" input
  # (GitHub Actions booleans arrive here as the literal string "true"). This
  # is expected to be rare — alpha bootstrap, or after a full alpha rebuild
  # — not a routine part of every deploy.
  #
  # `--tags content_repo` ALONE would be wrong here: passing any `--tags`
  # restricts the whole playbook run to tasks carrying one of the given
  # tags, so `content_repo` by itself would skip all 118 ordinary converge
  # tasks (they don't carry that tag) and deploy no app code at all — a
  # silent no-op deploy an operator would have no reason to expect from a
  # checkbox framed as "also refresh the checkout". Ansible's built-in `all`
  # tag means "every task that isn't tag-gated" (i.e. the normal converge);
  # adding `content_repo` alongside it additionally activates this
  # specific `never`-tagged role. So `--tags all,content_repo` runs the
  # full ordinary converge PLUS the content-repo refresh, correctly
  # positioned in the play order (see site.yml).
  # Same idiom for the Arx I archive content sync (roles/arx1_archive,
  # `never`-tagged in site.yml): on-demand, expected roughly once ever. Both
  # opt-ins compose into ONE --tags list — two separate --tags flags would
  # not (ansible-playbook keeps only the last one).
  local ansible_run_tags="all"
  if [[ "${ARXII_RUN_CONTENT_REFRESH:-false}" == "true" ]]; then
    ansible_run_tags+=",content_repo"
  fi
  if [[ "${ARXII_RUN_ARX1_ARCHIVE_SYNC:-false}" == "true" ]]; then
    ansible_run_tags+=",arx1_archive"
  fi
  local ansible_extra_args=()
  if [[ "${ansible_run_tags}" != "all" ]]; then
    ansible_extra_args+=(--tags "${ansible_run_tags}")
  fi

  # Backup-writer keys are handed to ansible via env in-memory — never
  # written to disk/log, never --extra-vars.
  ARXII_BACKUP_WRITER_ACCESS_KEY="${backup_writer_access_key}" \
  ARXII_BACKUP_WRITER_SECRET_KEY="${backup_writer_secret_key}" \
  ansible-playbook -i "${INVENTORY}" "${ANSIBLE_DIR}/site.yml" "${ansible_extra_args[@]}"

  # An annotation, so the run's page and the API both say what production holds
  # now: the run itself records only the branch it was started from.
  [[ -n "${GITHUB_ACTIONS:-}" ]] && printf '::notice title=Deployed version::%s\n' "${APP_REF}"
  log "Stand-up complete. (Reminder: revoke the provisioning tokens at the provider — see README.)"

  check_live_site "${ip}" "${web_fqdn}" "${tls_telnet_port}"
}

main "$@"
