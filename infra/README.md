# Arx II Infrastructure — "the button"

This directory is the **turnkey production stand-up** for Arx II: OpenTofu (Linode + Cloudflare) +
Ansible, driven by one command. It is **built and statically validated with no cloud account**;
nothing here can run against real infrastructure until the prerequisites below are satisfied.

## What the button is

**Primary (one-click): a GitHub Actions workflow.** On github.com, open this repo →
Actions → "Stand up infra" → **Run workflow**. It pauses for a required-reviewer
approval on the gated `prod` environment, then runs — no local toolchain, no tokens
on your machine, no terminal. It is a thin wrapper that injects the stored
Environment secrets and invokes the exact same script below (one source of truth).

**Equivalent fallback (local):**
`scripts/standup.sh` = validate prerequisites → `tofu apply` (apply-only) → `ansible-playbook site.yml` → `scripts/smoke.sh` on the box (read-only checks of the live site).
Local toolchain: `tofu`, `ansible-playbook` (+ collections), `ssh`, **`jq`** (parses the single
`tofu output -json` read into the generated inventory/group_vars — preinstalled on GitHub-hosted
`ubuntu-latest` runners, so the CI button needs no extra install step; a local fallback run may
need `apt install jq`/equivalent), and `python3` with PyYAML (validates the generated group_vars
file parses as YAML before handing it to Ansible — already a transitive dependency of
`ansible-core`, so nothing extra to install if `ansible-playbook` is already set up locally).

- **Apply-only and safe to re-run.** It never runs `tofu destroy`, never restores data, never
  re-initialises an existing database. Pressing it twice is a no-op, not a reset.
- **It deploys the newest release unless told otherwise** (#6241, "Releasing a version" below).
  The `ref` input starts at `latest`. It also takes a version (`v0.4.0`), `main` for an urgent
  fix, or a commit SHA to recover a database the migration generation guard refused (ADR-0276) -
  see "Recovering a guard-refused database" below. A SHA works but forgoes the shallow clone
  (Ansible only shallow-clones branches and tags) and logs a warning.
- **It reloads, except when the Portal has to load the change.** `evennia reload` restarts
  only the Server; the Portal keeps the code it booted with. The deploy fingerprints the
  Portal-loaded files in the release (`src/server/portal/**` and the Portal-read
  `settings.py` keys) and does a full `systemctl restart` (players drop once) when that
  fingerprint moved or was never stamped. The `full_restart` input forces the restart by
  hand for a Portal-side change already deployed through a reload (#3863, ADR-0291). After
  either path the converge probes the public websocket and fails if the keepalive ping is
  not seen before the edge's idle timeout.
- **SSH identity.** The very first converge (brand-new host) connects as `root` — Linode injects
  the operator's key there via cloud-init before `arxadmin` exists. That first run's `base` role
  creates a dedicated `arxadmin` sudo user and installs the admin key(s) there; `ssh_hardening`
  then disables root login. Every later run connects as `arxadmin` instead — `standup.sh` probes
  both (non-destructively, `select_ssh_user()`) and picks whichever answers, so the operator never
  hand-edits the inventory user. The `arxii` service account stays a non-login (nologin) user.
- **Restore is deliberately separate.** Disaster recovery is `scripts/restore.sh`, a distinct,
  human-gated tool that refuses to run without an explicit `--i-understand-this-overwrites` flag.
  It is *not* reachable from the button. It terminates existing connections and drops/recreates the
  target database before restoring (a half-applied plain-SQL restore can otherwise pass a naive
  "has tables" check), then verifies both `django_migrations` row-count and a floor of public
  tables. When restoring into the box's own local Postgres (the default, `RESTORE_TARGET_HOST=
  127.0.0.1`), it stops `arxii.service` first and restarts it afterward — even on failure, via a
  trap.
- **Rehearsal proves restore works, without ever touching prod or your machine.**
  `scripts/restore-rehearsal.sh` spins up an ephemeral stage box (separate Terraform state and
  credentials), installs Postgres on it, then runs `restore.sh` *on that box over SSH* — restoring
  into the stage box's own loopback Postgres, never the operator's local machine (the original bug
  this rework fixed: `RESTORE_TARGET_HOST` defaulting to `127.0.0.1` used to mean "whoever invoked
  the script"). It rehearses both the Linode and R2 copies in one run, then always tears the stage
  down (trap, even on failure).
- **Telnet:** TLS-only. A TLS-capable MUD client (Mudlet, TinTin++, etc.) is required; the bare
  `telnet` command-line binary is intentionally unsupported. Plaintext telnet is closed.
- **Single entry point — state has no locking.** The S3-compatible backend (Linode Object
  Storage) does not support Terraform state locking. Never run the local `standup.sh` fallback
  while the CI button may be running (or vice versa) — a concurrent `tofu apply` against the
  same state can corrupt it. Treat the GitHub Actions button as the one true entry point; use
  the local fallback only when you know the button isn't running (its `concurrency` group
  serializes runs of itself, but cannot see a local run).

## Releasing a version

1. On GitHub open Releases, then "Draft a new release". Type the next version as a new tag
   (`v0.4.0`) and press "Generate release notes". GitHub lists the merged pull requests under
   "What's Changed".
2. Write what players should read **above** that heading. Only that text reaches the site's
   `/patch-notes` page; a release with nothing above the heading is left off it. Keep the
   heading as GitHub wrote it, because the page cuts the text there.
3. Publish the release, then press the button. Publish just before pressing it: the page shows
   the notes within five minutes of publishing, deployed or not. Notes can still be edited after.

- **Numbers:** the first stays 0 during alpha and becomes 1 when the game opens; the second
  goes up for an ordinary release; the third goes up for an urgent fix between releases.
- **`latest` is GitHub's own "latest" release.** Drafts and releases ticked "Pre-release" are
  never it, and never on the page. Until a first release is published, `latest` deploys `main`.
- **After pressing `main` for an urgent fix, publish a release that contains it.** Until then an
  ordinary press refuses, because the newest release is older than what is live.
- **Going back to an older version returns the code, never the database.** The older code then
  runs on the newer tables. That works only if no newer migration dropped or renamed something
  it reads, or added a required column without a `db_default`, because its inserts then fail.
- **What is deployed now** is the "Deployed version" note on the last green run's page. Skip a
  run whose note says `none (dry run)`. The run's own commit is only the branch it was started from.

## Human prerequisites checklist (do these once, before pressing the button)

- [ ] LLC formed.
- [ ] **Accounts created, each with 2FA enabled:** Linode, Cloudflare (with R2 enabled),
      Resend (transactional email), GitHub.
- [ ] **Domain registrar:** 2FA enabled **and registrar lock on**.
- [ ] API tokens placed in their documented secret locations — **never committed to the repo**.
- [ ] **The Linode API token is used only operator/CI-side to run the button. It is NEVER placed
      on the production box.**
- [ ] **SSH admin keypair generated and pasted into the gated `prod` Environment**
      (see "Generating the SSH admin key" below). Keep the *private* key in your
      password manager — it is your emergency break-glass into the host if Ansible
      ever can't reach it. (The operator does not type any password at button-time;
      the secrets below come from the gated GitHub Environment, gated on a
      required-reviewer approval before the job starts.)
- [ ] **DECISION — SSH admin source CIDR allowlist:** defaults to `0.0.0.0/0` (open to the
      internet, behind key-only auth + fail2ban). Consciously decide whether to restrict it to a
      known admin CIDR. This is a real decision, not a default to ignore.
- [ ] Domain nameservers delegated to Cloudflare.
- [ ] **Resend sending domain added, and its records copied into `resend_records`.** On the
      domain's DNS page choose **Manual setup**, not the Cloudflare auto-configure button —
      auto-configure writes the records into the zone itself and collides with the
      `cloudflare_dns` module (and grants Resend standing write access to the zone that also
      points at the game server). Paste every row verbatim, including the return-path SPF TXT
      and the bounce-feedback MX; only the MX takes `priority`. Do not hand-add them in
      Cloudflare either. The domain stays **unverified** until the first `tofu apply` publishes
      them, which cannot happen before the compute instance exists (the module takes the origin
      IPs from `module.compute`) — that pending state is expected, not a fault.
- [ ] One-time Terraform remote-state bootstrap run (`terraform/bootstrap/`, see its README).

## Credential hygiene

- **Provisioning tokens are STANDING credentials** (`TF_LINODE_TOKEN`,
  `TF_CLOUDFLARE_API_TOKEN`): the button is the daily deploy vehicle and its
  tofu step consumes both tokens on every run, so mint-per-run is not viable.
  (Ruled by Tehom 2026-08-17, superseding the original revoke-after-every-run
  checklist written when stand-ups were assumed rare.) The per-run control is
  the gated `prod` Environment itself — a human approves every run before any
  job can read the secrets. The standing-risk controls are:
  - **Scope tight:** Cloudflare token zone-scoped to the prod zone with
    exactly the scopes listed under its secret entry above; Linode token
    scoped as narrowly as Linode allows.
  - **Expire and rotate on a calendar:** mint with ~1-year expiry; rotate
    quarterly or on any suspicion of compromise (revoke at the provider, not
    just replace the secret).
- [ ] The **runtime app secrets stay** (`ARXII_PG_PASSWORD`, `ARXII_DJANGO_SECRET_KEY`,
      the Cloudinary trio, `ARXII_RESEND_API_KEY`, the R2 credential, the SSH admin
      private key, etc.).
      Unlike the provisioning tokens above, these are long-lived: the running game needs
      them every day. Rotate only on suspicion of compromise. Do **not** pass them as
      workflow inputs (dispatch inputs are unmasked — they belong in Environment Secrets,
      where they are GitHub-encrypted and exposed only to the approved job).
- Note: fully keyless (GitHub OIDC, no stored token) is not cleanly available for Linode,
  so short-lived + revoke-after is the realistic best posture, not OIDC.

## GitHub Environment secrets (gated `prod`)

NAMES ONLY below — never values (safe in this public repo). All live in the
gated `prod` GitHub Environment (required-reviewer approval before any run).
They are exposed ONLY to the approved job, never echoed, never `--extra-vars`.

**Pre-stored by the operator — provisioning (tofu step; operator/CI-only,
NEVER reach the box; standing credentials — see "Credential hygiene"):**
- `TF_LINODE_TOKEN` — Linode API token
- `TF_CLOUDFLARE_API_TOKEN` — Cloudflare API token. Since the zone-security
  module (#3205) it needs, beyond the DNS scopes: **Zone Settings: Edit** and
  **Bot Management: Edit** (scoped to the zone). Without them the tofu step
  fails on `cloudflare_zone_settings_override` / `cloudflare_bot_management`.
  Since backup retention (#3152) it also needs **Workers R2 Storage: Edit**
  (account-level), which lets the button read and set the R2 bucket's
  lifecycle rules. Without it the rule that expires the extra dumps under
  `recent/` is not set: every press logs a warning while R2 retention is off,
  and refuses once it is on. A press also refuses when it cannot read the rules.
- `TF_STATE_S3_ACCESS_KEY`, `TF_STATE_S3_SECRET_KEY` — the Object Storage key
  for the remote-state bucket (created manually in bootstrap; scoped to that
  bucket only)

**Pre-stored by the operator — runtime app secrets (ansible step → exported
as `ARXII_*` on that step ONLY; rendered to the 0600 on-box EnvironmentFile;
long-lived, rotate on suspicion):**
- `ARXII_PG_PASSWORD`, `ARXII_DJANGO_SECRET_KEY`,
  `ARXII_MFA_SECRETS_KEY` (Fernet key for 2FA secrets; generate with the
  python one-liner in `src/.env.example`),
  `ARXII_CLOUDINARY_CLOUD_NAME`, `ARXII_CLOUDINARY_API_KEY`,
  `ARXII_CLOUDINARY_API_SECRET` (three discrete secrets — settings.py's
  `cloudinary.config()` reads each individually via `env()`, so a single
  combined `CLOUDINARY_URL` would be silently ignored, not an error),
  `ARXII_RESEND_API_KEY`, `ARXII_OFFBOX_ALERT_TOKEN`
- `ARXII_PG_PASSWORD` also feeds a *derived*, non-secret-named env var:
  `secrets_vault` renders `DATABASE_URL=postgres://arxii:<urlencoded
  password>@127.0.0.1:5432/arxii` on-box (django-environ's `env.db()` reads
  `DATABASE_URL` directly — settings.py has no discrete-`PG*`-vars path).
  The password is passed through Ansible's `urlencode` filter so special
  characters (`@`, `:`, `/`, etc.) in a generated password survive URL
  parsing intact — if you ever hand-set `ARXII_PG_PASSWORD` yourself rather
  than letting a generator produce it, any of those characters is safe to
  use; the encoding step handles it. `POSTGRES_PASSWORD` (the discrete var)
  is *also* still rendered — the postgres role's own tasks, the backup
  script, and psql's `PGPASSWORD` all read that key directly, never
  `DATABASE_URL`.
- `ARXII_CADDY_CF_DNS_TOKEN` — Cloudflare **DNS-edit-scoped** token used by
  Caddy for ACME DNS-01 (distinct from the provisioning Cloudflare token;
  needed because Cloudflare proxies the web hostname so HTTP-01 won't work)
- `ARXII_R2_ACCESS_KEY_ID`, `ARXII_R2_SECRET_ACCESS_KEY` — the SEPARATE,
  out-of-band R2 credential (distinct from Linode, scoped to the offsite
  bucket; this is what makes the 3-2-1 independent)
- `ARXII_DJANGO_SUPERUSER_PASSWORD` — password for the first-run Django/Evennia
  superuser; consumed once by `python -m django createsuperuser --noinput`, then
  long-lived (it's still the correct password if you ever delete/recreate the
  superuser). That command resolves to `core_management`'s override, which heals
  the row Django's version leaves without Evennia's first-save setup (#3812: the
  bare row could log in and run no command); the server-start sweep heals any
  such row on every deploy regardless. Username + email are non-secret Variables (see below) so they
  default sensibly without you touching the Environment Variables page; just
  the password is a Secret.
- `ANSIBLE_SSH_PRIVATE_KEY` — private half of the SSH admin keypair Ansible uses
  to reach the host. See **"Generating the SSH admin key"** below for one-time
  setup steps (this is a chicken-and-egg: you generate the key, Terraform tells
  Linode to inject the matching public half into the new instance at first boot)

**Pre-stored by the operator — OPTIONAL (#2236 Phase 5; missing/empty just
disables the feature, never refuses the converge — `secrets_vault`'s
`secrets_map_optional`, not `secrets_map`; not in `standup.sh`'s
`REQUIRED_ARXII`):**
- `ARXII_SENTRY_DSN` — error tracking. Sentry has a free tier; create a
  project at [sentry.io](https://sentry.io) and grab the project's DSN
  under Settings -> Client Keys (DSN). Leave unset to run without Sentry
  (settings.py only calls `sentry_sdk.init()` when this is non-empty).
  `SENTRY_ENVIRONMENT` (prod: `production`; rehearsal: `rehearsal`) is
  derived on-box, not operator-supplied. The release tag is not configured at
  all: each game process reads its commit from its own checkout at startup
  (#5364). Reading errors *back*
  out of Sentry is a separate credential (`SENTRY_AUTH_TOKEN`, an internal-
  integration token) used only by CI and developer tooling, never by the game
  process — see `docs/operations/sentry-triage.md`.
- `ARXII_STAFF_NOTIFICATION_EMAILS` — who gets the mail about a new roster
  application or a new character: addresses separated by commas (#5751).
  Set it as a secret and not as a Variable, because the addresses are
  personal and the repository is public. A changed value reaches the server
  on the next press of the button. Leave it unset to send no staff mail.
- `ARXII_STAFF_ALERT_DISCORD_WEBHOOK` — the Discord webhook for urgent staff
  alerts (#6242, [submissions.md](../docs/systems/submissions.md)). In Discord:
  the channel's settings, Integrations, Webhooks, New Webhook, Copy Webhook URL.
  The downtime notices come from the outside monitor behind
  `ARXII_OFFBOX_ALERT_TOKEN`, so they need no webhook here; the two may share a
  channel. Anybody who has the address can post there, so store it as a secret.

**Pre-stored by the operator — ansible-step-only, never written to the app's
own EnvironmentFile (#3153; a third category alongside "on-box runtime"
above and "tofu-step-only" below — the running Django/Evennia process never
needs this, only the one Ansible task that clones the checkout does):**
- `ARXII_CONTENT_REPO_TOKEN` — a GitHub **fine-grained PAT**, scoped to
  *only* the private lore repo, **Contents: Read-only** permission. Consumed
  once per converge by the `content_repo` role via `lookup('env', ...)`
  (`no_log: true`) and deliberately never written to the box's own
  `/etc/arxii/arxii.env` (what the running app process reads) — see
  "Content-repo checkout credential" below for how to mint it. The token is
  injected into `git` via its environment-variable config mechanism
  (`GIT_CONFIG_COUNT`/`GIT_CONFIG_KEY_n`/`GIT_CONFIG_VALUE_n`, set through
  Ansible's `environment:` task keyword) as an HTTP `Authorization: basic`
  header, for the duration of that one clone/pull subprocess only — it is
  never written to any file, not the app's EnvironmentFile, not the
  checkout's `.git/config`, not anywhere, so no scrubbing step is needed.

**NOT pre-stored — produced by the tofu step at run time and piped into the
ansible step's env in-memory (masked, never to disk/log):**
- `ARXII_BACKUP_WRITER_ACCESS_KEY`, `ARXII_BACKUP_WRITER_SECRET_KEY` — the
  Linode primary-backups writer key (the `object_storage` module emits these
  as sensitive `tofu output`s; the button wires output → ansible env)

**Non-secret config** (domain, bucket labels, `cloudflare_account_id`,
public `authorized_keys`, `dmarc_rua`, `resend_records`, `ssh_admin_cidrs`,
`ARXII_DJANGO_SUPERUSER_USERNAME`, `ARXII_DJANGO_SUPERUSER_EMAIL`,
`ARXII_CONTENT_REPO`) goes in repo/Environment **Variables**, not Secrets.
The superuser username/email default to `arxii_admin` / `admin@example.invalid`
if you leave the Variables unset — fine for a private playtest box, override
for prod.

- `ARXII_SSH_ADMIN_CIDRS` — **required**, maps to `TF_VAR_ssh_admin_cidrs`. A
  JSON array of operator CIDRs, e.g. `["203.0.113.10/32"]`. `standup.sh`'s
  preflight refuses to run at all if this is unset/empty — the SSH admin
  allowlist is a conscious decision (see the checklist above), not a
  default to leave unmade.
- `ARXII_ACME_EMAIL` — optional; Caddy's ACME account email. Defaults to
  `admin@<domain>` if unset.
- `ARXII_RESEND_RECORDS` — **required for mail to work**, maps to
  `TF_VAR_resend_records`. A JSON array of every row on Resend's domain page,
  taken from its **Manual setup** view — never its Cloudflare auto-configure
  button, which writes the records itself and collides with the
  `cloudflare_dns` module. `priority` is set on the MX row only:
  ```
  [{"type":"TXT","name":"resend._domainkey","value":"p=MIGf..."},
   {"type":"TXT","name":"send","value":"v=spf1 include:amazonses.com ~all"},
   {"type":"MX","name":"send","value":"feedback-smtp.us-east-1.amazonses.com","priority":10}]
  ```
  Leave it unset and the workflow substitutes `[]`, the apply succeeds, and
  the sending domain silently never verifies — so no registration or
  password-reset mail ever leaves the box.
- `ARXII_WEB_HOSTNAME` / `ARXII_TELNET_HOSTNAME` — optional; default to `play`
  and `telnet`. Both are substituted in the workflow rather than left to the
  tofu default, because an unset GitHub Variable renders as an empty string,
  and an empty hostname would place the record at the zone apex.
- `ARXII_CONTENT_REPO` — the private lore repo's `owner/repo` slug. Pairs
  with `ARXII_CONTENT_REPO_TOKEN` above; knowing the slug alone grants no
  access without the token, which is what keeps this a Variable rather than
  a Secret. Keeps the slug out of infra config, resolved only via this
  gated Environment Variable — see `docs/systems/content-authoring.md`'s
  "One-time setup" section for the same discipline applied to the
  session-PR push flow.

## What the button actually does to game state (first run vs. re-run)

Before touching the box, `standup.sh` reads `tofu output` and writes a gitignored
`ansible/inventory/group_vars/arxii_prod.yml` (0600) — firewall allow-lists, FQDNs,
bucket/endpoint config, the admin's public keys — so none of that needs hand-editing or
living in the repo; every ansible role's fail-closed asserts (host_firewall,
django_hardening, ...) exist because a role must never silently converge against an empty,
ungenerated config.

**CA dependency update (#4505).** The project requires certifi 2026.10.19 or
newer, and the base role installs uv 0.13.4 with a verified archive checksum.
Apply the base role to update uv on an existing host, then deploy the
updated lockfile to refresh the application venv. Restart the running services
(including the Portal) so they reload the updated CA bundle; a Server reload
alone does not refresh the Portal. Development uses the matching mise uv pin;
the existing CI setup-uv configuration continues to install the latest release.
Linux system and Node trust-policy assessment is tracked separately in #4506.
The supported Linux/Node minimums, devcontainer rebuild procedure and
credential-free validation are documented in
[outbound TLS trust](../docs/operations/tls-trust.md). Applying the repository
change does not by itself update running containers or restart clients.

The deploy is idempotent: re-runs are safe and mostly no-ops. Per release,
after the box itself is provisioned, the app_deploy role runs (in order):

1. **Git checkout** the release ref (the `ref` input, the newest release by default) into
   `/opt/arxii/releases/main`. Every version uses that one folder, whatever its name says: a
   reload keeps the old Portal, whose pidfile and code path stay in the folder it started in.
2. **`uv sync --frozen --no-dev`** — rebuild the project venv from the
   locked `uv.lock` (no implicit resolution drift). Idempotent: a no-op
   if nothing changed.
3. **Frontend build, on-box.** Installs patched Node.js 22.x (NodeSource, signed apt
   keyring) and pnpm (corepack), then
   `pnpm install --frozen-lockfile && pnpm build` for the release's frontend
   bundle. Node is upgraded when below the supported minimum; the frontend rebuild
   recurs every release. **The first deploy takes noticeably longer** than
   subsequent ones as a result. Every press of `main` builds in the one
   directory the live game runs from, and the build empties its output folder
   first. Until it writes the new page, the running game serves the page
   `collectstatic` copied from the build before.
4. **`python -m django migrate --noinput`** — apply Django/Evennia migrations.
   Idempotent: a no-op once everything is applied. The **first** run on a new
   database applies 143 `arxii` migrations at roughly 30-35 seconds each, so
   allow about 80 minutes for it; later deploys apply nothing and return in
   seconds. The task runs detached (Ansible `async`/`poll`) because a dropped
   SSH connection during that window would otherwise kill the migration.
5. **`python -m django collectstatic --noinput`** — gather admin/Evennia
   static files for Caddy. Idempotent.

   Steps 4, 5 and 7 all call `python -m django`, never the `evennia`
   launcher. The launcher runs `check_database()` first, which imports
   `evennia.utils.gametime` and queries `server_serverconfig` at import time,
   and which prompts interactively to create Account #1 when it is missing.
   On a fresh box both conditions hold, so the launcher cannot run the very
   commands that would resolve them. Do not "simplify" these back to
   `evennia <command>`; `acceptance.sh` fails the build if you do.
6. **Atomic symlink** `/opt/arxii/current → /opt/arxii/releases/main` — done
   **last** among the release-prep steps, only after the venv, frontend
   build, migrations, and static collection all succeed against the new
   release directory. Only a first deploy changes the link, because every
   version uses that one folder. After a later deploy fails, the running game
   keeps the code it has in memory, but the folder holds the new files and a
   restart would start them. Press again with a version that works.
7. **Superuser check + create**. If any superuser already exists in the DB
   (the *common* case after the first run), the create step is **skipped
   entirely** — your existing superuser is untouched, password unchanged.
   Only on a truly first run (or after a manual delete) does it create
   one from the `DJANGO_SUPERUSER_*` env vars.
8. **systemd** brings the service up (`evennia start` under the gated
   service user, in the `arxii.slice` cgroup with the memory cap from
   `base_game_memory_max`). On subsequent deploys it `reloads` instead
   of restarting, so the Portal keeps connected players online across
   code/deps/migration changes. The reload is hardened two ways
   (2026-08-23 standup failure): it survives a dropped SSH connection
   (ignore-unreachable + reconnect + retry), and "needs a reload" is
   re-derived from a host-side stamp file (`app_reload_stamp`, written
   only after a post-reload health check against the localhost backend
   succeeds) — so a run that dies on the reload task is fixed by simply
   pressing the button again; the re-run cannot silently skip the reload.
   The reload is `arxii-reload` (#4999): it succeeds only when a new Server
   answers under the same Portal, and it recovers the Server alone for up to
   three minutes first. If that runs out (a wedged Server, the 2026-08-23
   dead-DB-connection incident, is now usually recovered without this), the
   play falls back to a full `systemctl restart`: players drop on that path
   only, and the deploy still lands. If the play dies first, the watchdog
   recovers the game anyway (`docs/operations/ops-access.md`). A reload never restarts the Portal,
   so when the release's Portal-loaded fingerprint (`app_portal_paths`,
   `app_portal_settings_regex`) differs from the stamped one, or the
   operator set `full_restart`, the play restarts instead of reloading
   (#3863). After a reload or restart it runs `tools/ws_idle_probe.py`
   from the controller against the public hostname and fails the converge
   if the edge closes the idle socket before a keepalive ping arrives.

### Recovering a guard-refused database (ADR-0276)

`migrate` is wrapped by a generation guard. When a regenerated migration chain
lands on `main` while production has not yet recorded every migration of the
previous generation, the deploy fails at step 4 with `Migration generation guard:
generation N is partially recorded (K of M migrations)` and names a commit. It
happened on 2026-09-06: production sat at `0227`, `#3651` added `0228`, and the
regeneration (#3662) was cut from that tip, so generation 1 was 227 of 228
recorded. Django cannot cross that gap on its own and the `arxops` account
cannot run `migrate` (it has no Postgres and no shell as the service user), so
the button is the only migrate there is. Recovery is two presses:

1. Press the button with `ref` = the commit the guard names (`COMMITS[N]` in
   `src/world/migrations/_generations.py`, the last commit of the previous
   generation). That deploy applies the missing migrations at the old chain.
2. Press it again with the version (or `main`) you meant to deploy. The previous generation is now fully
   recorded, Django's `replaces` handling marks the new one applied, and the
   deploy lands.

Step 1 briefly runs the older commit in production; it is the code `main` was at
a few hours earlier, so nothing rolls back that a player would notice. Prevent the
whole thing by cutting a regeneration only from a commit production has already
deployed (the rule in ADR-0276 and `docs/evennia-quirks.md`).

What the button **does not** do (deliberately, by-design):
- It does not load any game-content fixtures. The plan is to load those
  via the Django admin site once the superuser exists; that's an
  application-layer concern, not the deploy's job.
- It does not run `tofu destroy`, drop the database, reset the
  superuser, or restore from backup. Disaster recovery is the separate,
  `--i-understand-this-overwrites`-gated `scripts/restore.sh`.
- **It does not open registration.** Alpha starts closed by default (#3054,
  `world.registration.RegistrationConfig`, closed unless a row explicitly
  flips it) — the box being reachable does not mean anyone can self-register.
  Web signup requires a staff-issued single-use invite link
  (`/staff/invites` in the app, once a superuser is logged in) until staff
  flip the singleton toggle to open registration for early access, via the
  Django admin's "Registration Config" entry — no deploy required.

## The `aws` CLI is installed from Amazon's bundle, not apt

Ubuntu 24.04 removed the `awscli` package from the archive. Universe is enabled on the box
and `apt-cache policy awscli` still reports no candidate, so an apt install fails outright:
that is how the 2026-08-15 standup died at the `backups` role with `No package matching
'awscli' is available`.

The `base` role therefore installs **AWS CLI v2** from Amazon's official bundle, pinned to a
version with a `sha256` checksum, using the same `get_url` + verify + install idiom as `uv`
(`base_awscli_version` / `base_awscli_sha256` / `base_awscli_bin`). It lives in `base`, not
in `backups` or `offsite_replication`, because both roles need `aws` and neither should own a
second copy of the install.

Do not "fix" this back to apt, and do not switch to another S3 client casually: `aws` is
called in 11 places across the backup, offsite and restore paths, `infra/scripts/restore.sh`
and `pull_prod_db.sh` included. Changing the tool means rewriting the restore path, which is
the last thing that should acquire untested differences. `acceptance.sh` fails the build if a
role apt-installs `awscli` again, or if the pin loses its version or checksum.

Bumping the version is deliberate work: change both `base_awscli_version` and
`base_awscli_sha256` together. The versioned download URL is byte-identical to the floating
"latest" one, so the pin costs nothing but has to be maintained by hand.

## The live site check at the end of a deploy

`standup.sh` ends by running `scripts/smoke.sh` on the server, over SSH, against the
live domain name (#2236). It asks whether the three services are active and the four
timers are enabled, and whether the built front page, a static file, the admin
sign-in redirect, the websocket and the TLS telnet port answer. It signs nobody up,
sends no mail and leaves no file on the server. Each try opens two pages, and each
page leaves one empty visitor session, as any browser's first visit does.

A failed check is tried three times, twenty seconds apart. If it still fails, the run
turns red. **Nothing is undone: the new version is live.** The list of checks, passed
and failed, is on the run's summary page in GitHub.

- It runs on the server because the firewall admits only Cloudflare to the web ports.
  So it proves the server, the certificate and the site, not Cloudflare or DNS. The
  websocket probe in `app_deploy` goes the public way after each reload.
- A red run did deploy. A recipe that looks for the last green "Stand up infra" run
  finds the one before it, which is the safe direction.

## Ongoing safety nets (after stand-up)

Installed once by the converge, then running unattended on the box:

- **Pre-migration dump** (`app_deploy`, ADR-0237). Every converge applies whatever
  migration reached `main`, unattended, with no operator in the loop. Since alpha the
  database holds authored content that exists in no other copy, so a `RemoveField` or
  `DeleteModel` merged into `main` is a permanent loss the moment this runs. The deploy
  therefore takes a local `pg_dump` immediately **before** `migrate`, and only when
  `migrate --check` says there is something to apply (code-only deploys pay nothing).

  It **fails closed**: a dump that cannot be written, cannot be verified, or would fill
  the disk aborts the play with the migration *unapplied*. A dump that is not verified
  complete is deleted rather than left looking legitimate. It never uploads and never
  restores; it is a short-horizon net (`app_premigrate_keep`, default 5 migrating
  deploys) against the mistake you just shipped, and it is deliberately the one guard
  in the chain that does not depend on anyone having anticipated the failure. Long-
  horizon durability stays the backup + offsite chain's job.

  **To restore from one** (`/var/backups/arxii-premigrate/premigrate-<UTC ts>.sql.gz`,
  root-only): these are plain-SQL dumps in the same format `restore.sh` consumes, but
  `restore.sh` fetches from the bucket and has no local-file mode, so a pre-migration
  dump is applied by hand. Piping plain SQL into an existing schema aborts on the first
  object collision, so the target database must be dropped and recreated first — the
  same reasoning as `restore.sh`'s own drop/recreate step, and the same reason a bare
  "has tables" check is not proof of a good restore. Stop `arxii.service`, drop and
  recreate the database, `gunzip -c … | psql -v ON_ERROR_STOP=1`, then verify
  `django_migrations` has rows before starting the service back up.

- **Portal/Server watchdog** (`arxii-watchdog.timer`, every minute). Evennia runs Server +
  Portal as two separate processes; if the unit's supervised process (Server) stays up but
  the Portal alone dies, systemd sees the unit as "active" and does nothing while players
  can no longer connect. The watchdog checks both pidfiles, restarts the unit, and fires an
  off-box alert when either is dead but the unit claims active. It also honours a staff
  `@reboot` (#4001): the game writes `<gamedir>/server/reboot.requested` and shuts both
  daemons down; the watchdog starts the unit again when it finds it inactive with a request
  younger than ten minutes, deleting the file first. A plain `@shutdown` writes no file and
  stays down, which is the point of keeping the two verbs apart (see
  `docs/operations/ops-access.md`, "Restarting the game without SSH"). The unit deliberately
  stays `Restart=on-failure`, never `Restart=always`; `acceptance.sh` checks both halves.
- **Memory alerting** (#3200, in the heartbeat). The game runs inside `arxii.slice`, capped
  at `base_game_memory_max` (1500 M), so a leak gets the SLICE OOM-killed instead of taking
  the box and Postgres down. That contains the damage but makes it **invisible**: the kernel
  kills inside the slice, the watchdog above restarts the service, and the restart clears the
  idmapper cache, so the box looks healthy the whole time. The only visible symptom would be
  periodic unexplained restarts. Two signals close that gap, both read from the cgroup rather
  than from process RSS, because the slice is what carries the cap:
  - `memory.events`' cumulative `oom_kill` counter — definitive, and it lives on the slice,
    which a service restart does not recreate, so it survives the restart that erases
    everything else. Non-zero means it already happened.
  - `memory.stat`'s `anon` against `memory.max`, warning at `offbox_slice_anon_warn_percent`
    (60%). Deliberately **not** `memory.current`: that includes reclaimable page cache
    (measured on prod 2026-08-16: 447 MB current, of which 152 MB was file cache against only
    286 MB anon), so thresholding it would alert on a healthy kernel doing its job.

  Related: `IDMAPPER_CACHE_MAXSIZE` is set explicitly in `settings.py` (400 MB) rather than
  inherited silently from Evennia. Raise it and `offbox_slice_anon_warn_percent` must move
  with it — the alert has to stay above Evennia's own flush point or routine cache flushes
  page us. Arx I ran on the 8 GB plan and `SharedMemoryModel` consumed all of it regularly;
  this box has 4 GB, so the ceiling is a deliberate number, not a default.
- **Backup-failure alerting.** `arxii-backup.service`, `arxii-offsite.service` and
  `arxii-media-mirror.service` carry `OnFailure=` units that fire an immediate off-box alert
  on failure; the heartbeat (every 15 minutes) independently re-flags any of them, or
  `arxii-telnet-cert.service`, still in a failed state. It also alerts on a stale success
  stamp ("Backup retention" below).
- **Disk alerting** (#2236, in the heartbeat). Every mounted ext4/xfs filesystem is checked
  for used space and used inodes, and the alert names the mount point, how full it is and how
  much is free. The limit is `offbox_disk_warn_percent` (75%). A disk warning on its own is
  posted once a day, or at once for a newly full disk or one 5 points fuller, and the other runs ping healthy, so the check recovers and can still
  report a dead server. Expect a down and an up notice at least once a day until the disk has room. Note that nothing in `infra/`
  formats or mounts the Terraform data volume: unless it is mounted on the box, Postgres
  lives on the root disk and there is no second disk to check.
- **One alert for everything found.** The heartbeat posts all its problems in one message,
  and says so when a check stopped with an error. All alerts share one off-box check, so
  while it stays down the outside service may send no new notification for a second problem.
  Read the newest ping body on the check.
- **SSL-telnet needs pyOpenSSL installed.** `django_hardening` sets `SSL_ENABLED = True`
  with `SSL_PORTS = [4003]` (and `TELNET_ENABLED = False`, so TLS is the only telnet
  offered). Evennia's Portal imports `OpenSSL` to bind that listener, and it is NOT a
  base Evennia dependency: upstream keeps it in the `extra` extra, alongside jupyter,
  scipy and boto3 that a game server has no use for. `pyopenssl` and `service-identity`
  are therefore declared directly in `pyproject.toml`. Without them the Portal exits with
  `ImportError: No module named 'OpenSSL'`, never writes `server.pid`, and systemd fails
  the unit on `protocol` — which is what happened on the first standup that got this far.
- **Telnet cert renewal** (`arxii-telnet-cert.timer`, daily). Caddy's ACME cert is the
  source of truth; Evennia's SSL-telnet paths are hardcoded and don't reload on `evennia
  reload`, so this timer syncs the cert in and reboots Evennia **only when the cert
  actually changed** (no needless player disconnects). Synced to `GAME_DIR/server/ssl.cert`
  and `ssl.key`, where `GAME_DIR` is `/opt/arxii/current/src` — the `src/` dir nested inside
  the `current` symlink, NOT `current` itself (the same distinction the release-flip step
  above draws for `app_gamedir`; `roles/tls_telnet_cert`'s `ttc_game_dir` and
  `roles/django_hardening`'s `dh_game_dir` both had this off-by-one until #2236 review).
  The heartbeat's cert-expiry and self-signed-issuer checks catch the case where this sync
  has silently stopped working. The sync installs `ssl.cert` at `0644` and `ssl.key` at
  `0600`, and Evennia writes the same split when it generates the self-signed pair on a
  first start; `roles/secrets_perms` asserts that posture per file, so do not "harden" the
  cert to `0600` — the next renewal would revert it and fail the converge.

## Gated devcontainer ops access (`arxops`)

A second, deliberately weaker SSH identity exists for devcontainer/agent
sessions: the `arxops` user (roles/ops_access) — journal + log reads, sudo
for exactly `systemctl reload/restart/start arxii`, nothing else. Access is
double-gated (client: `ARXII_OPS_KEY_DIR` mount + container firewall;
server: the `ARXII_OPS_SSH_PUBKEY` Environment Variable) and both gates
fail closed. Full setup + session workflow:
`docs/operations/ops-access.md`.

The game's log files live in `/var/log/arxii` (owned `arxii:adm`, pruned after
30 days by systemd-tmpfiles), so `arxops` reads them with plain `tail`/`grep`;
see "Reading the game logs" in that doc.

## Generating the SSH admin key (one-time)

The button creates a brand-new Linode instance and Ansible needs to SSH into it
to finish setting it up — but the instance does not exist yet, so there is no
host to copy a key onto in advance. The way around the chicken-and-egg: **you
generate the keypair yourself, give Terraform the *public* half, and Linode
injects it into the new instance at first boot** (via cloud-init), so by the
time Ansible tries to connect the matching public key is already in place.

Do this once, on your own machine:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/arxii_admin -N '' -C 'arxii-admin'
```

That produces two files:

- `~/.ssh/arxii_admin` — the **private** key (multi-line, starts with
  `-----BEGIN OPENSSH PRIVATE KEY-----`). Never share this.
- `~/.ssh/arxii_admin.pub` — the **public** key (single line, starts with
  `ssh-ed25519 AAAA…`). This one is safe to publish; that is its job.

`-N ''` makes the key passphrase-less. A CI runner can't unlock a
passphrase-protected key, so for an automation key this is the right tradeoff;
the *protection* of the key comes from where it is stored, not a passphrase
on the file. (Do not reuse a personal SSH key for this — generate one
dedicated to Arx II.)

Then in GitHub: **repo → Settings → Environments → `prod`**:

| Where it goes              | Name                       | What to paste                                                 |
| -------------------------- | -------------------------- | ------------------------------------------------------------- |
| **Secrets**                | `ANSIBLE_SSH_PRIVATE_KEY`  | the entire contents of `~/.ssh/arxii_admin`                   |
| **Variables** (not secret) | `ARXII_AUTHORIZED_KEYS`    | a JSON array of one line: `["ssh-ed25519 AAAA… arxii-admin"]` |

Two things that catch people out:

- **Public keys go in Variables, not Secrets.** Public keys are not secret by
  definition — that is the entire point of public-key crypto. Variables let
  you see and audit the value in the UI. The Terraform variable is
  `list(string)`, so the value MUST be a JSON array like `["…"]`, not a bare
  line. To add more keys later (your laptop key for break-glass, another
  admin's key), just extend the array —
  `["ssh-ed25519 AAA… key1", "ssh-ed25519 BBB… key2"]` — and re-run the
  button: the base role's converge installs every key in the array for
  `arxadmin`. (The instance's own cloud-init key list is create-time-only and
  deliberately `ignore_changes`-frozen in Terraform — without that, editing
  this variable planned a full instance replacement, which `prevent_destroy`
  hard-failed; see `modules/compute/main.tf`.)
- **Back up the private key to your password manager** (1Password, Bitwarden,
  etc.) before you close the terminal. If the GitHub Secret is ever lost or
  the runner can't reach the host for any reason, that file is your only
  emergency way back in short of re-provisioning the box from a fresh
  Terraform apply.

## Content-repo checkout credential (one-time)

**#3153.** The `content_repo` Ansible role clones/refreshes the private lore
repo onto the box, using a scoped GitHub credential — never a full-access
token. It is **on-demand, not every-deploy**: the role carries `site.yml`'s
special `never` tag, so it's dormant on every ordinary "Stand up infra" run.
To actually run it, trigger `standup.yml` (Actions → "Stand up infra" → Run
workflow) with the **"Also refresh the private lore-repo checkout"**
`workflow_dispatch` input checked — that flag appends `--tags
all,content_repo` to the converge, so the ordinary deploy still runs in
full and this role additionally runs alongside it. Expect to use this once
during alpha bootstrap and maybe again if alpha is ever torn down and
rebuilt — not as a routine,
ongoing action. To provision the credential itself:

1. GitHub → Settings → Developer settings → **Fine-grained personal access
   tokens** → Generate new token.
2. **Repository access:** "Only select repositories" → the private lore
   repo only.
3. **Permissions:** Repository permissions → Contents → **Read-only**.
   Nothing else.
4. Set an expiration; calendar a reminder to rotate before it lapses (no
   auto-rotation exists yet).
5. Add to the gated `prod` Environment:
   - `ARXII_CONTENT_REPO_TOKEN` (Secret) — the token from step 4.
   - `ARXII_CONTENT_REPO` (Variable) — the repo's `owner/repo` slug.

This credential is deliberately never written to any file on disk at
all — not the box's own `/etc/arxii/arxii.env`, not the checkout's
`.git/config`, nowhere. It's injected into `git` via environment-variable
config for the duration of the clone/pull subprocess only; see
`group_vars/secrets.env.example`'s "ANSIBLE-STEP-ONLY, NEVER ON-BOX"
section for why.

## Dress rehearsal (run this before the first prod button press)

**#2236 Phase 3 P1.** Before the very first real "Stand up infra" run, run the
dress rehearsal: **Actions → "Dress rehearsal (stage)" → Run workflow.** It
pauses for a required-reviewer approval on the gated `stage` Environment
(separate from `prod`), then stands up a throwaway Linode, converges the
**FULL, real `site.yml`** on it (the same playbook `standup.sh` runs, no
role/task forking — only a rehearsal-only `group_vars` overlay), smoke-tests
the running game end-to-end, rehearses a real backup + restore against real
(stage-scoped) object storage, and **always** tears everything down —
whether it passed or failed. Equivalent local fallback:
`scripts/rehearse.sh` (same preconditions as the workflow: `REHEARSAL_CONFIRM=1`,
`RUN_ID`, the stage-scoped env below).

### What it proves

- The full `ansible/site.yml` role list actually converges, end to end, on a
  brand-new box — not just `ansible-lint`/`--syntax-check` (CI's static
  gate) or a human reading the roles.
- The running game actually serves the real built frontend (not the
  `FrontendAppView` "Frontend not built" fallback), static assets, a
  websocket upgrade, a TLS-telnet handshake, and the admin sign-in — see
  `scripts/smoke.sh`.
- The backup path (`arxii-backup.service`) actually produces an
  object in real object storage, and `scripts/restore.sh` actually restores
  it back — the SAME script, invoked the SAME way (over SSH, onto the box's
  own loopback Postgres) `restore-rehearsal.sh` already used, but this time
  against a box that just went through a real converge, not a bare
  Postgres-only box.
- Idempotency, fail-closed asserts (`host_firewall`, `django_hardening`,
  `secrets_vault`), and the isolation doctrine below all hold under a real
  `tofu apply`/`ansible-playbook` run, not just a static grep
  (`acceptance.sh`).

### What it deliberately CANNOT prove (first-prod-run-only residual risks)

Rehearsal mode keeps the ephemeral-stage root's isolation absolute: **no
prod refs, no prod-adjacent credential, ever.** That means four real things
are structurally untested here and remain **residual risk on the actual
first prod run**:

- **Real ACME issuance (DNS-01).** Caddy runs with its own internal CA
  (`local_certs`) via `Caddyfile.rehearsal.j2` instead of the real
  `Caddyfile.j2`'s `acme_dns cloudflare` directive — there is no Cloudflare
  DNS-edit token to give it (the ephemeral-stage root holds none, by
  design). The `caddy-dns/cloudflare` plugin build step is skipped
  entirely in rehearsal for the same reason.
- **Real DNS.** The fqdn (`stage.rehearsal.invalid`, an RFC 2606 reserved
  TLD — guaranteed unroutable and unissuable for real) is resolved via a
  single `/etc/hosts` entry written directly on the stage box, not through
  Cloudflare or any real nameserver.
- **R2 offsite replication.** `offsite_replication` is skipped entirely
  (`offsite_enabled: false`) — the R2 credential pair is a real Cloudflare
  account/bucket, prod-adjacent, and the isolated ephemeral-stage root has
  no such credential to give it.
- **The `content_repo` role (#3153).** Skipped entirely in rehearsal
  (`content_repo_enabled: false`) — same isolation-doctrine reasoning as R2
  offsite replication above: `ARXII_CONTENT_REPO_TOKEN` is a real GitHub PAT
  with real private-repo read access, prod-adjacent, and the isolated
  ephemeral-stage root has no such credential to give it. Its very first
  execution is against real prod.

These four should be watched closely on the actual first `standup.sh` /
"Stand up infra" run — they are the only parts of the stack this rehearsal
does not exercise.

### Isolation doctrine

Same blast-radius isolation as `restore-rehearsal.sh` (§4.8): a **separate**
Terraform root (`terraform/ephemeral-stage`), **separate** state (its own
S3-compatible backend key), **separate** stage-scoped Linode token
(`STAGE_LINODE_TOKEN` — never the prod `LINODE_TOKEN`). `rehearse.sh`'s tofu
calls never touch `terraform/prod`; teardown runs via a `trap`, always,
even on failure. Runtime secrets (`ARXII_PG_PASSWORD`,
`ARXII_DJANGO_SECRET_KEY`, the first-run superuser password) are generated
**fresh, every run, via `openssl rand`** — never operator-supplied, never
reused between runs.

Two Terraform modules exist **only** for this isolation: `modules/
compute_ephemeral` and `modules/object_storage_ephemeral` mirror the prod
`modules/compute`/`modules/object_storage` but omit `lifecycle {
prevent_destroy = true }` — a literal that Terraform/OpenTofu cannot
parameterize, so there is no way to flag "skip prevent_destroy in
rehearsal" on the prod modules themselves. (Verified empirically while
building this: `prevent_destroy` blocks `tofu destroy` on ANY root/state
that calls the module, not just "prod usage" — a previous version of
`ephemeral-stage/main.tf` reused the prod `compute` module directly on the
mistaken belief that this didn't matter for a root meant to be destroyed;
left uncorrected, every rehearsal/restore-rehearsal teardown would have
failed to destroy the stage instance+volume, leaking a billed Linode every
run.) The prod modules are untouched.

Two more teardown-correctness fixes (#2236 review): the stage backups
bucket has **versioning OFF** (unlike the prod bucket) — the backup step
above writes a real object into it, and versioning would leave delete
markers behind a plain `s3 rm --recursive`, which would keep blocking
`tofu destroy` on a non-empty bucket the same way `prevent_destroy` used
to; `rehearse.sh`'s teardown now empties the bucket before destroying it.
And before every `apply`, `rehearse.sh` now asserts the stage state is
empty first — a leftover stage from a failed teardown would otherwise
silently re-converge in place (Ansible is idempotent) instead of actually
proving a true first boot, while still printing `REHEARSAL PASSED`.

### The gated `stage` Environment — minimal secret contract

Mirrors `prod`'s contract (see above), stage-scoped:

**Secrets:**
- `STAGE_LINODE_TOKEN` — a Linode API token scoped to a **separate** account
  or a token you are comfortable letting an automated job create/destroy
  instances+volumes+buckets with; never the prod token.
- `STAGE_TF_STATE_S3_ACCESS_KEY`, `STAGE_TF_STATE_S3_SECRET_KEY` — the
  Object Storage key for the stage state key/prefix (scoped so it cannot
  read/list the prod state key — see `docs/operations/observability-baseline.md`
  §4.3/§4.8).
- `ANSIBLE_SSH_PRIVATE_KEY` — reuse the SAME admin keypair prod uses (see
  "Generating the SSH admin key" above); store a copy in the `stage`
  Environment too (GitHub Environments don't inherit secrets from each
  other).

**Variables (non-secret):**
- `STAGE_TF_STATE_BUCKET`, `STAGE_TF_STATE_KEY`, `STAGE_TF_STATE_REGION`,
  `STAGE_TF_STATE_ENDPOINT` — the stage state backend config.
- `ARXII_AUTHORIZED_KEYS` — reuse the same var name/value `prod` uses (the
  public key is not secret by definition).
- `ARXII_DJANGO_SUPERUSER_USERNAME`, `ARXII_DJANGO_SUPERUSER_EMAIL` —
  optional; default to `arxii_admin` / `admin@rehearsal.invalid`.

### Cost note

One small Linode (`g6-standard-1`, smaller than prod's default) plus a
throwaway Object Storage bucket, for roughly the 30–60 minutes the workflow
runs (`timeout-minutes: 60`). Both are destroyed by the trap at the end of
every run, pass or fail.

### restore-rehearsal.sh vs. rehearse.sh

`restore-rehearsal.sh` still exists — it's the narrower, faster,
**backup/restore-ONLY** drill: a bare stage box, Postgres installed by hand,
`restore.sh` rehearsed from BOTH the linode and R2 copies. Use it when all
you need is "does restore still work" without paying for a full converge.
`rehearse.sh` (this section) folds the SAME `restore.sh`-over-SSH logic in
as its own final step, but only rehearses the stage bucket copy (there is no
R2 in rehearsal — see "What it deliberately cannot prove" above) — its value
is proving the restore path against a box that just went through a REAL
site.yml converge, not a bare Postgres install.

## Pull prod data down (dev/local)

`just pull-prod yes` fetches the latest daily prod DB dump (the first of the day) and restores it
into your LOCAL dev Postgres (drop/recreate + `arx manage migrate`) — one
command instead of the previous manual multi-step (#2236 Phase 4). It runs
`infra/scripts/pull_prod_db.sh`, which:

- Uses the READ-ONLY `dev_reader` Object Storage key (§4.9 of
  `docs/operations/observability-baseline.md`) — structurally cannot `Put`/
  `Delete`, so this tool can never write to the bucket and never touches
  prod itself.
- Picks the latest `arxii-*.sql.gz` under the bucket's `db/` prefix by the
  timestamp embedded in the object name (not S3 list order — same technique
  `restore.sh` uses).
- OVERWRITES your local dev DB. Refuses without the explicit
  `--i-understand-this-overwrites-local` flag (mirrors `restore.sh`'s gate
  style); `just pull-prod` with no `confirm=yes` refuses and changes
  nothing.
- Can only ever drop a LOCAL database. `DATABASE_URL`'s host must resolve
  entirely to loopback/RFC1918/link-local addresses (every A record is
  checked, not just the first); a public address or an unresolvable host
  refuses before anything is dropped. So a hand-re-pointed `DATABASE_URL`
  cannot turn this into a remote drop — `restore.sh` is the remote-target
  tool, with its own operator-supplied `RESTORE_*` gating.

**Firewall note (devcontainer):** the egress allowlist in
`.devcontainer/init-firewall.sh` must include the bucket's endpoint host
(`us-east-1.linodeobjects.com` for the `us-east` region) or the first S3 call
dies on a connect timeout. It is allowlisted there already; a different
region needs the matching entry added and
`sudo /usr/local/bin/arxii-firewall.sh` re-run.

**One-time setup** — after a successful stand-up, the dev_reader credentials
and bucket config live only in the prod Terraform outputs, and Terraform has
only ever run in the CI standup. `just dev-reader-env`
(`infra/scripts/dev_reader_env.sh`) reads them from the remote state and
appends the five `ARXII_*` lines to the env file the devcontainer actually
reads - `.devcontainer/dev.env` when it exists, else `src/.env` - without
printing a secret. Run it on the HOST (the container firewall blocks the tofu
provider registry) with `tofu` on PATH (`mise use -g opentofu`) and a
credentials file OUTSIDE the repo, `$HOME/arxii-ops-key/tfstate.env`, holding
the six values the standup workflow reads from the gated `prod` environment
(four Variables, two Secrets):

```
TF_STATE_BUCKET=            TF_STATE_KEY=
TF_STATE_REGION=            TF_STATE_ENDPOINT=
TF_STATE_S3_ACCESS_KEY=     TF_STATE_S3_SECRET_KEY=
```

The outputs it copies, should you ever need them by hand:
`dev_reader_access_key` → `ARXII_DEV_READER_ACCESS_KEY`,
`dev_reader_secret_key` → `ARXII_DEV_READER_SECRET_KEY`, `backups_bucket` →
`ARXII_BACKUPS_BUCKET`, `backups_s3_endpoint` → `ARXII_BACKUPS_S3_ENDPOINT`,
`region` → `ARXII_BACKUPS_REGION`. Do not paste them into `src/.env` on a
devcontainer machine: `dev.env` is bind-mounted over it inside the container,
and `sync-env.sh` never regenerates an existing `dev.env`.

The pull ends by migrating the restored copy forward to the checkout's chain
and then proving it: the migration listing must show applied migrations and
none pending, or the script fails. That is the step that reproduces a
migration failure production would hit on its next converge (the
2026-09-24 `0149` constraint failure surfaced on the first pull), so a failing
pull is a finding, not noise. `settings.py` needs `MFA_SECRETS_KEY` to import
at all; the script checks for it up front.

`DATABASE_URL` (already required for local dev) is the restore target.
Accepted form: `postgres[ql]://user[:pass]@host[:port]/dbname` (no query
string, no surrounding quotes) — password and port are optional (port
defaults to 5432 when omitted). The dbname charset check mirrors the
justfile's `_testdb-url` recipe's own check on the same variable, but that
recipe doesn't otherwise parse the URL (it just splits on the last `/`), so
this is not full parity with it — just the same dbname restriction.
Out of scope (fails loudly, not silently): bracketed IPv6 hosts,
percent-encoded passwords.

## Media durability (Cloudinary → R2 mirror)

User portraits/crests (`world.roster`'s `PlayerMedia`) live ONLY in
Cloudinary — the DB dump never covers binary media, so a
Cloudinary-account-level loss previously had **no backup at all**.

**Built (#2236 Phase 4):** `arxii-media-mirror.service` (+ weekly
`arxii-media-mirror.timer`), installed by `roles/offsite_replication`
alongside the existing DB offsite job. It pages through every Cloudinary
resource (images/video/raw, all of them — not just `PlayerMedia`) and
uploads any object not yet present in the SAME R2 offsite bucket under a
`media/` prefix, using the existing R2 credential/endpoint. **Incremental,
NEVER deletes** — a Cloudinary-side delete or overwrite never touches the
R2 copy; the mirror is a backup, not a live sync. Cloudinary stays the
primary/serving copy (the app never reads media from R2); R2 is
recovery-only, so:

- **RPO ≈ 7 days on media** (weekly cadence) vs. ~6h on the DB — accepted:
  media is comparatively low-churn (portraits/crests, not gameplay state),
  and this closes a "zero backup" gap, not a tight-RPO requirement.
- Skipped entirely in rehearsal (`offsite_enabled: false` — same gate as
  the DB offsite job; the R2 credential is prod-adjacent, see "Dress
  rehearsal" above).
- Watched by the off-box heartbeat (`roles/offbox_alerting`) alongside
  `arxii-backup.service`/`arxii-offsite.service`.

## Arx I archive (`archive.<domain>`, read-only, basic auth)

The retired Arx I game's history lives in both backup buckets under the
`arx1/` prefix (sqlite snapshot, rpevent logs, resurrection kit — uploaded
and byte-verified by `infra/scripts/arx1/`), and a static export of its
website is served by the Arx II box's Caddy at `<web_fqdn>/arxmush-archive`
behind an Arx II account login (#3320, ADR-0232 — superseding the shared
basic-auth password ADR-0225 shipped with). Three levers:

- **Route**: `roles/caddy` mounts the archive on the WEB vhost as two
  `handle_path` blocks. `/arxmush-archive/*` goes through `forward_auth` to
  Django's `/api/arx1-archive/authorize/`, which answers 200 / 403 /
  302-to-login; `/arxmush-archive/static/*` is ungated (assets reveal
  nothing, and sparing them the subrequest keeps a page load to one
  authorization round trip). A path rather than a subdomain so the
  host-only session cookie reaches it — `SESSION_COOKIE_DOMAIN` stays unset.
  There is no archive secret any more.
- **Access**: staff and any account holding a `GMProfile` are admitted
  outright; everyone else needs `PlayerData.arx1_archive_access`, which
  defaults to `False` and is granted per account in the Django admin.
- **Content**: `roles/arx1_archive` (`never`-tagged, like content_repo)
  pulls `arx1/arx1-site-export.tar.zst` from the primary bucket, verifies
  its checksum, re-points its root-relative links under the prefix
  (`arx1_prefix_rewrite.py` — the export was crawled from a host root), and
  installs it at `/srv/arx1-archive` — the button's "Also pull the static
  Arx I archive export" checkbox.

`archive.<domain>` survives as a 301 onto the new path (rendered only when
`caddy_archive_fqdn` is wired), so links already handed out keep working.

The GM/OOC rpevent logs are backup-only and never served. Full runbook
(freeze, upload, export, serve, Linode teardown):
`docs/operations/arx1-archival.md`; decision: ADR-0225.

## Backup retention

Decision: ADR-3152. The database is dumped four times a day, at 03:30, 09:30,
15:30 and 21:30 server time (`backups_window`), and `arxii-offsite` copies each
dump to R2 twenty minutes later (`offsite_window`). A lost server costs at most
about six hours of play (#2236). Each backup bucket keeps:

| Prefix | What is in it | Kept for |
|---|---|---|
| `db/arxii-<ts>.sql.gz` | the first dump of each UTC day | 14 days |
| `recent/arxii-<ts>.sql.gz` | the later dumps of a day | 3 days |
| `weekly/<GGGG-Www>/arxii-<ts>.sql.gz` | the first dump of each ISO week | 56 days |
| `monthly/<YYYY-MM>/arxii-<ts>.sql.gz` | the first dump of each month | forever |
| `arx1/`, `media/` | the Arx I archive, the media mirror | forever (no rule names them) |

**The extra dumps never add up.** Every dump is the whole database. The rule for
`recent/` is therefore always on in Linode and in R2. It can delete nothing that is meant
to be kept, because `recent/` only holds later dumps of a day whose first dump is
in `db/`. The ages for `db/` and `weekly/` count only once a person has switched
them on (below). Until then both are kept forever.

Before each upload the job asks `arxii-backup-retention place` where the dump
goes. If the bucket cannot be listed, the dump goes to `db/`, where it is kept
longer. The weekly and monthly copies are only ever made from `db/`, so they are
the same dumps that one dump a day gave.

The same jobs make the weekly and monthly copies. `arxii-backup` copies
inside Linode and `arxii-offsite` copies inside R2, each running
`/usr/local/sbin/arxii-backup-retention sync` after its upload. The planner
only adds objects, and it never writes to a key that exists. A run fails on a
failed listing, a copy that does not land at its source's size, or a newest
dump that is missing, older than 9 hours, or not yet kept for its week and
month.

Each job records its upload in a stamp in `/var/lib/arxii-backup/`
(`backup-ok`, `offsite-ok`) and a successful planner run in a second stamp
(`backup-retention-ok`, `offsite-retention-ok`). A planner failure does not
fail the unit, so it never reads as a lost dump. The heartbeat alerts, naming
the stamp, when any of the four is older than 9 hours, so one missed dump is
known about three hours after it was due. That also catches a
timer that stopped firing, which `OnFailure=` cannot see. Every run also logs
a verdict on whether expiry is safe. It reads one monthly copy back through
`gzip -t` on any run that made copies, and a copy that fails is read again
on every run until it passes. A lifecycle rule that deletes outside `db/`,
`recent/` and `weekly/` fails the run, so the stamp goes stale and the heartbeat alerts.
So does a dump under `recent/` that is older than 7 days: the rule that should
have deleted it after 3 is missing or does not work, and the run's log says so.

The bucket lifecycle rules are the only thing that deletes a dump:

- **Linode:** Terraform (`modules/object_storage`) always expires `recent/`
  after 3 days. With its switch on it also expires `db/` after 14 days and
  `weekly/` after 56. An expired or overwritten
  dump stays as an old version for 30 more days (1 day for `recent/`). A rule
  may only name `db/`, `recent/` or `weekly/`, so it
  can never reach `monthly/`, `arx1/` or the rest of the bucket. Terraform
  owns this bucket's rules alone, so a rule added in Cloud Manager is removed
  by the next apply.
- **R2:** `infra/r2/backup-lifecycle.json`, the same prefixes and ages, and the
  same rule for the switch: `recent/` always, `db/` and `weekly/` only with it on. R2 has no
  versioning, so **an R2 expiry cannot be undone**. The pinned Cloudflare
  provider cannot manage R2 lifecycle rules, so the button applies the file
  through Cloudflare's API (`infra/scripts/r2_backup_lifecycle.sh`) and reads
  it back. A PUT replaces every rule, which is why the file keeps R2's default
  multipart-abort rule. **Never edit R2 lifecycle rules in the dashboard**: the
  next press would replace them, and a mistyped prefix there could delete the
  archive. The Cloudflare token needs `Workers R2 Storage: Edit` for this. When
  Cloudflare refuses the new rules and the switch is off, the deploy goes on and
  its log has a `WARNING` that names the permission. Nothing is lost then, but
  `recent/` grows until the rule is set, and the offsite job reports it after 7
  days. When the rules on the bucket cannot be read, the button sends the wanted
  ones all the same. The deploy stops if they still cannot be read back, because
  `db/` and `weekly/` may be expiring. It stops before it reaches the server, so
  the game goes on as it was.

### Switching expiry on

Both switches are off in `infra/terraform/prod/variables.tf`, so today only
`recent/` expires. They govern `db/` and `weekly/`. Turn them on in this order, each with a one-line PR that changes the
variable's `default`:

1. Merge, deploy, and let the backup jobs run for at least two days. The
   first run copies one monthly dump for every month still in `db/` and a
   weekly dump for every recent week.
2. Run `just backup-retention-check linode` (read-only, needs `just
   dev-reader-env` once) and `just backup-retention-check r2` (reads the latest
   offsite run's verdict from the prod journal through the ops login). Both
   must exit 0 and end in `safe to switch on expiry`. A `NOT SAFE` lists each
   reason:
   - a copy still to be made, or a month with no complete copy;
   - a file under `db/`, `recent/` or `weekly/` that is not a dump (an expiry
     rule would delete it with no kept copy: move it under `monthly/` or
     somewhere else first);
   - a lifecycle rule that reaches past `db/`, `recent/` and `weekly/`;
   - a monthly copy that fails `gzip -t`.

   A month with no dump at all (the box was down all month) cannot be fixed
   by the planner and needs a person to decide.
3. Send a test alert (`sudo /usr/local/sbin/arxii-alert 'test alert'` as `arxadmin`) and
   confirm it arrives, so the stale-backup alert is known to work.
4. Rehearse the Linode rules (below), then set
   `backup_retention_expiry_enabled = true` and press the button. The button
   applies without a separate plan step, so read the apply in its log: it must
   change only `module.object_storage.linode_object_storage_bucket.backups`,
   which goes from one `lifecycle_rule` block to three. Then run `just
   backup-retention-check linode` again; it reads the bucket's rules back when
   the key allows it, and refuses any rule outside `db/`, `recent/` and
   `weekly/`.
5. At least 30 days later, run the R2 check again, set
   `backup_retention_r2_enabled = true` and press the button. The deploy log
   prints the rules it set and confirms it read them back.

### Stopping expiry in an emergency

Set the switch back to `false` and press the button.

- **Linode:** Terraform replaces the bucket's rules with the one for `recent/`.
  Nothing under `db/` or `weekly/` expires after that, and their old versions
  are kept until they have a rule again.
- **R2:** the button replaces the bucket's rules with the one for `recent/` and
  the multipart-abort rule, then reads that back. It fails if a delete rule for
  anything else may still be there. If the button itself cannot run, deleting
  the rules for `db/` and `weekly/` in the Cloudflare dashboard is the one
  dashboard edit that is safe: it can only keep more.

`recent/` keeps its own rule in both buckets. Its dumps are never the only copy
of a day.

### Rehearsing the Linode rules

Before step 4, prove the rules on a bucket that holds nothing real, in the
same region as the production bucket. Create a scratch bucket in Cloud Manager
with versioning on and a key scoped to it, and export that key as
`SCRATCH_KEY` and `SCRATCH_SECRET`.

1. Upload dumps the planner will recognise, at least one of them over 8 MB
   (the size of a production dump since November 2026). The planner copies
   each one with a single `CopyObject` request (`aws s3api copy-object`),
   which a store accepts for a source of up to 5 GB; a dump larger than that
   fails the run until the copy is made in parts (#5572). One dated last
   month and one dated now are enough:
   `db/arxii-<last month>T033000Z.sql.gz` and `db/arxii-<now>.sql.gz`.
   Keep a local copy of each and its `sha256sum`. Upload one more under
   `recent/`, dated now. The planner never copies that one.
2. Add two canaries the rules must never touch: `arx1/canary.txt` and
   `canary.txt` at the top of the bucket.
3. Make the copies with the real planner, exactly as the backup job does:
   `python3 infra/ansible/roles/backups/files/arxii_backup_retention.py sync
   --endpoint "$ENDPOINT" --region "$REGION" --bucket "$SCRATCH"
   --access-key-env SCRATCH_KEY --secret-key-env SCRATCH_SECRET`.
4. Apply the production rules with every age set to one day. Use the legacy
   form with a top-level `Prefix`, because that is what the Linode provider
   sends:

```bash
aws --endpoint-url "$ENDPOINT" s3api put-bucket-lifecycle --bucket "$SCRATCH" \
  --lifecycle-configuration '{"Rules":[
    {"ID":"expire-daily-dumps","Status":"Enabled","Prefix":"db/",
     "Expiration":{"Days":1},"NoncurrentVersionExpiration":{"NoncurrentDays":1}},
    {"ID":"expire-recent-dumps","Status":"Enabled","Prefix":"recent/",
     "Expiration":{"Days":1},"NoncurrentVersionExpiration":{"NoncurrentDays":1}},
    {"ID":"expire-weekly-dumps","Status":"Enabled","Prefix":"weekly/",
     "Expiration":{"Days":1},"NoncurrentVersionExpiration":{"NoncurrentDays":1}}]}'
```

5. Record `aws s3api list-object-versions --bucket "$SCRATCH"` once a day
   until the `db/` sources' old versions are gone (three to four days). The
   expected result: `db/`, `recent/` and `weekly/` objects gain a delete marker, then
   their old versions go; the `monthly/` copies and both canaries are
   untouched throughout.
6. After the sources are gone, download each `monthly/` copy and compare its
   `sha256sum` with the local original. A same-bucket copy can share storage
   with its source, so this is the step that proves the kept copy stands on
   its own.

Delete the scratch bucket afterwards.

### Recovering a dump

- **The newest dump:** `restore.sh` with no `--key` looks under both `db/` and
  `recent/` and takes the later one.
  It stops when that dump is smaller than half of the largest one there. It
  names both dumps with their sizes, and it has stopped and dropped nothing.
- **Within three days:** after that the later dumps of the last day have expired
  from `recent/`, and the newest dump left is the first one of that day in `db/`.
- **After a server was built again:** the new server dumps its new, empty game
  into the same bucket within six hours. That dump is now the newest one, and
  it is what the size check above is there to refuse. Name the last dump from
  before the loss with `--key`, which is always taken. Do the same when the
  loss was inside the data, because a damaged game can have an ordinary size.
- **A dump that is still current:** `restore.sh --key` restores any dump by
  name, for example `--key monthly/2026-11/arxii-20261101T033012Z.sql.gz`.
- **A Linode dump expired or deleted in the last 30 days** (1 day for one from
  `recent/`): expiry left a
  delete marker on top of the dump, and the dump is still there as an old
  version. Find its id with `aws s3api list-object-versions --bucket <bucket>
  --prefix <key>` (the `Versions` entry, not the `DeleteMarkers` one), then
  restore it directly: `restore.sh --i-understand-this-overwrites --key <key>
  --version-id <id>`. That only reads the bucket (`s3api get-object`), works at
  any size, and needs no read-write key. Do not delete the delete marker: an
  `s3api delete-object --version-id` with the wrong id destroys the dump.
- **An R2 dump that expired:** gone. Use the Linode copy, or the monthly copy.

### Size

How many dumps each bucket holds at most in the first year of 365 days. One dump
is the whole database, so each number is also a multiple of the size of one dump:

| | Linode, switches off | R2, switches off | Linode, both on | R2, both on |
|---|---|---|---|---|
| `db/` | 365 | 365 | 15 | 15 |
| `recent/` | 12 | 12 | 12 | 12 |
| `weekly/` | 53 | 53 | 9 | 9 |
| `monthly/` | 13 | 13 | 13 | 13 |
| old versions | 6 | none | 43 | none |
| **together** | **449** | **443** | **92** | **49** |

The numbers count a store that deletes at the midnight after the age has passed,
which is why `recent/` can hold four days and not three. The old versions with
both on are 31 from `db/`, 6 from `recent/` and 6 from `weekly/`. The Arx I
archive and the media mirror come on top. After the first year each bucket gains
12 monthly dumps a year with both switches on, and about 430 dumps a year with both off.

There is no total in GB here, because a dump grows with the game. It went from
0.5 MB in August to 16 MB in December 2026 with nobody playing yet.
**Revisit this design when a compressed dump passes
10 GB, or a dump takes longer than an hour.** At that size the
answers are to thin old monthly dumps to one a year or move them to cheaper
storage, and to replace `pg_dump` with WAL archiving (pgBackRest or
WAL-G), which `docs/operations/observability-baseline.md` already names as the
deferred lever.

### What a dump costs the running game

`pg_dump` reads one snapshot and blocks no reader or writer. What it uses is
processor time: about a second or two of one core, of the box's two, at today's
size. When both cores are busy, the kernel shares them equally between the game's own
slice (`arxii.slice`) and everything else on the box, so the game keeps one core's
worth. Within the rest, the backup unit has a CPU weight of 20 against the usual
100 (`backups_cpu_weight`), so `pg_dump`, `gzip` and the upload give way to their
neighbours. The part of a dump that Postgres does itself runs at Postgres's own
weight. Nobody has measured this on the production server. A migration that
starts during a dump waits for the dump to finish.

## Known gap: Object Lock

The Linode primary bucket has **versioning enabled** and the Cloudflare R2 offsite bucket does
not; neither has **Object Lock (immutability).** This is a known gap, not an oversight:

- The Linode provider (pinned `~> 2.20`) exposes no Object Lock argument on
  `linode_object_storage_bucket` at all — there is nothing to wire without fabricating a resource
  the provider doesn't support.
- Cloudflare's R2 lock resource (`cloudflare_r2_bucket_lock`) needs provider `>= 5.4`; this repo
  pins `~> 4.40`.

**Compensating posture in the meantime:** the on-box Linode writer key is bucket-scoped
(read/write only to the primary backups bucket, cannot reach any other bucket or account) and
the R2 offsite copy is a genuinely independent second copy — separate provider, separate
account, separate out-of-band credential — so a compromise of one copy's credential cannot
reach or delete the other. Neither backstop is immutability against a compromised credential
with delete rights on *its own* bucket, which is the residual risk Object Lock would close.
Tracked in **#3410** (split out of #2236 when ADR-0237 made the backups the corpus's only
redundancy); revisit when either provider pin is deliberately bumped past the versions above.
Note what the compensating posture does *not* cover: it defends against a compromised
credential, not against a stronger-than-intended credential being handed over by mistake, for
which immutability is the only remaining control.

## Layout

- `terraform/bootstrap/` — one-time, idempotent: creates the remote-state bucket (no Object Lock).
- `terraform/modules/` — compute, linode_firewall, cloudflare_dns, object_storage, r2_offsite;
  plus `compute_ephemeral`/`object_storage_ephemeral` (#2236 Phase 3 P1) — ephemeral-only
  mirrors of `compute`/`object_storage` without `prevent_destroy` (see "Dress rehearsal" above).
- `terraform/prod/` — production composition; remote backend; full `prevent_destroy` set.
- `terraform/ephemeral-stage/` — separate state + credential scope (blast-radius isolation);
  now also provisions a throwaway backups bucket (`object_storage_ephemeral`) for the dress
  rehearsal's backup+restore step.
- `ansible/` — `site.yml` and 17 roles. **No committed secret material**: the `secrets_vault`
  role reads `ARXII_*` env vars (set on the ansible step by `standup.yml`/`rehearse.sh` from the
  gated Environment) and renders a `0600` on-box `EnvironmentFile` in one `no_log` task.
  `group_vars/secrets.env.example` is the names-only contract. `roles/caddy` carries TWO
  Caddyfile templates (`Caddyfile.j2` real DNS-01, `Caddyfile.rehearsal.j2` internal CA) —
  edit both together, see either template's header.
- `scripts/standup.sh` — the button. `scripts/restore.sh` — separate gated disaster recovery.
  `scripts/rehearse.sh` — the dress-rehearsal ladder (#2236 Phase 3 P1; see above).
  `scripts/restore-rehearsal.sh` — the narrower backup/restore-only drill. `scripts/smoke.sh` —
  end-to-end HTTP/WS/TLS-telnet checks, run by the rehearsal and at the end of every deploy.
  `scripts/lib.sh` — shared helpers (`wait_for_tcp`, `select_ssh_user`, tofu-output caching,
  inventory/YAML generation, `verify_restored_db` — the post-restore two-count+floor check) used
  by `standup.sh`/`rehearse.sh`/`restore-rehearsal.sh` and, for `verify_restored_db`, also
  `scripts/pull_prod_db.sh` (#2236 Phase 4; `just pull-prod`) — dev-side prod→local DB pull.
  `scripts/restore.sh` keeps its OWN inline copy of that same check rather than sourcing
  `lib.sh` — it deploys standalone to the prod box over SSH, where `lib.sh` is never shipped
  (see "Pull prod data down" above).
- `roles/offsite_replication` owns BOTH offsite jobs (#2236 Phase 4): the original DB dump
  mirror (`arxii-offsite.service/.timer`) and the new weekly Cloudinary→R2 media mirror
  (`arxii-media-mirror.service/.timer`, see "Media durability" above) — both gated by the same
  `offsite_enabled` role-level condition in `site.yml`, both using the same R2 credential/bucket.

## Status

Account-gated, built incrementally. The full task breakdown lives in the (gitignored) plan
`docs/superpowers/plans/2026-05-17-arxii-turnkey-infra-iac.md` — that plan is a disposable
artifact; **this `infra/` tree is the deliverable.**
