# Development Commands Reference

Command reference for working on Arx II. The load-bearing *rules* live in
`CLAUDE.md`; this file is the lookup table for the commands themselves.

> All `arx` commands require the venv to be activated, or must be prefixed with
> `uv run` (e.g. `uv run arx test`). Use `uv run arx` when unsure whether the
> venv is active.

## Development Setup

- `uv sync` — Install Python dependencies
- `uv venv` — Create virtual environment
- `just install-git-hooks` - Install the git hooks: a pre-commit hook that never
  clears the worktree (#3814), plus a pre-push hook (#4428). Both are shims for the
  tracked hooks in `tools/githooks/`, which find pre-commit when they run, so a
  removed worktree cannot strand them. Not `pre-commit install`, which would put back
  pre-commit's own worktree-clearing hook and a venv path baked in at install time
- **Sandboxed devcontainer** (for `--dangerously-skip-permissions`): see `docs/devcontainer-setup.md`

## Common Development Commands

- `arx test` — Run Evennia tests (Postgres by default; on a fresh environment
  go through `just test-parity` / `just build-test-schema` rather than bare
  `arx test`/`arx test --keepdb` — see the `running-tests` skill)
- `arx test <args>` — Run specific tests with additional arguments
- `arx test --tag <name>` — Run only tests decorated with `@tag(<name>)`;
  `--exclude-tag <name>` skips them. Both repeat.
- `just mutate <source-file> --kept <label>... --units <label>...` — Change one
  source file a small edit at a time and report whether the kept group
  (journeys and properties) or only the units group notices each edit. A
  measurement, never a gate; it edits the file on disk while it runs and puts
  it back. See `tools/mutation_run.py` and `.mutation/<file stem>/report.md`.
- `arx shell` — Start Evennia Django shell with correct settings
- `arx manage <command>` — Run arbitrary Django management commands
- `arx build` — Build docker images (runs `make build`)

For the full test-tier model (SQLite fast tier vs Postgres parity, `just`
recipes, `--keepdb`), see the `running-tests` skill. `just build-test-schema`
builds the Postgres parity-tier test DB straight from current model state (no
migration replay); `just test-parity` and `just regression` build it
automatically the first time and reuse it via `--keepdb` on every run after —
pass `--rebuild` to either (e.g. `just test-parity --rebuild world.vitals`) to
force a rebuild after a model change. A plain `arx manage migrate` (with no
`build_schema.py` run) leaves the seed functions
(`world/progression/seeds.py`, `world/magic/seeds_soul_tether.py`) uncalled —
a deploy pipeline must invoke them explicitly or lookups like the
`social_engagement` KudosSourceCategory row will be missing.

## Content Pipeline

Loads/exports the private lore-repo content checkout (`CONTENT_REPO_PATH` in
`src/.env`). See `docs/systems/content-authoring.md` and
`docs/evennia-quirks.md` (#946) for the upsert-not-`loaddata` rationale.

- `just load-content` — build fixtures from the content checkout, then load them into an
  empty database; it refuses one that has content (#6203)
  (`tools/build_content_fixtures.py --load`; clones the checkout first if
  `CONTENT_REPO_URL` is set and it doesn't exist yet).
- `uv run python tools/build_content_fixtures.py --load --strict` — same load, but
  exits `7` if any skipped row isn't covered by
  `<content_root>/fixtures/KNOWN_DRIFT.txt` (#2501). A health report (per-source
  skip counts, known-drift count, unexpected entries) always prints after the load
  summary, `--strict` or not.
- `just check-content` (`--check`) — validate content files + report remaining
  `PLACEHOLDER` slots; writes nothing.
- `just export-content` / `just check-export` — export authored content from the DB
  to the content repo's `fixtures/` dir (`--check` for a dry run).
- `just push-content` / `just check-push` — commit and push exported fixtures to the
  content repo's origin `main` (`--check` for a dry run).

## Server Management

- `arx start` — Start the Evennia server (**PREFERRED** for running the server).
  First removes this checkout's own stale server and portal (a crash or unclean
  stop leaves them behind). It leaves test runs (`evennia test`, `arx test`) and
  every process of another checkout or worktree alone, and prints one line per
  process saying which it killed and which it left alone and why. It cannot tell
  which checkout a process belongs to where `/proc` is not readable (Windows, macOS);
  there it still removes server and portal processes but spares test runs.
  A server in another worktree still holds ports 4001 and 4002, so it stays a
  port conflict: only one worktree runs a server at a time.
- `arx stop` — Stop the Evennia server
- `arx stop --hard` — Force-kill all Evennia processes of every checkout, test runs
  included (use when server hangs; not while another worktree runs tests)
- `arx reload` — Reload the Evennia server (picks up code changes)
- `arx ngrok` — Start ngrok tunnel and auto-update .env for manual testing
  - Updates `src/.env` with `FRONTEND_URL` and `CSRF_TRUSTED_ORIGINS`
  - Updates `frontend/.env` with `VITE_ALLOWED_HOSTS` (for Vite dev server)
  - `arx ngrok --status` — Check if ngrok is running and show current URL
  - `arx ngrok --force` — Kill existing ngrok and restart with new tunnel
  - **Note:** ngrok URLs are ephemeral and dev-only. `frontend/.env` is gitignored
    to prevent committing ngrok domains.

**Always use `arx start` to run the server, NOT `arx manage runserver`.** `arx
start` properly starts the Evennia portal and server processes; `runserver` is a
Django-only command that doesn't fully initialize Evennia.

### Production data, read-only

- `just pull-prod yes` — Replace the local dev database with last night's
  production backup, migrated forward to the checkout's chain (devcontainer:
  the throwaway `arxiidev`). Never touches production or the bucket. A failing
  migrate step here is a real finding: it is what the next deploy would hit.
- `just prod-migration-check [target_migration] [--tables a,b,c] [--keep]` -
  Prove a migration or data check against the NEWEST production dump without
  touching `arxiidev`. Fetches the dump with the read-only `dev_reader` key,
  restores it into a fresh `scratch_pmc_<timestamp>_<pid>` database, migrates
  forward to the branch head, back to main's tip (or `target_migration`),
  forward again, prints row counts for `--tables` before and after, the
  pending migrations, the dump name and the head SHA, and exits non-zero on any
  failure. The database and dump are removed on every exit path unless `--keep`
  (which prints the `dropdb` command). It refuses any database that is not a
  fresh scratch name and any name in `src/.env`, and runs under
  `flock /tmp/claude-1000/arx-heavy.lock` with a 20 minute ceiling itself.
  Takes about six minutes; paste its report as the Verification evidence.
  Script: `tools/prod_migration_check.sh`; decision: ADR-4246 amendment.
- `just dev-reader-env` — One-time setup for `pull-prod`: copies the read-only
  bucket key and bucket address from the prod Terraform outputs into
  `.devcontainer/dev.env` (else `src/.env`). Host only, needs `tofu` and
  `$HOME/arxii-ops-key/tfstate.env`; see `infra/README.md` "Pull prod data down".
- `just scan-prod-logs` — Recent production tracebacks through the gated
  read-only `arxops` SSH account (`docs/operations/ops-access.md`).

## Django admin names

The admin is the tool of last resort: players and GMs never reach it, so a tool
(the almanach, the world builder) is the right home for anything they touch. When you
do need it, a model's admin section is its `verbose_name`, which usually matches the
class name spelled out ("Chartered Fief" is `CharteredFief`). These
23 admin sections do not, so a search by class name finds nothing:

| Admin section | Class |
|---|---|
| Family Template | `HouseTemplate` |
| Government | `SuccessionLaw` |
| Upbringing | `OriginTemplate` |
| Upbringing Prompt | `OriginTemplateSlot` |
| Upbringing Prompt Choice | `OriginTemplateSlotChoice` |
| Character Upbringing Answer | `CharacterOriginSlot` |
| Pronoun Set | `Pronouns` |
| Social Consent Whitelist Entry | `SocialConsentWhitelist` |
| Social Consent Blacklist Entry | `SocialConsentBlacklist` |
| Currency Instrument | `CurrencyInstrumentDetails` |
| Favor Token | `FavorTokenDetails` |
| Character Distinction Other Entry | `CharacterDistinctionOther` |
| Scheduled Task | `ScheduledTaskRecord` |
| Soulfray Configuration | `SoulfrayConfig` |
| Prepared Crossing Text | `CharacterCrossingText` |
| Prepared Surge Text | `CharacterSurgeText` |
| Fall / Redemption Config | `FallRedemptionConfig` |
| Fall / Redemption Record | `FallRedemptionRecord` |
| Spreading Configuration | `SpreadingConfig` |
| Association settings | `AssociationConfig` |
| Legend Settlement Configuration | `LegendSettlementConfig` |
| Naming Ritual Configuration | `NamingRitualConfig` |
| Player Allow List Entry | `PlayerAllowList` |

Most of these are deliberate renames toward the player-facing term in the glossary,
so the class name lags the display name on purpose. When you send someone to the
admin, name both ("Family Template, `HouseTemplate`"). The table is a snapshot:
`arx shell` with `admin.site._registry` compared against
`camel_case_to_spaces(model.__name__)` regenerates it.

## Linting and Formatting

- `ruff check .` — Run Python linting (import sorting, flake8 rules, and more)
- `ruff check . --fix` — Auto-fix Python linting issues where possible
- `ruff format .` — Format Python code (replaces black/isort, line length 100)
- `pre-commit run --all-files` — Run all pre-commit hooks (uses ruff). **Heavy —
  whole-repo; can crash the devcontainer. Not for pre-push prechecks (see caution
  below); prefer the diff-scoped `--from-ref origin/main --to-ref HEAD` form.**
  That form clears the worktree while hooks run (only `--files` and `--all-files`
  do not), so use it only when nobody else has uncommitted work in the worktree.

**Always commit with hooks — never `--no-verify`.** `--no-verify` skips this
repo's **custom linters** (`getattr-literal`, `string-literal`, `objectdb-param`,
plus SharedMemoryModel/migration/FilterSet checks) that `ruff`/`ty` do not
cover, so a `--no-verify` commit looks clean locally and then fails CI's
`pre-commit` job — a wasted round trip. It also skips `ty` (the project-wide
type checker) and `ruff-format` (a separate hook from `ruff check`), so running
just `ty check` + `ruff check` by hand afterward is not equivalent to the real
hook set. If a branch was ever built via `--no-verify` commits, run the
**diff-scoped** catch-up `uv run pre-commit run --from-ref origin/main --to-ref
HEAD` before push and confirm every hook passes (with no other agent's
uncommitted work in the worktree: that form clears it while hooks run, #3814).

**Avoid `pre-commit run --all-files` as a pre-push precheck.** The whole-repo
pass (ty/ruff over thousands of files) can crash this devcontainer — a real
stability limit, not a style preference. The per-file hooks already run at each
commit and **CI's `pre-commit` job is the authoritative gate**; let it catch any
untouched-file reflow rather than risking the session. Use the diff-scoped
`--from-ref origin/main --to-ref HEAD` form above when you genuinely need to
re-run hooks locally.

### CI Quality Gates (SonarCloud)

This repo runs **SonarCloud Automatic Analysis** (the zero-config GitHub App —
there is no `SonarSource/*` scanner action in `.github/`). A few
Automatic-Analysis-specific behaviors that differ from a configured scanner:

- **`sonar.issue.ignore.*` in `sonar-project.properties` is a no-op** under
  Automatic Analysis (proven twice: once by a PR where scoping a rule off
  `**/models.py` had zero effect, and again in #3548, where three such entries
  had sat in the file for months while every rule they named kept firing on
  exactly the files they named). `sonar.exclusions` (not `sonar.issue.ignore.*`)
  is the one properties-file setting that reliably works — it's how this repo
  excludes test files from analysis. **Do not re-add a `multicriteria` block.**
- **Turning a rule off goes through `sonar-rules.yaml`, not the SonarCloud UI.**
  Since #3548 the repo owns custom Quality Profiles (`Arx II Python`, `Arx II
  TypeScript`, …), declared in `sonar-rules.yaml` at the repo root and pushed by
  `tools/sonar_profile.py --apply`. CI runs `--check` and **fails on drift**, so a
  rule toggled by hand in the web UI will break the build until the file that
  records *why* is updated to match. Two tiers:
  - **rule-level** — the rule is wrong for this codebase everywhere. Add it to
    `disabled:` with a rationale, run `--apply`. Takes effect at the next
    main-branch analysis (a merge), which is also when existing findings clear.
  - **instance-level** — the rule is right in general, wrong in one place. Leave
    it active and mark those findings:
    `uv run python tools/sonarcloud_triage.py --rule <key> --path "<glob>"`
    (add `--dry-run` first). Record it under `false_positives:` in the YAML.
    Unlike a profile change, this takes effect **immediately**.

  Inline `# NOSONAR` is also honored by Automatic Analysis, but prefer the two
  tiers above — they keep the reasoning in git where it gets reviewed.
- **The Quality Gate here fails specifically on "Reliability Rating on New
  Code ≥ A"** — Reliability = Bug-rule findings (e.g. float-equality checks
  flagged as S1244), not code smells (cognitive complexity, S134) or `TODO`
  markers, which annotate but don't fail the gate on their own. Read the check
  summary's *named gate* to see which category is actually failing
  (Reliability=Bugs, Maintainability=Code Smells, Security=Vulnerabilities).
  Fetch precise annotations via the Checks API (`gh api
  repos/<repo>/commits/<sha>/check-runs`, filter for a Sonar check name, follow
  `.output.annotations_url`) — Sonar is an external status check, not a `gh
  run` workflow, so `get-ci-failure.sh`-style tooling reports "no failing run."
- **The separate "SonarCloud Code Analysis" PR check fails on >3% new-code
  duplication** (`new_duplicated_lines_density`), exit 5 from `watch-ci.sh`.
  Test files are fully excluded via `sonar.exclusions`, so a new-code
  duplication failure is always in **source**, never tests — don't touch
  tests to fix it. The recurring trigger is a cluster of thin, near-identical
  wrapper functions (e.g. repetitive `Action` classes each doing
  `try: service(...); except DomainError: return failure`); fix by
  extracting a shared helper. Sonar's mechanical duplication check doesn't
  grade semantic justification, so even duplication a human reviewer calls
  "reasonable" still fails the gate.
- **The duplication gate is an aggregate percentage, not a per-file
  annotation** — the Checks API only tells you the failing metric name and
  its value, not which lines are duplicated against which. To find the exact
  duplicate blocks, call SonarCloud's own API directly (`SONAR_TOKEN` is
  already in the devcontainer env; anonymous calls return empty bodies, so
  basic-auth with the token and no password):
  ```bash
  # Find offending files on this PR/branch:
  curl -su "$SONAR_TOKEN:" "https://sonarcloud.io/api/measures/component_tree?component=Arx-Game_arxii&metricKeys=new_duplicated_lines_density&pullRequest=<PR#>&ps=500"
  # Exact duplicate block locations for one file (component key from above):
  curl -su "$SONAR_TOKEN:" "https://sonarcloud.io/api/duplications/show?key=<file-component-key>"
  # Full issue list with rule + message (also works for non-duplication findings):
  curl -su "$SONAR_TOKEN:" "https://sonarcloud.io/api/issues/search?componentKeys=Arx-Game_arxii&pullRequest=<PR#>&resolved=false"
  ```
  This needs `sonarcloud.io`/`api.sonarcloud.io` reachable from the
  devcontainer — see the SonarCloud row in `docs/devcontainer-setup.md`'s
  egress table if these calls fail with a connection error rather than an
  HTTP error.
- **A backend-only model retype (e.g. int→enum) can trip both the duplication
  gate indirectly and, separately, the frontend `api-types-drift`/build gates**
  (see "Generated API Schema" in `django_notes.md`) — regenerating the
  *generated* frontend types isn't sufficient if a **hand-written** frontend
  type shadows the changed field; `tsc --noEmit` (project-check mode) does not
  catch that mismatch, only `pnpm build` (`tsc -b`, the mode CI actually runs)
  does. Always verify a frontend TS fix with the literal CI command.
- **`gh pr checks`/`statusCheckRollup` can report a FAILING check for a commit
  that's already fixed, immediately after pushing** — it's showing the
  last-completed conclusion for that check *name*, not necessarily tied to
  current HEAD, while the new run is still queued/in-progress. Cross-check
  `gh run list --branch <branch> --json databaseId,status,headSha` for a run
  whose `headSha` matches `git rev-parse HEAD` before trusting a poller.

## Frontend Development (in `frontend/`)

- `pnpm dev` — Start Vite development server with Django API proxy
- `pnpm build` — Build production assets to `src/web/static/dist/`
- `pnpm lint` — Run ESLint on TypeScript/React files
- `pnpm lint:fix` — Run ESLint with auto-fix
- `pnpm format` — Format code with Prettier
- `pnpm typecheck` — Run TypeScript type checking
- `pnpm test` — Run the Vitest suite once (`vitest run`). CI splits it into four
  parallel shards (`frontend-shard`, `--shard=i/4`) beside separate `frontend-typecheck`
  and `frontend-build` jobs; the required `frontend` check aggregates all three (#4677).
  Add `--reporter=default` when an agent runs it: vitest 5's agent reporter hides the
  console output of passing tests.
- `just gen-api-types` — Regenerate OpenAPI schema (`src/schema.json`) and frontend
  TypeScript API types (`frontend/src/generated/api.d.ts`)

### `pnpm build` must always chain `collectstatic`

`pnpm build` writes hashed assets to `src/web/static/dist/`. Django serves static
files from `src/server/.static/`, populated by `arx manage collectstatic`. Without
that step, the freshly-built HTML points at hashes the server 404s on — symptom is
a blank page with console 404s for `index-*.js` / `index-*.css`.

`frontend/package.json` has a `postbuild` script that auto-chains `collectstatic
--noinput` after every `pnpm build` (covers `just fe-build`, CI, etc.). If you see
blank-page-with-404 symptoms, check whether the postbuild ran (the `pnpm build`
output should end with a `static files copied to .../src/server/.static` line). If
someone disabled the postbuild or runs `tsc -b && vite build` directly bypassing
pnpm scripts, reinstate the chain.

### Screenshots of a change (`just shot`, #5310)

- `just shot <path>...` — full-page PNGs of this worktree's code running on its own
  server (ports 4100-4106 via `ARX_PORT_BASE`), its own `rt_<issue>` database and its
  own build, signed in as `e2e_test_account` (`--as <account>`, `--anon`,
  `--viewport WxH`, `--spec <file>`). Worktree only; waits for the container-wide
  heavy-work lock; `BLOCKED: resources` under 8 GiB total or 3 GiB available. PNGs
  land in `frontend/test-results/shots/<stamp>/`.

They are for looking at here. The pictures on a PR come from CI, which runs the specs the
PR adds or changes in `frontend/e2e/evidence/` (ADR-5745, `docs/testing/README.md`).

See `tools/skills/real-testing/SKILL.md` and
`tools/skills/issue-to-merged-pr/references/evidence-screenshots-not-in-main.md`.

## Integration Testing

- `arx integration-test` — Automated integration test environment (highly automated!)
  - Requires `ALLOW_INTEGRATION_TESTS=true` in `src/.env` (safety check)
  - See `src/integration_tests/QUICKSTART.md` for usage guide
  - Automatically: starts ngrok, Django, frontend, registers test account, fetches
    verification email
  - Human verification: click verification link, confirm UI, test login
  - Press Ctrl+C to cleanup and restore everything
