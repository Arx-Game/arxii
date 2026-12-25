#
# arx-ii task runner
#
# Common developer tasks wrapped as named recipes so they can be
# invoked via a single whitelist rule (Bash(just:*)) instead of
# accumulating per-path permission approvals for raw bash/python scripts.
#
# List recipes:   just
# Run one:        just <recipe> [args...]
#

# A developer's own `just` settings, read if the file exists (#5376). `local.just` is
# gitignored, so nothing in it reaches another checkout. Its one known use: on a Windows
# host `just` finds no POSIX shell on a default PATH and the host-side `dc-` recipes
# fail, so that developer names their shell there. The devcontainer reads the same
# checkout, so the file may hold only settings Linux ignores. See
# docs/devcontainer-setup.md, Prerequisites.
import? "local.just"

# Default recipe — print the list.
default:
    @just --list --unsorted

# --- Testing -----------------------------------------------------------------

# Internal: warn when tests run from the 9p-mounted main checkout — Python
# imports over 9p add ~25s to every test invocation vs an ext4 worktree
# under .claude/worktrees/ (the arxii-worktrees named volume).
_fs-warn:
    #!/usr/bin/env bash
    if [ "$(findmnt -no FSTYPE -T . 2>/dev/null)" = "9p" ]; then
        echo "WARNING: this checkout is on a 9p mount; test runs pay ~25s extra here." >&2
        echo "         Prefer an ext4 worktree under .claude/worktrees/ (docs/devcontainer-setup.md)." >&2
    fi

# Run `arx test` with the given args. Thin pass-through; use when you
# don't need to capture output to a file.
#   just test flows --keepdb
#   just test world.combat.tests.test_combat_service --keepdb -v 2
test *args: _fs-warn
    uv run arx test {{args}}

# Offline shared workflow fixtures, or non-paid real-harness preflight.
workflow-scenarios *args:
    uv run python tools/workflow_scenarios.py {{args}}

# Inner-loop SQLite tier — fast in-memory DB, excludes @tag("postgres")
# tests that don't work on SQLite. Auto-confirms the destroy-test-DB
# prompt. Auto-enables --parallel when multiple apps are passed (measured
# ~35% faster on 300+ tests); stays serial for a single app/module to
# avoid per-worker DB-clone overhead that regresses small suites.
# Force parallel on a single large app with `just test-fast-par <app>`.
# See CLAUDE.md "Running Tests" for the working/broken per-app set.
#   just test-fast world.missions
#   just test-fast world.checks world.flows
# For apps where the SQLite tier doesn't work (character_sheets, roster,
# magic, scenes, codex, areas, societies) use `just test-parity` instead.
test-fast *args: _fs-warn
    #!/usr/bin/env bash
    set -euo pipefail
    N=$(echo "{{args}}" | wc -w)
    if [ "$N" -gt 1 ]; then
        echo "yes" | uv run arx test --sqlite --parallel {{args}}
    else
        echo "yes" | uv run arx test --sqlite {{args}}
    fi

# Force --parallel on the SQLite fast tier, even for a single app.
# Use when a single app has 100+ tests and serial is too slow.
#   just test-fast-par world.conditions
test-fast-par *args: _fs-warn
    echo "yes" | uv run arx test --sqlite --parallel {{args}}

# Derive the Postgres parity-tier test DB name (test_<dbname>) and its
# host's maintenance-DB URL from src/.env's own DATABASE_URL. A shell-exported
# DATABASE_URL does NOT reach `arx` subcommands (setup_env() reloads
# src/.env with override=True), so every recipe that needs the test DB name
# re-derives it from the file instead of trusting the environment.
# Only supports the plain documented form (postgres://user:pass@host:port/dbname)
# — no query string, no surrounding quotes. Both would silently mis-derive the
# DB name (query lands in it; quotes leak into it), so this validates the
# derived name and fails loudly instead, rather than building a name Postgres
# will accept but nothing else will match.
#   just _testdb-url                 # prints "TESTDB=... MAINT_URL=..." (eval'd by callers)
_testdb-url:
    #!/usr/bin/env bash
    set -euo pipefail
    DBURL=$(grep -E '^DATABASE_URL=' src/.env | head -1 | cut -d= -f2-)
    DBNAME=${DBURL##*/}
    PREFIX=${DBURL%/*}
    if ! [[ "$DBNAME" =~ ^[A-Za-z0-9_]+$ ]]; then
        echo "_testdb-url: src/.env's DATABASE_URL isn't in the supported form." >&2
        echo "  DATABASE_URL=${DBURL}" >&2
        echo "  Derived db name: '${DBNAME}' (must match ^[A-Za-z0-9_]+\$)" >&2
        echo "  Supported form: postgres://user:pass@host:port/dbname" >&2
        echo "  (no query string, no surrounding quotes)" >&2
        exit 1
    fi
    echo "TESTDB=test_${DBNAME}"
    echo "MAINT_URL=${PREFIX}/postgres"
    echo "TESTDB_URL=${PREFIX}/test_${DBNAME}"

# Build (or rebuild) the Postgres parity-tier test database straight from
# current model state — no migration replay. Drops/recreates test_<dbname>
# via psql against the host's `postgres` maintenance DB, then runs
# tools/build_schema.py against it (syncdb + partition/matview SQL + seeds).
# `test-parity`/`regression` call this automatically when the test DB is
# missing, but re-run it by hand (or pass `--rebuild`) after a model change —
# --keepdb reuses whatever schema is already there, it does not detect drift.
#   just build-test-schema
build-test-schema:
    #!/usr/bin/env bash
    set -euo pipefail
    eval "$(just _testdb-url)"
    echo "build-test-schema: rebuilding ${TESTDB}"
    psql "$MAINT_URL" -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS \"${TESTDB}\";"
    psql "$MAINT_URL" -v ON_ERROR_STOP=1 -c "CREATE DATABASE \"${TESTDB}\";"
    DATABASE_URL="$TESTDB_URL" uv run python tools/build_schema.py

# Internal: build the test DB if it doesn't exist yet, if its schema isn't
# actually complete, or if `rebuild` is non-empty. Shared by test-parity and
# regression.
#
# Existence alone isn't enough: a bare `arx test`/`arx test --keepdb` run
# (bypassing this recipe) can make Django itself create test_<dbname> via
# plain syncdb — no partition, no composite FKs, no matviews, no seeds — and
# with --keepdb that broken schema persists. So probe the same signal
# build_schema.py itself uses for its idempotency guard (arxii_interaction
# being partitioned, relkind='p') against the actual test DB, not just
# pg_database existence, and rebuild if it's missing or wrong. A run that held a
# TransactionTestCase leaves every table empty, so a DB without its level rows
# (`core.testing.seed_test_database`) is rebuilt too.
_ensure-testdb rebuild="":
    #!/usr/bin/env bash
    set -euo pipefail
    eval "$(just _testdb-url)"
    # Django keeps a parallel run's per-worker copies under --keepdb, and a copy that ran a
    # TransactionTestCase is empty. Drop them so the next parallel run copies them afresh.
    for clone in $(psql "$MAINT_URL" -tAc \
        "SELECT datname FROM pg_database WHERE datname ~ '^${TESTDB}_[0-9]+$'"); do
        psql "$MAINT_URL" -v ON_ERROR_STOP=1 -qc "DROP DATABASE \"${clone}\";"
    done
    EXISTS=$(psql "$MAINT_URL" -tAc "SELECT 1 FROM pg_database WHERE datname='${TESTDB}'")
    SCHEMA_OK=""
    if [ "$EXISTS" = "1" ]; then
        SCHEMA_OK=$(psql "$TESTDB_URL" -tAc \
            "SELECT 1 FROM pg_class WHERE relname='arxii_interaction' AND relkind='p'
             AND EXISTS (SELECT 1 FROM arxii_modifierlevelbaseline)" \
            2>/dev/null || echo "")
    fi
    if [ -n "{{rebuild}}" ] || [ "$EXISTS" != "1" ] || [ "$SCHEMA_OK" != "1" ]; then
        just build-test-schema
    fi

# CI-parity tier — runs the same Postgres path CI runs, against a pre-built
# test DB (schema from current model state, no migration replay). Builds the
# test DB automatically the first time; pass `--rebuild` to force a rebuild
# after a model change. Always uses --keepdb — the test DB's schema comes
# from `build-test-schema`, not Django's migration-driven create_test_db.
# Serial by default — this tier is expensive enough that going parallel
# should be a deliberate choice, not automatic; pass --parallel yourself if
# you actually want it (e.g. reproducing a CI failure).
# Use before pushing, and for apps that can't run on the SQLite tier.
#   just test-parity world.character_sheets
#   just test-parity --rebuild world.character_sheets   # after a model change
#   just test-parity                              # full suite
test-parity *args: _fs-warn
    #!/usr/bin/env bash
    set -euo pipefail
    REBUILD=""
    ARGS=()
    for tok in {{args}}; do
        if [ "$tok" = "--rebuild" ]; then
            REBUILD="1"
        else
            ARGS+=("$tok")
        fi
    done
    just _ensure-testdb "$REBUILD"
    echo "yes" | uv run arx test --keepdb "${ARGS[@]}"

# Change-impact-aware regression: tests only the apps your branch
# actually touches PLUS apps that import from them (catches the
# "I changed missions, but a stories test uses MissionTemplateFactory"
# case). Falls back to the full suite if any change lands outside
# src/world/<app>/ scope (settings, server config, etc.). Runs on the
# Postgres parity tier — builds the test DB automatically the first time
# (see `build-test-schema`), then always reuses it via --keepdb.
#
# Diffs against origin/main via merge-base. Run `git fetch origin`
# first if you suspect your tracking branch is stale.
#
#   just test-affected
#   just test-affected -v 2             # extra args passed to arx test
test-affected *args: _fs-warn
    #!/usr/bin/env bash
    set -euo pipefail
    BASE=$(git merge-base HEAD origin/main 2>/dev/null || git merge-base HEAD main)
    CHANGED=$(git diff --name-only "$BASE" HEAD -- 'src/**/*.py')
    if [ -z "$CHANGED" ]; then
        echo "test-affected: no .py changes vs origin/main."
        echo "Use 'just regression' for the full suite, or 'just test-fast <app>' for one."
        exit 0
    fi
    OUTSIDE=$(echo "$CHANGED" | grep -vE '^src/world/' || true)
    if [ -n "$OUTSIDE" ]; then
        echo "test-affected: changes outside src/world/ - running full regression:"
        echo "$OUTSIDE" | sed 's/^/  /'
        just _ensure-testdb ""
        echo "yes" | uv run arx test --keepdb --parallel {{args}}
        exit 0
    fi
    # #2906 collapsed world.* into one app (arxii); world/apps.py, models.py,
    # admin.py are its aggregators (every sub-package's ready()/models/admin
    # wiring funnels through them) and migrations/ holds the app's one
    # schema history - a change to any of these can affect every world.*
    # sub-package's tests, so map them to the whole world app rather than
    # either guessing one sub-app or running a full cross-repo regression.
    ROOT_OR_MIGRATIONS=$(echo "$CHANGED" | grep -E '^src/world/([^/]+\.py|migrations/)' || true)
    if [ -n "$ROOT_OR_MIGRATIONS" ]; then
        echo "test-affected: world app-root/migrations changed - running the whole world app:"
        echo "$ROOT_OR_MIGRATIONS" | sed 's/^/  /'
        just _ensure-testdb ""
        echo "yes" | uv run arx test --keepdb world {{args}}
        exit 0
    fi
    CHANGED_APPS=$(echo "$CHANGED" | sed -E 's|^src/world/([^/]+)/.*|\1|' | sort -u)
    ALL_APPS="$CHANGED_APPS"
    for app in $CHANGED_APPS; do
        DEPS=$(grep -rlE "from world\.${app}([.]| import)" src/world/ --include='*.py' 2>/dev/null \
               | sed -E 's|^src/world/([^/]+)/.*|\1|' | sort -u || true)
        ALL_APPS="${ALL_APPS}"$'\n'"${DEPS}"
    done
    APPS=$(echo "$ALL_APPS" | sort -u | grep -v '^$')
    DOTTED=$(echo "$APPS" | sed 's|^|world.|' | tr '\n' ' ')
    COUNT=$(echo "$APPS" | wc -l)
    echo "test-affected: $COUNT app(s) — $(echo $APPS | tr '\n' ' ')"
    just _ensure-testdb ""
    if [ "$COUNT" -gt 1 ]; then
        echo "yes" | uv run arx test --keepdb --parallel $DOTTED {{args}}
    else
        echo "yes" | uv run arx test --keepdb $DOTTED {{args}}
    fi

# Run the full regression suite against a pre-built Postgres test DB (schema
# from current model state, no migration replay) — matches CI's path exactly,
# including CI's own --keepdb (CI builds the test DB once via
# tools/build_schema.py, then reuses it across the run). Builds the test DB
# automatically the first time; pass `--rebuild` to force a rebuild after a
# model change. Uses --parallel; the worker count is cpu_count() capped by
# available memory, since each worker holds a full Django+Evennia stack
# (~350MB) — see _parallel_worker_count in src/cli/arx.py, and override with
# ARX_TEST_MAX_WORKERS. Auto-confirms the destroy-test-DB prompt.
#   just regression
#   just regression --rebuild
regression *args: _fs-warn
    #!/usr/bin/env bash
    set -euo pipefail
    REBUILD=""
    ARGS=()
    for tok in {{args}}; do
        if [ "$tok" = "--rebuild" ]; then
            REBUILD="1"
        else
            ARGS+=("$tok")
        fi
    done
    just _ensure-testdb "$REBUILD"
    echo "yes" | uv run arx test --keepdb --parallel "${ARGS[@]}"

# What no journey reaches (#3657, ADR-3657): run the journey layer alone under
# coverage and list the source files it never executed, by package. Design
# input (a missing journey or a stub), never a gate and never a target. The
# same report runs weekly on main (.github/workflows/journey-coverage.yml).
#   just coverage-journeys
#   just coverage-journeys --min-percent 10
coverage-journeys *args: _fs-warn
    #!/usr/bin/env bash
    set -euo pipefail
    just _ensure-testdb ""
    echo "yes" | uv run arx test --coverage --keepdb integration_tests
    uv run coverage json --data-file=src/.coverage -o .coverage-journeys.json -q
    uv run python tools/coverage_gaps.py .coverage-journeys.json {{args}}

# Which test group notices each small change to one source file (#4248): changes the
# file one small edit at a time, runs the kept group (journeys and properties) and the
# units group against each, and writes .mutation/<file stem>/report.md. It changes the
# file on disk while it runs and puts it back, so the file must be committed first.
# Never a gate and never a target; the lists are for a person to read.
#   just mutate src/world/magic/services/primum.py --functions points_to_power \
#       --kept integration_tests.fuzz.test_primum_curve_fuzz \
#       --units world.magic.tests.test_primum_math
#   just mutate src/world/magic/services/primum.py --lines 434-435 --kept <label> --units <label>
mutate *args: _fs-warn
    uv run python tools/mutation_run.py {{args}}

# --- Lint / format -----------------------------------------------------------

# Run ruff check.
lint *args:
    uv run ruff check {{args}}

# Run ruff check --fix.
lint-fix *args:
    uv run ruff check --fix {{args}}

# Run ruff format.
fmt *args:
    uv run ruff format {{args}}

# Run all pre-commit hooks on every file.
precommit:
    uv run pre-commit run --all-files

# Install the git hook shims: the no-clearing pre-commit hook (#3814) and the pre-push
# hook (#4428). Both resolve their tooling from the worktree that runs them, so nothing
# is baked in. post-create.sh runs this on container create; run it to refresh an
# existing container.
install-git-hooks:
    bash tools/githooks/install.sh

# Format-then-commit (#756): pre-applies ruff format to the named files so
# the pre-commit format hook can't abort the first pass ("files were
# modified by this hook") and leave HEAD silently unmoved. Hooks still run.
#   just commit "fix(#N): message" src/world/foo/bar.py src/world/foo/baz.py
commit msg +files:
    uv run ruff format {{files}}
    git add {{files}}
    git commit -m "{{msg}}"

# --- Django management -------------------------------------------------------

# Pass-through to `arx manage`. Example:
#   just manage migrate flows
#   just manage makemigrations flows --name add_foo
manage *args:
    uv run arx manage {{args}}

# Apply migrations for all apps.
migrate:
    uv run arx manage migrate

# --- Migration number conflicts (ADR-4879) -----------------------------------

# Do by hand what the migration-conflict-rebase bot does (#4879, #5254): merge
# origin/main, renumber this branch's migrations after main's tip, update the docs
# that name them, prove the result, and commit it under YOUR git identity. Use it
# when max_migration.txt is the PR's only conflict and the bot has not run. Clean
# tree, on the PR's branch. Where it refuses, use `arx manage rebase_migration
# arxii` instead.
#   just migration-rebase-like-bot
migration-rebase-like-bot:
    git fetch origin main
    uv run python tools/auto_rebase_migration.py --main-ref origin/main

# --- Migration chain regeneration (ADR-0276) ----------------------------------

# Regenerate the arxii migration chain to its floor. Replaces Django's
# squashmigrations (core_management overrides it). Worktree only, clean tree,
# dev DB at the chain tip. Writes regeneration-report.md for the PR body.
#   just regenerate-migrations
regenerate-migrations:
    uv run arx manage squashmigrations arxii

# Prove a regenerated chain: replay it into a fresh scratch DB, build a second
# from model state, assert the partition, diff the two schemas, print replay
# time and peak RSS. SEQUENTIAL by design: a full replay is most of a 4 GiB
# container on its own; never run it alongside anything else. Refuses if the
# scratch DBs exist and never drops them: pass a tag to name a fresh pair
# (`just verify-regeneration 2`), or drop the old pair by hand:
#   psql "$MAINT_URL" -c 'DROP DATABASE arxii_regen_migrate' (and _models)
# Plain `python` entry points on purpose: `arx` re-reads src/.env with
# override, which would send the replay at the dev database.
#   just verify-regeneration [tag]
verify-regeneration tag="":
    #!/usr/bin/env bash
    set -euo pipefail
    eval "$(just _testdb-url)"
    PREFIX=${MAINT_URL%/postgres}
    SUFFIX="{{tag}}"; SUFFIX=${SUFFIX:+_$SUFFIX}
    MIGRATE_DB="arxii_regen_migrate${SUFFIX}"; MODELS_DB="arxii_regen_models${SUFFIX}"
    for db in "$MIGRATE_DB" "$MODELS_DB"; do
        if psql "$MAINT_URL" -tAc "SELECT 1 FROM pg_database WHERE datname='${db}'" | grep -q 1; then
            echo "verify-regeneration: ${db} already exists; drop it by hand first (this recipe never drops)." >&2
            exit 1
        fi
        psql "$MAINT_URL" -v ON_ERROR_STOP=1 -c "CREATE DATABASE \"${db}\";"
    done
    echo "verify-regeneration: replaying the chain into ${MIGRATE_DB}"
    DATABASE_URL="${PREFIX}/${MIGRATE_DB}" uv run python tools/replay_timing.py
    RELKIND=$(psql "${PREFIX}/${MIGRATE_DB}" -tAc "SELECT relkind FROM pg_class WHERE relname='arxii_interaction'")
    if [ "$RELKIND" != "p" ]; then
        echo "verify-regeneration: arxii_interaction relkind='${RELKIND}', expected 'p' (partition lost: see #2982)" >&2
        exit 1
    fi
    echo "verify-regeneration: building ${MODELS_DB} from model state"
    DATABASE_URL="${PREFIX}/${MODELS_DB}" uv run python tools/build_schema.py
    uv run python tools/compare_schemas.py "${PREFIX}/${MIGRATE_DB}" "${PREFIX}/${MODELS_DB}"
    echo "verify-regeneration: OK (empty schema diff)"

# --- Prod data pull ------------------------------------------------------------

# Fetch the LATEST prod DB dump (via the read-only `dev_reader` Object
# Storage key) and OVERWRITE the local dev DB with it (drop/recreate, then
# migrate) — see infra/README.md "Pull prod data down" for the one-time
# ARXII_DEV_READER_*/ARXII_BACKUPS_* config in src/.env. Explicit
# explicit confirmation required — mirrors the confirmation-flag gate
# infra/scripts/restore.sh already uses for the same class of destructive
# operation; a bare `just pull-prod` refuses and changes nothing.
#   just pull-prod yes
#
# It is `just pull-prod yes`, NOT `just pull-prod confirm=yes`. A `name=value`
# token AFTER the recipe name is passed to just as the positional argument's
# literal VALUE, so the old spelling bound confirm="confirm=yes", fell into the
# else branch and refused every time — the documented invocation could never
# have worked. Hence the explicit third case below: a stale copy-paste of the
# old form now says what to type instead of bottoming out in the script's
# generic "flag required" refusal.
# Read recent production tracebacks through the gated, read-only arxops account.
# Keep this recipe argument-free: variadic just interpolation is not shell-safe.
# Use the script directly when changing bounded defaults, e.g.
#   python3 infra/scripts/scan_prod_logs.py --days 2 --json
scan-prod-logs:
    python3 infra/scripts/scan_prod_logs.py

# One-time setup for pull-prod: read the dev_reader key + backups bucket
# settings from the prod Terraform outputs into the devcontainer's env file
# (.devcontainer/dev.env, else src/.env). Run on the HOST with tofu on PATH
# (the container firewall blocks the tofu registry); needs the six TF_STATE_*
# values in $HOME/arxii-ops-key/tfstate.env. Never prints a secret.
#   just dev-reader-env
dev-reader-env *args:
    bash infra/scripts/dev_reader_env.sh {{args}}

pull-prod confirm="no":
    #!/usr/bin/env bash
    set -euo pipefail
    case "{{confirm}}" in
        yes) bash infra/scripts/pull_prod_db.sh --i-understand-this-overwrites-local ;;
        no)  bash infra/scripts/pull_prod_db.sh ;;
        *)   echo "pull-prod: unrecognized confirmation '{{confirm}}' — use 'just pull-prod yes'" >&2
             exit 2 ;;
    esac

# Prove a migration (or data check) against the NEWEST production dump in a
# throwaway scratch database (#4390). Fetches the dump with the read-only
# dev_reader key, restores into scratch_pmc_<timestamp>, migrates forward to
# this branch's head, back to main's tip (or the given migration), forward
# again, prints row counts and pending migrations, then drops the database and
# the dump. Never touches arxiidev. Runs under the arx-heavy lock.
#   just prod-migration-check [target_migration] [--tables a,b,c] [--keep]
prod-migration-check *args:
    bash tools/prod_migration_check.sh {{args}}

# Is it safe to switch on backup expiry (#3152)? Changes nothing.
#   just backup-retention-check linode   lists the Linode backups bucket with the
#       read-only dev_reader key (set up by `just dev-reader-env`), checks every
#       month since the first dump has a monthly/ copy, and runs gzip -t on the
#       newest monthly copy.
#   just backup-retention-check r2       reads the offsite job's own verdict for
#       the R2 bucket from the prod journal through the read-only ops login
#       (`ssh arxii-prod`, docs/operations/ops-access.md). No R2 key is needed.
# Both print "safe to switch on expiry" or "NOT SAFE"; infra/README.md
# "Backup retention" says what to do next.
backup-retention-check target="linode":
    #!/usr/bin/env bash
    set -euo pipefail
    case "{{target}}" in
        linode)
            : "${ARXII_DEV_READER_ACCESS_KEY:?run just dev-reader-env first}"
            : "${ARXII_DEV_READER_SECRET_KEY:?run just dev-reader-env first}"
            python3 infra/ansible/roles/backups/files/arxii_backup_retention.py check \
                --endpoint "${ARXII_BACKUPS_S3_ENDPOINT:?run just dev-reader-env first}" \
                --region "${ARXII_BACKUPS_REGION:?run just dev-reader-env first}" \
                --bucket "${ARXII_BACKUPS_BUCKET:?run just dev-reader-env first}" \
                --access-key-env ARXII_DEV_READER_ACCESS_KEY \
                --secret-key-env ARXII_DEV_READER_SECRET_KEY ;;
        r2)
            # Only the LATEST planner run counts: everything after its last
            # "run start" line. It passes only if that run ended "ok" and
            # "safe"; a crash, a NOT SAFE or no run at all fails the recipe.
            # One quoted string: ssh joins its arguments with spaces and the remote
            # shell splits them again, so `--since '3 days ago'` passed as separate
            # words reaches journalctl as `--since 3` (#5572).
            log="$(ssh arxii-prod "journalctl -u arxii-offsite --since '3 days ago' --no-pager -o cat")"
            last="$(awk '/arxii-backup-retention: run start/ { buf = "" } { buf = buf $0 "\n" } END { printf "%s", buf }' <<<"${log}")"
            if ! grep -qF 'arxii-backup-retention: run start' <<<"${last}"; then
                echo "backup-retention-check: no planner run in the offsite journal in 3 days" >&2
                exit 1
            fi
            printf '%s\n' "${last}"
            grep -q 'arxii-backup-retention: ok:' <<<"${last}" \
                && grep -q '; safe to switch on expiry$' <<<"${last}" \
                || { echo "backup-retention-check: the latest R2 run is NOT SAFE" >&2; exit 1; } ;;
        *)  echo "backup-retention-check: use 'linode' or 'r2' (got '{{target}}')" >&2
            exit 2 ;;
    esac

# --- Server ------------------------------------------------------------------

start:
    uv run arx start

stop:
    uv run arx stop

reload:
    uv run arx reload

# --- Frontend ----------------------------------------------------------------

fe-dev:
    cd frontend && pnpm dev

fe-build:
    cd frontend && pnpm build

fe-typecheck:
    cd frontend && pnpm typecheck

fe-lint *args:
    cd frontend && pnpm lint {{args}}

# Run Vitest unit tests. Pass a file/glob to run a subset.
#   just fe-test
#   just fe-test src/rituals/__tests__/fields.test.tsx
fe-test *args:
    cd frontend && pnpm test {{args}}

# Run Playwright e2e tests against the Django-served frontend (production
# build). Requires the Evennia server to be running on :4001 (just start).
# The smoke tests (frontend/e2e/smoke.spec.ts etc.) can also run against
# `vite preview` with no backend — use `fe-e2e-frontend` for that mode.
#   just fe-e2e                      # all e2e tests against Django backend
#   just fe-e2e user-journey          # specific spec file
fe-e2e *args:
    cd frontend && npx playwright test --config e2e.backend.config.ts {{args}}

# Run Playwright e2e tests against the Vite preview build (no backend).
# This is the original smoke-test mode — pages render but all API calls fail.
#   just fe-e2e-frontend
#   just fe-e2e-frontend smoke
fe-e2e-frontend *args:
    cd frontend && npx playwright test {{args}}

# Install Playwright's Chromium browser binary. Must be run once before e2e
# tests work. Requires the devcontainer firewall to allowlist cdn.playwright.dev
# (already configured in init-firewall.sh via Azure Front Door ranges).
fe-e2e-install:
    cd frontend && npx playwright install chromium

# Screenshots of this worktree's code running for real, to look at here (#5310); a PR's
# pictures come from CI (ADR-5745). Own server, own
# rt_<issue> database, own build; waits for the container-wide heavy-work lock.
# Run from a worktree, by the coordinator or PR shepherd, never by an implementer.
#   just shot /characters/1/sheet /roster
#   just shot --anon /
#   just shot --spec e2e/foo.spec.ts
shot *args:
    bash tools/shot.sh {{args}}

# Seed a pre-verified test account for e2e / integration testing.
# Creates username 'e2e_test_account' with verified email — idempotent.
#   just seed-test-account
seed-test-account:
    cd src && uv run arx manage seed_test_account

# --- Cache / scratch ---------------------------------------------------------

# Delete all Python bytecode caches under src/.
# Useful when stale .pyc files cause import errors (e.g. after renaming/moving
# modules). Safe to run at any time; Python will recompile on next import.
#   just clean-pyc
clean-pyc:
    uv run python -c "import pathlib, shutil; [shutil.rmtree(p) for p in pathlib.Path('src').rglob('__pycache__')]"
    @echo "clean-pyc: bytecode caches removed."

# --- API codegen -------------------------------------------------------------

# Regenerate the OpenAPI schema + frontend TypeScript API types.
# Runs drf-spectacular to write src/schema.json, then runs
# openapi-typescript (via pnpm) to write frontend/src/generated/api.d.ts.
# Either step's failure aborts the pipeline.
# Note: `arx manage` chdirs to src/ before invoking evennia, so the --file
# path is relative to src/ (i.e. schema.json lands at src/schema.json).
#   just gen-api-types
# Build fixtures from the private content checkout, then load them.
# Requires CONTENT_REPO_PATH in src/.env (the content repo is never named here).
# If CONTENT_REPO_URL is also set and the checkout doesn't exist, clones it first.
load-content:
    bash tools/ensure_content_repo.sh
    uv run python tools/build_content_fixtures.py --load

# Export authored content from the DB to the private content repo's fixtures/ dir.
# Requires CONTENT_REPO_PATH in src/.env.
export-content:
    uv run python tools/export_content.py

# Dry-run: show what would be exported, write nothing.
check-export:
    uv run python tools/export_content.py --check

# Commit and push exported fixtures to the private content repo's origin main.
# Run after `export-content`. Stages fixtures/, commits, and pushes.
push-content:
    uv run python tools/push_content.py

# Dry-run: show what would be committed, commit nothing.
check-push:
    uv run python tools/push_content.py --check

# Validate content files + report remaining PLACEHOLDER slots; writes nothing.
check-content:
    uv run python tools/build_content_fixtures.py --check

# Report how much player-facing prose is still a placeholder, by area.
prose-report:
    uv run python tools/prose_report.py

gen-api-types:
    uv run arx manage spectacular --file schema.json --validate
    pnpm --prefix frontend generate:types
    # openapi-typescript output isn't prettier-formatted; normalize so the diff is
    # just the real schema change, not a whole-file quote/indent reflow.
    pnpm --prefix frontend exec prettier --write src/generated/api.d.ts
    @echo "gen-api-types: schema regenerated and frontend types updated."

# --- Devcontainer (host-side; run these OUTSIDE the container) ---------------

# Requires the devcontainer CLI: npm i -g @devcontainers/cli
# These wrap the devcontainer CLI (NOT raw docker compose) so the
# claude-code feature install and postCreate/postStart hooks actually run.
# Raw `docker compose up` would give an unprovisioned container.
_dc := ".devcontainer/docker-compose.yml"

# Build + start the stack and run all devcontainer setup hooks
dc-up:
    bash .devcontainer/sync-env.sh
    bash .devcontainer/safe-up.sh

# Full rebuild (no cache) and re-run setup
dc-build:
    bash .devcontainer/sync-env.sh
    bash .devcontainer/safe-up.sh --build-no-cache --remove-existing-container

# Open a shell INSIDE the app container (this is where you run `claude`).
# zsh explicitly: `devcontainer exec` ignores $SHELL, so without naming it here
# dc-shell would drop you in bash while dc-attach panes get zsh.
dc-shell:
    devcontainer exec --workspace-folder . zsh

# Reattaches to <name> if it exists, creates it otherwise. Detach on purpose
# with Ctrl-o d; agents inside keep running. See docs/devcontainer-setup.md
# "Persistent sessions".
# Like dc-shell, but in a persistent zellij session that survives disconnects
dc-attach name="main":
    devcontainer exec --workspace-folder . zellij attach --create {{name}}

# Re-copy polytoken-compatible skills (compatibility: polytoken or
# polytoken-only) into .polytoken/skills/ after editing a bridged skill.
# post-create.sh runs this at container creation; this recipe is for picking up
# mid-session edits. Claude Code needs no equivalent — it follows the
# ~/.claude/skills symlinks live (and skips polytoken-only skills there).
sync-polytoken-skills:
    bash tools/skills/sync-polytoken-skills.sh

# --- Demo content -------------------------------------------------------------

# Spawn a playable combat scenario via the PlayableCombatScenarioFactory.
# Materializes Scene + DECLARING encounter + 2 PCs (with sheets/vitals/anima/
# techniques/threads/resonance) + NPC opponent + active Clash. Prints the
# entity IDs so a logged-in dev user can navigate to /scenes/<scene_id>/combat
# in the frontend.
#
# Note: this is a developer/QA tool — it creates fresh entities each run, not
# tied to any existing dev-user account. Full dev-user provisioning is a
# follow-up.
demo-combat:
    uv run arx manage shell -c "from world.combat.factories import PlayableCombatScenarioFactory; s = PlayableCombatScenarioFactory.create(); print(f'\\nScene: /scenes/{s.scene.pk}/combat\\nEncounter: {s.encounter.pk}\\nPCs: {[p.pk for p in s.participants]}\\nOpponent: {s.opponent.pk}\\nClash: {s.clash.pk}')"

# Run the test suite inside the container
dc-test *args:
    devcontainer exec --workspace-folder . bash -lc "uv run arx test {{args}}"

# Copy the Windows host's per-project Claude memory dir into the running devcontainer.
# Fresh devcontainers start with empty in-container memory; this recipe bridges the
# gap so Claude has continuity across container rebuilds.
#
# NOTE: This recipe runs on the Windows host (Git Bash), not inside the
# container. Mac/Linux contributors can ignore it.
#
# Hardcodes container name (arxii-devcontainer-app-1) — matches the compose
# project name; fragile if anyone renames the compose stack.
dc-sync-memory:
    #!/usr/bin/env bash
    set -euo pipefail
    WIN_PROJ=$(pwd -W | sed 's|/|\\|g; s|\\|/|g; s|:||; s|^|/|')
    SRC="$USERPROFILE/.claude/projects/${WIN_PROJ//\//-}/memory"
    DEST="/home/vscode/.claude/projects/-workspaces-arxii/memory"
    if [ ! -d "$SRC" ]; then
        echo "No memory dir found at $SRC — nothing to sync." >&2
        exit 1
    fi
    MSYS_NO_PATHCONV=1 docker cp "$SRC/." "arxii-devcontainer-app-1:$DEST/"
    echo "Synced $(ls "$SRC" | wc -l) file(s) to container:$DEST"

# Stop the stack (named db volume is preserved by the pinned project name)
dc-down:
    docker compose -p arxii-devcontainer -f {{_dc}} down
