# Sandboxed devcontainer setup

This guide explains how to run Claude Code with `--dangerously-skip-permissions` safely
on a Windows host using the project's Docker devcontainer.

## Why this exists

`--dangerously-skip-permissions` lets Claude Code execute shell commands without
approval prompts. That is powerful and needs a real boundary around it.

**Plain WSL2 is NOT a security boundary.** A WSL2 shell shares the Windows filesystem
(your `C:\` is mounted at `/mnt/c`) and the Windows network stack. Anything running in
WSL2 can reach your files and your LAN.

This setup provides two independent boundaries:

- **Filesystem**: only the repository workspace is bind-mounted into the container;
  the rest of your Windows filesystem is invisible to it.
- **Network**: an egress firewall (iptables + ipset) runs inside the container on every
  start. It is default-deny for outbound traffic and allows only the destinations Claude
  Code actually needs (Anthropic API, GitHub, PyPI, npm). Everything else is rejected.
  SSH to the prod Linode is additionally gated: it is rejected unless the operator
  opted in at `just dc-up` time via `ARXII_OPS_KEY_DIR` — see
  `docs/operations/ops-access.md`.

This is defense-in-depth, not a full sandbox: a compromised or mistaken agent can still
modify anything in the bind-mounted workspace and can still send data to the explicitly
allowlisted destinations (GitHub, PyPI, npm, the Anthropic API). The container and
firewall bound the blast radius; they do not eliminate it.

WSL2 itself is just the Linux kernel Docker Desktop uses under the hood. You interact
with it only through Docker; you do not need a WSL terminal.

## Mental model

A devcontainer is a Docker container the devcontainer CLI (or an IDE) treats as your
development machine. Key points:

- The repository folder is **bind-mounted** into the container at `/workspaces/arxii`.
  Edits you make on the host in PyCharm appear instantly inside the container and vice
  versa.
- `.venv` and `frontend/node_modules` are **named volumes** (container-local). This
  prevents Windows-format binaries from leaking into the Linux environment.
- `.claude/worktrees` is a named volume (`arxii-worktrees`) for the same reason it
  matters even more there: a git worktree gets its own ~245 MB `uv` venv, and on the
  bind-mounted Windows path (`D:\` over WSL2's 9p) that venv is full-copied
  file-by-file — ~10 min to create or delete. With the worktree tree on a
  Linux-native volume **and `UV_CACHE_DIR` pointed at the same volume**
  (`.claude/worktrees/.uv-cache`), `uv` hardlinks from cache instead, so a fresh
  worktree's `uv sync` is under a second. Verify with `stat -c %h` on a sampled venv
  file showing links > 1. Worktrees are ephemeral, so wiping this volume is safe.
  On the memory-capped solo laptop (under 8 GiB visible to the container) a single
  sequential agent branches in the main checkout instead, whose `.venv` is a named
  volume too; `start-work.sh` applies that test itself (CLAUDE.md "Tool & Subagent
  Sequencing", `ARXII_BRANCH_IN_PLACE=1|0` to override).
  (One-time migration note: an existing worktree under `.claude/worktrees` is shadowed
  by the empty volume on the first rebuild after this lands — finish or remove it
  first; its files remain on the host disk underneath the mount.) See #1037.
- The database lives in the `arxii-pgdata` named volume. It is test-only and safe to
  wipe.
- Your Claude Code login persists in the `arxii-claude-home` named volume (mounted at
  `~/.claude`), so you authenticate once — it survives `dc-down` and `dc-build`.
- "Run Claude Code" means: get a bash shell inside the `app` container, then run
  `claude --dangerously-skip-permissions`.
- Your host shell stays PowerShell. Your editor stays PyCharm (or whatever you use).
  You do not need to touch WSL at all.

## Host bootstrap

Run this once per machine. Re-run it only if you reinstall Docker Desktop or set up a new machine — a routine reboot does not require re-running it.

```powershell
.\scripts\bootstrap-devcontainer-host.ps1
```

If PowerShell blocks the script with an execution-policy error, allow local scripts for your user once with `Set-ExecutionPolicy RemoteSigned -Scope CurrentUser`, then re-run it.

The script is **idempotent and detection-first**: it checks what is already installed
before doing anything. It handles:

- WSL2 detection (distro present, default version = 2)
- Docker Desktop detection + install via winget
- `@devcontainers/cli` detection + install via npm

What it **cannot** do for you (and will tell you about with instructions):

- Run commands that require an Administrator shell (e.g. `wsl --install`)
- Trigger a reboot (required after WSL2 install)
- Complete Docker Desktop's interactive first-run (EULA acceptance and enabling
  WSL integration in Settings -> Resources -> WSL Integration)

**Exit codes:** `0` = host ready; `1` = manual action required. The script prints
exactly what to do. Re-run it after completing each action; it will tell you when
everything is ready.

## Path B: terminal only (primary / recommended)

This is the supported, editor-agnostic path. PyCharm stays open on the host for editing;
you interact with the container entirely from PowerShell.

### Prerequisites

- Docker Desktop running with WSL integration enabled
- `devcontainer` CLI on PATH (`npm i -g @devcontainers/cli`)
  (the bootstrap script installs this for you)
- On a Windows host, a POSIX shell for `just`. `just` runs every recipe through `sh`
  and a default Windows PATH has none, so `just dc-up` fails until you name one. Create
  `local.just` beside `justfile` (it is gitignored, and `justfile` imports it if it
  exists) with the `sh.exe` your Git for Windows installed:

  ```just
  set windows-shell := ["C:\\Program Files\\Git\\bin\\sh.exe", "-c"]
  ```

  Use `set windows-shell`, never plain `set shell`: the devcontainer reads the same
  checkout, and a Windows path in `set shell` breaks every `just` command inside it.
  `just` 1.56.0 and later call `set windows-shell` deprecated; there the same thing is
  `[windows]` on the line above `set shell := [...]`. Both forms were checked on
  `just` 1.59.0 in the container, where Linux ignores them. Adding
  `C:\Program Files\Git\bin` to the Windows PATH works too and needs no file.
  The import needs `just` 1.21.0 or later on the host (`just --version`).

### Daily workflow

**Start the stack (first time or after `dc-down`):**

```powershell
just dc-up
```

The first run is slow — it builds the Docker image, bakes the mise toolchain (Python,
Node, uv, pnpm) into the image layer, installs Python and frontend dependencies, and
builds the database schema. This can take a few minutes. Subsequent starts are fast
because the image layer is cached and only the firewall re-initialization runs.

(#2977: `post-create.sh` builds the schema straight from current model state via
`tools/build_schema.py` instead of replaying the full migration chain, then runs
`arx manage migrate --fake` to populate `django_migrations` so later incremental
migrations still apply normally - continuing ADR-0083, which already moved CI and
both test tiers onto this path. Measured on this box: ~5-9 minutes for the new path
versus ~27-29 minutes for a full `arx manage migrate` replay (#2906 measured 27 vs 35
minutes pre/post the single-app collapse - #2906 flattened every first-party app's
migration history into `world/migrations/`, 102 files, not one; see ADR-0195 - the
squash itself only trims a further ~1.3x because migration replay's cost is
Django's per-operation state re-rendering, not real DDL, and `build_schema.py` skips
that machinery entirely rather than shrinking it). If the target database is
non-empty and wasn't built by `build_schema.py`, `post-create.sh` refuses instead of
grafting onto it - see "Stale bootstrap database" in Troubleshooting below. To
exercise the real migration chain locally instead (e.g. reproducing a
migration-only bug), point `DATABASE_URL` at a fresh empty database and run `uv run
arx manage migrate` directly. Nothing runs that path on a schedule (ADR-4250);
each chain regeneration replays it with `just verify-regeneration`.)

**Get a shell inside the container:**

```powershell
just dc-shell
```

You are now in a bash shell at `/workspaces/arxii` inside the `app` container. This is
where you run Claude Code:

```bash
claude --dangerously-skip-permissions
```

**Refresh the dev database from production (optional, any time):**

```bash
just pull-prod yes
```

Drops the container's throwaway `arxiidev` and refills it from last night's
production backup, then migrates it forward to the checkout's chain and proves
the listing is clean. Every agent session in the container then reproduces bugs
against real accounts, characters and codex entries instead of fixture data,
and the migrate step catches data-dependent migration failures before the next
deploy does. It never writes to production or the backup bucket (the key is
read-only by construction). One-time setup on the host: `just dev-reader-env`
(`infra/README.md` "Pull prod data down"). The MFA key `settings.py` needs is
generated into `dev.env` by `sync-env.sh` on a fresh machine; an older `dev.env`
without one needs a line added by hand (the pull script says how).

### Persistent sessions (zellij)

A plain `dc-shell` rides on `docker exec`, which has **no reattach mechanism**: if
the PowerShell window closes or the connection drops, every TUI in that shell
(Claude Code, polytoken) is permanently orphaned — still running, but with no way
to see its screen again. Run agents inside a zellij session instead, and a dropped
connection costs nothing:

```powershell
just dc-attach            # attach to (or create) the session named "main"
just dc-attach lore       # separate named session per workstream
```

Inside the session, run `claude` as usual. The bindings that matter (the status
bar at the bottom shows the rest):

- `Ctrl-o d` — detach; everything keeps running. Reattach later with the same
  `just dc-attach <name>`.
- `Ctrl-t n` / `Ctrl-t 1..9` — new tab / switch tabs, for several agents in one
  session.
- `zellij ls` (from any container shell) — list sessions.

Prefer one named session (or tab) per workstream — `just dc-attach 2450-maps` —
so reattaching after a disconnect is self-describing.

**Recovery ladder** when things die anyway: zellij survives a lost host
connection; `claude --resume <session-id>` (run in a fresh shell) survives a dead
zellij session; pushed branches and PRs survive a dead container. If a Claude
process is orphaned outside zellij, confirm it is idle (no tests/subagents in
flight), `kill` it, then resume it inside `just dc-attach`.

`tmux` is also installed as a fallback multiplexer. Use one or the other for a
given session, never nested. A TUI that dies mid-screen can leave the host
terminal spewing mouse-escape garbage on every mouse move — that is cosmetic;
fix it with `reset`, not by killing processes.

**Run the test suite from the host (without entering the container):**

```powershell
just dc-test
just dc-test world.magic --keepdb
```

**Stop the stack:**

```powershell
just dc-down
```

The database volume (`arxii-pgdata`) is preserved by the pinned compose project name
(`arxii-devcontainer`). To stop and destroy everything including volumes:

```powershell
docker compose -p arxii-devcontainer -f .devcontainer/docker-compose.yml down -v
```

**Full rebuild (after editing the `Dockerfile` or `.devcontainer/init-firewall.sh`):**

```powershell
just dc-build
```

The firewall script is copied into the image at build time and `postStartCommand` runs
that baked copy, so workspace edits to `init-firewall.sh` only take effect after
`just dc-build`. This passes `--build-no-cache --remove-existing-container` to the
devcontainer CLI.

### Shell setup

**zsh + oh-my-zsh is the default interactive shell.** `just dc-shell` and every
`just dc-attach` pane land in it (`SHELL` is pinned to `/bin/zsh` in
`docker-compose.yml`, and zellij takes its pane shell from `$SHELL`). Config lives in
`.devcontainer/zshrc`.

bash keeps an equivalent setup in `.devcontainer/shell-extras.sh` — `devcontainer
exec`, `bash -lc` and agent tooling still land in bash, and it should not be a
downgrade. **Atuin's database is shared between the two**, so history recorded in a
zsh pane is searchable from a bash shell and vice versa. The plain `HISTFILE`s are
separate.

Edit either file and `just dc-build`; a hand-edit inside the container is lost on the
next rebuild, because `/home/vscode` is image state rather than a named volume.

oh-my-zsh runs a deliberately short plugin list: `git` (the `gst`/`gco`/`gd` alias
pack), `z`, `fzf-tab`, `zsh-autosuggestions`, `zsh-syntax-highlighting`. That order is
load order and matters — see the comments in `zshrc` before changing it. omz's `fzf`
plugin is deliberately **not** enabled: its `Ctrl-R` binding would shadow atuin's.
zsh and oh-my-zsh itself come from the base devcontainer image; only the three custom
plugins are pinned here.

**Reaching a worktree** is a two-move habit. `z 2462` matches the issue number
anywhere in the path and is what you want most of the time — but `z` only knows
directories the shell has already visited, and worktrees are usually created by an
agent or another session. For that first visit use `cd ~wt/<TAB>`, which opens the
fzf-tab picker over every worktree; `z` learns it from there.

Directory jumping is the `z` plugin rather than a separate zoxide binary. omz ships
[agkozak/zsh-z](https://github.com/agkozak/zsh-z), a native-zsh implementation with no
`awk`/`sed` subprocesses — a wash with zoxide on speed, one less pinned dependency,
and `z frag<TAB>` gets an fzf picker through fzf-tab. It is zsh-only, so bash has no
`z`; that shell exists for `devcontainer exec` and scripts rather than hand
navigation, and atuin records cwd for finding your way back.

| Key | Does |
|---|---|
| `Tab` | fzf-tab: completion menu as an fzf picker (zsh only) |
| `→` | Accept the inline autosuggestion (zsh only) |
| `Up` | The shell's own history — one command back, no TUI |
| `Ctrl-R` | atuin: fuzzy search over full history, with exit code, duration and cwd |
| `Ctrl-T` | fzf: pick a file, insert its path at the cursor |
| `Alt-C` | fzf: pick a subdirectory and `cd` into it |
| `z <fragment>` | jump to a previously visited directory, e.g. `z 2462` (zsh only) |
| `z <fragment>`+`Tab` | same, but pick from an fzf list when several match |
| `~wt` / `~arxii` | named directories for the worktree root and the workspace (zsh only) |

Up-arrow is deliberately left as the shell's own history — atuin's full-screen TUI is
wanted on `Ctrl-R`, not on every "previous command". Change that by dropping
`--disable-up-arrow` from the `atuin init` line in `zshrc` / `shell-extras.sh`.

**atuin is local-only**: no account, no sync, and `update_check = false`. It never
contacts a network service, so it needs no `init-firewall.sh` allowlist entry. Its
`?`-key AI binding is disabled for the same reason.

History persists across `just dc-build` via two named volumes —
`arxii-shell-history` (the bash and zsh `HISTFILE`s, plus the `z` plugin's jump
database via `ZSHZ_DATA`) and `arxii-atuin` (atuin's SQLite database). History is
unlimited and flushed after every command, so several zellij
tabs interleave instead of the last one to exit overwriting the rest.

Tab completion is installed for `gh`, `just`, `uv` and `mise`, generated at image
build time.

### Do not use raw docker commands for daily use

`docker compose up` and `docker exec` skip the devcontainer hooks. That means:

- The `claude-code` devcontainer feature is not installed
- `post-create.sh` (deps + migrations) does not run
- The firewall (`postStartCommand`) does not run

Always enter via `just dc-*` recipes or VS Code "Reopen in Container".

## Path A: VS Code (alternative)

1. Install the **Dev Containers** extension.
2. Open the repository folder.
3. Command palette: "Dev Containers: Reopen in Container".
4. VS Code's integrated terminal opens inside the `app` container.
5. Run `claude --dangerously-skip-permissions` in that terminal.

## PyCharm note

PyCharm Professional has devcontainer support (backend-in-container + thin-client
model). Community edition does not have a remote-dev backend and cannot use this.

The Professional integration is less seamless than VS Code for projects that use
compose + devcontainer features (a known rough edge). It is optional. The recommended
approach is: keep editing in PyCharm on the host (edits sync via the bind mount) and
use terminal Path B for anything that needs to run inside the container.

## What is isolated and what is not

| What | Isolation |
|---|---|
| Windows filesystem | Isolated — only `/workspaces/arxii` is visible inside the container |
| `.venv` | Container-local named volume — Linux binaries, not Windows |
| `frontend/node_modules` | Container-local named volume — same reason |
| `.claude/worktrees` | Named volume (`arxii-worktrees`) — keeps worktree venvs off the slow 9p mount; `UV_CACHE_DIR` colocated so `uv` hardlinks. Ephemeral, safe to wipe |
| Database (`arxii-pgdata`) | Named volume — persists across `dc-down`, safe to wipe |
| Claude Code login (`~/.claude`) | Named volume (`arxii-claude-home`) — auth/config persists across rebuilds; log in once |
| Network | Default-deny egress — see firewall section below |
| Host LAN / other services | Blocked by the firewall default-deny policy |

## The egress firewall

`init-firewall.sh` runs on every container start via `postStartCommand`. It uses
iptables + ipset to enforce **default-deny egress**: all outbound connections are
rejected unless the destination is on the allowlist.

The container requires `NET_ADMIN` and `NET_RAW` capabilities (set in
`.devcontainer/docker-compose.yml` `cap_add`) to manipulate iptables. The `vscode`
user has a passwordless sudo entry for this specific script only.

### Always-open rules (not in the ipset)

- Loopback (lo) — unrestricted
- DNS (UDP + TCP port 53) — needed to resolve allowlist domains
- SSH (TCP port 22) — for git-over-SSH
- `172.16.0.0/12` — the Docker bridge network range; keeps the `app` container able
  to reach the `db` service regardless of which bridge address Docker assigns at runtime

### Allowed egress destinations (ipset `allowed-domains`)

The firewall populates the ipset before applying the default-deny policy, using
published IP-range data so CDN edge nodes are covered:

| Destination group | Hosts | Resolution method |
|---|---|---|
| Anthropic API | `api.anthropic.com` | dig A record |
| Anthropic telemetry | `statsig.anthropic.com`, `statsig.com`, `sentry.io` | dig A record |
| PyPI index | `pypi.org` | dig A record |
| GitHub | `github.com`, `api.github.com`, git, packages | GitHub meta API (`api.github.com/meta` git+api+web+packages CIDRs) |
| GitHub CDN / PyPI files | `objects.githubusercontent.com`, `files.pythonhosted.org` | Fastly published ranges (`api.fastly.com/public-ip-list`) |
| npm registry | `registry.npmjs.org` | Cloudflare published ranges (`cloudflare.com/ips-v4`) |
| GitHub Actions log downloads | `productionresultssaN.blob.core.windows.net` (N unbounded, no fixed IPs — each shard is a different Azure region behind Traffic Manager) | Azure's global `Storage` service tag (Microsoft's `ServiceTags_Public_*.json`) |
| SonarCloud | `sonarcloud.io`, `api.sonarcloud.io` (both CloudFront-fronted, rotating edge IPs) | AWS's published `CLOUDFRONT` service tag (`ip-ranges.amazonaws.com/ip-ranges.json`) |

If any required fetch fails during initialization the script exits 1 **before**
applying the default-deny policy, so the container retains open egress rather than
locking itself out of its own dependencies.

### Symptom of a missing destination

A hang or network error when running `uv sync`, `pnpm install`, or any Claude Code
network call usually means a needed host is not in the allowlist (or the
`172.16.0.0/12` db rule is not matching).

To add a destination:

1. Edit `.devcontainer/init-firewall.sh` — add a `resolve_and_add "hostname"` call for
   small/stable hosts, or add a new published-ranges fetch for CDN-backed hosts.
2. Rebuild: `just dc-build`.

### ngrok

ngrok is intentionally not in the allowlist. The container is not designed for
integration tests that need an inbound tunnel. If you need that, add the relevant
ngrok API and tunnel hosts to `init-firewall.sh` and rebuild.

## Git author identity

`post-create.sh` wires your name + email into the container's `~/.gitconfig`
so commits made inside the devcontainer attribute to you. The values are
read from `.devcontainer/dev.env` (gitignored, per-contributor):

```
GIT_USER_NAME=Your Name
GIT_USER_EMAIL=you@example.com
```

`sync-env.sh` includes empty placeholders for these when it generates
`dev.env` for the first time. Fill them in before running `just dc-up`,
or `post-create.sh` will skip the git identity step and print a hint
telling you to set them yourself.

If you change them later, edit `dev.env` and rebuild the container
(`just dc-down && just dc-up`) so `post-create.sh` re-runs and picks up
the new values, or run `git config --global user.name/email ...` directly
inside the container for an immediate one-off override.

## GitHub access for the issue→PR workflow

The container ships with `gh` installed and reads `GH_TOKEN` from `dev.env`
at startup. This lets the in-container Claude run the
`issue-to-merged-pr` skill (see
`tools/skills/issue-to-merged-pr/README.md` and the
[design spec](superpowers/specs/2026-05-25-issue-to-merged-pr-design.md))
— picking up issues, opening PRs, watching CI, addressing comments, and
cleaning up after merge.

To enable:

1. Create a **fine-grained personal access token** at
   <https://github.com/settings/personal-access-tokens>:
   - Resource owner: the GitHub org or user that owns the repo
     (for `arxii`, the org). Fine-grained PATs cannot be scoped to a
     single org-owned repo; the token is scoped to "all repositories I
     have access to" — its effective reach is bounded by your actual
     permissions on each repo and by the per-permission scopes below.
   - Permissions (required):

     | Permission | Read | Write |
     |---|---|---|
     | Metadata | ✓ | — |
     | Contents | — | ✓ |
     | Pull requests | — | ✓ |
     | Issues | — | ✓ |
     | Workflows | — | ✓ |
     | Actions | ✓ | — |
     | Commit Statuses | ✓ | — |
     | Dependabot alerts | ✓ | — |

     `Dependabot alerts: read` is what `tools/security_monitor.py` uses
     (`docs/operations/security-alert-triage.md`); `Issues: write` lets it keep the
     generic tracking issues.

     `Workflows: write` is needed because CI fixes occasionally touch
     `.github/workflows/*.yml`. `Actions: read` + `Commit Statuses: read`
     together cover what `gh pr checks` needs (GitHub's fine-grained
     PAT taxonomy no longer has a single "Checks" category).

   - Permissions (optional, for future-proofing):

     | Permission | Read | Write |
     |---|---|---|
     | Code Scanning Alerts | ✓ | — |
     | Secret Scanning Alerts | ✓ | — |
     | Repository Security Advisories | ✓ | — |
     | Code Quality | ✓ | — |

     None are required for v1 of the skill, but granting them lets the
     agent read CodeQL findings and security advisories when a CI fix
     or PR comment requires addressing them. Dependabot already echoes
     some of this.

   - Pick an expiry you're willing to rotate (90 days is GitHub's default).
2. Append a line to `.devcontainer/dev.env` (which is gitignored):
   ```
   GH_TOKEN=github_pat_…your_token_here…
   ```
   (Fine-grained PATs start with `github_pat_`; classic PATs start with
   `ghp_`. Either form works with `gh`.)
3. Recreate the container (`just dc-down && just dc-up`) so compose
   re-reads the env file.
4. Inside the container, `gh issue view`, `gh pr create`, `gh pr checks`,
   etc. work without further configuration. Direct push to `main` is
   still blocked by branch protection — the token's write scopes cannot
   bypass it.

To revoke: delete the line from `dev.env` and recreate the container, or
revoke the token on the GitHub settings page (effective immediately).
Either takes the autonomous workflow offline cleanly.

## Superpowers brainstorm server

The `superpowers:brainstorming` skill starts a local Node web server to show
mockups in a browser. By default `server.cjs` picks a random port from the IANA
dynamic range (49152–65535) and binds to `127.0.0.1`. Neither is reachable from
the Windows host out of the box.

The compose file pins `BRAINSTORM_PORT=39200` and forwards exactly that port to
the Windows host. The port is deliberately below 49152: Windows' dynamic port
range starts there, and Hyper-V/WinNAT reserves whole blocks inside it after
reboots (`netsh interface ipv4 show excludedportrange protocol=tcp`), which
makes the host-side bind fail and the whole devcontainer refuse to start. The skill's launcher script still defaults to binding the
loopback interface and emitting a `127.0.0.1` URL, so when invoking it inside
the container pass `--host` and `--url-host` explicitly:

```bash
bash ~/.claude/plugins/.../skills/brainstorming/scripts/start-server.sh \
  --host 0.0.0.0 --url-host localhost --project-dir /workspaces/arxii
```

`--host 0.0.0.0` makes the server listen on the interface Docker forwards;
`--url-host localhost` ensures the URL printed in the result is something the
Windows browser can open. Once it's running, open the printed
`http://localhost:39200/...` URL in your Windows browser.

To change the port (e.g. it collides with something else on Windows), edit
`BRAINSTORM_PORT` and the `ports:` mapping in `.devcontainer/docker-compose.yml`
together — they need to match.

## Phone access (optional)

Claude Code's Remote Control lets the Claude mobile app (or claude.ai/code in a
browser) drive a Claude Code session that runs inside this container. The session,
its files and its tools stay in the container; the phone is only a window onto it.
A phone that sleeps or loses signal therefore costs nothing: the session keeps
working and the app picks it up again when you reopen it. What takes a session
offline is the host PC sleeping or the `claude` process dying, so the setup below
is about those two. Upstream reference:
<https://code.claude.com/docs/en/remote-control>.

Remote Control needs Claude Code logged in with a claude.ai account on a paid plan
(`/login` inside the container). An API key login does not support it. It makes
outbound HTTPS requests only and opens no inbound port, so it needs no port
forward, and the egress firewall's existing allowlist already covers it.

**One-time setup:**

1. On the phone, install the Claude app, sign in with the same account Claude Code
   uses in the container, and allow notifications. On Android, exempt the app from
   battery optimization. On iOS, check that a Focus mode is not silencing it.
2. On the host, stop Windows from sleeping while plugged in (and set the lid-close
   action to "Do nothing" on a laptop). Docker Desktop has to stay running. A host
   that does sleep pauses the session, and the session reconnects when it wakes.
3. In any Claude Code session in the container, run `/config` and turn on **Push
   when actions required** and **Push when Claude decides**. The phone then buzzes
   when Claude finishes or needs an answer, which is what makes a sleeping phone
   workable. Permission prompts and questions wait until you answer them.

**Each time you want a session on the phone,** start it inside a zellij session
(see "Persistent sessions" above) so that a closed terminal does not take it
offline:

```powershell
just dc-attach phone
```

```bash
claude --rc arxii
```

Detach with `Ctrl-o d`. On the phone, open the Code tab in the Claude app and pick
the session named `arxii`, or scan the QR code the terminal shows. A session that
is already running joins the same way when you type `/rc` in it. To make every
session reachable without the flag, set **Enable Remote Control for all sessions**
to on in `/config`.

Use `claude --rc` (or `/rc`) and not `claude remote-control`. The second form is a
server mode that exits after about ten minutes without a network connection, where
an interactive session keeps retrying for as long as the outage lasts.

**Limits from the phone:** the app offers the Manual, Accept edits, Plan and Auto
permission modes but cannot select bypass-permissions, and terminal-only commands
such as `/resume` and `/plugin` do not run from it.

**Recovery:** if the session reports that it could not reach the Remote Control
server, run `/rc` in it again. If the `claude` process itself died, reattach with
`just dc-attach phone` and run `claude --continue`.

## Running tests

Inside the container (from `just dc-shell`), use `arx test` normally:

```bash
arx test
arx test world.magic --keepdb
```

From the host, use the `dc-test` recipe:

```powershell
just dc-test
just dc-test world.magic --keepdb
```

## Resource limits and host sizing

Everything in this section is **per-machine**. A 16GB laptop needs caps that a
big workstation must not inherit, so none of the actual numbers are committed —
the repo only carries the mechanism.

**The mechanism:** `devcontainer.json` merges
`.devcontainer/docker-compose.local.yml` (gitignored) on top of the shared
`docker-compose.yml`. `sync-env.sh` generates a no-op default when the file is
absent; `just dc-up` runs it automatically. If you use the VS Code path, run
`bash .devcontainer/sync-env.sh` once before the first "Reopen in Container"
(same requirement `dev.env` already imposes). Changes to it need a container
**recreate**: `docker compose -p arxii-devcontainer down`, then `just dc-up`
(`dc-up` alone uses `--no-recreate`).

**Why it exists:** two host lockups on a 16GB/one-NVMe laptop (2026-08-31,
2026-09-05: 100% disk, near-full RAM, Docker daemon wedged so hard `docker ps`
hung and Desktop couldn't quit). The defense principle: a runaway workload
should die as a **fast, visible OOM kill inside its container**, never degrade
into VM-wide swap-thrash that saturates the disk and wedges the daemon. On a
machine with plenty of headroom, leave the local file as the no-op default.

What the constrained laptop runs in its `docker-compose.local.yml`:

```yaml
services:
  app:
    # In-container OOM kill instead of VM-wide thrash. memswap_limit ==
    # mem_limit forbids container swap (fast OOM over slow thrash). Sized
    # against a 6GB .wslconfig VM cap, leaving ~1GB for dockerd/kernel.
    mem_limit: 4g
    memswap_limit: 4g
    # pre-commit fans `pass_filenames: true` hooks out to cpu_count() batches
    # at once, and the container sees the host's 16 CPUs, not its 4 GiB. A
    # merge from main staging 64 frontend files ran 16 eslint processes
    # (~275 MB each) and the OOM killer took the Claude session, four times
    # on 2026-09-23. The repo marks the node hooks `require_serial`; this
    # serialises every hook on this box, including branches cut before that.
    environment:
      PRE_COMMIT_NO_CONCURRENCY: "1"
  db:
    # Throwaway-DB durability trade: this DB is test-only and wipe-safe
    # (production lives elsewhere); full-durability defaults spent ~90s per
    # checkpoint fsyncing 500+ files during test-DB builds. Consequence:
    # after an unclean stop the volume may be unrecoverable — always
    # `docker volume rm arxii-pgdata` + rebuild, never repair.
    command: postgres -c fsync=off -c synchronous_commit=off -c full_page_writes=off -c checkpoint_timeout=30min -c max_wal_size=2GB
    mem_limit: 1g
    memswap_limit: 1g
```

Paired host-side pieces on that machine (also per-machine, never in the repo):

- **`~/.wslconfig`** (Windows): `memory=6GB`, `swap=1GB`,
  `autoMemoryReclaim=gradual`, so Windows keeps 10GB and doesn't page to the
  same disk as the WSL vhdx. Takes effect on the next `wsl --shutdown`.
- **Memory-aware test parallelism** (`src/cli/arx.py`, this part IS shared):
  `--parallel` worker count derives from available memory, not `cpu_count()`.
  It reads `/proc/meminfo` (VM-wide), not the cgroup limit, so a worker pileup
  OOMs the test run inside `app` — the intended failure mode.

## Troubleshooting

**Docker daemon hung (docker ps blocks, Desktop won't quit)** — force-kill
`Docker Desktop.exe` and `com.docker.backend.exe`, then `wsl --shutdown`,
relaunch Docker Desktop, `just dc-up`. Named volumes (worktrees, pgdata, venvs)
survive; containers showing `Exited (255)` is the unclean-shutdown signature,
not corruption.

**Postgres won't start after an unclean stop** — if your machine-local override
sets `fsync=off` (see above), the pgdata volume has no crash-safety. Don't debug
it: `docker volume rm arxii-pgdata` (stack down first), then `just dc-up` and
re-run the bootstrap.

**Startup output and credentials:** `just dc-up` and `just dc-build` suppress the
Dev Container CLI's output because it can print the expanded Compose environment,
including credentials. A failure reports its exit code and the path to a private temporary diagnostic log.
That log may contain credentials: inspect it locally and delete it when finished.
Calling `devcontainer up` directly bypasses this protection; never paste or share its
output. Use Docker Desktop to inspect container state when startup fails.

**First `just dc-up` is slow** — expected. The image build bakes the entire toolchain.
Subsequent starts skip the build and are much faster.

**Migration failure or db connection error on first start** — the `post-create.sh`
script waits up to 90 seconds for the db service. If the container exits with "db
service did not become ready within 90s", run `just dc-up` again; Docker sometimes
needs a moment on first run.

**Stale bootstrap database** (`post-create.sh` refuses with "target database ...
is non-empty and was not built by tools/build_schema.py") - the schema-from-models
bootstrap (#2977) assumes an empty target, or one it already built itself; anything
else (an old pre-#2906 database, or one built by some other route) gets refused
rather than silently grafted onto. The failure message names the exact commands, but
in short: drop and recreate the database, then re-run `post-create.sh` (or `just
dc-build`). `PGPASSWORD` is the password from `DATABASE_URL` in `src/.env` - export
it yourself (the failure message never prints it):

```bash
export PGPASSWORD=... # the password from DATABASE_URL in src/.env
dropdb -h db -U arxii arxiidev
createdb -h db -U arxii arxiidev
```

This is the **devcontainer's own bootstrap database** (`-h db`, `arxiidev`) and it is
the only database in this repo's docs that is ever dropped. It is not a template for
any other database: production holds the only copy of our authored content and is never
dropped (ADR-0237), and a dev database with real work in it is refilled with
`just pull-prod`, not recreated.

This is deliberate, not a bug - CLAUDE.md's "preserve the dev database" rule means
tooling never drops a developer's database automatically, even a stale one.

One consequence worth knowing about ahead of time: because the migration chain is
currently missing the `arxii_interaction` partition rewrite and its composite FK
constraints (a pre-existing gap from the #2906 squash, unrelated to this bootstrap
change - see #2982), a database built by a **fully successful**
`arx manage migrate` also ends up with an unpartitioned `arxii_interaction`. That
means this guard refuses it too, reporting it as "not built by
tools/build_schema.py" even though nothing actually failed. That's arguably correct
- such a database genuinely has the less-correct schema - but it's surprising if
you hit it after a clean `migrate`. It resolves itself once the migration chain
regains the partition/composite-FK SQL.

**Network call hangs or fails inside the container** — a needed host is not in the
firewall allowlist. Check `.devcontainer/init-firewall.sh`, add the host, then
`just dc-build`.

**`permission denied` running the firewall** — the container is missing `NET_ADMIN`
or `NET_RAW` capabilities. Verify the `cap_add` block in
`.devcontainer/docker-compose.yml` is present and that you started via `just dc-up`
(not raw `docker run`).

**Windows `.venv` or `node_modules` errors** — the named-volume shadow is not mounted.
This can happen if the container was started with raw `docker compose up` instead of
`just dc-up`. Run `just dc-down` then `just dc-up` to re-provision.

**`claude`/`just`/`uv` not found, or up-arrow prints `^[[A`, inside a `dc-attach`
pane** — the pane is running `/bin/sh` (dash) instead of the configured shell, so no
rc file ran and `mise activate` never put the toolchain on `PATH`; dash also has no
line editing, hence the dead arrow keys. `docker-compose.yml` sets `SHELL: /bin/zsh`
to prevent this (zellij reads `$SHELL`, and `devcontainer exec` supplies none). If you
land in such a pane anyway, `exec zsh -l` recovers it; confirm the fix stuck with
`ps -eo pid,args --forest` — pane shells should be `/bin/zsh`.

**`devcontainer: command not found`** — the CLI is not installed. Run:
```powershell
npm install -g @devcontainers/cli
```
Or re-run `.\scripts\bootstrap-devcontainer-host.ps1`.
