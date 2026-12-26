---
name: running-tests
compatibility: polytoken
description: Use when running or writing tests in this repo — choosing the SQLite fast tier vs Postgres parity tier, the just test recipes, @tag("postgres") decisions, --keepdb pitfalls, or diagnosing SQLite-vs-PG test failures.
---

# Running Tests

## Overview

Tests run in a **two-tier model**: a fast SQLite in-memory inner loop and a Postgres parity tier (what CI runs). **IMPORTANT: Always use `arx test` (or its `just` wrappers) to run tests.** Never use `uv run python -m`, `python manage.py test`, sourcing venvs to find binaries, or any other method.

## Testing philosophy

Prefer big **E2E user-journey integration tests** over many fine-grained unit tests. A single telnet-driven journey test that drives command → action → service → DB end-to-end is worth more than a dozen unit tests of individual layers. Don't create marginal unit tests that duplicate what the E2E already covers: they add maintenance cost without adding safety, and an existing one is removed when the PR names the journey or property test that asserts the same rule and value (ADR-5471).

A unit test is written in one case only: as the evidence of a bug fix (ADR-4248; the next section). A rule a journey cannot reach, such as a pure function's arithmetic or a parser's branches, gets a Hypothesis property in `integration_tests/fuzz/`, with its statement taken from a spec, a docstring or a ruling and never from what the code returns.

**The harness is `integration_tests.harness.JourneyCase`** (#3657): `telnet()` types a line through the real command handler (never build a `Cmd` and call `.func()` by hand; that skips cmdset membership and `parse`, which is how #4352's unparsed switches stayed green), `web()` dispatches a registry action, `api_as(character)` is a REST client acting as a character (any API test gets it from `ApiClientMixin`), `assertTold()` reads what a character was told. Journeys are PostgreSQL-only; the fuzz layer (`integration_tests/fuzz/`, Hypothesis) and the ledger rubric are in `docs/testing/README.md`.

**Don't assume player omniscience.** E2E journey tests should assert that the game tells the player what to do next, not just that the underlying state changed. If the game should emit a prompt ("use `flourish <resonance>` to declare your entrance"), assert that the caller received it. A journey test that only checks DB state leaves a gap: the player could be left with no idea what action is available to them, and the test wouldn't catch it.

## Bug-fix regression evidence

1. Write the regression test and run it with the unfixed implementation. Record the code revision, test command, and failure output. Check that the failure demonstrates the reported behavior.
2. Apply the fix. Run the same test unchanged with the same command and relevant environment. Record the fixed revision and passing output.
3. Include both results in the PR or handoff, with log links when available. Keep sensitive data out of shared logs and excerpts.
4. Mark the test `@tag("regression")` (from `django.test`) and begin its docstring with `Regression for #<issue>.` The test stays after the fix merges. A mutation run counts what it catches with the kept tests and never grades it for removal.

If the fix already exists, apply only the test to an isolated checkout of the unfixed revision and record that run. For a PostgreSQL-only regression, capture test-only and fixed runs in the parity CI tier. If the unfixed code passes or fails for an unrelated reason, investigate the reproduction and report the gap. A passing run alone establishes coverage of the tested behavior and leaves the fix unverified.

## Mutation runs (`just mutate`)

`just mutate <source-file> --kept <labels> --units <labels>` shows, for each small change to one file, whether the kept tests, only the unit tests, or no test notices (`docs/testing/README.md`, "Mutation run"). It is the way to find what a property misses. It is optional, and since ADR-5471 it is no longer the evidence for removing a unit test.

- Locally it runs on the SQLite tier, one run at a time. Narrow it with `--functions` or `--lines`; it refuses a run it estimates above `--max-minutes` (60 by default).
- A run changes the source file on disk and restores it at the end, on Ctrl-C too. Do not commit, push or run other tests in that worktree while it runs: a git hook that stashes the changed file spoils a result.
- A run that needs journeys passes `--tier postgres` and runs locally, one function per run, after `just build-test-schema`. It takes 30 to 100 minutes per function, so it never runs in CI. It runs locally only when the maintainer asks for that run, because `CLAUDE.md` keeps the Postgres tier off the local machine.

## Two-tier model: SQLite for the inner loop, Postgres for parity

Production runs Postgres exclusively. Tests run in TWO tiers:

1. **Fast tier — SQLite in-memory.** `just test-fast <app>` / `arx test --sqlite <app>`. Schema built from current model state with NO migration replay (`MIGRATION_MODULES = DisableMigrations()` in `server.conf.sqlite_test_settings`), and cached: `SqliteTestRunner` saves the built test DB to `src/.test_schema_cache/` keyed by a model-state fingerprint and restores it on later runs, so only the first run after a model change pays the schema build (~15s extra). Tests decorated with `@tag("postgres")` are auto-skipped. Inner-loop speed: ~6-10s of fixed per-invocation overhead (imports, discovery, cached-schema restore) plus the tests themselves. `ARX_SCHEMA_CACHE=0` bypasses the cache if you suspect it.
2. **Parity tier — Postgres, run by CI** (not locally; see the local testing rule). `just test-parity <app>` / `arx test` (no flag — PG is the default). Uses the same schema-from-models build CI uses: the test DB is pre-built by `tools/build_schema.py` (via `just build-test-schema`) and reused across runs with `--keepdb`, not rebuilt from migration replay per run. Migration replay only happens at chain regeneration, in `just verify-regeneration` (ADR-0083, ADR-4250). Building the test DB once (`just build-test-schema`, or automatically on the first `just test-parity`/`just regression` run) takes seconds, not the 48 minutes a full migration replay cost on a dev box on 2026-09-05 (ADR-0276 regenerates the chain; a monthly job opens an issue once 100 incremental migrations pile up, ADR-4250) — parity runs are fast locally afterward. When this tier does run (CI, or the rare local repro), it goes through `just test-parity <app>` / `just regression` (or `build-test-schema --rebuild` after a model change), not bare `arx test`/`arx test --keepdb` — only the `just` recipes probe that the pre-built schema (partition, matviews, seeds) is actually complete before reusing it; a bare Django-created test DB is syncdb-only and missing all three. CI's shards (`.github/workflows/ci.yml`) run every PR on this tier. `tools/split_test_labels.py` puts every test module into one shard, balanced by the timings of the latest merge-queue run, so a new app or module needs no CI edit.

### Local testing rule

**Locally, run only the test module you added or changed, on the SQLite fast tier, serially, one app per invocation** (`just test-fast <app>.tests.test_module`). CI is the gate: it runs the Postgres tier and every other app on each PR, so the local run proves your new tests and nothing more. The owner's rulings (2026-07 to 2026-10-31): "I don't even want you using the postgres database locally. Like virtually never. It's much too slow." and "If we're ever running tests in parallel we're doing something wrong."

- **The Postgres tier runs in CI.** For a PG-only app (magic, scenes, etc.) write the test, read it through, push, and read the result on CI's shard. Locally that leaves out `just test-parity`, `just regression` and `@tag("postgres")` runs.
- **One app per invocation.** Several apps in one `just test-fast` call turn on `--parallel`, which pegs every core of the shared container.
- **After a rebase or a conflict fix, push.** CI re-runs everything.
- **CI evidence for a challenge** includes the log at the PR head. For a bug-fix regression, also include the unfixed failure described above.

### Per-invocation overhead

Most of a fast-tier run's wall time is **fixed per-invocation cost** (interpreter + Django/Evennia imports, test discovery, schema restore), not test execution — 109 tests execute in ~3s inside a ~10s invocation. So a run of one module costs about what a run of its whole app costs; choose the module for what you want to see, and keep to one app per invocation (see the local testing rule).

- **Run from an ext4 worktree.** The 9p-mounted main checkout adds ~25s of import stat-storm per invocation; the `just` test recipes warn when you're on 9p. Worktrees under `.claude/worktrees/` don't pay it.

### Working app set for `--sqlite`

| Tier | Apps |
|---|---|
| **SQLite-clean** | action_points, forms, achievements, game_clock, skills, relationships, flows, checks, events, missions, journals, mechanics, progression, conditions |
| **SQLite with caveats** (5-15% broken, partial tagging) | combat, items, vitals, actions |
| **PG only — CI runs them** | roster, character_sheets, magic, scenes, codex, areas, societies |

For the PG-only apps, `--sqlite` either fails immediately (carved out via `MIGRATION_MODULES = None` in settings) or the fixture chain hits PG-vs-SQLite FK timing differences.

## Recipes

```bash
# Inner-loop (SQLite tier — fast, excludes @tag("postgres")):
just test-fast <app>                     # one app (serial)
just test-fast <app>.tests.test_module   # one module (serial)
just test-fast <app1> <app2>             # multiple apps (auto --parallel): CI only
just test-fast-par <app>                 # force --parallel: CI only

# Change-impact-aware (touched apps PLUS importers; many apps at once, so CI only):
just test-affected                       # diff vs origin/main: not run locally
just test-affected --keepdb              # extra args passed to arx test

# Parity tier (PG, serial by default; CI runs it):
just test-parity <app>                   # one app: CI's tier, not run locally
just test-parity                         # full suite: CI's tier, not run locally

# Generic pass-through (PG, no parallel):
just test <args>

# Full-suite parity gate (CI runs this; not run locally):
just regression                          # echo "yes" | arx test

just mutate <file> --functions <name> --kept <labels> --units <labels>   # which test group notices each change
```

```bash
# Direct arx test (when you need exact CLI control):
arx test <app>                                 # PG, serial (default): CI only
arx test --sqlite <app>                        # SQLite inner loop; skips @tag("postgres")
arx test --parallel <app>                      # PG, parallel: CI only
```

## Invocation & tooling gotchas (#756)

Recurring stumbles, all avoidable:

- **Non-interactive runs go through `just`, never raw `arx test`.** The
  Postgres tier prompts "database test_arxiidev already exists — recreate?"
  which `EOFError`s in a non-interactive shell; the `just` recipes wrap it
  with `echo "yes" |`. (Raw runs also leave a stale `test_arxiidev` behind
  when killed — the next run's prompt is exactly that leftover.)
- **Dotted test paths need the `world.` prefix:**
  `just test-fast world.covenants.tests.test_rites`, not
  `covenants.tests.test_rites` (the latter →
  `ModuleNotFoundError: No module named 'covenants'`).
- **`arx test` rejects `-v`** (it's a typer CLI, not Django's manage.py) —
  grep the output instead.
- **`ruff` and `pre-commit` are not on PATH** — use `uv run ruff` /
  `uv run pre-commit` (same as `uv run arx`).
- **Bare `arx` is not on PATH either** for the main Bash tool's non-interactive
  shell (or `run_in_background` shells) — subagents get it via their profile,
  but the controller doesn't. Always invoke via `uv run arx test ...` or the
  `just` recipes, never bare `arx`.

Four more specific failure signatures (DbHolder/`setUpTestData` copy errors,
`EvenniaTest` login breakage, `pnpm test` watch-mode hangs, parallel-session
Postgres DB contention) are in
[`references/known-test-failures.md`](references/known-test-failures.md) —
look there when you actually hit one of those symptoms.

## When tests fail on SQLite but pass on PG

The two-tier model exposes a small set of patterns:

- **Tag with `@tag("postgres")`** when the failure is genuinely PG-required: queries a materialized view, uses `DISTINCT ON`, uses raw `REFRESH MATERIALIZED VIEW`, or hits Evennia-internal `DbHolder` copy issues. The PG tier still runs them.
- **Fix the test** when the failure is a test-design issue PG happened to mask: `assertEqual(queryset[0].field, expected)` without `order_by`, direct ID comparison (`[2, 3] != [1, 2]`), or SharedMemoryModel identity-map pollution from other tests in the class. Fix via `order_by("pk")`, set comparison, or `from evennia.utils.idmapper.models import SharedMemoryModel; SharedMemoryModel.flush_instance_cache()` in setUp. (See the `sharedmemory-model` skill for identity-map / cache-flushing details.)

See `src/world/checks/tests/test_legend_award_handler.py:189-195` for the canonical `@tag("postgres")` pattern.

**A test failing only on the SQLite fast tier is not automatically your bug.** Two whole apps (`world.areas`, and `world.magic`/`world.vitals`/`world.mechanics` via `apply_condition`) have known pre-existing PG-only failure patterns, and parallel worktree sessions can contend over the shared Postgres test DB. See [`references/known-test-failures.md`](references/known-test-failures.md) before spending time chasing either.

## CI is the full-regression gate

**For PR work, run the module you added or changed** (`just test-fast <app>.tests.test_module`, see the local testing rule), then push and **monitor the PR**. CI runs the full Postgres parity suite on every PR, in parallel shards; let it catch regressions and fix what it reports there. To understand a CI failure, read CI's log for that test first (the Checks API annotations if the log is long). A local Postgres run is the rare exception, for a failure CI's log cannot explain.

## Background-run lifecycle (kills, hangs, branch switches)

A background `arx test` run holds live shared state; three recurring traps:

- **After killing a run, reset the test DB before relaunching.** A killed run
  can leave a stale PG session on `test_arxiidev`; the next run then blocks at
  the destroy/create step or errors "database is being accessed by other
  users." Fix: `pg_terminate_backend` the `test_arxiidev` sessions and
  `DROP DATABASE IF EXISTS test_arxiidev` via psql, then relaunch.
- **"Creating test database..." silence up to ~5 minutes is NORMAL on PG** —
  it's ~80 migrations applying with no streamed output, not a hang. Check
  `pg_stat_activity` before killing: an active/committing session is healthy;
  an idle blocked session is the stale-session trap above.
- **Never `git checkout` while a background run is live.** Runs read source
  files live from the shared tree; a mid-run branch switch makes modules
  inconsistent and produces bogus import tracebacks. Finish or kill the run
  first (then see the reset step above).
- **Runaway allocations die at a 4GB/process ceiling (`ARX_TEST_MEM_LIMIT_GB`).**
  The runner sets `RLIMIT_AS` so a memory runaway — classic cause: a bare
  `MagicMock` fed into a `while node is not None: node = node.parent` walk,
  where the mock fabricates `.parent` forever (#2386) — fails as an ordinary
  test ERROR with a `MemoryError` traceback naming the loop, instead of
  swap-thrashing the devcontainer or OOM-killing the CI runner. Diagnostic
  corollary: a CI shard dying with "runner received a shutdown signal" and
  zero test failures printed is an OOM suspect first, infra second. Raise the
  env var only if a suite legitimately exceeds 4GB; `0` disables.

## `--keepdb` and faithful local repro

CI always starts from a fresh DB. In the rare case a CI failure must be reproduced locally (see "CI is the full-regression gate"), run without `--keepdb` so Evennia setup objects (Limbo room #2, default Account #1) and prior-run state don't leak in:

```
just regression                        # echo "yes" | arx test — fresh DB, matches CI
```

`--keepdb` speeds local iteration but hides bugs that depend on a fresh DB — migrations, factories, service functions that call `create_object`, typeclass initialization, test settings. Drop it for the repro run.

## Never rely on Evennia defaults in service functions

**Never rely on Evennia defaults in service functions.** When calling `create_object`, always either pass explicit `home=`, `location=`, etc., or pass `nohome=True` / `nolocation=True`. The implicit fallback to `settings.DEFAULT_HOME` (Limbo #2) only works when Evennia's initial setup has run — CI test DBs do not run initial setup, so FK violations fire before any graceful fallback. Same caution for `DEFAULT_SCRIPT_HOME`, Account #1 references, and anything else that assumes "Evennia will figure out the default."

## Use `just` for task runners, not raw `bash`/`python`

**Use `just` for task runners, not raw `bash`/`python`.** The repo has a `justfile` at the root with recipes for common dev tasks (test, lint, manage, etc.). `just` is pinned in `mise.toml` and covered by a single `Bash(just:*)` allowlist entry, so any recipe invocation auto-approves.

```bash
just                        # list recipes
just test flows --keepdb    # arx test pass-through
just test-fast world.foo    # SQLite inner loop (serial)
just test-fast-par world.foo # SQLite, forced parallel: CI only
just test-affected          # only apps your branch touches + importers: CI only
just test-parity world.foo  # PG parity tier (CI's tier)
just regression             # full no-keepdb regression run (CI's tier)
just lint                   # ruff check
just manage migrate flows   # arx manage pass-through
```

Prefer `just <recipe>` over raw `bash <script>`, `python <script>`, `sh <script>` — these invoke "can do anything" interpreters and trigger per-command approval every time. Never give `Bash(bash:*)` blanket approval.

**When no recipe exists:** add one to `justfile` rather than running raw scripts or accumulating per-path allowlist entries.
