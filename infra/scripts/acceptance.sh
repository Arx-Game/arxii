#!/usr/bin/env bash
#
# acceptance.sh — STATIC CONTRACT CHECKS for the IaC ("the tests"; tofu/
# ansible can't run locally on Windows, CI is the dynamic gate). Greps the
# repo for the plan's safety invariants AND (see the #2236 section below)
# cross-file contracts that a single-file grep can't see. Exit 1 on ANY
# violation. Account-independent: no creds, no cloud, no apply.
#
# HONEST SCOPE (per the #2236 audit): a PASS here means the checked
# invariants hold in the source text right now — it is NOT a deploy-
# readiness proof. It cannot catch a real `tofu apply`/`ansible-playbook`
# failure, a bad credential, or a runtime-only bug. See the ACCOUNT-TIME
# checklist printed at the end for what still needs real infrastructure.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"; cd "${ROOT}"
fails=0
ok()   { printf '  PASS  %s\n' "$1"; }
bad()  { printf '  FAIL  %s\n' "$1"; fails=$((fails+1)); }
chk()  { if eval "$2" >/dev/null 2>&1; then ok "$1"; else bad "$1"; fi }
chkno(){ if eval "$2" >/dev/null 2>&1; then bad "$1"; else ok "$1"; fi }
# Strip comment lines (#...) so checks assert real CODE, not the prose/docs
# that *describe* the safe behaviour (a test matched by its own explanation
# is a broken test).
nc(){ sed -E '/^[[:space:]]*#/d; s/[[:space:]]+#.*$//' "$1"; }
# has_code <pattern> <file>: extended-regex <pattern> appears in <file>'s
# non-comment lines. Deliberately NOT `nc f | grep -q p`: that form's exit
# status depends on two concurrent processes, and an early-exiting `grep -q`
# made one such check flip red on CI while passing 60/60 locally on the
# IDENTICAL commit (PR #3407, run 33090635697 vs 33090640942 — same SHA, one
# FAIL, one PASS). The command substitution here completes before grep starts,
# so there is nothing left to race. Prefer this over a pipeline in new checks.
has_code(){ grep -qE "$1" <<<"$(nc "$2")"; }
# has_code_between <start_re> <end_re> <pattern> <file>: like has_code, but
# scoped to the non-comment lines between two anchors — for asserting things
# about ONE task block rather than a whole file.
has_code_between(){
  grep -qE "$3" <<<"$(sed -n "/$1/,/$2/p" "$4" \
    | sed -E '/^[[:space:]]*#/d; s/[[:space:]]+#.*$//')"
}
# line_no <pattern> <file>: 1-based line number of the first match, or ""
# if not found. Used by assert_before() below (previously two hand-rolled
# grep+cut+head pipelines per ordering check).
line_no(){ grep -nE "$1" "$2" | head -1 | cut -d: -f1; }
# assert_before <name> <pattern_a> <pattern_b> <file>: pattern_a's first
# match must exist AND appear at an earlier line than pattern_b's first
# match, in the same file.
assert_before(){
  local name="$1" pat_a="$2" pat_b="$3" file="$4" la lb
  la="$(line_no "${pat_a}" "${file}")"
  lb="$(line_no "${pat_b}" "${file}")"
  chk "${name}" "[[ -n '${la}' && -n '${lb}' && '${la}' -lt '${lb}' ]]"
}

echo "== non-destruction =="
chkno "the button (standup.sh) never runs tofu destroy" \
  "nc infra/scripts/standup.sh | grep -E 'tofu .*destroy'"
chkno "the CI button (standup.yml) never runs tofu destroy" \
  "nc .github/workflows/standup.yml | grep -iw destroy"
for r in 'terraform/bootstrap/main.tf' 'terraform/modules/compute/main.tf' \
         'terraform/modules/object_storage/main.tf' \
         'terraform/modules/r2_offsite/main.tf' \
         'terraform/modules/cloudflare_dns/main.tf'; do
  chk "prevent_destroy present in ${r}" \
    "grep -q 'prevent_destroy = true' infra/${r}"
done

echo "== state bucket: object lock OFF =="
chkno "bootstrap state bucket has NO active object_lock" \
  "grep -nE '^[^#]*object_lock' infra/terraform/bootstrap/main.tf"

echo "== firewall =="
chk   "linode_firewall default-deny inbound"  "grep -q 'inbound_policy  = \"DROP\"' infra/terraform/modules/linode_firewall/main.tf"
chkno "no plaintext-telnet (4000) rule, edge" "grep -n '\"4000\"' infra/terraform/modules/linode_firewall/main.tf"
chk   "host nftables policy drop"             "grep -q 'policy drop' infra/ansible/roles/host_firewall/templates/nftables.conf.j2"

echo "== postgres / app hardening =="
chk   "postgres binds localhost only" "grep -q \"listen_addresses = 'localhost'\" infra/ansible/roles/postgres/templates/10-arxii.conf.j2"
chkno "pg_hba has no 'trust'"         "nc infra/ansible/roles/postgres/templates/pg_hba.conf.j2 | grep -w trust"
chk   "app runs as non-root user"     "grep -q 'User={{ app_user }}' infra/ansible/roles/app_deploy/templates/arxii.service.j2"
# Caddy runs as its own user and serves /static/* off disk from under
# /opt/arxii, so both parent dirs need the execute bit for "other" or every
# asset 403s and the frontend renders a blank page. Traversal only: the dirs
# still cannot be listed and file modes are untouched, so secret_settings.py
# (0640) and the EnvironmentFile (0600) stay unreadable to the web server.
chk   "app root is 0751 (Caddy can traverse, not list)" \
  "grep -q 'mode: \"0751\"' infra/ansible/roles/base/tasks/main.yml"
chk   "releases dir is 0751 (Caddy can traverse, not list)" \
  "grep -q 'mode: \"0751\"' infra/ansible/roles/app_deploy/tasks/main.yml"
# The tempting shortcut. Group membership would make the 0640 secret_settings.py
# readable by Caddy — SECRET_KEY, DB password, Resend key. Traversal is the
# smaller grant; never widen it to group membership.
chkno "caddy is never added to the app group" \
  "grep -rnE 'name: *caddy' infra/ansible/roles/*/tasks/main.yml | grep -iE 'group|append'"
chk   "django: DEBUG = False"         "grep -q 'DEBUG = False' infra/ansible/roles/django_hardening/templates/secret_settings.py.j2"
chk   "django: TELNET_ENABLED False"  "grep -q 'TELNET_ENABLED = False' infra/ansible/roles/django_hardening/templates/secret_settings.py.j2"
# SSL_ENABLED binds a TLS-telnet listener, and Evennia's Portal imports OpenSSL
# to do it. pyOpenSSL is NOT a base Evennia dependency (upstream parks it in the
# `extra` extra with jupyter/scipy/boto3), so it has to be declared here or the
# Portal dies on ImportError, never writes server.pid, and systemd fails the unit
# on 'protocol'. That is exactly how the 2026-08-15 standup failed.
chk   "SSL-telnet's pyOpenSSL dependency is declared" \
  "grep -qi '^ *\"pyopenssl' pyproject.toml && grep -qi '^ *\"service-identity' pyproject.toml"

# PG15+ revoked CREATE on schema public from PUBLIC, so a database-level GRANT
# ALL leaves the migration unable to create django_migrations. The schema
# grant is the fix; without it the very first migrate fails on every fresh
# cluster (Ubuntu 24.04 ships PG16).
chk   "postgres role grants CREATE on schema public (PG15+ requirement)" \
  "grep -q 'type: schema' infra/ansible/roles/postgres/tasks/main.yml && grep -q 'privs: CREATE,USAGE' infra/ansible/roles/postgres/tasks/main.yml"

echo "== first-run setup =="
chk   "base role installs uv (pinned + sha-verified)" \
  "grep -q 'sha256:{{ base_uv_sha256 }}' infra/ansible/roles/base/tasks/main.yml"
chk   "base role pins uv version + sha256"           \
  "grep -qE '^base_uv_version: ' infra/ansible/roles/base/defaults/main.yml && grep -qE '^base_uv_sha256: ' infra/ansible/roles/base/defaults/main.yml"
chk   "app_deploy runs uv sync --frozen --no-dev"    \
  "grep -q 'sync --frozen --no-dev' infra/ansible/roles/app_deploy/tasks/main.yml"
# Ubuntu 24.04 dropped the awscli package from the archive (universe included),
# so `apt-cache policy awscli` reports no candidate and the apt install fails
# outright — that is how the 2026-08-15 standup died at the backups role. The
# `aws` command appears in 11 places across the backup, offsite and restore
# paths, so it is installed once in base from Amazon's pinned bundle.
chk   "base role installs AWS CLI v2 (pinned + sha-verified)" \
  "grep -q 'awscli-exe-linux-x86_64-{{ base_awscli_version }}.zip' infra/ansible/roles/base/tasks/main.yml && grep -q 'sha256:{{ base_awscli_sha256 }}' infra/ansible/roles/base/tasks/main.yml"
chk   "base role pins AWS CLI version + sha256" \
  "grep -qE '^base_awscli_version: ' infra/ansible/roles/base/defaults/main.yml && grep -qE '^base_awscli_sha256: ' infra/ansible/roles/base/defaults/main.yml"
chkno "no role apt-installs awscli (no such package on Ubuntu 24.04)" \
  "grep -rn 'name: awscli\|\\[awscli' infra/ansible/roles/"
chk   "app_deploy runs django migrate --noinput"     \
  "grep -q 'python -m django migrate --noinput' infra/ansible/roles/app_deploy/tasks/main.yml"
chk   "app_deploy runs django collectstatic --noinput" \
  "grep -q 'python -m django collectstatic --noinput' infra/ansible/roles/app_deploy/tasks/main.yml"
# Regression guard. Every deploy-time Django command must use `python -m
# django`, never the `evennia` launcher: the launcher's check_database() both
# queries server_serverconfig at import time (fatal on a half-migrated
# database) and prompts interactively to create Account #1 (blocks with no
# tty). Either one strands a first-run standup. See the migrate task comment.
chk   "app_deploy never shells out to the evennia launcher" \
  "! grep -qE '(^|[^-])\\brun evennia ' infra/ansible/roles/app_deploy/tasks/main.yml"
chk   "app_deploy migrate runs detached (survives an SSH drop)" \
  "grep -q 'async: \"{{ app_migrate_async_timeout }}\"' infra/ansible/roles/app_deploy/tasks/main.yml"
chk   "ansible.cfg sets SSH keepalives for long silent tasks" \
  "grep -q 'ServerAliveInterval=30' infra/ansible/ansible.cfg"
# 2026-08-23: the reload must survive an SSH drop (ignore_unreachable +
# retry) AND be re-derivable on a re-run (stamp written only after the
# health check), or a run that dies on the reload leaves the Server on
# pre-deploy code with the next converge reporting green.
chk   "app_deploy reload survives an SSH drop (ignore_unreachable + retry)" \
  "grep -q 'ignore_unreachable: true' infra/ansible/roles/app_deploy/tasks/main.yml && grep -q 'Retry the reload after a reconnect' infra/ansible/roles/app_deploy/tasks/main.yml"
chk   "app_deploy stamps the reloaded SHA after a health check" \
  "grep -q 'app_reload_stamp' infra/ansible/roles/app_deploy/tasks/main.yml && grep -q 'Wait until the reloaded Server answers' infra/ansible/roles/app_deploy/tasks/main.yml"
# 2026-08-23 reload-wedge: a reload needs the running Server's cooperation
# (a dead DB connection made shutdown() raise, so the Server never stopped
# and four deploys stranded); the rescue restart needs none.
chk   "app_deploy reload falls back to a full restart on failure (wedged Server)" \
  "grep -q 'rescue:' infra/ansible/roles/app_deploy/tasks/main.yml && grep -q 'state: restarted' infra/ansible/roles/app_deploy/tasks/main.yml"
# 2026-09-14 (#3863): `evennia reload` restarts only the Server. A Portal-side
# change (the websocket keepalive of ADR-0291) rode two stand-ups through a
# reload and never loaded. The role must fingerprint Portal-loaded code and
# restart when it moved, honour the button's full_restart input, and probe the
# public websocket after a reload or restart.
chk   "app_deploy restarts (not reloads) when Portal-loaded code changed" \
  "grep -q 'app_needs_restart' infra/ansible/roles/app_deploy/tasks/main.yml && grep -q 'app_portal_fingerprint_stamp' infra/ansible/roles/app_deploy/tasks/main.yml"
chk   "standup.sh plumbs the full_restart input into app_full_restart" \
  "grep -q 'ARXII_FULL_RESTART' infra/scripts/standup.sh && grep -q '^app_full_restart:' infra/scripts/standup.sh && grep -q 'ARXII_FULL_RESTART' .github/workflows/standup.yml"
chk   "app_deploy probes the public websocket after a reload or restart" \
  "grep -q 'ws_idle_probe.py' infra/ansible/roles/app_deploy/tasks/main.yml && grep -q 'closed by peer' infra/ansible/roles/app_deploy/tasks/main.yml"
chk   "app_deploy's health-check backend == caddy's caddy_backend" \
  "[ \"\$(sed -n 's/^app_web_backend: //p' infra/ansible/roles/app_deploy/defaults/main.yml)\" = \"\$(sed -n 's/^caddy_backend: //p' infra/ansible/roles/caddy/defaults/main.yml | sed 's/ *#.*//')\" ]"
chk   "app_deploy guards superuser create with an exists-check (idempotent)" \
  "grep -q 'is_superuser=True' infra/ansible/roles/app_deploy/tasks/main.yml && grep -q \"'YES' not in\" infra/ansible/roles/app_deploy/tasks/main.yml"
chk   "secrets_vault maps ARXII_DJANGO_SUPERUSER_PASSWORD -> DJANGO_SUPERUSER_PASSWORD" \
  "grep -q 'ARXII_DJANGO_SUPERUSER_PASSWORD: DJANGO_SUPERUSER_PASSWORD' infra/ansible/roles/secrets_vault/defaults/main.yml"
chkno "no plaintext superuser password committed anywhere"               \
  "git grep -nE '^[^#]*DJANGO_SUPERUSER_PASSWORD\\s*[=:]\\s*\"[^{$]' -- ':!infra/scripts/acceptance.sh' ':!infra/ansible/group_vars/secrets.env.example'"
chk   "systemd unit uses uv run (not a bare evennia binary)" \
  "grep -q '{{ base_uv_bin }} run evennia start' infra/ansible/roles/app_deploy/templates/arxii.service.j2"
chk   "app_pidfile points at the Evennia gamedir (src/server/server.pid)" \
  "grep -q 'app_pidfile: /opt/arxii/current/src/server/server.pid' infra/ansible/roles/app_deploy/defaults/main.yml"

echo "== secrets posture (public repo) =="
chkno "no tracked *.tfstate"          "git ls-files | grep -E '\\.tfstate'"
chkno "no tracked .env"               "git ls-files | grep -E '(^|/)\\.env$'"
chkno "no ansible-vault ciphertext committed" "git grep -lE '^\\\$ANSIBLE_VAULT;1' -- ."
chkno "no --vault-password-file in real config" "grep -rn --include='*.sh' --include='*.cfg' --include='*.yml' -- 'vault[_-]password[_-]file' infra/ .github/ | grep -v 'infra/scripts/acceptance.sh' | grep -vE '#'"
chk   "secrets_vault uses lookup('env')"      "grep -q \"lookup('env'\" infra/ansible/roles/secrets_vault/tasks/main.yml"
# The app-checkout secret scan matches the venv's vendored CA bundle/TLS test
# fixtures and Evennia's own SSL-telnet cert+key on every healthy box. Those
# exclusions must stay, or the guard fails every converge and gets disabled —
# which is how a real leak eventually gets through. The SSL-telnet material is
# excluded from the scan and then positively checked, so it is never simply
# ignored.
chk   "secret scan excludes the venv and Evennia's SSL-telnet material" \
  "grep -q 'secrets_scan_exclude_venv_re' infra/ansible/roles/secrets_perms/tasks/main.yml && grep -q 'secrets_ssl_telnet_files' infra/ansible/roles/secrets_perms/tasks/main.yml"
# Split by what each file actually is. Only ssl.key is private. ssl.cert and
# ssl-public.key go to every SSL-telnet client, and both Evennia's first-start
# generation and tls_telnet_cert's sync write them 0644 — so a 0600 assertion
# on them fails the converge on a healthy box. They get an owner +
# not-group/world-writable assertion instead, which is the property that holds.
chk   "SSL-telnet PRIVATE key has its own 0600/owner assertion" \
  "grep -q 'SSL-telnet private key must be 0600' infra/ansible/roles/secrets_perms/tasks/main.yml"
chk   "SSL-telnet PUBLIC material is asserted not group/world-writable" \
  "grep -q 'SSL-telnet public material must be service-user-owned and not group/world-writable' infra/ansible/roles/secrets_perms/tasks/main.yml"
chkno "no assertion demands 0600 on the public SSL-telnet cert/public key" \
  "grep -n 'secrets_ssl_telnet_public_files' -A 12 infra/ansible/roles/secrets_perms/tasks/main.yml | grep \"mode == '0600'\""
chk   "forbidden-env guard uses REAL token names (not a dead ARXII_ guard)" \
  "grep -A4 secrets_forbidden_env infra/ansible/roles/secrets_vault/defaults/main.yml | grep -q '^[[:space:]]*- LINODE_TOKEN$'"
chkno "standup.sh never passes secrets via --extra-vars" "nc infra/scripts/standup.sh | grep -- '--extra-vars'"
chk   "gitleaks secret-scan job exists"       "grep -q 'gitleaks' .github/workflows/validate.yml"

# #2236: the end of a real deploy checks the live site. The behaviour is proven by
# tools/tests/test_standup_live_check.py; these pin what must never creep in.
assert_before "standup.sh checks the live site only after the converge" \
  '^  ansible-playbook -i' '^  check_live_site ' infra/scripts/standup.sh
chkno "smoke.sh only reads (no request body, no other method, no sudo, no mail)" \
  "nc infra/scripts/smoke.sh | sed 's/tr -d//g' | grep -nE '(^|[^A-Za-z0-9_-])(-[A-Za-z]*[XdFT]|--(request|data|form|json|upload-file)|sudo|sendmail|psql)'"

echo "== email / MTA =="
chk   "django_hardening asserts NO on-box MTA" "grep -q 'forbidden MTA' infra/ansible/roles/django_hardening/tasks/main.yml"
chkno "no role installs postfix/sendmail/exim" "grep -rn 'name: \\(postfix\\|sendmail\\|exim\\)' infra/ansible/roles/*/tasks/"

echo "== CI button shape =="
chk   "standup.yml is workflow_dispatch"      "grep -q 'workflow_dispatch' .github/workflows/standup.yml"
chk   "standup.yml uses the gated prod env"   "grep -q 'environment: prod' .github/workflows/standup.yml"
chk   "standup.yml invokes the shared script" "grep -q 'infra/scripts/standup.sh' .github/workflows/standup.yml"
# ADR-0276 recovery lever: a database the generation guard refuses has to
# migrate at an older commit first, and the button is the only way to run
# migrate on prod. Three files must agree: the workflow input, the env var
# standup.sh reads, and the group_vars line app_deploy consumes.
chk   "standup.yml exposes a deploy ref input"        "grep -q '^      ref:' .github/workflows/standup.yml"
chk   "standup.yml hands the ref to standup.sh"       "grep -q 'ARXII_APP_REF: \${{ inputs.ref }}' .github/workflows/standup.yml"
chk   "standup.sh writes app_ref into group_vars"     "grep -q '^app_ref: \"\${APP_REF}\"' infra/scripts/standup.sh"
# #6241: a folder per version strands the running Portal's pidfile (see the default's comment).
chk   "every ref deploys into the one releases/main folder" "grep -q '^app_release_dir: \"{{ app_releases_dir }}/main\"' infra/ansible/roles/app_deploy/defaults/main.yml"
chk   "standup.sh shape-checks the ref (one path segment)" "grep -q 'APP_REF.*=~' infra/scripts/standup.sh"

echo "== #2236 cross-file CONTRACT checks (regression guards) =="
# These exist because the #2236 audit found the 23 single-file grep checks
# above would have caught NONE of the real blockers — every one of them was
# a mismatch BETWEEN two files (a preflight list vs. a secrets map, a task
# order, a paired plugin+directive) that a same-file grep can't see. Each
# check below asserts one such cross-file invariant.

# (a) Every secrets_vault secrets_map key must have a standup.sh preflight
# guard, with two documented exemptions: the ARXII_BACKUP_WRITER_* pair is
# produced by tofu post-apply and handed to ansible in-memory (never
# operator-supplied, so it can't be a preflight requirement); and
# ARXII_DJANGO_SUPERUSER_USERNAME/EMAIL are non-secret with sensible
# defaults (live in Variables, not Secrets — see secrets.env.example) and
# so are never added to secrets_map at all. A secret added to the map
# without also adding it to REQUIRED_ARXII (or documenting a real
# exemption here) would silently ship with no preflight guard.
secrets_map_missing=""
# shellcheck disable=SC2013  # tokens are single-word ARXII_* names, word-split is fine
for k in $(sed -n '/^secrets_map:/,/^[^ ]/p' \
             infra/ansible/roles/secrets_vault/defaults/main.yml \
             | grep -oE 'ARXII_[A-Z0-9_]+'); do
  case "${k}" in
    ARXII_BACKUP_WRITER_ACCESS_KEY|ARXII_BACKUP_WRITER_SECRET_KEY) continue ;;
  esac
  grep -q "${k}" infra/scripts/standup.sh || secrets_map_missing="${secrets_map_missing} ${k}"
done
chk "every secrets_vault secrets_map key (less the tofu-post-apply BACKUP_WRITER pair) has a standup.sh preflight guard" \
  "[[ -z '${secrets_map_missing}' ]]"

# (a2) #2236 Phase 5: ARXII_SENTRY_DSN must be exempted from the coverage
# check above STRUCTURALLY (living in secrets_map_optional, a dict the sed
# scan above never reaches) rather than via a third hardcoded name in the
# BACKUP_WRITER case-statement exemption above. Verifies both halves: the
# entry exists in secrets_map_optional, AND it is genuinely absent from the
# secrets_map block the coverage check actually scans, AND it is absent
# from standup.sh's REQUIRED_ARXII (it is genuinely optional, not just
# undocumented).
chk "ARXII_SENTRY_DSN lives in secrets_map_optional (optional-in-prod), not secrets_map (fail-closed-required)" \
  "grep -q 'ARXII_SENTRY_DSN: SENTRY_DSN' infra/ansible/roles/secrets_vault/defaults/main.yml"
chkno "ARXII_SENTRY_DSN never appears inside the fail-closed secrets_map block" \
  "sed -n '/^secrets_map:/,/^[^ ]/p' infra/ansible/roles/secrets_vault/defaults/main.yml | grep -q ARXII_SENTRY_DSN"
chkno "ARXII_SENTRY_DSN is not in standup.sh's REQUIRED_ARXII (optional secret)" \
  "sed -n '/REQUIRED_ARXII=(/,/)/p' infra/scripts/standup.sh | grep -q ARXII_SENTRY_DSN"

# (a2b) #5751: ARXII_STAFF_NOTIFICATION_EMAILS is optional the same way, and it
# has to pass through every step from the gated Environment to settings.py. The
# template quotes optional values because app_deploy sources the file in a shell.
chk "ARXII_STAFF_NOTIFICATION_EMAILS reaches the ansible step from a secret" \
  "has_code 'ARXII_STAFF_NOTIFICATION_EMAILS: .*secrets\.ARXII_STAFF_NOTIFICATION_EMAILS' .github/workflows/standup.yml"
chk "ARXII_STAFF_NOTIFICATION_EMAILS lives in secrets_map_optional" \
  "sed -n '/^secrets_map_optional:/,/^[^ ]/p' infra/ansible/roles/secrets_vault/defaults/main.yml | grep 'ARXII_STAFF_NOTIFICATION_EMAILS: STAFF_NOTIFICATION_EMAILS'"
chkno "ARXII_STAFF_NOTIFICATION_EMAILS is not in standup.sh's REQUIRED_ARXII (optional secret)" \
  "sed -n '/REQUIRED_ARXII=(/,/)/p' infra/scripts/standup.sh | grep ARXII_STAFF_NOTIFICATION_EMAILS"
chk "arxii.env.j2 quotes the optional values" \
  "has_code 'secrets_map_optional' infra/ansible/roles/secrets_vault/templates/arxii.env.j2 && has_code 'lookup\(.env., src\) \| quote' infra/ansible/roles/secrets_vault/templates/arxii.env.j2"
chk "settings.py reads STAFF_NOTIFICATION_EMAILS from the environment" \
  "has_code 'env\(.STAFF_NOTIFICATION_EMAILS.' src/server/conf/settings.py"
# #6242: the same road for the Discord webhook.
chk "ARXII_STAFF_ALERT_DISCORD_WEBHOOK reaches settings.py from a secret" \
  "has_code 'ARXII_STAFF_ALERT_DISCORD_WEBHOOK: .*secrets\.ARXII_STAFF_ALERT_DISCORD_WEBHOOK' .github/workflows/standup.yml \
   && sed -n '/^secrets_map_optional:/,/^[^ ]/p' infra/ansible/roles/secrets_vault/defaults/main.yml | grep 'ARXII_STAFF_ALERT_DISCORD_WEBHOOK: STAFF_ALERT_DISCORD_WEBHOOK' \
   && has_code 'env\(.STAFF_ALERT_DISCORD_WEBHOOK.' src/server/conf/settings.py"

# (a3) #3153: ARXII_CONTENT_REPO_TOKEN stays structurally EXCLUDED from
# secrets_map (it's ansible-step-only, never written to the box's
# EnvironmentFile; see secrets.env.example's new category comment) — that
# half is unchanged. But per the on-demand redesign, it and ARXII_CONTENT_REPO
# are now deliberately ABSENT from standup.sh's fail-closed REQUIRED_ARXII
# preflight too: the content_repo role no longer runs on every deploy (see
# the `never`-tag check below), so requiring a valid PAT on every ordinary
# redeploy would be wrong. The role's own internal fail-closed assert (see
# roles/content_repo/tasks/main.yml) still validates these WHEN the role
# actually runs — that's unchanged and still correct, just no longer
# duplicated at the standup.sh preflight layer.
chkno "ARXII_CONTENT_REPO_TOKEN never appears inside the fail-closed secrets_map block (ansible-step-only, never on-box)" \
  "sed -n '/^secrets_map:/,/^[^ ]/p' infra/ansible/roles/secrets_vault/defaults/main.yml | grep -q ARXII_CONTENT_REPO_TOKEN"
chkno "ARXII_CONTENT_REPO_TOKEN is NOT a standup.sh preflight-required secret (on-demand role, not every-deploy)" \
  "sed -n '/REQUIRED_ARXII=(/,/)/p' infra/scripts/standup.sh | grep -q ARXII_CONTENT_REPO_TOKEN"
chkno "ARXII_CONTENT_REPO is NOT a standup.sh preflight-required var (on-demand role, not every-deploy)" \
  "sed -n '/REQUIRED_ARXII=(/,/)/p' infra/scripts/standup.sh | grep -qE '(^|[[:space:]])ARXII_CONTENT_REPO([[:space:]]|\\)|$)'"
chk "content_repo role in site.yml carries the 'never' tag (on-demand only, not every-deploy)" \
  "grep -q 'role: content_repo.*tags:.*never' infra/ansible/site.yml"

# (b) standup.sh must unset the provisioning tokens BEFORE invoking
# ansible-playbook (order-sensitive — defense-in-depth so LINODE_TOKEN /
# CLOUDFLARE_API_TOKEN can never reach the box even by accident).
assert_before "standup.sh unsets LINODE_TOKEN/CLOUDFLARE_API_TOKEN before invoking ansible-playbook" \
  '^[[:space:]]*unset LINODE_TOKEN CLOUDFLARE_API_TOKEN' '^[[:space:]]*ansible-playbook -i' \
  infra/scripts/standup.sh

# ansible.cfg only auto-loads from the process CWD (repo root in CI), so the
# SSH keepalives/ControlPersist in infra/ansible/ansible.cfg were silently
# never in effect until ANSIBLE_CONFIG was exported (2026-08-23: both reload
# attempts died at the Azure SNAT ~4-min idle timeout). Guard the export in
# BOTH converge scripts, before their ansible-playbook invocations.
assert_before "standup.sh exports ANSIBLE_CONFIG before invoking ansible-playbook" \
  '^export ANSIBLE_CONFIG=' '^[[:space:]]*ansible-playbook -i' \
  infra/scripts/standup.sh
assert_before "rehearse.sh exports ANSIBLE_CONFIG before invoking ansible-playbook" \
  '^export ANSIBLE_CONFIG=' '^[[:space:]]*ansible-playbook -i' \
  infra/scripts/rehearse.sh

# (c) The caddy DNS-01 plugin install and the Caddyfile directive that
# needs it are paired — if either half disappears the other is stale.
chk   "caddy role fetches the caddy-dns/cloudflare plugin build" \
  "grep -q 'p=github.com/caddy-dns/cloudflare' infra/ansible/roles/caddy/tasks/main.yml"
chk   "caddy role verifies the staged binary before swapping it in" \
  "grep -q 'caddy_staged_modules' infra/ansible/roles/caddy/tasks/main.yml"
chk   "Caddyfile.j2 still uses DNS-01 via cloudflare (paired with the plugin fetch above)" \
  "grep -q 'acme_dns cloudflare' infra/ansible/roles/caddy/templates/Caddyfile.j2"
# Caddyfile.j2's {env.CADDY_CF_DNS_TOKEN} is only as good as whatever puts
# that key in caddy's environment. secrets_vault renders it into the APP's
# EnvironmentFile, which the caddy user cannot read — so the role must give
# caddy its own file AND a drop-in that loads it, or DNS-01 silently gets an
# empty token (validate fails; worse, a runtime miss issues no cert).
chk   "caddy role renders caddy's own DNS-01 EnvironmentFile" \
  "grep -q 'CADDY_CF_DNS_TOKEN={{ lookup' infra/ansible/roles/caddy/tasks/main.yml"
chk   "caddy role loads that file into caddy.service via a drop-in" \
  "grep -q 'caddy.service.d' infra/ansible/roles/caddy/tasks/main.yml"
chk   "Caddyfile validate gets the DNS-01 token in its environment" \
  "grep -q 'CADDY_CF_DNS_TOKEN: ' infra/ansible/roles/caddy/tasks/main.yml"

# (c2) The hardening overlay is rendered by one role and consumed by another.
# app_deploy flips `current` LAST, so the overlay must NOT live under a
# release path: on a first converge `current` does not exist, and on later
# ones it points at the PREVIOUS release, so the release being migrated would
# never get it. Pin the two paths equal, and pin the link before migrate.
chk   "django_hardening's overlay path is not under a release/current path" \
  "sed -n 's/^dh_settings_path: //p' infra/ansible/roles/django_hardening/defaults/main.yml | grep -qv '/opt/arxii'"
chk   "dh_settings_path == app_deploy's app_secret_settings_src" \
  "[ \"\$(sed -n 's/^dh_settings_path: //p' infra/ansible/roles/django_hardening/defaults/main.yml)\" = \"\$(sed -n 's/^app_secret_settings_src: //p' infra/ansible/roles/app_deploy/defaults/main.yml)\" ]"
assert_before "app_deploy links the overlay BEFORE the migration reads it" \
  'secret_settings\.py' 'django migrate --noinput' \
  infra/ansible/roles/app_deploy/tasks/main.yml

# app_deploy clones from app_repo. A wrong value does not fail cleanly: GitHub
# 404s an unreachable repo, git prompts for credentials, and with no tty it
# blocks until the connection dies — reported as UNREACHABLE, which sends the
# operator hunting a network fault. Pin the org, and pin the prompt guard.
chk   "app_repo points at this repo's own org (Arx-Game/arxii)" \
  "grep -q '^app_repo: \"https://github.com/Arx-Game/arxii.git\"' infra/ansible/roles/app_deploy/defaults/main.yml"
chk   "the checkout disables git's credential prompt (hang -> clear error)" \
  "grep -q 'GIT_TERMINAL_PROMPT' infra/ansible/roles/app_deploy/tasks/main.yml"

# (d) nftables must never `flush ruleset` (wipes fail2ban's own table too);
# it must flush only OUR table. nc() strips comments first so the check
# asserts real code, not the explanatory comment that mentions the banned
# phrase.
chkno "nftables.conf.j2 has no 'flush ruleset'" \
  "nc infra/ansible/roles/host_firewall/templates/nftables.conf.j2 | grep -w ruleset"
chk   "nftables.conf.j2 flushes only OUR table (flush table inet ...)" \
  "nc infra/ansible/roles/host_firewall/templates/nftables.conf.j2 | grep -qE 'flush table inet\\b'"

# (e) SSH identity: base creates a login-capable admin (arxadmin) via
# authorized_key, and ssh_hardening's allowlist names that same user — not
# the nologin service account.
chk   "base role creates the arxadmin login user" \
  "grep -q 'name: arxadmin' infra/ansible/roles/base/tasks/main.yml"
chk   "base role authorizes SSH keys for arxadmin (authorized_key task)" \
  "grep -q 'ansible.posix.authorized_key' infra/ansible/roles/base/tasks/main.yml && grep -q 'user: arxadmin' infra/ansible/roles/base/tasks/main.yml"
chk   "ssh_hardening's ssh_allow_users references arxadmin (not the nologin service user)" \
  "grep -A1 '^ssh_allow_users:' infra/ansible/roles/ssh_hardening/defaults/main.yml | grep -q arxadmin"
# Gated agent-ops access (docs/operations/ops-access.md): the sudoers file
# must be visudo-validated and wildcard-free (a sudoers glob matches spaces,
# so `systemctl status arxii*` would authorize arbitrary trailing argv).
chk   "ops_access sudoers is visudo-validated" \
  "grep -q 'visudo -cf' infra/ansible/roles/ops_access/tasks/main.yml"
chkno "ops_access sudoers contains no wildcards" \
  "grep 'NOPASSWD' infra/ansible/roles/ops_access/tasks/main.yml | grep -F '*'"
chk   "ops_access clears authorized_keys when the pubkey Variable is empty (revoke path)" \
  "grep -q \"if ops_pubkey else ''\" infra/ansible/roles/ops_access/tasks/main.yml"
chk   "devcontainer firewall gates prod SSH on the ops-key mount" \
  "grep -q 'arxii-ops-key/arxii_ops' .devcontainer/init-firewall.sh && grep -q -- '--dport 22 -j REJECT' .devcontainer/init-firewall.sh"

# (e2) Game logs outside the release tree (#3599): LOG_DIR is env-driven and
# points at /var/log/arxii in prod; the dir is created by app_deploy BEFORE
# the first Django command (settings.py makedirs on import as the service
# user, which cannot create it under /var/log); pruned by systemd-tmpfiles
# (Evennia rotates but never prunes, so logrotate would double-rotate);
# settings.py recomputes all four Evennia file paths from LOG_DIR.
chk   "arxii.env.j2 sets LOG_DIR from app_log_dir" \
  "has_code '^LOG_DIR=\{\{ app_log_dir \}\}' infra/ansible/roles/secrets_vault/templates/arxii.env.j2"
chk   "app_deploy defaults app_log_dir to /var/log/arxii" \
  "has_code '^app_log_dir: /var/log/arxii' infra/ansible/roles/app_deploy/defaults/main.yml"
chk   "app_deploy creates the log dir with the adm group (arxops reads via adm)" \
  "has_code_between 'name: Ensure the game log dir exists' 'name: Ensure releases dir exists' 'group: adm' infra/ansible/roles/app_deploy/tasks/main.yml"
assert_before "app_deploy creates the log dir BEFORE the first Django command" \
  'name: Ensure the game log dir exists' 'name: Check whether this release has migrations to apply' \
  infra/ansible/roles/app_deploy/tasks/main.yml
chk   "app_deploy installs a tmpfiles.d age rule for the log dir" \
  "has_code 'tmpfiles.d/arxii-logs.conf' infra/ansible/roles/app_deploy/tasks/main.yml && has_code 'app_log_retention_days' infra/ansible/roles/app_deploy/tasks/main.yml"
chk   "app_deploy sets a default ACL on the log dir (twistd umask 0077 makes rotated files 0600)" \
  "has_code_between 'name: Default ACL so twistd' 'name: Install the tmpfiles.d rule' 'default: true' infra/ansible/roles/app_deploy/tasks/main.yml && has_code_between 'name: Default ACL so twistd' 'name: Install the tmpfiles.d rule' 'entity: adm' infra/ansible/roles/app_deploy/tasks/main.yml"
chk   "settings.py recomputes all four Evennia log-file paths from LOG_DIR" \
  "has_code '^SERVER_LOG_FILE = ' src/server/conf/settings.py && has_code '^PORTAL_LOG_FILE = ' src/server/conf/settings.py && has_code '^HTTP_LOG_FILE = ' src/server/conf/settings.py && has_code '^LOCKWARNING_LOG_FILE = ' src/server/conf/settings.py"

# (f) The first-run superuser PASSWORD (unlike username/email) is a real
# secret with no safe default — it must be preflight-required.
chk   "ARXII_DJANGO_SUPERUSER_PASSWORD is a standup.sh preflight-required secret" \
  "sed -n '/REQUIRED_ARXII=(/,/)/p' infra/scripts/standup.sh | grep -q ARXII_DJANGO_SUPERUSER_PASSWORD"

# (g) app_deploy must flip `current` AFTER uv sync/migrate/collectstatic —
# never before, or a mid-deploy failure leaves `current` pointing at a
# half-prepared release.
assert_before "app_deploy flips the current symlink AFTER uv sync/migrate/collectstatic" \
  'name: Build the project venv from uv.lock' 'name: Atomically point' \
  infra/ansible/roles/app_deploy/tasks/main.yml

# (h) Backups: PGPASSWORD must be exported (pg_hba requires scram, not
# trust, even on 127.0.0.1) and both the backup + offsite units must carry
# OnFailure= alerting (a failed backup that fails silently is worse than no
# backup — you find out at restore time).
chk   "arxii-backup.sh.j2 exports PGPASSWORD" \
  "grep -q 'export PGPASSWORD=' infra/ansible/roles/backups/templates/arxii-backup.sh.j2"
chk   "arxii-backup.service carries OnFailure= alerting" \
  "grep -q 'OnFailure=arxii-alert-failure@%n.service' infra/ansible/roles/backups/tasks/main.yml"
chk   "arxii-offsite.service carries OnFailure= alerting" \
  "grep -q 'OnFailure=arxii-alert-failure@%n.service' infra/ansible/roles/offsite_replication/tasks/main.yml"

# (i) restore.sh supports a real drop/recreate restore with a remote
# target; restore-rehearsal.sh must run it ON the ephemeral stage box over
# SSH, never against the operator's own local machine (the original bug
# this rework fixed).
chk   "restore.sh supports RESTORE_TARGET_HOST and drops/recreates the DB before restoring" \
  "grep -q 'RESTORE_TARGET_HOST' infra/scripts/restore.sh && grep -q 'dropdb' infra/scripts/restore.sh"
chk   "restore-rehearsal.sh runs restore.sh remotely on the stage box via ssh (ssh_stage marker), not locally" \
  "grep -qE 'ssh_stage \"set -a;.*bash /root/restore\.sh' infra/scripts/restore-rehearsal.sh"
chkno "restore-rehearsal.sh never reintroduces the split 'ssh_stage bash -c' argv shape (ssh flattens multi-arg remote commands with un-requoted spaces, so sourcing rehearsal.env under set -a in the outer shell never reaches restore.sh as a child process — see the fix comment above the ssh_stage call)" \
  "grep -q 'ssh_stage bash -c' infra/scripts/restore-rehearsal.sh"
# Every mention of restore-rehearsal.sh's OWN local copy of restore.sh
# (SCRIPT_DIR}/restore.sh) must be the scp_stage line that ships it to the
# stage box — never a bare local bash-exec of that same path. Direct
# disallowed-shape check: any line mentioning the path that is NOT also a
# scp_stage line is the bug (previously a count-comparison between two
# separate greps, which passes vacuously if BOTH counts are zero).
chkno "restore-rehearsal.sh's only local reference to restore.sh is the scp_stage copy (never exec'd against the invoking machine)" \
  "grep -n 'SCRIPT_DIR}/restore.sh' infra/scripts/restore-rehearsal.sh | grep -v scp_stage"

# (j) standup.sh generates the group_vars the fail-closed asserts below
# depend on; host_firewall and django_hardening both refuse to converge on
# an empty (ungenerated) config rather than silently opening/allowing
# everything.
chk   "standup.sh generates group_vars/arxii_prod.yml from tofu output" \
  "grep -q 'Generating inventory + group_vars from tofu output' infra/scripts/standup.sh"
chk   "host_firewall fails closed on empty allow-lists" \
  "grep -q 'Fail-closed' infra/ansible/roles/host_firewall/tasks/main.yml && grep -q 'length > 0' infra/ansible/roles/host_firewall/tasks/main.yml"
chk   "django_hardening fails closed on empty ALLOWED_HOSTS" \
  "grep -q 'dh_allowed_hosts | length > 0' infra/ansible/roles/django_hardening/tasks/main.yml"

# (k) #2236 F1 regression guard: settings.py's guarded prod-overlay import
# and secrets_vault's EnvironmentFile rendering of the env vars settings.py
# actually reads must both be present. This exact mismatch (an overlay
# nothing ever imported; an EnvironmentFile providing names settings.py
# never read — DJANGO_SECRET_KEY/CLOUDINARY_URL vs. the SECRET_KEY/
# CLOUDINARY_CLOUD_NAME+API_KEY+API_SECRET settings.py's env() calls
# actually use) was the #2236 review's headline finding.
chk   "settings.py guards the prod secret_settings overlay import" \
  "grep -q 'import server.conf.secret_settings' src/server/conf/settings.py && grep -B1 'import server.conf.secret_settings' src/server/conf/settings.py | grep -q 'contextlib.suppress(ImportError)'"
chk   "secrets_vault's EnvironmentFile renders SECRET_KEY and DATABASE_URL (settings.py's actual env-read contract)" \
  "grep -q 'ARXII_DJANGO_SECRET_KEY: SECRET_KEY' infra/ansible/roles/secrets_vault/defaults/main.yml && grep -q '^DATABASE_URL=' infra/ansible/roles/secrets_vault/templates/arxii.env.j2"
chk   "secrets_vault renders MFA_SECRETS_KEY (settings.py's required 2FA key, #3591)" \
  "grep -q 'ARXII_MFA_SECRETS_KEY: MFA_SECRETS_KEY' infra/ansible/roles/secrets_vault/defaults/main.yml && grep -q 'ARXII_MFA_SECRETS_KEY' infra/scripts/standup.sh"

echo "== #2236 Phase 3 P1 (dress rehearsal) =="
# (a) rehearse.sh must NEVER touch the prod terraform root — grep its own
# STAGE_DIR wiring rather than trusting a comment.
chk   "rehearse.sh's STAGE_DIR resolves under terraform/ephemeral-stage" \
  "grep -q 'terraform/ephemeral-stage' infra/scripts/rehearse.sh"
chkno "rehearse.sh never references terraform/prod in real code (comments-only mentions are fine)" \
  "nc infra/scripts/rehearse.sh | grep -n 'terraform/prod'"
chkno "rehearse.sh never runs tofu against a bare/unscoped -chdir (only \${STAGE_DIR})" \
  "nc infra/scripts/rehearse.sh | grep -E 'tofu -chdir=\"\\\$\\{(TF_DIR|INFRA_DIR)\\}' "

# (b) secrets_vault: vault_allow_empty is a fail-closed escape hatch, refused
# outside rehearsal_mode — the exact pairing that keeps prod's posture
# unweakenable by a stray/copy-pasted group_var.
chk   "secrets_vault refuses vault_allow_empty unless rehearsal_mode" \
  "grep -q 'vault_allow_empty | length == 0) or rehearsal_mode' infra/ansible/roles/secrets_vault/tasks/main.yml"
chk   "secrets_vault's vault_allow_empty/rehearsal_mode both default false/empty (prod-safe out of the box)" \
  "grep -q '^rehearsal_mode: false' infra/ansible/roles/secrets_vault/defaults/main.yml && grep -q '^vault_allow_empty: \\[\\]' infra/ansible/roles/secrets_vault/defaults/main.yml"

# (c) validate.yml's caddy job must loop ALL Caddyfile* templates, not just
# the first match (the #2236 review's actual finding: Caddyfile.rehearsal.j2
# would otherwise silently never be checked).
chkno "validate.yml's caddy job no longer uses '-print -quit' (first-match-only)" \
  "grep -n \"iname 'Caddyfile\\*' -print -quit\" .github/workflows/validate.yml"
chk   "validate.yml's caddy job iterates over all found Caddyfile* templates" \
  "grep -q 'for cf in \"\${cfs\[@\]}\"' .github/workflows/validate.yml"
chkno "validate.yml's caddy job no longer dispatches stock-vs-plugin by filename ('*rehearsal*' substring — same bug-class as -print -quit above)" \
  "grep -n '\\*rehearsal\\*)' .github/workflows/validate.yml"
chk   "validate.yml's caddy job dispatches stock-vs-plugin by template CONTENT (the acme_dns directive), not filename" \
  "nc .github/workflows/validate.yml | grep -q \"grep -q 'acme_dns'\""

# (d) both Caddyfile templates must carry the same site shape (ws + static
# routes) — the "EDIT BOTH" contract enforced by grep, not just a comment.
for cf in infra/ansible/roles/caddy/templates/Caddyfile.j2 \
          infra/ansible/roles/caddy/templates/Caddyfile.rehearsal.j2; do
  chk "${cf} carries the @ws websocket route"     "grep -q '@ws path /ws/\\*' ${cf}"
  chk "${cf} carries the /static/* handle_path route" "grep -q 'handle_path /static/\\*' ${cf}"
  chk "${cf} references caddy_backend/caddy_ws_backend/caddy_static_root" \
    "grep -q 'caddy_backend' ${cf} && grep -q 'caddy_ws_backend' ${cf} && grep -q 'caddy_static_root' ${cf}"
  # #4004: hashed assets from the Vite output first, immutable; a miss is
  # never cached (a cached deploy-window 404 blanked the page for 4 hours).
  chk "${cf} serves /static/dist/* from caddy_frontend_static_root first" \
    "grep -q 'caddy_frontend_static_root' ${cf}"
  chk "${cf} marks hashed /static/dist/assets/* immutable" \
    "grep -q 'header @hashed Cache-Control \"public, max-age=31536000, immutable\"' ${cf}"
  chk "${cf} sends no-store on a /static/* miss" \
    "grep -q 'header Cache-Control \"no-store\"' ${cf}"
done
chk   "Cloudflare respects origin cache headers (browser_cache_ttl = 0, #4004)" \
  "grep -qE '^\\s*browser_cache_ttl\\s*=\\s*0\\b' infra/terraform/modules/cloudflare_zone_security/main.tf"
chk   "Caddyfile.rehearsal.j2 uses local_certs (no DNS-01, no Cloudflare cred)" \
  "grep -q 'local_certs' infra/ansible/roles/caddy/templates/Caddyfile.rehearsal.j2"
chkno "Caddyfile.rehearsal.j2 never uses acme_dns (would need a credential rehearsal doesn't have)" \
  "grep -n 'acme_dns' infra/ansible/roles/caddy/templates/Caddyfile.rehearsal.j2"

# (e) caddy role: rehearsal must skip the DNS-01 plugin install (a
# guaranteed failure without a Cloudflare credential) and select the
# rehearsal template by caddy_rehearsal_mode.
chk   "caddy role skips the DNS-01 plugin steps when caddy_rehearsal_mode" \
  "grep -q 'not caddy_rehearsal_mode' infra/ansible/roles/caddy/tasks/main.yml"
chk   "caddy role selects Caddyfile.rehearsal.j2 via caddy_rehearsal_mode" \
  "grep -q \"Caddyfile.rehearsal.j2' if caddy_rehearsal_mode\" infra/ansible/roles/caddy/tasks/main.yml"

# (f) offsite_replication must be skippable (R2 is prod-adjacent; the
# isolated ephemeral-stage root has no such credential).
chk   "site.yml gates offsite_replication on offsite_enabled" \
  "grep -q 'role: offsite_replication, when: offsite_enabled' infra/ansible/site.yml"
chk   "offsite_replication defaults to enabled (prod: standup.sh never sets offsite_enabled)" \
  "grep -q '^offsite_enabled: true' infra/ansible/roles/offsite_replication/defaults/main.yml"

# (g) ephemeral terraform modules must NEVER carry prevent_destroy — the
# whole reason they exist separately from the prod modules (verified
# empirically during #2236 Phase 3 P1: prevent_destroy blocks `tofu destroy`
# regardless of which root/state calls the module, not just "prod usage").
for m in infra/terraform/modules/compute_ephemeral/main.tf \
         infra/terraform/modules/object_storage_ephemeral/main.tf; do
  chkno "${m} carries no real prevent_destroy (comments-only mentions are fine)" \
    "nc ${m} | grep -n 'prevent_destroy'"
done
chk   "ephemeral-stage/main.tf uses compute_ephemeral, not the prod compute module" \
  "grep -q 'source              = \"../modules/compute_ephemeral\"' infra/terraform/ephemeral-stage/main.tf"
chkno "ephemeral-stage/main.tf never sources the prod compute module" \
  "grep -n 'source *= *\"../modules/compute\"' infra/terraform/ephemeral-stage/main.tf"

# (h) rehearse.sh must ALWAYS attempt teardown via a trap (not a
# best-effort tail call that a mid-script `exit` could skip).
chk   "rehearse.sh registers the teardown trap before provisioning" \
  "grep -q 'trap teardown EXIT' infra/scripts/rehearse.sh"
assert_before "rehearse.sh's teardown trap is registered BEFORE the first tofu apply" \
  'trap teardown EXIT' 'tofu -chdir=.*STAGE_DIR.*apply' infra/scripts/rehearse.sh

# (i) rehearse.sh must generate its OWN throwaway secrets, never accept an
# operator-supplied one (the entire point of an unattended rehearsal box).
chk   "rehearse.sh generates PG/Django/superuser secrets via openssl rand (never operator env)" \
  "grep -q 'pg_password=\"\$(openssl rand -hex' infra/scripts/rehearse.sh && grep -q 'django_secret_key=\"\$(openssl rand -hex' infra/scripts/rehearse.sh && grep -q 'superuser_password=\"\$(openssl rand -hex' infra/scripts/rehearse.sh"

# (i2) #2236 review: rehearse.sh single-sources the TLS-telnet port into its
# generated group_vars (hostfw_tls_telnet_port/dh_tls_telnet_port) rather
# than relying on the role defaults happening to still match rehearse.sh's
# own TLS_TELNET_PORT constant. Extract the numeric default from all three
# sources and assert they agree — silent drift here would mean smoke.sh's
# TLS-telnet check probes a port host_firewall never actually opened.
hostfw_default_port="$(grep -oE '^hostfw_tls_telnet_port: [0-9]+' infra/ansible/roles/host_firewall/defaults/main.yml | grep -oE '[0-9]+')"
dh_default_port="$(grep -oE '^dh_tls_telnet_port: [0-9]+' infra/ansible/roles/django_hardening/defaults/main.yml | grep -oE '[0-9]+')"
rehearse_const_port="$(grep -oE 'readonly TLS_TELNET_PORT=[0-9]+' infra/scripts/rehearse.sh | grep -oE '[0-9]+')"
chk "hostfw_tls_telnet_port default, dh_tls_telnet_port default, and rehearse.sh's TLS_TELNET_PORT constant all agree" \
  "[[ -n '${hostfw_default_port}' && '${hostfw_default_port}' == '${dh_default_port}' && '${dh_default_port}' == '${rehearse_const_port}' ]]"
chk "rehearse.sh emits hostfw_tls_telnet_port into its generated group_vars (single-sourcing the port, not just trusting role defaults to match)" \
  "grep -q 'hostfw_tls_telnet_port: \${TLS_TELNET_PORT}' infra/scripts/rehearse.sh"
chk "rehearse.sh emits dh_tls_telnet_port into its generated group_vars" \
  "grep -q 'dh_tls_telnet_port: \${TLS_TELNET_PORT}' infra/scripts/rehearse.sh"

# (j) rehearse.yml workflow shape (mirrors standup.yml's CI button checks).
chk   "rehearse.yml is workflow_dispatch"      "grep -q 'workflow_dispatch' .github/workflows/rehearse.yml"
chk   "rehearse.yml uses the gated stage env"  "grep -q 'environment: stage' .github/workflows/rehearse.yml"
chk   "rehearse.yml invokes the shared script" "grep -q 'infra/scripts/rehearse.sh' .github/workflows/rehearse.yml"
chk   "rehearse.yml sets a concurrency group"  "grep -q 'group: arxii-rehearse' .github/workflows/rehearse.yml"

echo "== #2236 Phase 4 (pull-prod + media mirror) =="
# (a) pull_prod_db.sh: read-only dev tool, hard confirmation gate, and
# EXACTLY one 's3 cp' call whose direction is s3:// -> local tmp (a download)
# — never an upload/write path back to the bucket (the dev_reader key is
# read-only anyway, but the script itself must never even attempt a write).
chk   "pull_prod_db.sh refuses without --i-understand-this-overwrites-local" \
  "grep -q -- '--i-understand-this-overwrites-local' infra/scripts/pull_prod_db.sh"
chk   "pull_prod_db.sh's only 's3 cp' downloads (source s3://, dest local tmp)" \
  "grep -q 's3 cp \"s3://\${BACKUPS_BUCKET}/db/\${latest}\" \"\${tmp}/dump.sql.gz\"' infra/scripts/pull_prod_db.sh"
chk   "pull_prod_db.sh has exactly one 's3 cp' call (no upload path)" \
  "[[ \$(grep -c 's3 cp' infra/scripts/pull_prod_db.sh) -eq 1 ]]"
chkno "pull_prod_db.sh never calls a delete/rm S3 operation" \
  "grep -inE 's3 rm|delete-object' infra/scripts/pull_prod_db.sh"

# (b) justfile's pull-prod recipe gates on confirm=yes and passes the real
# flag through — a bare `just pull-prod` must not silently overwrite.
chk   "justfile's pull-prod recipe defaults confirm to \"no\"" \
  "grep -q 'pull-prod confirm=\"no\"' justfile"
chk   "justfile's pull-prod recipe passes --i-understand-this-overwrites-local only on confirm=yes" \
  "grep -q -- '--i-understand-this-overwrites-local' justfile"

# (c) the media mirror is a BACKUP, never a sync: no delete/rm S3 call
# anywhere in the script, by construction (this is the whole point — a
# Cloudinary-side delete must never propagate to the R2 copy).
chkno "arxii-media-mirror.py.j2 never calls a delete/rm S3 operation" \
  "grep -inE 's3 rm|delete-object|delete_resources|s3api delete' infra/ansible/roles/offsite_replication/templates/arxii-media-mirror.py.j2"

# (d) the weekly timer + service exist in offsite_replication (same role/
# bucket/credential as the DB offsite job — see meta/main.yml + defaults).
chk   "offsite_replication installs arxii-media-mirror.service" \
  "grep -q 'arxii-media-mirror.service' infra/ansible/roles/offsite_replication/tasks/main.yml"
chk   "offsite_replication installs + enables arxii-media-mirror.timer" \
  "grep -q 'arxii-media-mirror.timer' infra/ansible/roles/offsite_replication/tasks/main.yml && grep -q 'name: arxii-media-mirror.timer' infra/ansible/roles/offsite_replication/tasks/main.yml"
chk   "arxii-media-mirror.service carries OnFailure= alerting (same convention as backup/offsite)" \
  "awk '/dest: \\/etc\\/systemd\\/system\\/arxii-media-mirror.service/,/notify: Reload systemd/' infra/ansible/roles/offsite_replication/tasks/main.yml | grep -q 'OnFailure=arxii-alert-failure@%n.service'"

# (e) the heartbeat watch list picks up the new unit — a failed media-mirror
# run must surface the same way a failed backup/offsite run does.
chk   "offbox_alerting heartbeat watches arxii-media-mirror.service" \
  "grep -q 'arxii-media-mirror.service' infra/ansible/roles/offbox_alerting/templates/arxii-heartbeat.sh.j2"

echo "== #3152 backup retention: nothing expires the only copy =="
# The lifecycle rules are the ONLY thing that deletes a dump. These checks pin
# the shape that keeps the monthly/ archive and the rest of the bucket out of
# their reach. The switches govern db/ and weekly/. recent/ (#2236) always has its
# rule, or the extra dumps of a day would be kept forever.
RET_TF=infra/terraform/modules/object_storage
RET_PLANNER=infra/ansible/roles/backups/files/arxii_backup_retention.py
RET_R2=infra/r2/backup-lifecycle.json
chk   "Linode retention rules only accept the prefixes db/, recent/ and weekly/" \
  "grep -qF 'contains([\"db/\", \"recent/\", \"weekly/\"], r.prefix)' ${RET_TF}/variables.tf"
chk   "Linode retention rule defaults name exactly db/, recent/ and weekly/" \
  "[[ \"\$(nc ${RET_TF}/variables.tf | grep -oE 'prefix = \"[^\"]*\"' | sort | tr '\n' ' ')\" == 'prefix = \"db/\" prefix = \"recent/\" prefix = \"weekly/\" ' ]]"
chkno "no expiry rule anywhere names monthly/" \
  "nc ${RET_TF}/variables.tf | grep -E 'prefix *= *\"monthly' || jq -e '[.rules[].conditions.prefix | select(startswith(\"monthly\"))] | length > 0' ${RET_R2}"
chk   "the backups bucket keeps versioning on (lifecycle rules live only beside it)" \
  "has_code 'versioning = true' ${RET_TF}/main.tf"
chk   "old versions of an expired dump stay recoverable for at least 30 days" \
  "grep -qF 'var.retention_noncurrent_days >= 30' ${RET_TF}/variables.tf"
# The switches themselves are flipped by a one-line PR, so their values are
# not pinned here; what is pinned is that each one gates its rules.
# modules/object_storage/tests/retention.tftest.hcl evaluates the Linode rule in
# CI's terraform job; tools/tests/test_r2_backup_lifecycle.py runs the R2 script.
chk   "Linode: recent/ always has its expiry rule, db/ and weekly/ only with the switch on" \
  "has_code 'if var.retention_expiry_enabled \|\| rule.prefix == \"recent/\"' ${RET_TF}/main.tf"
r2_wanted_deletes() { # <switch>: the prefixes a deploy wants R2 to delete from
  bash infra/scripts/r2_backup_lifecycle.sh --wanted "$1" \
    | jq -r '[.[] | select(has("deleteObjectsTransition")) | .conditions.prefix] | sort | join(" ")'
}
chk   "R2: with the switch off (also the emergency stop) the one delete rule is for recent/" \
  "[[ \"\$(r2_wanted_deletes false)\" == 'recent/' ]]"
chk   "R2: with the switch on there are three delete rules, for db/, recent/ and weekly/" \
  "[[ \"\$(r2_wanted_deletes true)\" == 'db/ recent/ weekly/' ]]"
chk   "the offsite and backup jobs report recent/ dumps that outlived their rule" \
  "[[ \$(nc ${RET_PLANNER} | grep -cE 'problems \+= overdue_recent_problems\(') -eq 2 ]]"
chk   "R2 is sent jq's re-encoding of what was validated, never the raw file" \
  "has_code 'cf_api PUT \"\\\$\\{url\\}\" <\\(jq -c' infra/scripts/r2_backup_lifecycle.sh && \
   ! has_code 'cf_api PUT .*RULES_FILE' infra/scripts/r2_backup_lifecycle.sh"
# main.tf is what the provider actually sends. A missing prefix there means the
# whole bucket (monthly/ and arx1/ included), so its one rule block is pinned.
chk   "the Linode rule takes its prefix from the validated variable" \
  "has_code 'prefix += lifecycle_rule.value.prefix' ${RET_TF}/main.tf"
chk   "the backups bucket has exactly one lifecycle_rule block (the gated dynamic one)" \
  "[[ \$(nc ${RET_TF}/main.tf | grep -cE 'lifecycle_rule\"? *\\{|lifecycle_rule\" *\\{') -eq 1 ]]"
chkno "no literal prefix is written in the object storage module" \
  "nc ${RET_TF}/main.tf | grep -E 'prefix *= *\"'"
chk   "the R2 rules file passes its own validator (db/ and weekly/ 14 days or more, recent/ 3 days or more)" \
  "bash infra/scripts/r2_backup_lifecycle.sh --validate-only"
chk   "the R2 rules file keeps the default multipart-abort rule (a PUT replaces every rule)" \
  "jq -e '[.rules[] | select(.conditions.prefix == \"\" and has(\"abortMultipartUploadsTransition\"))] | length == 1' ${RET_R2}"
chkno "the copy planner never deletes or removes an object" \
  "grep -inE 's3 rm|s3 mv|delete-object|s3api delete|delete_object|\"rm\"|\"mv\"' ${RET_PLANNER}"
chk   "the copy planner never overwrites an existing key (it reports a mismatch instead)" \
  "grep -q 'not overwriting it' ${RET_PLANNER}"
chk   "the backup runs the planner only after the dump and its latest link" \
  "[[ \$(line_no 'arxii-backup-retention sync' infra/ansible/roles/backups/templates/arxii-backup.sh.j2) -gt \
      \$(line_no 'latest.sql.gz' infra/ansible/roles/backups/templates/arxii-backup.sh.j2) ]]"
chk   "the offsite job runs the planner only after its copy to R2" \
  "[[ \$(line_no 'arxii-backup-retention sync' infra/ansible/roles/offsite_replication/templates/arxii-offsite.sh.j2) -gt \
      \$(line_no 's3 cp \"\\\$real\"' infra/ansible/roles/offsite_replication/templates/arxii-offsite.sh.j2) ]]"
# #2236: four dumps a day, with the kept copies unchanged. The planner's tests
# (tools/tests/test_backup_retention.py) prove the counts; these pin the wiring.
BACKUP_SH=infra/ansible/roles/backups/templates/arxii-backup.sh.j2
OFFSITE_SH=infra/ansible/roles/offsite_replication/templates/arxii-offsite.sh.j2
chk   "both jobs ask the planner where a dump goes before they upload it" \
  "( for f in ${BACKUP_SH} ${OFFSITE_SH}; do \
     p=\$(line_no 'arxii-backup-retention place' \"\$f\"); u=\$(line_no '^ *s3 cp ' \"\$f\"); \
     [[ -n \"\$p\" && -n \"\$u\" && \$p -lt \$u ]] || exit 1; done )"
chk   "both jobs upload to the place the planner named" \
  "has_code 's3 cp .* \"s3://\{\{ backups_bucket \}\}/\\\$\{prefix\}arxii-' ${BACKUP_SH} && \
   has_code 's3 cp .* \"s3://\{\{ offsite_r2_bucket \}\}/\\\$\{prefix\}\\\$\{file\}\"' ${OFFSITE_SH}"
backup_minute="$(sed -nE 's/^backups_window: "[0-9,]+:([0-9]+)".*/\1/p' infra/ansible/roles/backups/defaults/main.yml)"
offsite_minute="$(sed -nE 's/^offsite_window: "[0-9,]+:([0-9]+)".*/\1/p' infra/ansible/roles/offsite_replication/defaults/main.yml)"
backup_hours="$(sed -nE 's/^backups_window: "([0-9,]+):[0-9]+".*/\1/p' infra/ansible/roles/backups/defaults/main.yml)"
offsite_hours="$(sed -nE 's/^offsite_window: "([0-9,]+):[0-9]+".*/\1/p' infra/ansible/roles/offsite_replication/defaults/main.yml)"
chk   "there are four dumps a day and the offsite copy follows each one" \
  "[[ 10#${backup_minute:-99} -lt 10#${offsite_minute:-0} && '${backup_hours}' == '${offsite_hours}' && \$(tr ',' '\n' <<<'${backup_hours}' | grep -c .) -eq 4 ]]"
chk   "the heartbeat's age limit equals the planner's, and allows one missed dump and no more" \
  "h=\$(sed -nE 's/^offbox_backup_stamp_max_age_hours: ([0-9]+)\$/\1/p' infra/ansible/roles/offbox_alerting/defaults/main.yml); \
   p=\$(sed -nE 's/^MAX_NEWEST_AGE_HOURS = ([0-9]+)\$/\1/p' ${RET_PLANNER}); \
   [[ -n \"\$h\" && \"\$h\" == \"\$p\" && \$h -gt 6 && \$h -lt 12 ]]"
chk   "Linode and R2 expire the same prefixes after the same number of days" \
  "[[ \"\$(nc ${RET_TF}/variables.tf | sed -nE 's/.*prefix = \"([^\"]+)\", days = ([0-9]+).*/\1 \2/p' | sort)\" == \
      \"\$(jq -r '.rules[] | select(has(\"deleteObjectsTransition\")) | \"\(.conditions.prefix) \(.deleteObjectsTransition.condition.maxAge / 86400)\"' ${RET_R2} | sort)\" ]]"
chk   "restore.sh looks for the newest dump under both db/ and recent/" \
  "has_code 'for prefix in db/ recent/' infra/scripts/restore.sh"
chk   "the heartbeat alerts on a stale dump stamp and a stale retention stamp, in both jobs" \
  "( for st in backup-ok backup-retention-ok offsite-ok offsite-retention-ok; do \
     grep -q \"service:\${st}\\\"\" infra/ansible/roles/offbox_alerting/templates/arxii-heartbeat.sh.j2 || exit 1; done )"
chk   "both jobs bound the planner with timeout and record the dump before running it" \
  "( for f in infra/ansible/roles/backups/templates/arxii-backup.sh.j2 \
            infra/ansible/roles/offsite_replication/templates/arxii-offsite.sh.j2; do \
     has_code 'if timeout [0-9]+h /usr/local/sbin/arxii-backup-retention sync' \"\$f\" || exit 1; \
     d=\$(line_no '[-]ok\"\$' \"\$f\"); r=\$(line_no 'arxii-backup-retention sync' \"\$f\"); \
     [[ -n \"\$d\" && -n \"\$r\" && \$d -lt \$r ]] || exit 1; done )"
chk   "standup.sh applies R2 rules before it drops the Cloudflare token" \
  "[[ \$(line_no 'r2_backup_lifecycle.sh\" ' infra/scripts/standup.sh) -lt \
      \$(grep -nE '^ *unset .*CLOUDFLARE_API_TOKEN' infra/scripts/standup.sh | head -1 | cut -d: -f1) ]]"
chk   "standup.sh refuses when the backups bucket is the Terraform state bucket" \
  "grep -q 'TF_STATE_BUCKET}\" != \"\${backups_label}' infra/scripts/standup.sh && \
   [[ \$(line_no 'TF_STATE_BUCKET}\" != ' infra/scripts/standup.sh) -lt \$(line_no '^main\\(\\)' infra/scripts/standup.sh) ]]"

echo "== #3200 memory observability =="
# The game slice carries the MemoryMax cap, so a leak is contained but SILENT:
# the kernel kills inside the slice, the watchdog restarts the service, and the
# restart clears the idmapper cache. These checks keep the two signals that
# survive that restart wired up.
chk   "base still caps the game slice (the heartbeat's percentage is meaningless without it)" \
  "grep -q 'MemoryMax={{ base_game_memory_max }}' infra/ansible/roles/base/tasks/main.yml"
chk   "heartbeat alerts on the slice's cumulative oom_kill counter" \
  "grep -q 'oom_kill' infra/ansible/roles/offbox_alerting/templates/arxii-heartbeat.sh.j2"
# anon, NOT memory.current: page cache is reclaimable and would page us for a
# healthy kernel. Measured on prod 2026-08-16: current 447MB vs anon 286MB.
chk   "heartbeat's early warning reads anon, not memory.current" \
  "grep -q 'anon' infra/ansible/roles/offbox_alerting/templates/arxii-heartbeat.sh.j2"
chkno "heartbeat never thresholds on the reclaimable memory.current figure" \
  "nc infra/ansible/roles/offbox_alerting/templates/arxii-heartbeat.sh.j2 | grep -nE 'memory\.current'"
chk   "the idmapper ceiling is set explicitly, not inherited from Evennia" \
  "grep -q 'IDMAPPER_CACHE_MAXSIZE' src/server/conf/settings.py"
chk   "a periodic task logs idmapper cache size (the trend survives a restart)" \
  "grep -q 'ops.memory_snapshot' src/world/game_clock/tasks.py"

echo "== #2236 Phase 5 (real Sentry wiring) =="
# The dependency declaration and the guarded init call are paired — either
# half missing without the other is a real bug (a declared-but-never-
# initialized dep, or an init call that would ImportError with no
# dependency declared).
chk   "pyproject.toml declares sentry-sdk" \
  "grep -q 'sentry-sdk' pyproject.toml"
chk   "settings.py guards sentry_sdk.init() behind a non-empty SENTRY_DSN" \
  "grep -q 'if SENTRY_DSN:' src/server/conf/settings.py && grep -q 'sentry_sdk.init(' src/server/conf/settings.py"
chk   "settings.py disables Sentry PII capture (send_default_pii=False)" \
  "grep -q 'send_default_pii=False' src/server/conf/settings.py"
# server_name is sentry_sdk's socket.gethostname() fallback. An unnamed box
# reports every event as "localhost", which is useless attribution the moment
# there is more than one host — so base must name it, and must write the
# /etc/hosts mapping first or sudo warns for the rest of the converge.
chk   "base names the box (sentry_sdk's server_name is socket.gethostname())" \
  "has_code 'ansible.builtin.hostname' infra/ansible/roles/base/tasks/main.yml && has_code 'base_hostname' infra/ansible/roles/base/defaults/main.yml"
assert_before "base maps the hostname in /etc/hosts BEFORE renaming the host" \
  'name: Map the hostname in /etc/hosts' 'name: Set the box hostname' \
  infra/ansible/roles/base/tasks/main.yml

echo "== #3320 / ADR-0232 (Arx I archive behind Arx II accounts) =="
# The URL prefix is a cross-file contract with no single source of truth:
# Caddy mounts it as a LITERAL (a templated path matcher would not survive
# validate.yml's placeholder stubbing), the sync role rewrites the export's
# root-relative links to it, and Django builds its login redirect from it.
# Drift in any one of the three serves a page whose links all escape the
# archive - which is exactly the failure the prefix rewrite exists to stop.
chk   "Caddyfile mounts the archive at the literal /arxmush-archive path" \
  "grep -q 'handle_path /arxmush-archive/\*' infra/ansible/roles/caddy/templates/Caddyfile.j2"
chk   "the rehearsal Caddyfile mounts the same path (templates stay in lockstep)" \
  "grep -q 'handle_path /arxmush-archive/\*' infra/ansible/roles/caddy/templates/Caddyfile.rehearsal.j2"
chk   "assets are exempted from the auth subrequest by a longer, earlier prefix" \
  "grep -q 'handle_path /arxmush-archive/static/\*' infra/ansible/roles/caddy/templates/Caddyfile.j2"
chk   "the gated block forwards auth to the Django endpoint that answers it" \
  "grep -q 'uri /api/arx1-archive/authorize/' infra/ansible/roles/caddy/templates/Caddyfile.j2 && grep -q 'arx1-archive/authorize/' src/web/api/urls.py"
chk   "the sync role rewrites the export's links to the same prefix" \
  "grep -q 'arx1_archive_url_prefix: /arxmush-archive' infra/ansible/roles/arx1_archive/defaults/main.yml"
chk   "Django builds its login redirect from the same prefix" \
  "grep -q 'ARCHIVE_URL_PREFIX = \"/arxmush-archive/\"' src/web/api/views/arx1_archive_views.py"
chk   "the sync script actually invokes the rewriter before installing" \
  "grep -q 'arx1-prefix-rewrite' infra/ansible/roles/arx1_archive/templates/arx1-archive-sync.sh.j2"
chk   "the link rewriter's own contract holds (idempotence, off-site links)" \
  "python3 infra/scripts/arx1/arx1_prefix_rewrite.py --self-test"
# The shared password is gone; a lingering basic_auth block would silently
# re-gate the archive behind a credential nobody has any more.
chkno "no basic_auth directive survives in Caddyfile.j2" \
  "nc infra/ansible/roles/caddy/templates/Caddyfile.j2 | grep -nE 'basic_auth'"
chkno "no basic_auth directive survives in Caddyfile.rehearsal.j2" \
  "nc infra/ansible/roles/caddy/templates/Caddyfile.rehearsal.j2 | grep -nE 'basic_auth'"
chkno "no role still READS the retired archive basic-auth secret" \
  "nc infra/ansible/roles/caddy/defaults/main.yml | grep -nE 'ARX1_ARCHIVE_BASICAUTH'"
chkno "the standup workflow no longer passes the retired secret through" \
  "nc .github/workflows/standup.yml | grep -nE 'ARX1_ARCHIVE_BASICAUTH'"
# ADR-0225 made the archive deliberately Django-free; ADR-0232 reverses that,
# and an unmarked ADR-0225 would keep directing readers at the old design.
chk   "ADR-0225 is marked superseded by ADR-0232" \
  "grep -q 'ADR-0232' docs/adr/0225-arx1-archived-to-object-storage-static-site.md"

echo "== ADR-0237 (pre-migration dump: alpha DB is durable) =="
DEP=infra/ansible/roles/app_deploy/tasks/main.yml
# The whole point is ORDER: a dump taken after the migration is worthless.
# Anchored on the EXECUTION task's name, not on the script path — the path also
# appears in the earlier "Install the pre-migration dump script" task, which
# stays put even if the execution task moves, making a path-anchored check
# vacuous (caught by mutation-testing this check when it was first written).
assert_before "pre-migration dump runs BEFORE the migrate task" \
  'name: Dump the database before migrating' 'python -m django migrate --noinput' "${DEP}"
# `failed_when: false` on the dump task would silently reduce this to a
# best-effort nicety — the deploy would sail on and migrate with no recovery
# copy, which is precisely the failure the dump exists to prevent. The check
# reads the task block between the dump task's name and the migrate task's.
chkno "the dump task does not swallow its own failure" \
  "has_code_between 'name: Dump the database before migrating' 'name: Apply Django' \
     'failed_when' \"${DEP}\""
# Gate on `migrate --check` so code-only deploys pay nothing. If this ever
# turns into an unconditional dump, that is a (harmless) cost regression worth
# noticing; if it turns into NO gate at all, the `when:` is gone and the dump
# may not run when it must.
chk   "the dump is gated on a pending-migration check" \
  "has_code 'migrate --check' \"${DEP}\" && has_code 'app_migrate_check\\.rc' \"${DEP}\""
DUMPSH=infra/ansible/roles/app_deploy/templates/arxii-pre-migrate-dump.sh.j2
# A dump that is merely PRESENT is not a dump you can restore from. pipefail
# catches a failing pg_dump; the completion-marker check catches truncation.
chk   "dump script sets pipefail" \
  "has_code 'set -euo pipefail' \"${DUMPSH}\""
chk   "dump script verifies the dump completed, not just that it exists" \
  "has_code 'PostgreSQL database dump complete' \"${DUMPSH}\""
# This script must never grow a restore or an upload path: it runs unattended
# on every migrating deploy, where a destructive or network operation has no
# business being (see the header comment for the reasoning).
chkno "dump script never restores (no psql -f / pg_restore / dropdb)" \
  "has_code 'pg_restore|dropdb|createdb|psql[^|]*-f ' \"${DUMPSH}\""
chkno "dump script never uploads (no aws/s3)" \
  "has_code 'aws |s3://' \"${DUMPSH}\""
# Retention must stay scoped to its OWN directory and glob. roles/backups
# prunes {{ backups_staging }}/arxii-*.sql.gz; if these two ever share a path
# or a glob they start deleting each other's files.
chk   "dump retention is scoped to the premigrate- glob" \
  "has_code 'premigrate-[^ ]*sql\\.gz.*rm -f|rm -f' \"${DUMPSH}\" && has_code 'ls -1t .*premigrate-' \"${DUMPSH}\""
# pg_dump cannot dump a server newer than itself, so the client major must
# track postgres_version or every pre-migration dump fails (and, fail-closed,
# blocks the deploy).
chk   "premigrate pg client major == roles/postgres postgres_version" \
  "[[ \"\$(grep -oP '^app_premigrate_pg_version: \\K[0-9]+' infra/ansible/roles/app_deploy/defaults/main.yml)\" \
   == \"\$(grep -oP '^postgres_version: \\K[0-9]+' infra/ansible/roles/postgres/defaults/main.yml)\" ]]"
chkno "premigrate dir is not the backups staging dir" \
  "grep -q 'app_premigrate_dir: /var/backups/arxii$' \
     infra/ansible/roles/app_deploy/defaults/main.yml"

echo "== #4999 (a failed reload recovers without a person) =="
# The behaviour itself is proven on real systemd by
# .github/workflows/reload-recovery.yml; these pin the wiring that test renders from.
UNIT_TEMPLATE=infra/ansible/roles/app_deploy/templates/arxii.service.j2
RELOAD_SCRIPT=infra/ansible/roles/app_deploy/templates/arxii-reload.sh.j2
WATCHDOG_TEMPLATE=infra/ansible/roles/app_deploy/templates/arxii-watchdog.sh.j2
chk   "the unit supervises the Portal, the process that stays up through a reload" \
  "has_code '^PIDFile=\{\{ app_portal_pidfile \}\}' \"${UNIT_TEMPLATE}\""
chk   "ExecReload is arxii-reload, as root so it can name another user's listener" \
  "has_code '^ExecReload=\+/usr/local/sbin/arxii-reload' \"${UNIT_TEMPLATE}\""
chk   "the role installs arxii-reload before the unit that names it" \
  "[[ \$(grep -n 'src: arxii-reload.sh.j2' infra/ansible/roles/app_deploy/tasks/main.yml | cut -d: -f1) -lt \$(grep -n 'src: arxii.service.j2' infra/ansible/roles/app_deploy/tasks/main.yml | cut -d: -f1) ]]"
chk   "the role installs the new watchdog before the reload it may have to finish" \
  "[[ \$(grep -n 'src: arxii-watchdog.sh.j2' infra/ansible/roles/app_deploy/tasks/main.yml | cut -d: -f1) -lt \$(grep -n 'state: reloaded' infra/ansible/roles/app_deploy/tasks/main.yml | head -n1 | cut -d: -f1) ]]"
chk   "arxii-reload's budget ends inside systemd's cap on a reload" \
  "[[ \$(sed -n 's/^BUDGET_S=//p' \"${RELOAD_SCRIPT}\") -lt \$(sed -n 's/^TimeoutStartSec=//p' \"${UNIT_TEMPLATE}\") ]]"
chk   "arxii-reload leaves the last resort to its caller (a restart would cancel its own job)" \
  "! has_code 'systemctl +(restart|stop|start)' \"${RELOAD_SCRIPT}\""
chk   "the watchdog limits its full restarts" \
  "has_code 'RESTART_INTERVAL_S=' \"${WATCHDOG_TEMPLATE}\" && has_code 'RESTART_STAMP' \"${WATCHDOG_TEMPLATE}\""
# Evennia's default WEBSERVER_PORTS is [(4001, 4005)], and app_web_backend pins 4001.
chk   "the game keeps Evennia's default web ports, so app_server_web_port stays 4005" \
  "! has_code '^WEBSERVER_PORTS' src/server/conf/settings.py && grep -q '^app_server_web_port: 4005$' infra/ansible/roles/app_deploy/defaults/main.yml"

echo "== #4001 (staff @reboot: request file + watchdog start; @shutdown stays down) =="
# The game user has no sudo and Restart=always was rejected (it would turn
# every @shutdown into a restart). @reboot writes a request file and shuts
# both daemons down; the root watchdog starts the unit again only when the
# unit is inactive AND a fresh request file exists, deleting it first so a
# start that fails cannot loop. The file name is a cross-file contract
# between the Python service and the shell template.
WATCHDOG=infra/ansible/roles/app_deploy/templates/arxii-watchdog.sh.j2
REBOOTPY=src/evennia_extensions/reboot.py
chk   "watchdog starts an inactive unit when a reboot request file is present" \
  "has_code 'REBOOT_REQUEST' \"${WATCHDOG}\" && has_code 'systemctl start \"\\$\{SERVICE\}\"' \"${WATCHDOG}\""
chk   "watchdog ignores a stale reboot request (bounded age)" \
  "has_code 'REBOOT_REQUEST_MAX_AGE_S' \"${WATCHDOG}\""
chk   "watchdog deletes the request before starting, so a failed start cannot loop" \
  "has_code 'rm -f \"\\$\{REBOOT_REQUEST\}\"' \"${WATCHDOG}\""
# Review finding (#4001): a request left behind by the \`failed\` resurrection
# path would auto-start the next deliberate stop within the age bound. Both
# non-active branches must consume it.
chk   "watchdog consumes a reboot request in the failed branch as well as the inactive one" \
  "[[ \"\$(grep -c 'consumed=\"\$(consume_reboot_request)\"' \"${WATCHDOG}\")\" -ge 2 ]]"
chk   "the request file name is the same in the watchdog and in the Python service" \
  "[[ -n \"\$(grep -oP 'server/\\K[a-z]+\\.requested' \"${WATCHDOG}\")\" && \
     \"\$(grep -oP 'server/\\K[a-z]+\\.requested' \"${WATCHDOG}\")\" \
     == \"\$(grep -oP '\"server\" / \"\\K[a-z]+\\.requested' \"${REBOOTPY}\")\" ]]"
chkno "arxii.service does not Restart=always (a deliberate @shutdown must stay down)" \
  "has_code 'Restart=always' infra/ansible/roles/app_deploy/templates/arxii.service.j2"

echo "== #2236 disk warning =="
HEARTBEAT=infra/ansible/roles/offbox_alerting/templates/arxii-heartbeat.sh.j2
chk   "heartbeat checks how full the disks and their inodes are" \
  "has_code 'df -P -k' ${HEARTBEAT} && has_code 'df -P -i' ${HEARTBEAT}"
chkno "no heartbeat check ends the run before the others" \
  "nc ${HEARTBEAT} | grep -c 'exit 0' | grep -qv '^1$'"

echo
if [[ "${fails}" -gt 0 ]]; then
  echo "ACCEPTANCE: ${fails} FAILED"; exit 1
fi
echo "ACCEPTANCE: all static contract checks PASS (single-file greps + #2236"
echo "cross-file checks) — this is NOT a deploy-readiness proof; see the"
echo "ACCOUNT-TIME checklist below for what still needs real credentials."
cat <<'EOF'

ACCOUNT-TIME checklist (run once real creds exist — cannot be static):
  [ ] 2nd `tofu apply` => no changes; `tofu plan` => 0 destroy/replace
  [ ] 2nd `ansible-playbook` => changed=0 (idempotent)
  [ ] external port scan: only SSH/80/443/TLS-telnet; NO plaintext telnet
  [ ] restore-rehearsal.sh passes from BOTH linode + r2 copies
  [ ] CI validate.yml (tofu/ansible-lint/caddy/gitleaks) green
  [ ] rehearse.sh (#2236 Phase 3 P1) passes end-to-end: full site.yml
      converge, smoke.sh all-PASS, backup object lands in the stage bucket,
      restore rehearsal verifies — run this BEFORE the first real
      standup.sh/"Stand up infra" button press
  [ ] `just pull-prod yes` (#2236 Phase 4) pulls a real dev_reader-
      keyed dump and restores it into a scratch local DB
  [ ] arxii-media-mirror.service (#2236 Phase 4) completes with 0 failed on
      a real box and lands objects under media/ in the real R2 bucket
EOF
