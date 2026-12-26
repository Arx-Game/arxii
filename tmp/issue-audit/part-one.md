

<<<ISSUE #2236>>> Production deployment readiness: business formation, service accounts, and first-deploy checklist (infra audit 2026-07-11)
labels:  | assigned: TehomCD, ApostateCD | opened 2026-07-11 | updated 2026-12-09

Everything standing between us and a live alpha on a Linode (Akamai Cloud) server, in dependency order. Audit date: 2026-07-11.

**Context.** The `infra/` stack (OpenTofu + Ansible + the `standup.yml` button) is real and well-designed, but has **never been run against a cloud account** — only statically validated. This audit ran 4 adversarial reviewers over every file in `infra/`, verified provider facts against the pinned provider versions (`linode 2.41.2`, `cloudflare 4.52.7`), Linode's live API, and current docs, and spot-checked all blockers by hand. Result: the design is sound, but **the first button press today would fail at roughly nine independent points**, several of them *after* creating real (non-destroyable, `prevent_destroy`'d) cloud resources. All are fixable in-repo before we ever spend a dollar.

## Status on 2026-12-09

Production is live. The "Stand up infra" workflow (`standup.yml`) has 108 recorded runs since 2026-08-15, and its latest green run was on 2026-12-07. Alpha began on 2026-08-26 (ADR-0237). The boxes below are ticked where the repository or GitHub shows the work is done, and each ticked box says what shows it. Items that only a person can confirm (legal, money, accounts, vaults) stay unticked unless the repository shows them.

- A verification pass on 2026-08-07 (the comment on this issue) checked every Phase 2 finding against the code and found each one fixed, except Object Lock. The Phase 2 boxes are ticked on that evidence, plus spot checks on 2026-12-09.
- Backup immutability (Object Lock) is tracked in #3410, and a retention policy for the backup buckets is tracked in #3152. This issue no longer tracks either.
- ADR-0238 made the production database the authoring surface and retired the content repo as a source. That superseded the Phase 4 write-back decision and changed what the content-load step means.
- `just pull-prod` (`infra/scripts/pull_prod_db.sh`), the `content_repo` Ansible role (#3153) and the weekly Cloudinary to R2 media mirror are built.
- Most of what remains is human work in Phases 0, 0.5, 1 and 5. These repository items also remain:
  - Backups run only once a day.
  - No check confirms that the newest dump is fresh.
  - Nothing schedules the restore rehearsal.
  - No runbook covers moving the database to the LLC account.
  - No external probe watches the web address or the telnet-TLS port.
  - The Terms of Service and Privacy Policy pages do not exist.

---

This issue is deliberately scoped to *deployment/business readiness*; gameplay launch-readiness is #2112. Companion runbook: `infra/README.md`.

Legend: 🧑 = human-only (legal/money/accounts) · 🤖 = agent-doable in-repo · file refs point at the defect.

---

## Phase 0 — Business formation (first: accounts below should be created AS the business)

**The one-paragraph version for first-timers:** form the LLC in the state where you actually live (not Delaware/Wyoming — at our size that means paying two states forever for zero benefit), get the free EIN from IRS.gov, sign an operating agreement that assigns the game's IP to the LLC, open a business bank account, and run every game dollar through it. Then sign up for every service below as the business, with credentials in a shared vault.

- [ ] 🧑 **Pick formation state = where the managing member lives.** Footguns: DE/WY + operating from home = registering in BOTH states (double fees/reports/agents). California = $800/yr franchise tax regardless of revenue. New York = costly newspaper-publication requirement.
- [ ] 🧑 **Choose registered agent, then file Articles of Organization** ($35–$500 one-time by state; most $50–$150). DIY agent is free if a founder is reliably at an in-state address during business hours (their address becomes public record; a missed lawsuit notice = default judgment). Paid: ~$99–150/yr — watch first-year teaser pricing.
- [ ] 🧑 **Operating agreement — the highest-stakes item on this list.** Multi-member LLC without one = state default rules, under which **each member personally owns the IP they authored**; a departing member could take their content with them. Must cover: (a) written assignment of ALL pre-formation IP (code, lore, art — including Apostate's writing and the private lore repo) to the LLC plus future in-scope work; (b) member exit — buyout, valuation, IP retention; (c) profit allocation and decision rules. Worth ~1 hour with a small-business attorney in your state; best money on this list.
- [ ] 🧑 **EIN — free, from IRS.gov only, issued immediately online.** Footgun: lookalike sites charge $50–300 for this free form (FTC has warned about them).
- [ ] 🧑 **Calendar the partnership tax filing NOW.** A 2+ member LLC defaults to partnership taxation: **Form 1065 + K-1s due March 15 every year, even at $0 profit**. Late penalty is $255/partner/month (a 3-member LLC forgetting for 5 months owes ~$3,800). Consider a CPA for year one.
- [ ] 🧑 **FinCEN BOI: currently EXEMPT for US-formed LLCs** (Mar 2025 interim rule removed domestic companies) — but a final rule is expected in 2026, so **re-verify at fincen.gov at formation time**. NY has its own state regime.
- [ ] 🧑 **Business bank account** (needs EIN + articles + operating agreement + IDs). All donations in, all hosting bills out, documented capital contribution in — **never commingle**; commingling is the #1 way courts pierce the LLC veil and reach personal assets.
- [ ] 🧑 **Shared credential vault** (1Password/Bitwarden org): every account below is created with a business email and stored there. "Departed founder personally owns the domain/Cloudflare account" is a classic failure mode — same logic as the IP assignment.

## Phase 0.5 — 🧑 While waiting on LLC approval (start alpha on a personal account)

Recorded 2026-08-11 at Tehom's request (agent research session; verified against Akamai docs the same day). The LLC filing may take ~30 days; do not block alpha on it. Stand the stack up under a personal Akamai account now and cut over when the LLC exists. Cutover is low-risk because:

- Linode instances move between accounts via the self-service **Service Transfer** (Cloud Manager > Account > Service Transfers): the sending account generates a token, the receiving account accepts within 24h, the transfer completes in up to ~3h with no service interruption, the instance keeps its IP, and Linode-side backups ride along. Billing flips automatically at completion (final prorated invoice to the sender; receiver billed from then on). Requirements: admin on both accounts, no past-due balance on the sender; revoke any Longview keys first.
- Fallback if a transfer ever failed: the stack is fully automated (site.yml + rehearse.yml) and restore.sh restores the nightly pg_dump, so re-standup under the LLC account is a rerun + restore + DNS flip.
- Alpha ACCOUNTS and test characters are ephemeral by ruling (#3055) - but authored data in the database is NOT; see the database ruling in the next section for what protects it.

The checklist for the interim period:

Production runs on an Akamai account with a Cloudflare zone and an R2 bucket, because the button provisions into them. The repository cannot show whether each account is personal or the LLC's, so these boxes stay for a person to tick.

- [ ] 🧑 Create the Akamai account personally now (billing alerts on); run alpha there.
- [ ] 🧑 Anchor everything player-facing to the DOMAIN from day one: register the domain, set up the Cloudflare zone + R2, verify the domain in Resend (SPF/DKIM). Email reputation and player bookmarks attach to the domain, not the hosting account, so none of this moves at cutover. Cloudflare/Resend cutover is just swapping payment method + billing email in each dashboard.
- [ ] 🧑 Keep every alpha-period invoice: pre-formation hosting spend is typically reimbursable by the LLC as a startup expense via an accountable plan (confirm with the Phase 0 CPA; not legal advice).
- [ ] 🧑 **At cutover:** create a FRESH Akamai account as the LLC (per Phase 1), run the Service Transfer for the instance, and swap Cloudflare/Resend/registrar billing to the LLC card. Prefer the fresh-account transfer over just changing the card on the personal account: the account holder of record should be the LLC for liability separation.
- [ ] 🧑 **At cutover, Object Storage:** the backup bucket does NOT ride the automatic transfer (tickets on both accounts would be needed). Simpler: create a new bucket under the LLC account, rotate the backup job's keys in the GitHub `prod` Environment secrets, and let the old bucket age out after the retention window. No retention policy exists on the buckets yet; #3152 tracks it.
- [ ] 🧑 Accepted interim cost: a founder is personally operator-of-record until the transfer; exposure is time-boxed and alpha is closed-invite.

Sources: [Akamai: Transfer services to a different account](https://techdocs.akamai.com/cloud-computing/docs/transfer-services-to-a-different-account), [Linode Q&A 135](https://www.linode.com/community/questions/135/how-can-i-transfer-a-linode-from-one-account-to-another-account), [Linode Q&A 17117](https://www.linode.com/community/questions/17117/how-do-i-move-a-linode-to-another-account-without-disruption).

## Phase 0.6 — RULING (Tehom, 2026-08-11): the Postgres database is the primary artifact during alpha

During alpha the prod database is the authoritative store AND backup-of-record for authored data: authored content in the DB will routinely be AHEAD of the lore repo (content pipeline export lags authoring). Losing the DB loses real authored work, not just ephemeral test state. Consequences: maximum redundancy on the DB, a strong prod-to-local pipeline for testing, and a rehearsed DB move for the LLC-account cutover.

**What already exists (verified against `infra/` 2026-08-11):** nightly `pg_dump` to Linode Object Storage (`backups` role, daily timer at `backups_window`), daily offsite replication to Cloudflare R2 (`offsite_replication` role) + weekly media mirror, monthly restore rehearsal (`restore-rehearsal.sh`), `restore.sh` for on-box disaster recovery, and the prod-to-local path: read-only `dev_reader` Object Storage key + `just pull-prod yes` (`infra/scripts/pull_prod_db.sh`, overwrites local dev DB from the latest prod dump; the read-only key structurally cannot touch prod).

Ruling-elevated items (some restate Phase 2/3 items at higher priority):

- [ ] 🤖 **Raise dump cadence for alpha.** A nightly dump means a full day of authoring is the exposure window. `backups_window` is a single daily timestamp today; move to 6-hourly dumps during alpha (cheap at our DB size), or add WAL archiving for point-in-time recovery if authoring volume justifies it. Not done on 2026-12-09: `backups_window` is still one daily time, 03:30 (`infra/ansible/roles/backups/defaults/main.yml:8`). Since then every deploy that applies a migration also takes a local dump first (`app_deploy`, ADR-0237), which covers a bad migration but not a day of authoring.
- [ ] 🧑 **Formalize the off-cloud third copy.** `just pull-prod` doubles as one: schedule a weekly (minimum) pull to at least one founder machine during alpha, so a copy exists outside BOTH cloud vendors. Calendar it like the tax filing; an unscheduled redundancy layer does not exist.
- [ ] 🤖 **Immutability (Object Lock) is now ruling-critical, not just audit-critical** (Phase 2 item): a compromised on-box writer key must not be able to delete the only copies of authored work. If Object Lock stays unimplementable at the pinned providers, the compensating control (off-box R2 credential + the off-cloud copy above) must be verified real, not aspirational. #3410 tracks this now. `infra/README.md` ("Known gap: Object Lock") records the compensating posture: a bucket-scoped on-box writer key and an independent R2 copy with its own credential.
- [ ] 🤖 **Backup-failure visibility within a day** (elevates the Phase 3 dashboard item): a silently failing backup timer during alpha is an authored-data time bomb. `OnFailure=` alerting on the backup + offsite units and a dashboard/heartbeat check that the newest dump object is fresher than the cadence window. Half built: both units carry `OnFailure=` alerts, and the off-box heartbeat re-flags any failed backup, offsite or media-mirror unit (`infra/ansible/roles/offbox_alerting/templates/arxii-heartbeat.sh.j2:29`). No check that the newest dump is fresh exists yet.
- [ ] 🧑🤖 **Cutover runbook for the DB move** (pairs with Phase 0.5): announce a short maintenance window, stop the game service, take + verify a final dump, restore onto the LLC-account box (`restore.sh`), verify via post-restore marker + Game Setup content inventory, then flip DNS. Do NOT retire the personal-account bucket, the R2 copies, or the pre-cutover dumps until the new environment has produced its own verified nightly AND passed a restore rehearsal.
- [ ] 🤖 **Monthly restore rehearsal keeps running through alpha** (already built; this line exists so skipping it is a visible unchecked box, not an accident). The drill exists (`infra/scripts/restore-rehearsal.sh`), but nothing schedules it: `rehearse.yml` runs only on demand, and GitHub shows no run of it.

Note the interplay with #3055: the beta cutover reset runs IN-PLACE against this same database (progress reset, not fresh-DB rebuild), which is exactly why the DB, not any fixture set, is the artifact that must survive.

## Phase 1 — Accounts & services (sign up as the LLC, pay from the business account)

- [ ] 🧑 **Domain** under a business-owned registrar account (Cloudflare Registrar ≈ wholesale ~$10/yr and we want CF nameservers anyway; Porkbun also fine). If a founder personally holds the domain today, transfer it to the business account now — switching later is the awkward path.
- [ ] 🧑 **Cloudflare account** (business): DNS zone (the tofu `cloudflare_dns` module assumes the zone exists in the account), R2 bucket for offsite backups, two API tokens (provisioning; Caddy DNS-01).
- [ ] 🧑 **Akamai Cloud (Linode) account** (business). It's fully rebranded Akamai Cloud now; same products. Current prices: Shared 4GB $24/mo, 8GB $48/mo, Object Storage $5/mo (250GB) — the ~$40/mo budget in `docs/operations/observability-baseline.md` still holds. Enable billing alerts. Skip their Backup add-on (doesn't cover Object Storage and can corrupt in-flight DB writes — our pg_dump design is the right one) and skip Managed DB (from ~$63/mo; VPS Postgres + dumps is our design).
- [ ] 🧑 **Resend account** (business) for transactional email; free tier 3,000/mo is plenty. Verify the domain in Resend before first real signup — Google/Microsoft/Yahoo now hard-reject unauthenticated mail; our SPF/DKIM/DMARC records are already templated in `modules/cloudflare_dns`.
- [ ] 🧑 **Sentry account** (business; free tier 5k errors/mo). Previously `sentry_sdk.init` was not wired anywhere. Now `src/server/conf/settings.py:330` calls it when `SENTRY_DSN` is set, and the `sentry-digest.yml` workflow reads the account, so an account exists. Whether the LLC holds it is for a person to confirm.
- [ ] 🧑 **Uptime monitoring**: UptimeRobot's free tier became personal-use-only (Dec 2024); use its paid tier or Sentry's included cron/uptime monitors.
- [x] 🧑 **GitHub `prod` Environment**: populate secrets/vars per `infra/ansible/group_vars/secrets.env.example` + `infra/README.md`; configure required reviewers. (Two contract fixes in Phase 2 first: `ARXII_SSH_ADMIN_CIDRS` doesn't exist yet; superuser password isn't preflight-checked.) Done. The GitHub API shows a `prod` Environment with required reviewers. The button runs green from it. Both contract fixes are in, per the 2026-08-07 comment.
- [ ] 🧑 **Donations — when ready, not launch-blocking:** prefer a merchant-of-record platform (Patreon, or itch.io in "Collected" mode) — they handle sales tax/VAT globally. Raw Stripe/PayPal makes *us* merchant of record (state sales tax + foreign VAT are then our compliance problem). Footgun: never take game money on a personal PayPal — PayPal closes personal accounts used commercially and the upgrade is irreversible; open a Business account under the LLC from day one.

## Phase 2 — 🤖 Fix the audit findings (all in-repo, before the first button press)

The 2026-08-07 verification pass (the comment on this issue) found every item below fixed except Object Lock, which #3410 now tracks. Ticked on that evidence.

### Blockers — the first run fails here today

- [x] **SSH bootstrap identity is structurally broken** — inventory says `ansible_user: arxii` (`infra/scripts/standup.sh:125`) but Linode injects the admin key into **root** only; `base` then creates `arxii` as a *nologin system account* (`roles/base/tasks/main.yml`) and **no `authorized_key` task exists anywhere**, while `ssh_hardening` sets `AllowUsers arxii` + `PermitRootLogin no` → play can never start, and a naive "connect as root" fix ends in total SSH lockout (Lish console only). Separate the SSH admin identity from the service account; add the key before hardening. *(Found independently by 2 reviewers.)*
- [x] **No wiring from tofu outputs → Ansible vars** — `standup.sh` generates only `ansible_host`/`ansible_user`; nothing populates `hostfw_ssh_admin_cidrs`/`hostfw_cloudflare_*` (empty nftables sets → **host firewall drops all new SSH + all web traffic**), `dh_allowed_hosts` (`ALLOWED_HOSTS=[]` → every request rejected), `caddy_web_fqdn` (stays `play.example`), `ttc_web_fqdn`, `backups_bucket`/`backups_s3_endpoint`, `offsite_*`. Render a `group_vars/arxii_prod.yml` from `tofu output` + workflow Variables before `ansible-playbook`. *(Systemic; 2 reviewers.)*
- [x] **`secrets_vault`'s own anti-leak assertion fails every run** — `standup.yml` exports `LINODE_TOKEN`/`CLOUDFLARE_API_TOKEN` for the whole step and `standup.sh` never unsets them before `ansible-playbook` (line 133), so the `lookup('env', …) | length == 0` assert in `roles/secrets_vault/tasks/main.yml` (and `secrets_perms`) always trips. `unset` both after `tofu apply`. *(2 reviewers.)*
- [x] **Caddy is installed plugin-less but the Caddyfile needs `caddy-dns/cloudflare`** — `roles/caddy/tasks/main.yml` installs stock apt caddy; `Caddyfile.j2:8` uses `acme_dns cloudflare`; the template's own `caddy validate` fails → roles 8–15 (django_hardening, app_deploy, backups…) never run. `validate.yml` already builds a plugin-enabled binary for lint — port that into the role. *(2 reviewers.)*
- [x] **Terraform firewall IPv4/IPv6 split is wrong** — `modules/linode_firewall/main.tf:24-25` filters with `can(cidrhost(c, 0))`, which is true for IPv6 too, so `::/0` lands in the `ipv4` list → Linode API rejects the firewall **after the instance exists** (box left running with no firewall attached). Split on `strcontains(c, ":")` instead.
- [x] **Bucket versioning requires S3 keys the providers never get** — `versioning = true` (`modules/object_storage/main.tf:17`, `bootstrap/main.tf`) needs `obj_use_temp_keys`/access keys per the linode provider; absent from both `provider "linode"` blocks → **the bootstrap state bucket itself fails to create**, and prod partial-applies.
- [x] **Bootstrap outputs a nonexistent state endpoint** — `bootstrap/outputs.tf` string-builds `https://us-east.linodeobjects.com`; real endpoints are cluster-suffixed (`us-east-1.linodeobjects.com`). Prod `tofu init` can't reach state. Output the bucket's computed endpoint attribute.
- [x] **The React frontend is never built** — vite outputs to `src/web/static/dist/` which is **gitignored** (verified: zero tracked files under `server/.static/` or `src/web/static/dist/`), the box gets no node/pnpm, and `app_deploy` only runs `uv sync` + `collectstatic` → every player-facing route serves the `FrontendAppView` "Frontend not built" 500. Build in CI and ship the artifact, or add a node/pnpm build stage to `app_deploy`.
- [x] **Backups never produce a single dump** — `arxii-backup.sh.j2:11` runs `pg_dump -h 127.0.0.1` with **no password source** (unit env has only `BACKUP_WRITER_*`; pg_hba requires scram on loopback TCP; no `.pgpass`), so `set -euo pipefail` aborts before upload — and nothing alerts: the heartbeat checks host-up + cert expiry only, no `OnFailure=` on the backup unit. Fix auth AND wire backup-failure alerting.

### Critical — silent data-loss / security / core-feature holes

- [ ] **Object Lock (the ransomware backstop the module headers promise) does not exist** — commented out in `modules/object_storage/main.tf:22`, absent in `r2_offsite`, and unimplementable at the pinned providers (linode provider has no Object Lock; `cloudflare_r2_bucket_lock` needs provider ≥5.4). Since Linode has no write-only key scope, a compromised on-box writer key can currently delete every backup. Either do the documented out-of-band S3-API step **at bucket creation** (Linode requires it then) or strike the claim and compensate (e.g. R2 credential kept off-box). Moved to #3410.
- [x] **`restore.sh` can't restore over an existing schema and lies about success** — plain (non-`--clean`) dump piped into a live DB via `psql -v ON_ERROR_STOP=1` aborts on the first `CREATE TABLE` collision; the "verify" step only checks that tables exist (the old ones do) → **failed DR reports success**. Also never stops the game service first. Use `pg_dump -Fc` + `pg_restore --clean --if-exists` (or dropdb/recreate), stop/start `arxii.service`, verify against a post-restore marker.
- [x] **The restore rehearsal never touches the stage box** — `restore-rehearsal.sh` sets `RESTORE_TARGET_HOST`, which `restore.sh` never reads (both psql calls hardcode `-h 127.0.0.1`), and the ephemeral stage never gets Postgres installed. On a CI runner it fails safe; **on an operator laptop it would overwrite the local dev DB and print "REHEARSAL PASSED"**.
- [x] **WebSocket path is dead** — Caddy has exactly one `reverse_proxy` → `127.0.0.1:4001`; Evennia's WS listener (4002) is rebound to localhost, the firewall never opens it, and no `WEBSOCKET_CLIENT_URL`/proxy-port is set → the browser is told `wss://host:4002`, which is blocked. The realtime webclient — the primary interface — can't connect. Route WS through Caddy (second matcher → 4002) and set the client URL accordingly.
- [x] **fail2ban's nftables table is wiped by `flush ruleset`** — handler order (fail2ban restarts before host_firewall reloads `nftables.conf`, whose first line is `flush ruleset`) leaves fail2ban believing it bans while every ban silently no-ops. Reorder roles or stop flushing the whole ruleset.
- [x] **Telnet-TLS silently falls back to a 20-year self-signed cert** — Evennia auto-generates `ssl.cert/ssl.key` if absent; the cert-sync script early-exits without a Caddy cert; the expiry alert then watches the *self-signed* cert (expires in 20 years) → the "cert problem" alert is structurally blind to the actual cert problem.
- [x] **`standup.sh` preflight omits `ARXII_DJANGO_SUPERUSER_PASSWORD`** (`REQUIRED_ARXII`, lines 31-35) — failure surfaces only *after* tofu has created non-destroyable resources, violating the script's own fail-closed contract.
- [x] **`ssh_admin_cidrs` is never wired through the button** — defaults to `["0.0.0.0/0","::/0"]` and no `TF_VAR_ssh_admin_cidrs` mapping exists in `standup.yml`, so the README's "conscious operator decision" is silently open-to-internet. Add an `ARXII_SSH_ADMIN_CIDRS` Variable → `TF_VAR` mapping.
- [x] **S3 backend config missing the non-AWS flags** — add `skip_requesting_account_id`, `skip_s3_checksum`, `skip_metadata_api_check` to `standup.sh` `tofu init` (AWS SDK checksum headers are the known 2024-25 breakage against S3-compatibles like Linode).

### Major — fix before or shortly after first deploy

- [x] **First-boot apt lock**: no `lock_timeout` on any apt task; fresh Ubuntu images run apt on boot → first task likely fails. Add `lock_timeout: 600` (+ optionally `cloud-init status --wait`).
- [x] **No SSH-readiness wait** between `tofu apply` and `ansible-playbook` (fresh Linode boots ~30-90s). Bounded wait loop or `wait_for_connection`.
- [x] **No `timeout-minutes` on the standup job** (hang = 6h billed; queued second dispatch behind it). Add ~30min.
- [x] **Release symlink flips before validation** — `current` → new release *before* `uv sync`/migrate/collectstatic; any failure strands a broken `current` with no rollback. Order: build/migrate in the release dir, flip last.
- [x] **`Type=forking` + single `PIDFile=server.pid` can't see the Portal** — Evennia runs two daemons; a Portal-only crash (the process players actually connect to) leaves systemd reporting healthy and `Restart=on-failure` never fires.
- [x] **`X-Real-IP` is Cloudflare's edge IP** — map `CF-Connecting-IP`/`trusted_proxies` or all logs/rate-limits see Cloudflare, not players.
- [x] **Local-fallback parity**: `standup.sh` run locally hits `host_key_checking=True` (hang/fail on new host) — set it in the script, not just the workflow. Pin ansible + collection versions (currently unpinned `pip install ansible`). Done: `infra/scripts/standup.sh:185` sets it, `ansible-core==2.18.*` is pinned in `.github/actions/infra-bootstrap/action.yml:36`, and `infra/ansible/requirements.yml` caps the collections.
- [x] **No state locking** exists for concurrent local + CI applies; document single-entry-point or add locking. Done: `infra/README.md:62` documents the single entry point.
- [x] **`acceptance.sh` overstates safety** — all 23 checks are single-file greps; none would have caught any blocker above. Add cross-file contract checks (REQUIRED_ARXII ⊇ secrets_map; inventory user is login-capable; caddy binary has the plugin the Caddyfile needs) or relabel its PASS line. Done: `validate.yml` runs it as the cross-file infra safety contract job (`.github/workflows/validate.yml:219`).
- [x] **Static files**: Caddyfile has no `file_server` despite `app_deploy`'s comment; confirm Evennia serves `/static/` acceptably at `DEBUG=False` or add the file_server block. Done: the Caddyfile has a `file_server` block (`infra/ansible/roles/caddy/templates/Caddyfile.j2:81`).

## Phase 3 — 🧑🤖 First real deploy (the ladder — never straight to prod)

- [x] 🧑 Generate the dedicated SSH admin keypair; store in the vault (per `infra/README.md`). The key exists: the button has converged production green since 2026-08-15 and cannot connect without it. The repository cannot show the vault.
- [x] 🧑 Run `terraform/bootstrap` once (state bucket); record outputs; create the scoped state key; set `TF_STATE_*` Variables/Secrets. Done: the button's green runs read the remote state.
- [ ] 🤖 **Dry-run the whole button against ephemeral-stage first** — extend it to run the full `site.yml` (it currently provisions a bare box only), point it at a throwaway subdomain, and verify: SSH in as admin user, all 16 roles converge, Caddy issues a real cert, `https://stage.…` serves the built frontend, WS client connects, TLS-telnet answers with the real cert, one nightly backup object lands in the bucket AND replicates to R2, and `restore.sh` (fixed) restores it onto the stage box. **This single rehearsal exercises every blocker above.** Tear down. The rehearsal is built (`.github/workflows/rehearse.yml`, `infra/scripts/rehearse.sh`), but GitHub shows no run of the workflow, so nothing here shows that it ran.
- [x] 🧑 Press the real button (`standup.yml` → prod). Revoke provisioning tokens afterward (README credential-hygiene step). Pressed: the first run was on 2026-08-15, and production has run from the button since. The repository cannot show the token step.
- [x] 🧑🤖 DNS cutover per `docs/architecture/arxi-legacy-keep-playable-design.md` (keep Arx I playable; inventory MX/SPF/DKIM before nameserver flip). Superseded: on 2026-08-21 the maintainer ruled that Arx I retires to a read-only archive served from the Arx II box instead of staying playable (`docs/operations/arx1-archival.md`, ADR-0225, ADR-0232).
- [ ] 🤖 Post-deploy smoke: account signup (email arrives, SPF/DKIM pass), login, create character, enter a scene on web client, telnet-TLS connect, admin loads, ops dashboard shows deploy SHA. `infra/scripts/smoke.sh` exists, but only `rehearse.sh` runs it; the production button does not.
- [ ] 🤖 Schedule a **monthly restore rehearsal** (fixed version) + quarterly full DR drill; add backup-success visibility to the ops dashboard "Technical Health" panel.

## Phase 4 — 🤖 Content round-trip (the Apostate path — the thing the game lives or dies on)

What exists: authored files (frontmatter+markdown) in the private lore repo → `just load-content` / admin "Load private content repo" button upserts into any instance (idempotent, update-safe; `loaddata` is correctly avoided per #946). Admin Export/Import moves authored config between instances with natural keys. A read-only `dev_reader` object-storage key is already provisioned for pulling prod backups.

Previously content was loaded into the database from the lore repo. Now ADR-0238 makes the database the authoring surface: the content repo may still be written to and exported into, but it is never loaded into a populated database again.

- [x] **Extend the content pipeline beyond Phase 1** — today it covers `stats/` and `skills/` → `traits.Trait` ONLY. Rooms, NPCs, items, lore prose still live in factory seeders with PLACEHOLDER text or hand-authored admin rows. Decide the next domains (rooms/areas + NPCs first, by launch-content need per #2121) and onboard them so Apostate authors markdown locally → `--check` validates → button loads to prod. This is the single highest-leverage content-infrastructure item. Done, then superseded: by 2026-08-07 `CONTENT_MODELS` registered 152 models across 30 domains (comment on this issue), the whole corpus was loaded, and ADR-0238 then ended loading from the repo.
- [x] **Build the `just pull-prod` recipe** — fetch latest dump via the `dev_reader` key → restore into local dev Postgres (drop/recreate, then `arx manage migrate`). Today this is a manual multi-step; it should be one command so devs and writers can inspect real prod state locally. Done: `just pull-prod yes` runs `infra/scripts/pull_prod_db.sh` (`justfile:423`).
- [x] **Post-deploy content-load step** — the button deliberately doesn't load content; document (or add a gated flag for) the sequence: deploy → Big Button seed → "Load private content repo" → verify via Game Setup inventory (empty cluster = content gap). Done for the checkout: the `content_repo` Ansible role clones the private lore repo onto the box when the button's refresh input is checked (#3153, `infra/README.md:567`). ADR-0238 later limited the load half to an empty database.
- [x] **Decide the write-back story** — prod-admin edits currently can't round-trip into the lore repo (Export/Import emits JSON, not frontmatter). Either declare the lore repo the sole source of truth (prod content edits are made there and re-loaded — recommended, keeps Apostate's writing durably in git) or build a JSON→frontmatter exporter. Document whichever we pick. Superseded by ADR-0238: the database is the authoring surface, and the repo receives exports from it.
- [x] **Media durability** — Cloudinary-hosted portraits/crests are in NO backup (DB dumps only). Add a periodic Cloudinary→R2 mirror or accept + document the risk. Done: `roles/offsite_replication` installs a weekly `arxii-media-mirror` job (`infra/README.md`, "Media durability").
- [x] **Lore-repo backup hygiene** 🧑 — confirm the private lore repo has a second remote/mirror; it will hold the irreplaceable writing. Superseded by ADR-0238: the database, not the lore repo, now holds the irreplaceable writing, and the database backups in Phase 0.6 carry that risk.

## Phase 5 — Pre-player checklist

- [x] 🤖 **Wire Sentry for real** (`sentry_sdk.init` in settings behind `SENTRY_DSN`; the ops-dashboard probe and #1164's error service are already expecting it). Done: `src/server/conf/settings.py:330`.
- [ ] 🧑🤖 **Terms of Service + Privacy Policy** pages (we store emails + Cloudinary media; CF/analytics cookies) — plus an age statement (13+; COPPA means we must not knowingly collect under-13 data).
- [ ] 🧑 Ops access hygiene: 2FA on Akamai/Cloudflare/GitHub/Resend/Sentry org accounts; at least 2 founders with owner access to each (bus factor).
- [ ] 🤖 Uptime monitor on `https://` + telnet-TLS port; alert channel the team actually reads. Half built: the box pings an external dead-man's switch every 15 minutes (`roles/offbox_alerting`), which alerts when the box goes silent. Nothing probes the web address or the telnet-TLS port from outside.
- [ ] 🧑 Seed + content load verified on prod via Game Setup inventory (no empty clusters for launch content, per #2121). ADR-0238 records that the whole corpus was loaded into the database; the inventory check itself is for a person to confirm.
- [x] 🧑 Alpha invite plan + the #2112 gameplay checklist green. Done: #2112 is complete and alpha began on 2026-08-26 (ADR-0237).

---

<details>
<summary>Audit provenance</summary>

Produced 2026-07-11 by a 4-reviewer adversarial audit (Terraform, provisioning Ansible, app/edge Ansible, orchestration/secrets) + a backup/content-pipeline audit + current-source business research. Provider facts verified against the committed `.terraform.lock.hcl` versions (linode 2.41.2, cloudflare 4.52.7), Linode's live API, and vendored Evennia source. Cross-corroborated findings are marked; every blocker was additionally spot-checked by hand against the cited file. Things verified GOOD and not re-listed: apply-only/no-destroy contract, prevent_destroy placement, SHA-pinned workflow actions, gated `prod` Environment, secrets-via-env (never argv), scram-only pg_hba with localhost bind, plaintext telnet closed at every layer, DNS-only telnet record, `-input=false` everywhere, Resend SMTP contract, Evennia cert paths, port 4001 proxy target.
</details>




--- comment 2026-08-07 by TehomCD
## 2026-08-07 verification pass (post #2257/#2271)

Re-verified every Phase 2 finding against current code (`30b0a95d1`): **all 16 are genuinely fixed** — SSH admin identity + lockout guards, tofu→Ansible wiring, secrets unset ordering, Caddy DNS plugin, firewall family split, bootstrap endpoint/versioning, on-box frontend build, backup PGPASSWORD + OnFailure alerting, restore.sh drop/recreate + real verification, rehearsal touches the stage box, WS route + client URL, fail2ban table scoping, preflight superuser password, ssh_admin_cidrs fail-closed, release-symlink ordering, watchdog for the Portal, CF-Connecting-IP, apt lock_timeout, SSH wait, job timeouts. The stage dress rehearsal (`rehearse.yml`/`rehearse.sh`) is real and runnable end-to-end including backup+restore, with the documented residual gaps (no real ACME/DNS/R2 on stage). Object Lock remains the honest provider-blocked known gap.

**Corrections/updates to this issue's checklist:**
- Phase 4 "Decide the write-back story" is **already decided and shipped**: lore repo is the source of truth (`docs/systems/content-authoring.md`, ADR-0191 addition gate, ADR-0201 credited-row load freeze). That box can be checked.
- Phase 4 "Extend the content pipeline beyond Phase 1" is far beyond stale: `CONTENT_MODELS` now registers **152 models across 30 domains**. The remaining registration gaps are #3034 (ActionEnhancement/TechniqueVariant/MagicalAlterationTemplate) and the import-only asymmetry (ItemTemplate/BuildingKind/DecorationKind).
- Phase 4 "Post-deploy content-load step" is now the **single biggest open item**: nothing provisions the private lore-repo checkout, a deploy token, or `CONTENT_REPO_PATH` onto the prod box (`secrets.env.example` has no slot; app_deploy clones only the public repo; grep of infra/ for CONTENT_REPO returns nothing). Until that exists, the admin Load button, conflict page, export, and session-PR flow are all unreachable on a fresh box, and prod-admin prose edits have no round-trip path back to the lore repo.

**New gaps found (not in the original list):**
1. `infra/scripts/acceptance.sh` has one stale check failing live (the `settings.py` prod-overlay guard grep predates the SonarCloud refactor in `68a56e3a3`) and is not wired into any CI workflow — fix + wiring inbound as a small PR.
2. No CI job runs `build_content_fixtures.py --check`/`--load --strict` against the real corpus, which is why two live loader-rot rows went undetected (filed separately).
3. `roles/observability` is a documented no-op stub — Prometheus/Grafana from the observability baseline's own architecture are deferred; acceptance criterion #5 of that doc is unmet on first deploy.
4. Frontend builds on-box (NodeSource + pnpm in app_deploy) rather than as a CI artifact, diverging from observability-baseline §4.5's stated design — works and is idempotent, but worth an explicit decision.
5. Config nit before first press: `ARXII_DJANGO_SUPERUSER_*` Variables default to `arxii_admin`/`admin@example.invalid` if unset — set them deliberately.


<<<ISSUE #2892>>> Author the full WeaponClass grid in the production admin
labels: priority:next, authoring | assigned: TehomCD | opened 2026-08-02 | updated 2026-10-21

## Where to author

This is an authoring task. The open question (where weapon-class data is authored) is answered by ADR-0238: in the production admin.

1. Create each weapon class: https://play.arx2.com/admin/arxii/weaponclass/add/
2. Set the class on each weapon template: https://play.arx2.com/admin/arxii/itemtemplate/

State on the production copy of 2026-10-21: 3 weapon classes exist (https://play.arx2.com/admin/arxii/weaponclass/), and 3 item templates carry one.

---

## Verified mechanism

#2879 (this PR) built the `WeaponClass` weighted strength/agility blend mechanism:
`world.items.models.WeaponClass` (lookup table: `name`, `strength_tenths`, advisory
`gear_archetype`, `default_damage`), FK'd from `ItemTemplate.weapon_class`, consumed by
`world.combat.stat_mapping.weapon_stat_override()` and blended in
`world.checks.services._calculate_trait_points_with_override`. Confirmed `[BUILT & WIRED]`
end-to-end, including a real check-resolution test crossing the seam.

Only 3 `WeaponClass` rows exist today, all in `world/seeds/game_content/items.py`
(dev/test bootstrap infra, not real game content): "Balanced blade", "Heavy blade",
"Hunting bow" — wired to 3 reference `ItemTemplate` rows used for tests. Every other
`ItemTemplate` weapon in the game ships with `weapon_class = None` (falls back to the
coarser `GearArchetype` stat map). The original issue's proposed 15-class grid
(Precision weapon, Warbow, Light blade, Cleaver, Brute, Lance, etc., each with
authored `strength_tenths`/damage) was **not** authored as real content — that's
explicitly out of scope for #2879 per its own text ("the crafting-side umbrella issue
deliberately excludes all of this").

## Open question this issue should resolve

`items.WeaponClass` and `items.ItemTemplate` are **not** in `CONTENT_MODELS`
(verified `[ABSENT]` during #2879's final review) — `core_management/content_fixtures.py`'s
`_build_item_template_fixture` docstring states "Mechanical/balance flags … stay
admin/seeder-authored — this pipeline is for prose + identity, not tuning." So the real
weapon-class catalog for every authored weapon in the game currently has exactly one
viable authoring path: extending `world/seeds/game_content/items.py`'s `get_or_create`
pattern (or an admin bulk-entry pass) with the full 15-class grid and wiring every real
weapon `ItemTemplate` to its class — **not** a lore-repo fixture, unless someone first
decides to add `items.weaponclass`/`items.itemtemplate` to `CONTENT_MODELS` (a real
design call: mechanical/balance data has deliberately stayed out of the lore-repo
content pipeline so far, per the docstring above).

This needs a human call before any implementation: (1) confirm admin/seeder authoring
is the intended long-term home for weapon-class content, or (2) decide `ItemTemplate`
mechanical tuning should move into `CONTENT_MODELS` after all. Either answer unblocks
authoring the full grid across every real weapon template in the game.



--- comment 2026-09-04 by ApostateCD
Apostate, 2026-09-04: this is combat mechanics, so it is @TehomCD's to design; assigning to him. The open call is the authoring home for weapon-class rows (seeder code vs. moving ItemTemplate mechanical tuning into the content models).


<<<ISSUE #3410>>> Backup immutability: enable Object Lock on both backup buckets (Linode primary + R2 offsite)
labels: priority:next | assigned: TehomCD | opened 2026-08-27 | updated 2026-10-21

Both backup copies have **versioning enabled but not Object Lock**. `infra/README.md` § "Known gap: Object Lock" documents this as a deliberate gap tracked inside #2236; splitting it out because it is now the highest-value remaining control on the durability chain, and it needs its own PR (two provider pin bumps plus a rehearsal).

## Why this matters more since alpha

ADR-0235 (PR #3407) records that the production database is the only master copy of authored content — codex entries, lore prose, techniques, traditions, conditions, catalogs, grid rooms. Fixtures are gitignored and the content repo is downstream-only (ADR-0236). The backups are therefore not a convenience; they are the only redundancy the corpus has.

The specific risk this closes came up in session on 2026-08-26: **a credential stronger than intended reaching the box or an operator's hands.** The `arxops` ops account is carefully Postgres-less (`docs/operations/ops-access.md`), but that scoping is bypassed entirely if the wrong key is handed over by mistake rather than by compromise. Against that, account scoping does nothing — the current compensating posture (bucket-scoped writer key, independent R2 credential) prevents one copy's credential from reaching the *other* copy, but neither backstop is immutability against a credential with delete rights on *its own* bucket. Object Lock is the only control in the chain that survives it.

## Blockers (both are deliberate pins)

- **Linode**: provider pinned `~> 2.20` exposes no Object Lock argument on `linode_object_storage_bucket` at all. Needs a provider version that does, or an out-of-band configuration path.
- **Cloudflare R2**: `cloudflare_r2_bucket_lock` needs provider `>= 5.4`; this repo pins `~> 4.40`. A 4.x → 5.x major bump is not a one-line change and wants its own review.

## Acceptance

- [ ] Object Lock (compliance or governance mode, retention period chosen deliberately and recorded) active on the Linode primary backups bucket
- [ ] Object Lock active on the R2 offsite bucket
- [ ] Retention window stated and justified against `backups_window` (daily) and the restore-rehearsal cadence — long enough to outlast "nobody noticed for a while," short enough not to make storage unbounded
- [ ] `infra/scripts/acceptance.sh` asserts lock is configured on both (the § "Known gap" prose in `infra/README.md` gets removed/replaced in the same PR, per docs-are-directives)
- [ ] `restore-rehearsal.sh` still passes from BOTH copies afterward — immutability must not break the restore path
- [ ] Confirm a delete/overwrite attempt against a locked object actually fails, rather than assuming the provider honored the setting

## Note on scope

Bumping either provider pin can move unrelated resources. Check `tofu plan` for **0 destroy/replace** before applying, per the standing acceptance contract — the state bucket deliberately has Object Lock OFF (`acceptance.sh` asserts this) and must stay that way; this issue is about the two *backup* buckets only.

Related: #2236 (parent infra readiness), ADR-0235, ADR-0236, PR #3407.

--- comment 2026-09-04 by ApostateCD
Apostate, 2026-09-04: assigning to @TehomCD since he owns the backup pipeline; his call on the numbers. Apostate's gut for the lock mode: governance mode, so a superuser can still delete when needed rather than compliance mode's no-override lock. The lock window should follow whatever retention shape #3152 settles on.


<<<ISSUE #4065>>> Epic: Arx 1 translation pipeline
labels: tooling, epic:arx1-translation | assigned: TehomCD | opened 2026-09-29 | updated 2026-10-21

### Goal
Give the two translation epics (characters; GM rulings) a shared, repeatable way to
find Arx 1 material worth translating, analyse it against Arx 2, carry out the
translation with a human writing the prose, and record what has been done, without
publishing any Arx 1 content.

### Why
Arx 1 left behind a large corpus of characters and GM-adjudicated outcomes, almost
none of it mechanical. Translating it by hand, one ad hoc session at a time, loses
track of what was covered and leaks private material into public issues. A fixed
pipeline keeps the work resumable across agents and humans.

### Privacy boundary
- Public (this repo): epics, workflow issues, and generic code or admin gaps
  ("the creator cannot express X"), with counts at most.
- Private (the private content repo): candidate lists, dossiers, the ledger, and any
  quotation of Arx 1 material.
- Restricted even there: player RP logs and staff staffing notes are background only
  and are never used as translation source.

### Children
- #4066 Translation ledger and dossier format
- #4067 Candidate mining scripts
- #4068 `translating-arx1-content` repo skill

### Done when
#4066-#4068 are merged and the character and GM-rulings pilots have each run once
through the skill without needing a process change.



<<<ISSUE #4073>>> Epic: Arx 1 GM rulings as Arx 2 systems
labels: epic:arx1-translation | assigned: TehomCD | opened 2026-09-29 | updated 2026-10-21

### Goal
Much of Arx 1's play was resolved by GMs writing prose on the fly, sometimes under
ad hoc rules that decided the outcome. For each recurring kind of ruling, build
the Arx 2 system and author the data that would produce the same range of
narrative outcomes deterministically, so the outcome no longer depends on which GM
answered.

**Only the outcomes carry over, never Arx 1's mechanics.** Arx 1's ad hoc rules
(what was rolled, costs, limits) existed only to give GMs some structure. Arx 2
resolves everything through its own systems; the test is whether those systems can
produce what happened in the story.

### Design constraint: the content loop
Arx 2 does not have, and will not have, a free-form surface where players ask
staff to write outcomes for them on demand; that does not scale. The loop is:
GMs create content, players consume it, and what players are given takes real
time or effort to complete (missions, offscreen tasks, research and other
projects), which gates them before GMs need to create more. A player can ask the
GM of their own table for something; a staff member may still choose to write
bespoke responses, but only by their own choice. Every translated ruling kind has
to land somewhere in this loop, with its time gate intact.

### Unit of work
A recurring kind of GM ruling, drawn from a cluster of player-submitted actions,
checks called in GM events, and the magical abilities and events handed over from
the characters epic #4069 (secrets that were really minor magic; things NPCs did to
characters by magic). Single records are samples, not units.

### Per-cluster process
1. Sample real records from the cluster (private).
2. Catalogue the distinct narrative outcomes the cluster produced.
3. Test each outcome against Arx 2, inside the content loop: expressible today,
   expressible once staff author content, or a gap. Decided with a human, one
   outcome at a time.
4. Split into code gaps (public, generic) and content to author (database).
5. Guided authoring session; a human writes all outcome prose.
6. Replay: confirm each sampled outcome can be reached through Arx 2. One reached
   differently is recorded with the reason it is acceptable.

For magical events specifically, the test is whether a GM in a scene can produce
the event through existing catalog-only GM actions and authored content, without
fiat.

### Children
- #4074 Cluster the corpus of GM rulings
- #4075 Pilot one frequent cluster end to end
- #4076 Pilot one magical-event kind end to end
- #4077 Where player-submitted action kinds land in the content loop

Admin authoring refinements are filed once #4075 and #4076 show where authoring hurts,
not before.

### Depends on
#4066 (ledger and dossier format) and #4068 (the skill), both under #4065; #4074 also depends on #4067 (mining scripts).

### Privacy
Follows the privacy boundary in #4065: public issues never name an Arx 1 character, plot, player or record, never quote Arx 1 text, and never name the private content repo. Dossiers and the ledger live in the private content repo.




<<<ISSUE #4077>>> Arx 1 GM rulings: where player-submitted action kinds land in the content loop
labels: epic:arx1-translation | assigned: TehomCD | opened 2026-09-29 | updated 2026-10-21

Part of #4073. Follows the privacy boundary in #4065.

Arx 1's player-submitted actions (a player writes an ask, a GM writes the outcome)
were the main vehicle for ad hoc rulings. Arx 2 deliberately has no on-demand
counterpart (see the content-loop constraint in the epic). This issue takes #4074's
cluster catalogue and assigns each kind a home in the loop: a GM-authored mission
or story beat, a tasking or research-style project that resolves over real time, a
request a player makes to their own table's GM, or a catalog GM action in a scene.
Kinds with no workable home are recorded, with the reason, as candidates for new
time-gated surfaces. Output: the assignment table for review; each new surface it
calls for becomes its own issue.



<<<ISSUE #4138>>> Author production content for charmed enemies, Soulfray stages and language comprehension (#4089 #4090 #4091)
labels: authoring | assigned: TehomCD | opened 2026-10-03 | updated 2026-10-21

## Where to author

This is an authoring task; every model below is registered in the production admin.

- Charmed enemies: condition templates (Allegiance section) https://play.arx2.com/admin/arxii/conditiontemplate/, check types https://play.arx2.com/admin/arxii/checktype/, consequence pools https://play.arx2.com/admin/arxii/consequencepool/, consequences https://play.arx2.com/admin/arxii/consequence/
- Soulfray stages: the Soulfray builder https://play.arx2.com/admin/_soulfray_builder/ and thresholds https://play.arx2.com/admin/arxii/auderemajorathreshold/
- Language comprehension: modifier targets https://play.arx2.com/admin/arxii/modifiertarget/, trait rating unlocks https://play.arx2.com/admin/arxii/traitratingunlock/, trait XP costs https://play.arx2.com/admin/arxii/traitxpcost/, language training config https://play.arx2.com/admin/arxii/languagetrainingconfig/

---

Staff authoring in the **production admin** for three merged PRs: #4123 (#4089, Soulfray Stage Builder), #4126 (#4090, language comprehension) and #4133 (#4091, charmed, calmed and turned enemies). The code is live, but these mechanics do nothing until the rows below exist. Nothing here is seeded. Per ADR-0238 the database is the master copy, so every value here is yours to choose. The values below are what the code expects, not content.

**Check your progress:** [Game Ops](https://play.arx2.com/admin/_ops/), first panel "Required content" (superuser only). Every row named below should turn green. The language items have no dashboard row; check them by hand.

**Do these first (it's blocking):** production's existing **Charmed** and **Calm** conditions were set to "Fights for the charmer" and "Will not attack" by migration 0198, but they have no break check. The admin's validation now refuses to save either row until **Allegiance break check type** is set. Until then, a PC's blow on a charmed or calmed NPC never tests the hold, and a warning is logged.

---

## 1. Charmed, calmed and turned enemies (#4133)

Background: `docs/systems/conditions.md` ("Allegiance fields") and `docs/adr/adr-4091-won-over-is-derived-allegiance-and-an-ordinary-victory.md`.

Order: check type, then the settle consequences and pool, then the two conditions, then the Settle action.

- [ ] **1a. Pick or create the break check type.** Open [Check types](https://play.arx2.com/admin/arxii/checktype/). The PC who lands a blow rolls this check to break the hold, against `max(0, strength - target resistance - blow pressure)`. Strength is the condition's severity plus the charmer's level. No code names a particular check, so this is your call. A social check is the natural fit. Seed content defines Intimidation, Persuasion, Deceive, Parley, Taunt, Demoralize and others; I haven't verified which of these exist in production.
- [ ] **1b. (Optional) Settle consequences and pool.**
  - Create the consequences at [Add consequence](https://play.arx2.com/admin/arxii/consequence/add/): `outcome_tier` (the roll result), `label` (the line narrated to the room), `weight`, and optionally Can kill and Theater ("Spin the wheel").
  - Then create the pool at [Add consequence pool](https://play.arx2.com/admin/arxii/consequencepool/add/) and add those consequences as entries.
  - Settling always ends the hold. The pool only decides what gets narrated and applied, per roll tier, and a tier with no row narrates nothing.
  - Breaking a hold uses the same pool, but only a successful break ends the hold and fires it.
  - Leave this out if a plain "the hold ends" is enough for now.
- [ ] **1c. Charmed.** Open [Conditions filtered to "Charmed"](https://play.arx2.com/admin/arxii/conditiontemplate/?q=Charmed) and find the "Allegiance" fieldset:
  - `Sets allegiance` = **Fights for the charmer** (already set by the migration; confirm it).
  - `Allegiance break check type` = the check from 1a. **This is required.**
  - `Settle consequence pool` = the pool from 1b, or leave it empty.
  - A stage can have its own settle pool on the stage inline, which replaces the template's pool at that stage.
- [ ] **1d. Calm.** Open [Conditions filtered to "Calm"](https://play.arx2.com/admin/arxii/conditiontemplate/?q=Calm). Set `Sets allegiance` = **Will not attack** and give it a break check type. Settle pool is optional. A decisive parley uses this condition: it picks the "Will not attack" condition with the lowest id.
  - The migration matched the exact names "Charmed" and "Calm". If either has been renamed in production, set its allegiance by hand.
- [ ] **1e. (Optional) A "Turns on its own side" condition.** Nothing ships one. Author it only if you want a technique that turns an enemy on its allies; it also needs a break check type.
- [ ] **1f. The Settle action.** Open [Add action template](https://play.arx2.com/admin/arxii/actiontemplate/add/) and fill in:
  - `name`, for example Settle.
  - `category` = **social**. Validation requires this.
  - `check_type` = the check the settling PC rolls. The hold's strength is added as a modifier.
  - `consequence_pool` must stay **empty**, because the condition's settle pool supplies the results.
  - Tick **Settles allegiance**. Only one template may have it ticked.

  Existing social templates are at [Social action templates](https://play.arx2.com/admin/arxii/actiontemplate/?category=social).
- [ ] **1g. Charm durations.** How long a charm lasts is authored on the technique, not on the condition. Open [Techniques](https://play.arx2.com/admin/arxii/technique/) and use the applied-condition inline: `base_duration_rounds`, `duration_intensity_multiplier`, `duration_per_extra_sl`. If `base_duration_rounds` is empty, it falls back to the condition's `default_duration_value`. A one-minute sweep ends expired holds quietly.

Dashboard rows that should go green: `allegiance-charm-condition`, `allegiance-calm-condition`, `allegiance-break-check` (red today), `settle-action-template`.

**Why this matters:** without these, a fight won by charming or talking everyone down still ends in victory. But nobody can bind a charmed enemy as a companion, take one into service, or settle a charm. Blows never break a hold, and a decisive parley never calms anyone.

---

## 2. Soulfray stages (#4123)

Background: `docs/adr/adr-4089-b-soulfray-draws-use-the-shared-wheel-rule.md`.

- [ ] **2a. Stages exist.** The stages are the stage inline on the Soulfray condition: [Conditions filtered to "Soulfray"](https://play.arx2.com/admin/arxii/conditiontemplate/?q=Soulfray). The builder sends you back here if there are none.
- [ ] **2b. A consequence pool for every stage.** Use the [Soulfray Stage Builder](https://play.arx2.com/admin/_soulfray_builder/).
  - For each stage, fill in:
    - **Stage:** name, warning text (shown at the safety checkpoint), reached at severity, resist check and difficulty, and the tags it carries.
    - **Penalty:** on-entry conditions, and a stage penalty added to the resilience roll (negative makes it harder).
    - **Pool:** pick an existing pool or create one; it can inherit from another.
  - Each consequence row has a roll result, what happens, a weight, **Can kill**, **Spin the wheel**, and effects.
  - Dashboard row `soulfray-stage-pools`: "A caster who reaches the stage gains severity and nothing happens."
- [ ] **2c. At least one stage can kill.** Tick **Can kill** on at least one consequence row in some stage's pool. Dashboard row `soulfray-death-risk`: "Soulfray never kills. Non-lethal casts are never capped, the safety checkpoint never warns of death, and Audere's death deferral has nothing to defer."
  - **Spin the wheel** follows the game-wide rule: if any option for a roll result is ticked or can kill, that result spins the outcome wheel, and the wheel shows every option.
- [ ] **2d. Audere Majora thresholds.** Open [Audere Majora thresholds](https://play.arx2.com/admin/arxii/auderemajorathreshold/). Set the minimum warp stage for each boundary level (5, 10, 15, 20). The picker only offers Soulfray stages, so do this after 2a. Dashboard row `audere-majora-thresholds`: a boundary level with no row never gets the Audere Majora crossing offer.

---

## 3. Language comprehension (#4126)

Recipe: `docs/systems/species.md`, section "Comprehension from active conditions". There is no REQUIRED dashboard row for this section.

**How it works:** a listener understands a language at their trained fluency, plus the bonus from any active condition aimed at that language. Only spoken text gets garbled; poses never do. The bonus applies to listening only: speaking, teaching and self-study use trained fluency.

Order: category, then one target per language, then the condition and its effects, then optionally the technique.

- [ ] **3a. Modifier category.** Open [Add modifier category](https://play.arx2.com/admin/arxii/modifiercategory/add/) and create one category, for example "language". The name is your choice.
- [ ] **3b. One modifier target per language.** Open [Add modifier target](https://play.arx2.com/admin/arxii/modifiertarget/add/) and set `name`, `category` (from 3a) and **`target_trait`** (that language's trait). The trait must be a language trait linked to a Language row. Make only one target per language trait.
- [ ] **3c. The comprehension condition.** Open [Add condition](https://play.arx2.com/admin/arxii/conditiontemplate/add/). On the "Stat Modifiers" inline, add one row per language it grants:
  - `modifier_target` = that language's target.
  - `value` = the fluency points added. Fluent is 70.
  - `scales_with_severity` (optional): when ticked, the value is multiplied by severity.
  - A row can belong to the whole condition or to one stage.
- [ ] **3d. (Optional) Grant it from a technique.** Add an applied-condition row on the technique at [Techniques](https://play.arx2.com/admin/arxii/technique/). A GM can also apply the condition from the catalog; any way a condition gets applied counts.
- [ ] **3e. (Optional) Language breakthroughs.** Open [Add trait rating unlock](https://play.arx2.com/admin/arxii/traitratingunlock/add/):
  - `trait` = the language.
  - `target_rating` must be a multiple of 10.
  - Weekly training stops one point below each unlock until the player buys the breakthrough with XP.
  - **Also add a [trait XP cost](https://play.arx2.com/admin/arxii/traitxpcost/add/) for that language.** Without one, the breakthrough costs 0 XP. The dashboard doesn't flag this.
  - Existing language unlocks: [Language unlocks](https://play.arx2.com/admin/arxii/traitratingunlock/?trait__trait_type__exact=language).
- [ ] **3f. (Optional) Training rates.** Open [Language training config](https://play.arx2.com/admin/arxii/languagetrainingconfig/). It holds `teacher_dp_per_session` (default 15) and `self_study_dp_per_session` (default 8), both with a minimum of 1. The defaults apply until you change them. Dashboard row `language-training-config` (Tuning).

---

Notes:
- **Links:** model pages use the `arxii` app label under `/admin/`. The builder and Game Ops are superuser-only custom pages.
- **Ids:** production ids are unknown, so condition links open a filtered list one click from the form.
- **Not verified against production:** whether Charmed and Calm still have those exact names, and which check types exist there.




<<<ISSUE #4389>>> Authoring checklist: factory leftovers in production conditions, rituals and config rows
labels: authoring | assigned: TehomCD | opened 2026-10-16 | updated 2026-10-21

Authoring checklist for rows in the production database that hold factory output (Faker text, sequence names, factory default values) instead of authored content. The rows date from before #2698 (2026-07-25), when the Big Button still wrote content rows. Current code no longer writes them. The one remaining seed-path factory call was removed in #4387 and is now blocked by the `seed-factory` lint.

Found by auditing the production dump `arxii-20261016T033001Z`; see the audit comment below for the method. #4378 / #4387 already fixed the worst case: check outcomes with random success levels.

**How to use this issue:** every item is an edit in the production admin, made by staff. There is no data migration and no agent-written text. Each item gives the link, what is wrong, and a recommendation. Values that are really tuning (durations, timers) are marked **check after play**: correct them once the condition is seen in use, not now. If any of this turns out to be cumbersome in the admin, a custom admin form is the agent's job; say so on this issue.

## 1. Conditions with factory default values (behaviour)

None of these conditions has a live instance yet, so nothing has gone wrong in play.

- [ ] **Soulfray**: [template 74](https://play.arx2.com/admin/arxii/conditiontemplate/74/change/). Its duration is "rounds, 3", so it expires after 3 combat rounds when applied without a duration. #4381 now points the Soulfray config at this template. Recommendation: until cured, since it already decays per day. **Check after play** for the exact setting.
- [ ] **Tether Strain**: [search](https://play.arx2.com/admin/arxii/conditiontemplate/?q=Tether+Strain). Duration "rounds, 3". Its stages advance every 2 rounds. Recommendation: until cured; stages advance by severity only (clear the stage timer), as Soulfray's do. **Check after play.**
- [ ] **Soul Tether Active**: [search](https://play.arx2.com/admin/arxii/conditiontemplate/?q=Soul+Tether+Active). Duration "rounds, 3". Recommendation: lasts while the tether holds, or until cured if there's no such mechanism. **Check after play.**
- [ ] **Corrupted by Arderi** and **Corrupted by Despari**: [search](https://play.arx2.com/admin/arxii/conditiontemplate/?q=Corrupted+by). Duration "rounds, 3"; stages advance every 2 rounds. Recommendation: as Tether Strain. **Check after play.**
- [ ] **The five Oathbound buffs** (Resolve, Fury I, Fury II, Bulwark, Grace): [search](https://play.arx2.com/admin/arxii/conditiontemplate/?q=Oathbound). These sit in categories flagged harmful. Recommendation: move them to "Buff" (id 45) or "Magical Boon" (id 26).

## 2. Factory text players can see (needs a human author)

- [ ] **Rite of Imbuing**: [ritual 1](https://play.arx2.com/admin/arxii/ritual/1/change/). Its `description` and `narrative_prose` are Faker sentences, and it appears in the ritual picker.
- [ ] **Soulfray description**: reads "Test condition" ([template 74](https://play.arx2.com/admin/arxii/conditiontemplate/74/change/)).
- [ ] **Tether Strain's 5 stages**: the descriptions read "Test stage", though the stage names are real. Edit them on the template page; the stages are inline.
- [ ] **The two Corrupted conditions' 10 stages**: named "Stage 1" to "Stage 10", with descriptions "Test stage". Edit them on each template page.

## 3. Config descriptions with Faker text (name kept; code looks it up)

- [ ] [ModifierCategory 13 "check"](https://play.arx2.com/admin/arxii/modifiercategory/13/change/): replace the description. Keep the name; code looks it up as `CHECK_CATEGORY_NAME`.
- [ ] [ModifierTarget 51 `team_damage_percent`](https://play.arx2.com/admin/arxii/modifiertarget/51/change/): replace the description. Keep the name; code looks it up by name.
- [ ] [PropertyCategory 6 "PropertyCategory0"](https://play.arx2.com/admin/arxii/propertycategory/6/change/): rename it to **"Condition Effect"**, which is the name the seed looks up, and replace the description. It holds `blocks_anima_regen`, which Soulfray uses.
- [ ] [PropertyCategory 7 "Battle Unit Traits"](https://play.arx2.com/admin/arxii/propertycategory/7/change/): the name is correct; replace the description.

## 4. Junk rows to delete (nothing authored in them)

Do these in order: move the real conditions out first, then delete.

- [ ] **Move the 11 real conditions out of "Category N" categories.** They are Soulfray, Divine Intervention Cooldown, Tether Strain, Soul Tether Active, the five Oathbound buffs and the two Corrupted conditions. Recommendation:
  - Soulfray, Tether Strain, Soul Tether Active: "Magical"
  - the Corrupted pair: "Corruption" (id 42)
  - the Oathbound buffs: as in section 1
  - Divine Intervention Cooldown: a new "Cooldown" category
- [ ] **Delete 13 test templates** "Condition 1" to "Condition 13" (ids 75-86, 107): [search](https://play.arx2.com/admin/arxii/conditiontemplate/?q=Condition+). Use the changelist delete action.
- [ ] **12 "Corruption Twist" templates** (ids 116-127) and their category "Corruption Twist" (id 56). Nothing points at them. Recommendation: delete them, and write any real twists later.
- [ ] **Delete the "Category N" condition categories** (ids 10-24, 27-33, and 48) once they're empty: [search](https://play.arx2.com/admin/arxii/conditioncategory/?q=Category).

## 5. Deliberate seed placeholders (not factory output; same readers)

These say "PLACEHOLDER" on purpose. Recommendation: author each one when its system launches, not now.
- [ ] Rituals [6](https://play.arx2.com/admin/arxii/ritual/6/change/), [7](https://play.arx2.com/admin/arxii/ritual/7/change/), [8](https://play.arx2.com/admin/arxii/ritual/8/change/) and [18](https://play.arx2.com/admin/arxii/ritual/18/change/).
- [ ] The mission giver "The Back Room Wall PLACEHOLDER", one stature band `headline_template`, and one building kind described as a dev/test placeholder.

## Not in this issue

The code side (moving test-only modules out of `world/seeds/` and closing the `seed-factory` lint's grandfather list) is separate code work under #4387's lint.


--- comment 2026-10-17 by TehomCD
**Original audit (moved from the issue body when it became an authoring checklist, 2026-10-17).**

## What this is

#4378 found that seed code reachable on production called test factories. A factory invents values, so a missing row was created with random numbers and Faker text, and every later `get_or_create` left it alone. #4387 fixes `CheckOutcome` and adds a lint (`tools/lint_seed_factory.py`) that grandfathers 13 modules. This issue is the audit of everything else those factories left in the database, plus a cleanup plan. It is research only: no code, no migration and no production change has been made.

Source: the newest production dump (`arxii-20261016T033001Z`), restored into a throwaway scratch database and since deleted. Counts are from that dump. No player data was read or is quoted here.

## Headline

1. **Urgent, same class as #4378 (wrong behaviour):** 10 condition templates and 15 condition stages carry factory default values (duration "rounds, 3" and a stage timer of "2 rounds"). Soulfray, Tether Strain, Soul Tether Active and both Corrupted conditions are among them. None of these conditions has been applied to anyone yet (zero condition instances in the dump), so nothing has gone wrong in play. The first time one is applied it will behave wrongly. Details in section A.
2. **Junk text players can see:** the Rite of Imbuing description and prose, the Soulfray description, and 15 stage names or descriptions.
3. **Junk rows nobody sees:** 25 condition templates and 2 condition categories, none referenced by anything.
4. **Junk rows that are referenced** (cannot simply be deleted): 21 condition categories named "Category N", one modifier category, one modifier target and two property categories.
5. The code that made these is mostly already gated (see the reachability table). The rows are historical, from before #2698 (2026-07-25) stopped the Big Button writing content rows. A short list of factory calls is still reachable and ungated, and each passes every random or Sequence field explicitly.

## Reachability of the 13 grandfathered modules (checked against code)

"Big Button" means `seed_dev_database()` through `CLUSTER_SEEDERS` in `world/seeds/clusters.py`, which production runs.

| Module | Factory calls | Random or Sequence fields | Reachable in production |
|---|---|---|---|
| `seeds/game_content/battles.py` L103, 108, 115, 262 | BattleMapBlueprint, BlueprintBattlePlace, BlueprintFortification, BattleUnitTemplate | name (Sequence) and the stat fields, all passed explicitly | Yes, Big Button cluster `battles`. Rows in the dump match the seed table. |
| `seeds/game_content/missions.py` L317 | MissionGiver | name (Sequence), passed explicitly | Yes, cluster `missions` |
| `seeds/game_content/tutorial.py` L299, 342 | MissionGiver | same | Yes, cluster `tutorial` |
| `seeds/underworld.py` L228 | MissionGiver | same | Yes, cluster `underworld` |
| `seeds/game_content/magic.py` L2157, 2169 | ThreadPullCost | none left after the explicit args | Yes, cluster `magic`. The 4 rows match the seed. |
| `seeds/game_content/magic.py` L1962 | SoulfrayContentFactory (a helper, not a model factory) | would give description, duration, category | Gated by `authored_or_sample` since #2698 |
| `seeds/game_content/magic.py` L2063-2082 | Imbuing, Atonement, Durance ritual factories | description and narrative_prose are Faker paragraphs | Gated: runs only when the ritual already exists or `SEED_SAMPLE_CONTENT` is on (off by default) |
| `narrative/ambient_triggers.py` L123 | FlowStepDefinition | action (Iterator) and variable_name (Sequence), both passed | Yes, grid import and the world-builder action. Safe. |
| `combat/consider.py` L242 | StatTraitFactory (Perception) | description (Faker sentence) if the trait is missing | Yes, at runtime on first `consider`. Prod already has Perception with real text, so latent only. |
| `combat/simulation.py` many | CharacterSheet, ClassLevel (random_int), Technique and others | several random_int and Faker fields | Admin tuning dashboard. Runs inside a transaction that is always rolled back, so nothing persists. |
| `seeds/game_content/challenges.py`, `social.py`, `conditions.py`, `clash.py`, `characters.py`, and `magic.py` L202-521 | many (Capability, Property, ConditionTemplate, Gift, Technique, CharacterSheet, ...) | Sequence names, Faker text, random_int | **No.** Only reached from the integration-test suite (`SocialContent.create_all` and friends). No non-test caller. |

Two blind spots in the lint:

- Helpers that live inside `factories.py` modules and are imported by production code (`wire_*` and `ensure_*`) are exempt, because the lint skips `factories*.py` files. I read the ones production imports: none calls a model factory except `wire_penetration_factors`, which passes explicit values and whose 4 rows match. So there is no live leak today, but a future one would pass the lint.
- `CheckOutcomeFactory` still has two ungated calls in `actions/catalog_seeding.py` on `main` until #4387 merges.

## Findings by model

Classes: (a) wrong behaviour, (b) junk text shown to players, (c) junk rows nobody sees, (d) junk rows that are referenced.

### A. Conditions (the bulk of it)

The factory defaults are: category "Category N" described "Test category" and flagged harmful; template "Condition N" described "Test condition", duration rounds, value 3; stage "Stage N" described "Test stage", advance after 2 rounds.

**(a) Wrong behaviour, 10 templates and 15 stages.** Each row below has an authored name and often authored text, but one or more mechanical fields still hold the factory default. `apply_condition` with no explicit duration sets `rounds_remaining = 3` for a rounds-type template, and the round-end tick deletes the instance at zero (`world/conditions/services.py`: `_create_instance_from_context`, `_process_duration_and_progression`). A stage with `rounds_to_next = 2` moves the instance to the next stage every 2 rounds regardless of severity (`_adv


<<<ISSUE #4437>>> Follower pacts: what a character owes the NPCs who serve her, checked each period
labels: feature, needs-design | assigned: TehomCD | opened 2026-10-18 | updated 2026-10-21

Split from #4341 (pacts with beings), which carries the shared model.

**Value.** Today a follower serves for nothing in return. Nothing records what the character he serves owes
him, and neglecting him changes nothing. After this, each follower has a pact: what she must give
him each period, and what he does for her. If she neglects him, he slips away or turns against
her, and the game applies it on time.

Example: Sabeth keeps a sworn guard. His pact asks her to earn affection with him each
period by spending time with him. After two periods in which she earns too little affection with
him, his pact reaches a worse stage; at the last stage he turns against her, and the next time
she faces him in a standoff he holds a grudge.

**Decided.** Each follower gets his own pact and condition, with no cap for now. Slipping away is
the existing LOST or DISMISSED asset status, applied through the stage's settle consequence pool.
Turning goes through #4121's standoff causes: the final stage marks the asset as turned and gives
it a cause.

**What exists.** `NPCAsset` with charm and coercion acquisition, offscreen tasks, room guards and
status changes through consequences; affection through `NPCStanding` [BUILT & WIRED]. No status
or effect turns an asset against its owner, and causes live on creature templates and placements,
not on a named NPC [ABSENT].

**Scope.**
- A follower party column on `PactOffer` (by asset role) and `npc_asset` on `CharacterPact`.
- An AFFECTION_EARNED commitment kind, owed by the holder.
- The first commitment kind owed by the other party (for example a follower's errands per period).
- A turned asset status and its event.
- A cause held by a named NPC toward a character, agreed with #4121's design.
- A check that one condition per follower works with the existing condition stacking rules.




<<<ISSUE #4438>>> Spirit companions: bind the ghost of a dead NPC as a companion, and familiars
labels: feature, needs-design | assigned: TehomCD | opened 2026-10-18 | updated 2026-10-21

Split from #4341 (pacts with beings), which carries the shared model.

**Value.** A character cannot gain a ghost or spirit that follows and helps her, or link a ghost to
the person it was. After this, a character with the right gift can bind the spirit of a dead NPC
who cared for her, more easily the more he cared, and order it in a fight like any companion. A
familiar uses the same rules with a different companion kind.

Example: an admirer who adored a character dies. She binds his ghost; it appears on her companion
roster under his name and defends her in her next fight.

**Decided.** Spirits are `Companion` rows of a SPIRIT archetype, not one worshipped being per
ghost.

**What exists.** Companions, Companion Capacity, orders, archetype ultimates and archetype
manifestation options [BUILT & WIRED]. `CompanionDomain.SPIRIT` has no behavior, and Summon Spirit
content is created only from tests [BUILT, NOT WIRED]. No link from a spirit to a dead NPC
[ABSENT]. A companion gives its owner no modifier or capability outside a fight [ABSENT].

**Scope.**
- A nullable link from `Companion` to the dead NPC's `Persona`.
- A SPIRIT bind that needs a dead persona and is easier the more that persona regarded the binder.
- Optional pacts on an archetype, for help outside a fight (a jealous ghost, a familiar that must
  be fed).



<<<ISSUE #4440>>> Pact commitments that trigger on their own and options that apply only in some situations
labels: feature, needs-design | assigned: TehomCD | opened 2026-10-18 | updated 2026-10-21

Split from #4341 (pacts with beings), which carries the shared model.

**Value.** A being pact checks one thing each period. After this, an author can make a pact react
by itself (a stage that worsens when the holder enters a temple), give options only in certain
situations (an edge when outnumbered), and check commitments beyond favor (silver given,
sacrifices made, a thing never done).

Example: Hesk's pact gives Corwen a bonus when she fights alone, and worsens a stage whenever she
accepts a priest's blessing.

**What exists.** `ConditionTemplate.reactive_triggers` with `Trigger.source_stage`
[BUILT & WIRED]; `VowSituationalPerk` with coded situations, attached only to a covenant role
[BUILT & WIRED]; the pact commitment kinds and their period check from #4341.

**Scope.**
- Admin support for authoring stage triggers on a pact's condition.
- A second, nullable source on `VowSituationalPerk` (a `ConditionStage`), and the perk service
  reading it for the holder's pact condition.
- New commitment kinds, each with a check, and trigger-driven commitments that move the condition
  through the same handler.



<<<ISSUE #4499>>> Check-type cleanup: 7 orphan placeholder rows, 3 seed-only rows, Mental has no traits, Lockpick/Lockpicking duplicate
labels: epic:magic, epic:combat, backend, needs-design, authoring | assigned: TehomCD | opened 2026-10-20 | updated 2026-10-21

## Where to author

Mixed. It needs a ruling first, then the row changes, which are authoring in the check type list (https://play.arx2.com/admin/arxii/checktype/, where "Active" is editable per row; give "Mental" its traits on the check type's page). The code part: merging Lockpick into Lockpicking edits `world/actions/definitions/doors.py` and `world/seeds/investigation_checks.py`, and the seed references to Anima Restoration and Melee Attack have to go before those rows are deleted.

---

## Summary

While planning the check-type aspect tagging pass for the creation rework, every `CheckType` row on production (67, via the dev copy of prod) was audited two ways: every FK column that can point at a check type (59 columns across the schema), and every source file that names it. Most rows are real: 47 are looked up by name in code and 10 more are referenced only by content rows (recipes, condition stages, action templates). The rest look like placeholders from the original auto-generation that nothing ever picked up, plus a few duplicates. This issue lists them for a ruling before anyone retires rows by hand on prod.

Assigned to @TehomCD because these are combat/magic rows and the merges are one-constant code changes in systems he owns.

## Named by nothing (7)

Nothing in code or content references these. Their only FK rows are their own `CheckTypeTrait` and `CheckTypeCapabilityModifier` children.

| Check type | Traits | Why it looks dead |
|---|---|---|
| Initiative | agility, wits | Combat rounds do not roll an initiative check. |
| Magic Attack | occult, willpower | Techniques roll the caster's personal check via `resolve_cast_check` (`world/magic/services/magic_skills.py`), falling back to the Technique Cast template's check. |
| Magic Defense | composure, occult | Same as above; no defense roll looks this up. |
| Magic Control | ritualism, willpower | Same. |
| Physical Defense | agility, Athletics | Melee defense uses `MELEE_DEFENSE_CHECK_TYPE_NAME` ("Melee Defense"), not this. |
| Acrobatics | agility, Athletics | No reader. |
| Insight | Investigation, wits | No reader. |

Proposed: deactivate (`is_active=False`) on prod, or delete. Nothing breaks either way.

## Named only by a seed file (3)

Seeded, never looked up at runtime.

| Check type | Traits | Seed reference |
|---|---|---|
| Melee Attack | Melee Combat, strength | `world/combat/factories.py:1312` creates an **ActionTemplate** named "Melee Attack" whose check type is "Melee Combat", so the "Melee Attack" *check type* row on prod is a leftover from an earlier shape. |
| Ranged Attack | agility, perception | `world/seeds/game_content/magic.py:115` names a technique "Ranged Attack"; `combos.py:167` likewise. No code looks up a check type by this name. |
| Anima Restoration | ritualism, theology, willpower | `world/magic/seeds_checks.py:48` defines `ANIMA_RESTORATION_CHECK_TYPE_NAME` but the anima ritual rolls the per-character check (`get_character_cast_check`), so the constant has no runtime reader. It carries the only Arcana aspect tag outside the seven magic checks. |

Proposed: your call. If Anima Restoration was meant as the fallback for an unprovisioned caster, say so and it stays; otherwise all three can go with the seven above.

## Broken (1)

**Mental** (id 8) has **no traits**, so `_weighted_trait_points` always contributes 0 and the check resolves on modifiers alone. Two `ConditionCheckModifier` rows point at it (the focus/concentration penalties seeded by `world/dreams/conditions.py:99` and `:168`). Either give it traits (wits + composure would match the "Concentration" check) or repoint the two condition modifiers at Concentration and retire Mental.

## Duplicates with both halves wired (1 pair)

**Lockpick** (id 47) and **Lockpicking** (id 27) are both wits + Skulduggery.

- Lockpick is read through `SECURITY_CHECK_TYPE_NAMES[SecurityCheckKind.LOCKPICK]` in `world/checks/constants.py:128` (security checks on doors/windows). It also carries the only `CheckTypeSpecialization` row of the pair (Lockpicking).
- Lockpicking is read by `actions/definitions/doors.py:211` (the unlock action) and `world/seeds/investigation_checks.py:35`.

Merging is a one-line constant change on whichever side loses, then repoint and retire the other. Suggest keeping **Lockpick** (it has the specialization) and changing `doors.py` to the constant.

## Four spellings of looking around (not for this pass)

Perception (58), Search (25), Guard Detection (50) and Scrutinize Evidence (53) are all perception + Investigation. Each is read by different code (`Perception` and `Search` by seven call sites apiece, `Guard Detection` by the security kinds constant, `Scrutinize Evidence` by `world/justice/constants.py:22`). Search also has a `ContributionMethod` row. Mergeable, but every merge is a code change, so listed for awareness only.

## What is NOT on this list

The placeholder quality everywhere else is in trait composition (every social check is charm + Persuasion with no specialization, where the check tenet wants stat + skill + specialization). That is a composition pass after playtesting, not a row cleanup, and it does not block the aspect tagging pass since a tag survives a trait change.

## Evidence

Dev copy of prod, 2026-10-20: for each row above, every FK column referencing `arxii_checktype` was counted. The only non-zero counts for the eleven snip candidates are `arxii_checktypetrait`, `arxii_checktypecapabilitymodifier` and (Anima Restoration only) `arxii_checktypeaspect`. Mental's only references are the two `arxii_conditioncheckmodifier` rows. Source greps: `grep -rn '"<name>"' src --include='*.py'` excluding tests and migrations, per name.

<!-- discovery:lane=standard;state=awaiting-stakeholder -->




<<<ISSUE #4563>>> Place each Tradition technique on the Paths it belongs to (Path Gift Grants)
labels: authoring | assigned: TehomCD | opened 2026-10-22 | updated 2026-10-22

## Where to author

This is an authoring task with no code. Every edit is in the Path Gift Grant form in the production admin: https://play.arx2.com/admin/arxii/pathgiftgrant/

The list of techniques to place is on the Ops dashboard, in the Required content panel, on the row "Tradition techniques on no Path": https://play.arx2.com/admin/_ops/

---

## Why

Since #4555 (PR #4560), a technique is offered only on the Paths whose Path Gift Grant lists it, and a Tradition's list of techniques restricts who may take it. A technique that a Tradition lists but no Path lists is offered to nobody: not at character creation, not in Academy training, not on a Path crossing.

On production, every technique a Tradition lists is in that state today, so members of those Traditions are not offered their Tradition's own techniques until each one is placed on a Path.

This does not block anything players can see yet: no technique has a cast template, so no one can cast them anyway. It does block a Tradition's own techniques from ever appearing in character creation.

## How to author it

1. Open the Ops dashboard (https://play.arx2.com/admin/_ops/) and find the Required content row **Tradition techniques on no Path**. Each entry reads `Gift / Technique (listed by Tradition, ...)`.
2. For each technique, decide which Path or Paths it belongs to. This is the design call: a technique is the meeting of a Gift and a Path, so choose the Paths whose way of using that Gift it fits. It can go on more than one Path.
3. Open the Path Gift Grant list: https://play.arx2.com/admin/arxii/pathgiftgrant/. Use the **Path** and **Gift** filters on the right (the Gift is the part before the `/` in the dashboard entry) and open that grant.
4. In the **Techniques for this Path and Gift** box, find the technique in the left column (the search box above it filters by name), move it to the right column, and save.
5. If there is no grant for that Path and Gift yet, add one: https://play.arx2.com/admin/arxii/pathgiftgrant/add/. Pick the Path and the Gift, move the technique across, and save.
6. Repeat for every Path the technique belongs to.

When every technique is placed, the dashboard row turns green.

## Things to know while choosing

- **The Tradition restriction still holds.** Putting a Tradition's technique on a Path does not open it to everyone on that Path. It is offered only to members of the Traditions that list it, and only on the Paths that list it.
- **Putting it on every Path is a legitimate choice** for a technique that is not tied to one Path. That gives the Tradition's members the same access they had before #4555.
- **The Path decides the cast skill.** When a character casts it while on one of its Paths, the cast uses that Path's technique skill. On any other Path, it uses the skill of its first own Path (by stage, then sort order).
- **The form checks the Gift.** The save is refused if the technique does not belong to the grant's Gift, so a wrong pick cannot slip through.

## If the form gets in the way

Today you place techniques one Path and Gift at a time, from the grant's side. If that is slow (for example, putting one technique on several Paths means opening several grants), say so on this issue and an agent will add a Paths box to the technique's own admin page.



<<<ISSUE #5428>>> Design: how hard it is to ask an NPC for something
labels: epic:scenes-rp, status:in-progress, status:spec-draft, needs-design | assigned:  | opened 2026-12-06 | updated 2026-12-09

## Discovery assessment

<details>
<summary>Why this is heavyweight design work</summary>

- **Outcome:** a player can ask a non-player character for something and the roll is fair. Previously, asking a powerful character for a favor was close to impossible. Now the roll should follow how much the character minds the request.
- **Success signal:** a level 1 player making a convincing pitch to a level 20 character who likes them does not find the roll hard, and a hostile demand against that character's interests still does.
- **Stakeholder provenance:** the maintainer (designer and decision-maker); the implementer is an agent. The idea came up in review of #5405.
- **Impact:** every social check against a non-player character, boon requests, offers and the Court petition. The result is visible to players and hard to reverse.
- **Lane rationale:** it needs real design choices about how much a character minds a request, and players see the outcome.

</details>

<!-- discovery:lane=heavyweight;state=awaiting-stakeholder -->

## At a glance

- **What this is:** a design of how hard it is to ask a non-player character for something. It covers social checks, boon requests, service offers and the Court petition.
- **State:** not designed yet. The maintainer has given a direction, listed below, and the code facts are checked.
- **Next step:** a grilling session with the maintainer. A spec comes after it.
- **Boundary with #5405:** #5405 sets difficulty as a level plus a word and leaves social requests as they are today. This issue changes how those requests are measured.

## The maintainer's words

<details>
<summary>What was said on 2026-12-05 while reviewing #5405</summary>

- "A lot of these can't be pure level comparisons because then any player asking a powerful NPC for a favor will auto-fail."
- "In general, only more hostile actions that are very much against the NPC's best interests should use their unmodified level."
- "Think of it like effort: convincing an NPC to do something they're more or less okay with is extremely low effort on their part, they won't put any resistance forward, so it'd be trivial compared to their level, and possibly easier than that."
- "A level 1 making a really convincing pitch to a level 20 who thinks they're adorable and quite enjoys them should not find the roll to be particularly hard."
- Affection from the character for the asker should make the roll easier.

</details>

## What the code does today

<details>
<summary>Checked against the code on the #5405 branch (six facts)</summary>

- **Social checks on a character:** the code takes the target's affection for the actor, subtracts their conflict with the actor, and places the result on the relationship ladder. Each rung of that ladder gives a difficulty word, such as Easy or Hard. The roll then reads that word at the target's level. So when a level 1 character asks a level 20 character, the roll uses the level 20 difficulty for that word. The code is in `world/scenes/social_difficulty.py`.
- **Live game before #5405:** every social ask added the character's full level into the roll. The same auto-fail follows from it.
- **Boon requests:** a request to a non-player character moves up the ladder by one rung for each band of social rank the target stands above the asker, and the cost of the boon moves it too. A condition that has an "exploitable tiers" setting, such as Smitten, eases the roll by that many rungs.
- **Resistance:** a non-player character has no player to choose an effort. It resists every social ask at a fixed medium effort, and its own stats set how much that adds.
- **Service offers:** an offer rolls a fixed level that staff set on the offer (`check_difficulty_level`), so it ignores who is asking and how the character feels.
- **Court petition:** the servant rolls the offer's fixed level. The master's affection divided by the Court's `affection_divisor` setting eases the roll, and the master's level does not enter.

</details>

## Open points

<details>
<summary>What the grilling session needs to settle</summary>

- Which of these tells us how much a character minds a request: the act itself, the character's interests, the relationship, or a value authored on the request.
- Where a request sits between "trivial, maybe easier than trivial" and the character's unmodified level, and what sits at each end.
- Whether affection moves the roll by a flat amount or by whole difficulty words, since a flat bonus cannot close a gap of several words.
- Whether service offers and the Court petition read the same rule as a social check, so there is one way to ask.
- How a failed ask reads to the player when the character was never resisting.

</details>



<<<ISSUE #5492>>> Backup retention: switch on deletion, Linode first and then R2
labels: chore, priority:later | assigned: TehomCD | opened 2026-12-10 | updated 2026-12-18

Previously, #3152 (PR #5490) shipped backup retention with deletion switched off in both backup buckets. Since the deploy on 2026-12-10, the nightly jobs copy the first dump of each week into `weekly/` and the first dump of each month into `monthly/`, and nothing is deleted. Old daily dumps still pile up until deletion is switched on.

This issue tracks switching deletion on: Linode first, then R2 at least 30 days later. The full steps are in `infra/README.md` under "Backup retention". Nothing here is urgent, because with deletion off the only cost is storage.

## Steps

An agent can do every step marked **agent**. Only TehomCD can do the steps marked **TehomCD**.

- [ ] **Agent (after 04:00 UTC on 2026-12-12).** The nightly jobs need two runs with the planner first. The 2026-12-10 deploy finished after that night's 03:30 UTC run, so the first two runs are on 2026-12-11 and 2026-12-12; both finish by 04:00 UTC. Run `just backup-retention-check linode` and `just backup-retention-check r2`. Each must end with "safe to switch on expiry". If one says NOT SAFE, it lists each reason, and `infra/README.md` says what to do about each one.
- [ ] **TehomCD.** Send a test alert and confirm it arrives. As `arxadmin` on production, run `sudo /usr/local/sbin/arxii-alert 'test alert'`.
- [ ] **TehomCD.** Make a throwaway bucket for the trial run. In Linode Cloud Manager, create a bucket in the same region as `arxii-backups-arx2`, turn versioning on, and make an access key limited to that bucket. Give the key to the agent through an environment variable, never in chat.
- [ ] **Agent (takes 3 to 4 days).** Do the trial run in `infra/README.md` "Rehearsing the Linode rules". The run puts fake dumps and two canary files in the throwaway bucket, makes the copies with the retention script the nightly jobs use (the `sync` command of `infra/ansible/roles/backups/files/arxii_backup_retention.py`), and applies the real delete rules with every age set to 1 day. Once a day the agent saves the output of `aws s3api list-object-versions` for the throwaway bucket. The trial passes when these three things hold:
  - the `db/` and `weekly/` files and their old versions are deleted;
  - the `monthly/` copies and both canary files are never touched;
  - after the `db/` sources are deleted, the agent downloads each `monthly/` copy, and it has the same `sha256sum` as the local original the agent saved before the upload.

  Post those saved outputs as a comment here, then delete the throwaway bucket.
- [ ] **Agent.** Open the Linode switch PR. It sets `backup_retention_expiry_enabled = true` in `infra/terraform/prod/variables.tf`. The same PR fixes one log line: the R2 script prints the multipart abort rule's prefix as `prefix "null"` when it should say the rule covers the whole bucket.
- [ ] **TehomCD.** Merge the Linode switch PR and run the deploy button. The deploy log must show Terraform changing only `module.object_storage.linode_object_storage_bucket.backups` by adding two `lifecycle_rule` blocks. The agent then runs `just backup-retention-check linode` again.
- [ ] **TehomCD (at least 30 days after the Linode switch).** Add **Workers R2 Storage: Edit** to the Cloudflare token stored as `TF_CLOUDFLARE_API_TOKEN`.
- [ ] **Agent.** Run `just backup-retention-check r2` again, then open the R2 switch PR. That PR sets `backup_retention_r2_enabled = true`.
- [ ] **TehomCD.** Merge the R2 switch PR and run the deploy button. The deploy log must list the two R2 delete rules and confirm that the deploy read them back.

## If something goes wrong

To stop deletion, set the switch for that bucket back to `false` and run the deploy button: `backup_retention_expiry_enabled` for Linode, `backup_retention_r2_enabled` for R2. Switching off stops future deletions. It does not undo a deletion that has already happened. On R2 that dump is gone for good, because R2 has no versioning. On Linode the dump stays as an old version for 30 days and can be restored with `restore.sh --key ... --version-id ...`. `infra/README.md` "Stopping expiry in an emergency" covers both buckets.

This is the remaining work from the approved spec on #3152, whose spec and rulings still apply.


--- comment 2026-12-18 by TehomCD
## Step 1, run on 2026-12-18: Linode is safe, R2 is not

**Linode.** `just backup-retention-check linode` exited 0:

```
arxii-backup-retention: bucket arxii-backups-arx2: 124 daily, 10 weekly, 5 monthly
arxii-backup-retention:   monthly/2026-08/arxii-20260816T033004Z.sql.gz 468799 bytes
arxii-backup-retention:   monthly/2026-09/arxii-20260901T033041Z.sql.gz 746799 bytes
arxii-backup-retention:   monthly/2026-10/arxii-20261001T033006Z.sql.gz 3518639 bytes
arxii-backup-retention:   monthly/2026-11/arxii-20261101T033001Z.sql.gz 9868397 bytes
arxii-backup-retention:   monthly/2026-12/arxii-20261201T033020Z.sql.gz 13215961 bytes
arxii-backup-retention: monthly/2026-11/arxii-20261101T033001Z.sql.gz passes gzip -t
arxii-backup-retention: could not read the lifecycle rules with this key (not counted as a problem)
arxii-backup-retention: arxii-backups-arx2: every month and week is kept; safe to switch on expiry
```

**R2.** `just backup-retention-check r2` could not run. It ended with `Failed to parse timestamp: 3`, because the recipe's `ssh` command lost the quotes around `'3 days ago'`. I ran the same read-only `journalctl` command with the quotes kept. The offsite job has failed its retention step on each of the last three nights, and the error says it has failed since retention shipped:

```
arxii-backup-retention: FAILED: copy db/arxii-20260816T033004Z.sql.gz -> monthly/2026-08/arxii-20260816T033004Z.sql.gz failed: ... (NotImplemented) when calling the CopyObject operation: Header 'x-amz-tagging-directive' with value 'REPLACE' not implemented
arxii-backup-retention: arxii-offsite-arx2: NOT SAFE to switch on expiry
arxii-offsite: retention planner failed; the offsite copy itself is uploaded
```

R2 has no weekly or monthly copies yet. No backup is lost: deletion is off, and each night's dump still reaches R2.

Both bugs are written up in #5572, and its PR fixes them. The Linode steps here do not depend on it. The R2 steps do: after that PR is deployed, the next nightly run should make the copies, and `just backup-retention-check r2` has to be run again before the R2 switch.



<<<ISSUE #5675>>> Test cleanup: staff journeys replace the unit tests for the admin builder pages
labels: chore, tests, status:in-progress, status:implementing, complexity:medium | assigned: TehomCD | opened 2026-12-23 | updated 2026-12-23

## At a glance

- **What:** the staff admin has builder pages, where a staff member writes one thing (an Upbringing, a vow, a Soulfray stage) and everything that hangs off it, and saves it all at once. Fifteen test files with 412 tests cover the pages in the table below. This cleanup replaces most of those tests with journeys: a staff member opens the page, changes it, saves, and reads the result.
- **Why:** many of the 412 tests check page markup, links or a helper function, and stay green when the page itself is broken. They also cost time: every change to a builder page has to repair them.
- **Size:** test files and the documents that name them. No game code changes unless a new journey finds a bug.
- **Proof:** the new journeys pass in CI, and the pull request lists every removed test with the file and line of the test that replaces it, or the reason it needs no replacement.
- **Left out:** the other 1,161 tests in `web.admin`. Later pull requests cover them.

## Which pages this covers

<details>
<summary>Fifteen test files, listed page by page</summary>

| Page | Test files today |
|---|---|
| Upbringing Builder | `test_upbringing_builder.py` |
| Distinction Builder and its table paste | `test_distinction_builder.py`, `test_distinction_paste.py` |
| Tradition slate | `test_tradition_slate.py` |
| Vow page | `test_vow_builder.py`, `test_vow_builder_live.py` |
| Trial builder | `test_trial_builder.py` |
| Being Service builder and Answer builder | `test_being_service_builder.py`, `test_answer_builder.py` |
| Soulfray Stage Builder | `test_soulfray_builder.py`, `test_soulfray_builder_save.py`, `test_soulfray_builder_live.py` |
| Standoff Profile Builder and the standoff settings page | `test_standoff_profile_builder.py`, `test_standoff_config_admin.py` |
| Faction Rules page and Placement page | `test_faction_rules_page.py` |

All of them are in `src/web/admin/tests/`.

</details>

## How each test is decided

<details>
<summary>The four rules, from ADR-5471</summary>

The rule is ADR-5471 (`docs/adr/adr-5471-a-unit-test-is-retired-on-named-coverage.md`):

- A test is removed when it checks only what Django itself does, the shape of a payload, whether a mock was called, a test-data factory, a prefilled field, a link, or panel markup. The maintainer has ruled that admin work needs no tests for prefill, links or panel markup.
- A test whose rule a journey or property test asserts with the same expected value is removed, and the pull request names that file and line.
- A rule that has only unit tests gets a journey or a property first. Its expected value comes from a document, a docstring or a ruling, never from what the code returns.
- A test marked as bug-fix evidence stays. So does a test whose rule is not written down anywhere, and a test that guards authored content or private information, unless a journey asserts the same thing.

</details>

## Discovery assessment

<details>
<summary>Outcome, success signal, provenance, impact and lane</summary>

- **Outcome:** a builder page that breaks for staff fails a test that reads like what the staff member was doing.
- **Success signal:** the journeys pass in CI, and a separate reviewer who is asked to find a removed test whose rule is now unguarded finds none left.
- **Stakeholder provenance:** the maintainer asked for this cleanup across the whole suite. This is one of three trial runs, each on a different part of the suite.
- **Impact:** tests and documents only. It can be reverted as one commit, and no player or staff member sees a change.
- **Lane rationale:** lightweight. The outcome is stated, the removal rule is already decided (ADR-5471), and `src/integration_tests/test_power_builder_journeys.py` is the pattern to follow.

</details>

<!-- discovery:lane=lightweight;state=complete -->



<<<ISSUE #5676>>> Cleanup: trim the vitals unit tests to rules a player would notice
labels: epic:vitals, chore, tests, status:in-progress, status:implementing, complexity:medium | assigned: TehomCD | opened 2026-12-23 | updated 2026-12-23

## At a glance

- **What:** go through the 313 tests in `src/world/vitals/tests/` one at a time. A test goes when it checks only Django, a shape, a mock call or a factory, or when a journey or property already checks the same rule with the same value. Everything else stays.
- **Shape** here means that a value has a certain type, or that a payload has certain keys.
- **Why:** the repo has about 40,000 Python tests. Many of the vitals ones check that Django saves a field, that a mock was called, or that a helper written for tests returns what it was given. A green run of those says little about whether a dying character is treated correctly.
- **New tests:** some rules matter to players and have only unit tests. For those, a Hypothesis property or a journey is written first, and its expected value comes from a docstring, a decision record or a ruling. Then the unit tests go.
- **Size:** test files only. No migration, no model change, and no change to what a player sees unless a new journey exposes a small bug.
- **Left out:** tests tagged as bug-fix evidence, tests that guard private information or staff-written data, and tests whose rule is not written down anywhere. They stay as they are.

## Discovery assessment

<details>
<summary>Outcome, success signal, impact and why this is the lightweight lane</summary>

Outcome: the vitals tests that remain each state a rule about health, dying, waking, carrying or aging that a player would notice if it broke.

Success signal: the pull request lists every removed test with the file and line of the journey or property that asserts the same rule and value, or says that the test checked only Django, a shape, a mock or a factory. A reviewer who tries to find a removed test whose rule is now unprotected finds none.

Stakeholder provenance: the maintainer asked for this cleanup and set its rules in #5471 (`docs/adr/adr-5471*`). This package is one of three pilots before the same work runs over the rest of the suite. The people affected are the ones who read, run and change these tests.

Impact: test files and one or two rows of `docs/testing/journeys.md`. Any removal can be undone by restoring the file. The risk is losing the only check on a rule. The pull request's list of removed tests and a second reviewer are there to catch that.

Lane rationale: lightweight. The outcome is fixed, the method is already decided in ADR-5471, and nothing here needs a product decision.

</details>

<!-- discovery:lane=lightweight;state=complete -->

## How the work is done

<details>
<summary>What is removed, what is written, and what stays</summary>

1. A test that checks only Django, a shape, a mock call or a factory is removed, and the pull request lists it.
2. A test whose rule a journey or property already asserts with the same value is removed, and the pull request names that test's file and line.
3. Where a rule matters to a player and only unit tests state it, one property or one journey is written first. Its expected value comes from the docstring, decision record or ruling that states the rule. Then the unit tests go.
4. Everything else stays.

</details>



<<<ISSUE #5680>>> Test cleanup: seed the level tables once for every test database
labels: backend, tests, status:in-progress, status:implementing, refactor | assigned: TehomCD | opened 2026-12-23 | updated 2026-12-23

## At a glance

- **What:** a cleanup of how tests get the level, modifier and damage tables. Every test database will be created with those rows already in it, and the test classes that write the rows themselves will stop doing so.
- **Size:** the two places that create a test database, then the setup lines of about 200 test files. The PR changes no game code and adds no migration.
- **Proof:** the full CI run passes on the seeded database, and the PR lists every test whose expected value had to change and why.
- **Left out:** two other test helpers, `ensure_level_ladder` and `CheckSystemSetupFactory`, stay. The PR says what folding each one in would take.

<!-- discovery:lane=lightweight;state=complete -->

## Discovery assessment

<details>
<summary>Who asked, how we know it worked, and why this is the lightweight lane</summary>

- **Outcome:** a developer who adds a new level table changes `seed_modifier_value_tables()` and nothing else. Today they also have to add a line to every test class whose code reads the new table.
- **Success signal:** a combat or magic test works without any call that seeds level tables, and CI passes.
- **Stakeholder provenance:** the owner asked for shared test setup to have one home. A maintainer reviews the PR.
- **Impact:** test setup and one document. Players and staff see no change. Reverting the PR restores the old setup.
- **Lane rationale:** the code that creates a test database already seeds two tables for every test, since #5350. This work adds the rest of the level tables to it. No product choice is open.

</details>

<details>
<summary>What is wrong today, and how many test files it affects</summary>

The game reads its difficulty, damage, health and anima numbers from database tables. Production fills them with migrations. No test database runs migrations, so those tables start empty in every test.

- Each test class has to fill the tables itself. It calls `seed_modifier_value_tables()`, `seed_damage_levels()` or one of the smaller functions those two are built from. About 240 test files do this.
- The combat rework in PR #5437 made damage read from these tables. That PR edited 236 existing test files, and 142 of them only passed after a seed call was added.
- A class that forgets the call can still pass for the wrong reason. On a database with no level rows every difficulty reads as 0, so the test checks its roll against a difficulty of 0.

Two tables are already seeded once for every test database, since #5350: the effort modifiers and the limits on location stats. `_seed_value_rows()` in `src/server/conf/sqlite_test_runner.py` does it for the fast local tests, and a block in `tools/build_schema.py` does it for CI.

</details>

<details>
<summary>What the PR does, in two steps</summary>

1. **Seed the level tables when a test database is created.** A new function, `seed_test_database()`, runs `seed_modifier_value_tables()`, and both places call it. CI then shows which tests relied on empty tables and which ones create a row that now exists already. A test whose expected number came from a missing table gets its number from the rows. No game code changes to suit a test.
2. **Remove the calls that are now redundant** from the test classes, and remove `seed_damage_levels()` if nothing needs it any more.

`docs/testing/README.md` gets one sentence that tells a test author which rows are already there.

</details>

<details>
<summary>What stays as it is</summary>

- `ensure_level_ladder()` also writes the check rank rows. `seed_test_database()` does not write those.
- `CheckSystemSetupFactory` writes its own result charts, which differ from the ones the game uses. Moving tests onto the real charts would change the results they expect.
- Test files under `src/world/vitals`, `src/world/locations` and `src/web/admin` stay as they are, because #5675, #5676 and #5677 are already removing tests from those folders.

</details>



<<<ISSUE #5681>>> Cleanup: every test builds its check result with make_check_result
labels: chore, backend, tests, status:in-progress, status:implementing | assigned: TehomCD | opened 2026-12-23 | updated 2026-12-23

## At a glance

- **What:** every backend test that needs a check result gets it from one function, `make_check_result(level)`. The other ways of making one are removed.
- **Why:** the check display rework ([PR #5398](https://github.com/Arx-Game/arxii/pull/5398)) added fields to the real check result. Tests that had written their own copy broke, and 56 backend test files had to be edited in that PR.
- **Size:** test code and one page of test documentation. No game code changes and no migration.
- **Proof:** the changed test modules pass, and a search for the other ways finds only tests whose object is not a check result. The pull request lists those tests and says why each one stays.
- **Left out:** the `offense_check_fn`, `defense_check_fn` and `perform_check_fn` parameters stay as they are, because 20 of their 69 uses cannot be converted. Tests under `world/vitals`, `world/locations` and `web/admin` also stay, because other branches are removing tests in those folders.

## The problem

<details>
<summary>How tests fake a dice roll today, and what it costs.</summary>

A check is the game's dice roll. Its result is a `CheckResult` (`src/world/checks/types.py`), which carries the outcome, the check that was rolled, the chart and several point totals. Many tests replace the roll with a fixed result so that the dice cannot decide whether the test passes.

`make_check_result(2)` in `src/world/checks/test_helpers.py` makes a real `CheckResult` that landed at success level 2. 88 test files use it. The other test files make a result in one of these ways:

- `MagicMock(success_level=2, outcome=None)`, or a mock whose fields are set one line at a time;
- `SimpleNamespace(success_level=2)`, or a small class written inside the test;
- `recordable_check_double(...)` and `make_check_double_recordable(...)`, two helpers that add the missing fields to a mock;
- a real `CheckResult(...)` with all nine required fields typed out again.

A mock answers any question it is asked, so a test can pass while the game reads a field that the real result does not have. When the real result gains a field, each of these files may need the same edit.

</details>

## The change

<details>
<summary>Four steps, all in test code.</summary>

1. Every test that makes its result in one of the four other ways calls `make_check_result(...)` instead.
2. When a test needs a value the function cannot set yet, the function gains that value. No second function is added.
3. `recordable_check_double` and `make_check_double_recordable` are deleted.
4. The section "Start from the shared situation" in `docs/testing/README.md` says that every test uses `make_check_result`.

A test keeps its own object when that object is not a check result at all. The pull request lists each of those with the reason.

</details>

## Discovery assessment

<details>
<summary>This is a lightweight change. It touches only test code, uses a function that already exists, and changes nothing a player sees.</summary>

- **Outcome:** the next change to `CheckResult` edits one test function, not dozens of test files.
- **Success signal:** the two old helpers are gone. Outside the three folders left out, no test makes a check result in any of the four other ways.
- **Stakeholder provenance:** the maintainer asked for this cleanup after the check display rework. The people affected are those who write and maintain tests.
- **Impact:** test files and one documentation page. It is easy to undo, and it touches no private content and no player-facing text.
- **Lane rationale:** the function already exists and 88 files use it, so there is no design choice to make.

</details>

<!-- discovery:lane=lightweight;state=complete -->



<<<ISSUE #5682>>> Test cleanup: one shared builder per server object in the frontend tests
labels: chore, frontend, tests, status:in-progress, status:implementing, complexity:medium | assigned: TehomCD | opened 2026-12-23 | updated 2026-12-23

## At a glance

- **What:** give the frontend tests for combat, scenes, checks, actions and accounts one shared builder for each object the server sends. The builders live in `frontend/src/test/utils/`, and the private copies in the test files are deleted. #5698 does the same for magic, items, tables, stories, the world builder and character creation.
- **Why:** each test file writes the server's objects out by hand today. When the server gains or loses one field, every one of those files has to be edited, although nothing about the test changed.
- **Measured on two merged pull requests:** in #5437, 20 of the 28 frontend test files changed only because a `strain: null` or `available_strain: null` line was deleted. In #5398, 24 of the 73 changed only because a check field was added or renamed.
- **Size:** about 105 test files and 15 kinds of object. The change touches only test files and two documents. It changes no component, adds no migration, and changes nothing that any test checks.
- **Proof:** the same tests run before and after the change. Their names and their count stay the same, and every one of them passes before and after.
- **Left out:** objects that only the browser holds, such as form drafts and mocked request states. Also `game/attention.test.ts`, which builds the live websocket message, a different object from the one the scene page fetches.

## Discovery assessment

<details>
<summary>Outcome, success signal, impact and why this is the lightweight lane</summary>

- **Outcome:** a developer who adds a field to a server object edits one builder, and the tests that do not care about the field are not touched.
- **Success signal:** no payload in scope has a private builder left in a test file. Adding a required field to one of them gives one type error in one shared file. The affected tests have the same names, count and results as before.
- **Stakeholder provenance:** the maintainer asked for this cleanup after the churn above was measured. The people affected are the developers and agents who write frontend tests. Players see nothing.
- **Impact:** test files, `docs/testing/README.md` and `frontend/src/test/utils/README.md`. Reverting the pull request undoes all of it. The risk is a test that still passes but no longer sets up the case its name describes. So a test keeps every value that differs from the shared default, except a value that neither the component nor the test reads. The pull request lists those exceptions.
- **Lane rationale:** lightweight. The outcome is fixed, the pattern already exists for the combat tests on the server side (`make_fight`, #5584), and nothing here needs a product decision.

</details>

<!-- discovery:lane=lightweight;state=complete -->

## What is wrong today

<details>
<summary>The same object is written out by hand up to 16 times</summary>

A scan of the test files on `main` counted the functions that build a server object by hand. It looked for objects that three or more private functions build:

| Object | Private builders | Constants that write the whole object out |
|---|---|---|
| `PlayerAction`, an action the player can take | 16 | 8 |
| `Interaction`, one pose or line in a scene | 14 | 4 |
| `EncounterDetail`, a fight | 10 | 5 |
| `MyRosterEntry`, one of the player's characters | 9 | 21 |
| `Participant`, a character in a fight | 7 | 0 |

The other ten objects here have fewer private builders. The table in #5698 lists the objects it covers.

The header of `frontend/src/test/utils/playerActionFixtures.ts` calls this the convention, so each new test file copies the pattern.

</details>

## What changes

<details>
<summary>One builder per object, one way to call it</summary>

Before, in each test file:

```ts
function makeInteraction(marks) {
  return { id: 1, persona: {...}, check_lines: [], act_marks: marks /* and 18 more fields */ };
}
```

After, in each test file:

```ts
import { makeInteraction } from '@/test/utils/interactionFixtures';

makeInteraction({ act_marks: marks });
```

1. Each builder has a complete default and takes one argument, the fields that differ.
2. The default is typed with the type the page itself uses, which for most objects is generated from the server's schema. A new required field is then one type error in the shared file.
3. Every private copy is deleted, and constants that wrote a whole object out call the builder too.
4. Five browser specs in `frontend/e2e/` each declare a `NYX` constant that `frontend/e2e/support/gameHarness.ts` already exports, and four of them also copy its `CHARACTER` constant. They import both.
5. The header of `playerActionFixtures.ts` and `frontend/src/test/utils/README.md` describe the new rule, and `docs/testing/README.md` names the builders under "Start from the shared situation".

</details>



<<<ISSUE #5684>>> Documentation cleanup: INDEX.md becomes a short index, and each fact is written in one place
labels: documentation, tech-debt, status:in-progress, status:implementing | assigned: TehomCD | opened 2026-12-23 | updated 2026-12-24

## At a glance

- **What:** a cleanup of the system docs, so that each fact about the game's code is written down in one place. `docs/systems/INDEX.md` becomes a short index that says what each system is for and where to read about it.
- **Size:** `INDEX.md` has 12,898 lines and about 100 sections today. The PR rewrites that file and moves facts into the documents beside it. It changes no behavior and adds no migration.
- **Proof:** for each system, one agent checks the old section against the code, and a second agent compares the old and new text to look for a lost fact. The PR lists every false statement that was removed.
- **Left out:** the `CLAUDE.md` files inside code folders, the glossaries and the roadmap. A later pass covers them. This PR changes them only to repair a link.

<!-- discovery:lane=lightweight;state=complete -->

## Discovery assessment

<details>
<summary>Who asked, how we know it worked, and why this is the lightweight lane</summary>

- **Outcome:** someone who changes a feature updates one system document. They edit `INDEX.md` only when a system or one of its main entry points is added, renamed or removed.
- **Success signal:** `INDEX.md` is short enough to read in one sitting, every system in it links to its own document, and no link to the old text is broken.
- **Stakeholder provenance:** the owner asked on 2026-12-23 for fewer places to change per feature, and said the docs "lack cohesion or value" and are "constantly being updated as some lumbering mess". The agents and people who read the docs are the affected users. A maintainer reviews the PR.
- **Impact:** documentation only. Nothing a player sees changes, and reverting the PR brings the old text back.
- **Lane rationale:** the shape is the owner's request and no product choice is open. One sentence in the root `CLAUDE.md` has to change to match. It sits in its own last commit, so a maintainer can approve it on purpose or drop it alone.

</details>

<details>
<summary>What is wrong today, and the example and numbers that show it</summary>

`INDEX.md` changed in 73 of the last 162 commits on `main` (counted on 2026-12-23). It began as a quick reference. It now repeats signatures, rules and history that are also written somewhere else.

One example is `take_damage` in `src/world/vitals/`. It is the one way harm that can kill lowers a character's health, so every source of that harm has to call it. That rule and the function's signature appear in `docs/systems/INDEX.md` and in `src/world/vitals/CLAUDE.md`. `docs/systems/magic.md`, `docs/systems/areas.md` and `src/world/vitals/AGENT_GLOSSARY.md` tell parts of the rule again. A change to that function means five edits, and a reader who finds two versions cannot tell which one is current.

An audit of eight recent PRs counted 147 edits to docs. Up to 57 of them only repeated a fact that the same PR had already written in another document.

Some systems have no document of their own, so `INDEX.md` is the only place their facts live. Combat, vitals, missions and buildings are examples.

</details>

<details>
<summary>What the PR does</summary>

1. Puts each kind of fact in one place. A function's docstring says what the function takes, returns and refuses. `docs/systems/<system>.md` says how the system behaves. `INDEX.md` says what the system is for in one or two lines, names its main entry points without signatures, and links to the document.
2. Checks every fact in an old `INDEX.md` section against the code before cutting the section. A true fact that lives nowhere else moves into the system document, and a system without a document gets one. A repeated or false statement is dropped.
3. Points every reference to the old `INDEX.md` text at the place where the fact is now written. Those references are in docs, skills and code comments.
4. Changes the sentence in the root `CLAUDE.md` that tells agents to update `INDEX.md` for every model, service, enum, exception and endpoint. This is the last commit and stands alone.

</details>



<<<ISSUE #5691>>> Cleanup: one function for every way a character is hurt
labels: epic:vitals, backend, status:in-progress, status:implementing, complexity:high, refactor | assigned: TehomCD | opened 2026-12-23 | updated 2026-12-23

## At a glance

- **What:** every place in the code that hurts a character will call one function, `deal_harm(sheet, harm)`. Today ten places each call two functions in a row and work out part of the death rule themselves.
- **Why:** #5664 added one rule, "anima absorbs lethal damage". The rule is a single file of 98 lines, but the change touched 153 files, partly because there was no single place to put it.
- **What players will notice:** nothing, except one rare case described next.
- **The one deliberate difference:** a character already at 0 health or below falls, and somebody softens the fall so it does no damage. Today the landing still rolls a death check, though it hurt nobody. After this change it does not, the same as every other harm that does no damage.
- **Size:** two pull requests. The second is built on the first, and neither has a migration.
- **How it will be proved:** the existing journeys for falls, battles, fights and wounds pass unchanged, and a new test runs over every kind of harm.

<!-- discovery:lane=lightweight;state=complete -->

## Discovery assessment

<details>
<summary>Why this is lightweight although it touches the code that decides who dies.</summary>

- **Outcome:** a developer adds or changes a rule about harm in one package, and it applies to every way a character can be hurt.
- **Success signal:** if the rule from #5664 were built on this change, it would need one new file, one call to it inside the package, its tests and its docs.
- **Stakeholder provenance:** the maintainer asked for it after seeing how many files #5664 touched. Developers and agents are the people affected. A maintainer reviews both pull requests.
- **Impact:** falls, battles, fights, poison, traps, exhaustion and lethal outcomes all go through the changed code. This is the path on which characters are wounded, knocked out and killed, so a mistake here would matter to players. No data changes, and a revert undoes it.
- **Lane rationale:** the outcome is explicit and no product choice is open. The one case where play differs is stated above: a landing that does no damage follows the rule every other harm of 0 already follows. The risk is in keeping the order of events exactly as it is, which tests can show.

</details>

<!-- spec:start -->

## What happens today

<details>
<summary>Ten callers, two calls each, and the death rule repeated in every one.</summary>

Each caller first calls `take_damage`, which lowers health and lets anima absorb part of a lethal blow. It then calls `process_damage_consequences`, which rolls for a wound, death and a knockout. The caller passes who caused the harm to both, and works out for itself whether the death check applies.

The callers are:

- exhaustion
- traps and other harm a place does
- an outcome that can kill
- a fall
- a vehicle that breaks up in a battle
- a failed action in a battle
- poison and other damage each round
- a hit from an NPC in a fight
- a hard landing after being sent flying
- a blow reflected at the attacker

In a fight, other things happen between the two calls. Wards strike back, a god may answer, and allies may surge. Those answers can change whether the character is knocked out, so the order matters.

</details>

## What changes

<details>
<summary>One value, one function, and one place for what a fight adds.</summary>

1. `Harm` carries the amount, the damage type and who caused it. It lives in the new package `world/vitals/harm/`.
2. `deal_harm(sheet, harm)` owns every step all harm shares: it lowers health, lets rules absorb some of it, decides whether the blow may kill, rolls the injuries, records them and tells the character.
3. A kind of harm supplies only what differs. A place's harm stops at 1 health. A blow in a fight lets wards strike back, gods answer and allies surge after health is lowered and before the injury rolls.
4. All ten callers move to `deal_harm`. The two old functions are no longer available to other packages.
5. The second pull request covers the code that carries harm from one place to another: poison each round, traps, vehicles that break up, and harm that waits so somebody can step in. Today this code passes the cause along separately. It will pass the same `Harm` on.

`apply_clamped_chronic_damage` stays as the one named exception. It moves into the same package. Slow poison and the blood rituals use it. It always stops above the health at which a character can be knocked out, and it never injures.

</details>

## How it is checked

<details>
<summary>Journeys that must pass unchanged, and two new tests.</summary>

- The existing journeys pass, and nothing they expect is changed. They cover falls, battles, NPC hits, wounds, characters who lose control, and anima that absorbs damage.
- One test runs over every kind of harm and checks that a rule placed in `deal_harm` reaches it. A new kind that is not listed there fails the test.
- One test states that a landing that does no damage rolls no death check.

</details>

<!-- spec:end -->



<<<ISSUE #5698>>> Test cleanup: shared builders for magic, item and story tests
labels: chore, frontend, tests, status:in-progress, status:spec-draft, complexity:medium | assigned: TehomCD | opened 2026-12-23 | updated 2026-12-24

## At a glance

- **What:** give the frontend tests for magic, items, tables, stories, the world builder and character creation one shared builder for each object the server sends. The builders live in `frontend/src/test/utils/`, and the private copies in the test files are deleted.
- **Why:** each of these test files writes the server's objects out by hand today. When the server gains or loses one field, every one of those files has to be edited, although nothing about the test changed. #5682 has the measurements.
- **Why a second issue:** #5682 covers the combat, scene, check, action and account objects. One pull request for both issues would change about 180 files, and that is too much for one review. The two pull requests can merge in either order.
- **Size:** about 100 test files and 21 kinds of object. The change touches only test files and one document. It changes no component, adds no migration, and changes nothing that any test checks.
- **Proof:** the same tests run before and after the change. Their names and their count stay the same, and every one of them passes before and after.
- **Left out:** objects that only the browser holds, such as form drafts and mocked request states.

## Discovery assessment

<details>
<summary>Outcome, success signal, impact and why this is the lightweight lane</summary>

- **Outcome:** a developer who adds a field to a server object edits one builder, and the tests that do not care about the field are not touched.
- **Success signal:** none of the 21 objects has a private builder left in a test file. The affected tests have the same names, count and results as before.
- **Stakeholder provenance:** the maintainer asked for this cleanup, and #5682 records why. The people affected are the developers and agents who write frontend tests. Players see nothing.
- **Impact:** test files and `frontend/src/test/utils/README.md`. Reverting the pull request undoes all of it. The risk is a test that still passes but no longer sets up the case its name describes. So a test keeps every value that differs from the shared default, except a value that neither the component nor the test reads. The pull request lists those exceptions.
- **Lane rationale:** lightweight. The outcome is fixed, #5682 sets the pattern, and nothing here needs a product decision.

</details>

<!-- discovery:lane=lightweight;state=complete -->

## What is wrong today

<details>
<summary>The same object is built by up to 9 private functions</summary>

A scan of the test files on `main` counted the functions that build a server object by hand. These are the objects this issue covers that have the most copies:

| Object | Private builders | Constants that write the whole object out |
|---|---|---|
| `ItemInstance`, an item someone owns | 9 | 0 |
| `Thread`, a magical thread | 9 | 3 |
| `GMTable` | 8 | 2 |
| `Beat`, one step of a story | 6 | 1 |
| `WorldBuilderRoom` | 6 | 3 |

The other 16 have three to five private builders each.

</details>

## What changes

<details>
<summary>One builder per object, one way to call it</summary>

1. Each builder has a complete default and takes one argument, the fields that differ. A test writes `makeThread({ level: 3 })`.
2. The default is typed with the type the page itself uses, which for most objects is generated from the server's schema. A new required field is then one type error in the shared file.
3. Every private copy is deleted, and constants that wrote a whole object out call the builder too.
4. `frontend/src/test/utils/README.md` lists the new builders.

</details>



<<<ISSUE #5743>>> Cleanup: remove the AI tells from the almanach, the roster, and the front pages
labels: chore, frontend, status:in-progress, status:spec-draft | assigned: TehomCD | opened 2026-12-24 | updated 2026-12-24

## At a glance

- **What this is:** one area of #5627. This change reads every line on the almanach, the roster, the front page, the codex, help, organizations, buildings, and mail. It deletes each one that sounds written by an AI.
- **Why:** the owner on 2026-12-23: "Finding and mercilessly killing those grating AI tells is somewhat more important than our graphical layout". The full ruling and the rules for what stays are on #5627.
- **What a player sees change:** fewer lines on the screen, labels in ordinary words and ordinary case, and no dots between phrases.
- **What does not change:** the fonts, the colors, the layout, the panels, and what any control does.

It uses the shared label style and the shared component that the scenes and play change adds.

## Discovery assessment

<details>
<summary>The owner has stated the outcome</summary>

- Outcome: nothing in this area reads as written by an AI, and it has no small capital label, no title that repeats the page, and no middle dot between phrases.
- Success signal: a last read of every line that remains finds none worth cutting. Before and after pictures show the label changes.
- Stakeholder provenance: the owner set the outcome and the order in the two rulings quoted on #5627.
- Impact: words and label styling only. No behavior, permission, data, or API changes.
- Lane rationale: lightweight. It is one kind of change with a stated outcome, and any line can be put back.

</details>

<!-- discovery:lane=lightweight;state=complete -->



<<<ISSUE #5841>>> New feature: a mission's fight can go on when a player drops out
labels: status:in-progress, status:spec-draft | assigned:  | opened 2026-12-25 | updated 2026-12-25

<!-- discovery:lane=standard;state=awaiting-stakeholder -->

**At a glance**

- Some missions lead to a fight that no GM runs. The fight waits for every player's choice.
- When one player drops out, everybody else is stuck. A lost connection pauses the fight until that player is back. A player who walked away from the keyboard is waited for with no end.
- Now the others can press **Go on without them**. The missing player's character then makes a plain attack each round, and cannot die while the player is away.
- A duel between two players, a fight with a GM, and a battle are not part of this. A duel gets an issue of its own.

<!-- spec:start -->

<details open>
<summary>What the players see</summary>

1. The fight panel already says "The fight is paused. The fight waits for Wynn." Under that line there is now a button, **Go on without them**. Any player in the fight can press it. One press is enough.
2. The button also appears when the fight is not paused, but the only choices still missing belong to players who are away.
3. After the press, Wynn's character attacks in every round until Wynn is back.
4. When Wynn does anything in the game again, Wynn chooses for the character from the next choice on.
5. If a second player drops out later, the fight stops again, and the others decide again.
6. On telnet the status of the fight shows the same line, and one word does the same as the button.

</details>

<details>
<summary>The rules</summary>

- **Away** means one of three things: the player has no connection, the player typed `afk`, or the Who list shows the player as idle. The Who list does so after 15 minutes without any input, so no new number is added.
- **The attack** is a Strike with the weapon in the character's hand, or with bare hands. It goes to the nearest enemy within reach. The character casts nothing and spends no anima. With no enemy in reach the character does nothing that round.
- **Enemies pick somebody else** while a player is away. An attack that hits everybody can still hurt the character, but cannot kill them or knock them out.
- **The fight never goes on with nobody there.** A round resolves only after a player who is present has made a choice. If the only fighters left standing are away, the fight waits for them, as it does today.
- **Nothing starts by a clock.** The fight goes on only because a player pressed the button (ADR-0004).
- The press is remembered in memory only. After a restart of the server the others press again.

</details>

<details>
<summary>Where it is built</summary>

Each of these exists today and is extended. No new table or column is needed.

| Part | Where |
|---|---|
| The pause and whom it waits for | `src/world/combat/services/encounter/pause.py`, `players_away` in `src/world/roster/services/presence.py` |
| Whom a round waits for | `_nobody_left_to_wait_for` in `src/world/combat/services/encounter/readiness.py` |
| Which fights have no GM | `fight_goes_on_by_itself` in `going_on.py`, without its duels |
| The attack | `declare_strike` in `src/world/combat/services/declarations/strike.py` |
| Whom enemies may pick | `untargetable_participant_ids` in `src/world/combat/services/npc/npc_targeting.py` |
| Idle on the Who list | `idle_bucket` and the `afk` marker in `src/world/scenes/presence.py` |
| The line and the button | `frontend/src/combat/components/PauseNotice.tsx` |

The builder checks first that a choice made on the web page counts as input for the Who list, so that a player who only clicks is not shown as idle.

</details>

<details>
<summary>Verification</summary>

- One journey has three players in a mission's fight. One loses the connection and the others go on. The third character attacks. Then the player comes back and chooses again. The journey uses the web and telnet.
- The same journey runs with a player who is connected but idle.
- A property test: whatever the enemies do, a character whose player is away is neither killed nor knocked out.
- The builder plays it with the real server and three browsers. Pictures show the line and the button.

</details>

<!-- spec:end -->


--- comment 2026-12-25 by TehomCD
On hold since 25 December 2026: this needs more design thought before anyone builds it. In the draft an absent character only makes plain weapon attacks, and a character without magic is of little use in a fight. What an absent character does, and with which magic, is the open point.
