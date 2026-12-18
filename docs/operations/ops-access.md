# Gated devcontainer → prod SSH access (agent ops)

Lets the operator grant a devcontainer session SSH access to the prod Linode
for a specific piece of server work, and revoke it just as deliberately. Both
sides fail closed: a container brought up without the toggle has no key AND
no network route; a server converged without the pubkey Variable accepts no
login for the ops user.

Threat model: an agent inside the devcontainer doing something catastrophic
on prod without the operator having consciously opened the gate. It does NOT
defend against host-machine compromise (the key lives on the host), and it
does not protect the backups from a compromised box — that backstop is
bucket-side immutability (R2 Object Lock, tracked in #2236 / infra README
"Known gap: Object Lock").

## The pieces

| Layer | Where | Toggle |
| --- | --- | --- |
| Key possession | devcontainer mount → `~/.ssh/arxii_ops` | `ARXII_OPS_KEY_DIR` env var at `just dc-up` time |
| Network egress | container firewall REJECT of prod:22 | same mount (key absent = blocked) |
| Server account | `arxops` user, key-only, scoped sudo | `ARXII_OPS_SSH_PUBKEY` gated Environment **Variable** |

The server user `arxops` (roles/ops_access) is least-privilege by design:
`journalctl` and `/var/log` reads via groups, sudo for exactly
`systemctl reload/restart/start arxii`, and nothing else — no Postgres, no
`/etc/arxii` secrets, no user management. Real surgery stays on `arxadmin`,
performed by a human.

## One-time setup (operator)

1. **Mint the keypair** on your host machine (NOT inside the devcontainer,
   NOT inside the repo):

   ```bash
   mkdir -p ~/arxii-ops-key
   ssh-keygen -t ed25519 -f ~/arxii-ops-key/arxii_ops -C arxii-ops-devcontainer -N ""
   ```

   The comment matters: it's what you'll grep for in the box's
   `/var/log/auth.log` to tell agent sessions from your own. Keep the
   directory OUTSIDE the repo checkout — the repo dir is bind-mounted into
   the container wholesale, which would defeat the gate (and `git clean
   -fdx` must never be able to eat a private key).

2. **Authorize it server-side**: set the gated `prod` Environment
   **Variable** (not secret — it's a public key) `ARXII_OPS_SSH_PUBKEY` to
   the single-line content of `~/arxii-ops-key/arxii_ops.pub`, then press
   the button ("Stand up infra"). The converge creates `arxops` and installs
   the key.

3. **Rebuild the devcontainer image once** after this feature lands
   (`just dc-build`) — the firewall script is baked at image build time.

## Opening the gate for a session

```bash
just dc-down
ARXII_OPS_KEY_DIR=$HOME/arxii-ops-key just dc-up
```

(From a Windows shell, use the path form your Docker accepts, e.g.
`C:\Users\you\arxii-ops-key`.) On start, the firewall log line says
`Prod ops gate: OPEN`, the key is copied to `~/.ssh/arxii_ops` with 0600
perms, and `ssh arxii-prod` works (host alias written to `~/.ssh/config`;
first contact pins the host key via `accept-new`).

## Closing the gate

```bash
just dc-down && just dc-up   # without the env var
```

The mount reverts to the committed empty `no-ops-key/` dir: the firewall
REJECTs prod:22 again and the container-side key copy is deleted at start.
For a stronger revoke (e.g. you suspect the key leaked), also clear the
`ARXII_OPS_SSH_PUBKEY` Variable and press the button — the server then has
an empty `authorized_keys` and the key is dead everywhere; re-mint a fresh
pair before the next session.

## Restarting the game without SSH

Three verbs exist inside the game, all Developer-locked, and they are not
interchangeable (#4001):

| Verb | What stops | Comes back | Use it for |
| --- | --- | --- | --- |
| `@reload` (Evennia; `@restart` is its alias) | Server only; players stay connected through the Portal | at once, by the Portal | code-only changes, a wedged Server that still takes commands |
| `@reboot` (ours; the staff console's "Restart game" control, after an inline confirm) | both daemons, everyone drops | within about a minute, by the box's watchdog | Portal-side changes, a clean start of the whole process |
| `@shutdown` (Evennia) | both daemons | **no**, on purpose | taking the game down to work on it |

`@reboot` works without any privilege on the game user: it writes
`<gamedir>/server/reboot.requested`, announces to everyone, and shuts both daemons
down the way `@shutdown` does. `arxii-watchdog.timer` (root, every minute) starts
the unit again when it finds the unit inactive and the request file younger than
ten minutes, deleting the file first so a start that fails cannot loop. A
`Restart=always` on the unit was rejected because it would turn every deliberate
`@shutdown` into a restart, and a sudo grant for the game user was rejected as a
privilege the process does not otherwise need.

A staff `@reload` that fails, or a Server that dies by itself, needs no verb at all:
the watchdog sees a dead Server under a live Portal and recovers the Server alone (next
section).

None of the three can recover a Server whose reactor-thread database connection
has died (a Postgres restart under it): Evennia's shutdown routine writes to the
database on its first line, and in that state nobody can log in to type anything.
Since #4001 that state heals itself within one game tick (the tick script's
`close_old_connections()` from #3327, now actually armed at boot, plus a re-arm of
Evennia's maintenance loop). If it ever does not, "Stand up infra" recovers it:
the deploy's reload fails after five minutes and the role falls back to a full
restart, or press it with `full_restart` to skip the wait. Over the gate, the
equivalent is `ssh arxii-prod sudo systemctl restart arxii`.

## When a reload fails (#4999)

systemd supervises the Portal, so a Server exiting never stops the unit. Recovery runs
without anyone, and players stay connected through it:

1. `systemctl reload arxii` runs `/usr/local/sbin/arxii-reload`. It counts as success only
   when a new Server answers on port 4005 under the same Portal. If not, it ends any
   Server left in the unit (identified by cgroup, user and command line; it never signals
   anything else, whatever port that holds) and retries, for up to three minutes.
2. Then it exits nonzero. The deploy's rescue restarts the unit. Outside a deploy, the
   watchdog does: at most one full restart per 15 minutes. Inside that window it keeps
   trying Server-only recovery, which drops nobody, and alerts that the game is still down.
3. A dead Server outside a deploy reaches step 1 within about 105 seconds (the watchdog's
   one-minute tick and a 45-second re-check, which lets a healthy `@reload` finish).

Every recovery alerts off-box. **To find out what blocked a Server, read
`/var/log/arxii-reload/<UTC time>.log`** (readable by `adm`, so by `arxops`; kept 30 days).
It has the failure mode, the PIDs, and every process that listened on the Server's port
since the reload began.

A manual `evennia sstop` looks like a crash and the Server comes back. `@shutdown` and
`@reboot` stop the Portal as well, so they are unaffected.

After a crash or a kill, the Server's graceful shutdown never ran, so anything it had not
saved is gone. Players keep their connection, login and character.

## Two-factor authentication lockout resets

A player or administrator locked out of two-factor authentication (2FA, #3591)
is never recovered over SSH. The `arxops` user has no Postgres access and no
`/etc/arxii` secrets, and there is no shell-side reset path for
`allauth.mfa.Authenticator` rows even for `arxadmin`. The only sanctioned reset
is the Django admin: MFA > Authenticators, delete the account's rows after
verifying identity out of band. See `docs/systems/registration.md`'s "Account
settings" section for the full runbook, including the administrator-lockout
layers.

## Verifying the gate state

Inside the container: `ssh -o BatchMode=yes -o ConnectTimeout=5 arxii-prod true`
— exits 0 when open; "Connection refused"/"No route to host" when closed.
The postStart output also prints the gate state on every container start.

## Reading the game logs

Since #3599 the game writes its log files to `/var/log/arxii` on the box
(`LOG_DIR` in the EnvironmentFile; `roles/app_deploy` creates the directory
as `arxii:adm` 0750 and a systemd-tmpfiles rule deletes files older than 30
days). `arxops` is in `adm`, so with the gate open it reads them with no sudo.
A default ACL on the directory keeps rotated files group-readable (twistd
runs with umask 0077, so without it every rotated log would be 0600). After
the first deploy, confirm with `ssh arxii-prod "stat -c '%a %U:%G'
/var/log/arxii/server.log"` again after the first rotation, not only on day
one.

```bash
ssh arxii-prod tail -n 200 /var/log/arxii/server.log
ssh arxii-prod grep -n 'AccountDB' /var/log/arxii/server.log
ssh arxii-prod ls -la /var/log/arxii            # rotated copies: server.log.YYYY_MM_DD
ssh arxii-prod "journalctl -u arxii --since '1 hour ago' --no-pager"
```

A command with a quoted argument goes to `ssh` as one double-quoted string, as in
the last line. `ssh` joins its arguments with spaces and the remote shell splits
them again, so `--since '1 hour ago'` passed as separate words reaches
`journalctl` as `--since 1` (#5572).

`server.log` is the game process (Evennia's own lines plus, since #3599,
Django's `logging` output, which used to be discarded in daemon mode);
`portal.log` is the network process; `http_requests.log` is one line per
web request, including client IPs. Every error-level line in `server.log`
is also a Sentry event (tag `logger: evennia.twisted`), so check Sentry
before opening the gate for a traceback.

## Read-only traceback scan for agentic debugging

When Sentry is unavailable or rate-limited, use the checked-in scanner from the
operator's devcontainer while the ops gate is open:

```bash
just scan-prod-logs
# Custom bounds: run the script directly.
python3 infra/scripts/scan_prod_logs.py --days 2 --max-matches 20
```

The scanner reads only recent `server.log*` files. It uses a fixed SSH command
set (`find` to enumerate files and `tail` to read bounded tails); it does not
accept a remote command, invoke a remote shell script, use `sudo`, or write to
the host. The defaults read at most four files and four megabytes, and emit at
most 20 traceback blocks. `--json` emits the same bounded result for an agent
to parse. Use `--file path --json` to scan a copied log or fixture without SSH.

The command still requires the normal operator-approved `arxii` SSH gate. A
failed gate is an explicit error, not a fallback to a broader credential. Log
content can contain private player data; keep the output in the incident
session and do not paste a traceback into a public issue or PR.

A production traceback never goes into a public issue or PR
([ADR-0254](../adr/0254-sentry-digest-is-a-pointer-not-a-reproduction.md)).
