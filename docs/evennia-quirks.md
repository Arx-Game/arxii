# Evennia Quirks

Evennia-specific quirks and integration patterns. Consult when touching migrations, makemigrations, or evennia_extensions.

### Evennia makemigrations Solution
**FIXED: Custom makemigrations command prevents phantom Evennia library migrations**

We have a custom `makemigrations` command that prevents Django from creating problematic migrations in Evennia's library when our models have ForeignKeys to Evennia models.

```bash
# SAFE - our custom command prevents phantom Evennia migrations
arx manage makemigrations

# Still works - specify an app label when needed (almost always just this one:
# #2906 collapsed every first-party app into a single label, `arxii` -
# `arx manage makemigrations traits` no longer resolves, since `traits` is a
# sub-package of `world`, not an installed app in its own right; see ADR-0195)
arx manage makemigrations arxii
```

**The guard depends on `INSTALLED_APPS` order (#2885).** `django_linear_migrations`
ships a `makemigrations` too, and Django resolves the command in favour of the app
listed **earliest** — so `core_management` must precede it. Listed the other way
round, this whole section is a lie: the command runs, prints no warning, writes the
phantom, and hands CI a `NodeNotFoundError` (see the phantom-dependency section
below). `core_management.tests.test_command_resolution` is the standing guard.

**Details**: See `core_management/CLAUDE.md` for full technical documentation of the solution.

### A help text or choices edit needs no migration (#5415, ADR-5415)

Stock Django writes an `AlterField` for any change to a field's definition. Ours does
not: an edit that changes only `help_text`, `verbose_name`, `choices`, `validators`,
`error_messages` or `limit_choices_to` writes no migration, because the database stores
none of them. `makemigrations` reports "No changes detected" after such an edit, and
the `check-migrations` hook and CI's drift check agree with it. Do not write the
`AlterField` by hand. Every other field edit still needs its migration, `related_name`
and `on_delete` included. `core_management/CLAUDE.md` has the detail.

### makemigrations in a fresh worktree (no local dev DB)

`arx manage makemigrations <app>` can fail in a freshly created worktree: the
Evennia launcher requires `Account#1` (superuser) to exist before running *any*
command — even schema-only ones — and worktrees don't carry over the main
checkout's untracked local DB/`.env`, so `DATABASE_URL` falls back to the shared
devcontainer Postgres (which may carry an unrelated `InconsistentMigrationHistory`).

**Workaround (never touch the main dev DB):** create a disposable scratch
Postgres DB on the same `db` host, run `python -m django migrate` and then
`python -m django makemigrations <app>` directly against it (bypassing the
`evennia` launcher's superuser pre-check), copy the generated migration file,
and drop the scratch DB. Often the worktree's own `.venv` + SQLite fallback also
works — try `arx manage makemigrations <app>` first; reach for the scratch DB
only when the launcher blocks it.

### Evennia Integration Strategy
- **Use Evennia Models**: Keep using Evennia's Account, ObjectDB, etc. - don't reinvent the wheel
- **Extend via evennia_extensions**: Use the evennia_extensions app pattern for data storage that extends Evennia models
- **No Attributes**: Replace all Evennia attribute usage with proper Django models through evennia_extensions
- **Item Data System**: Consider reusing ArxI's item_data descriptor system for routing data to different storage models

### Migration Management for a New Subsystem

**There is no "new app" case any more.** #2906 collapsed every first-party
app into one (`world`, label `arxii`; see ADR-0195) - not because per-app
migration history was itself the cost driver (measurement disproved that;
see ADR-0195's "Why"), but because 46 of the previous 68 apps sat inside one
dependency cycle, which forced 1,153 FK edges to be deferred no matter how
each app's own migrations were written. Collapsing to one app lets that
deferral floor drop to the schema's true 49. A new subsystem is a new
`world/<name>/` sub-package with its own `models.py` (wired into
`world/models.py`'s aggregator and, if it needs a `ready()` hook,
`world/apps.py`'s call list) - its migration lands in the existing
`world/migrations/` history via a normal `arx manage makemigrations arxii`,
the same as any other model change. `django_notes.md`'s old per-app
clean-slate squash workflow (fake-to-zero, delete migration files, regenerate
`0001_initial.py`) is now obsolete for this case - the history is now one
flattened `world/migrations/` sequence (100 cost-weighted chunks plus tail
migrations plus whatever incrementals have landed since, not a single file).
Squashing it by hand, or with Django's `squashmigrations`, is not the tool;
regeneration is (next section).

### Migration Chain Regeneration (ADR-0276)

The chain grows by roughly 20 replay-minutes a month, and Django's
`squashmigrations` cannot shrink it (its optimizer never reorders models and is
blocked by every index/constraint operation in between; measured 2026-09-05: nine
minutes for a 3% reduction and a file that does not compile). So
`core_management` **replaces** `squashmigrations`, the way it already replaces
`makemigrations`:

```bash
just regenerate-migrations        # = arx manage squashmigrations arxii
just verify-regeneration          # replay into a scratch DB, build a second from
                                  # models, assert the partition, diff the schemas
```

What a regeneration does: snapshots the outgoing chain's names into
`world/migrations/_generations.py` (generated, underscore-prefixed so Django's
loader does not treat it as a migration), deletes every migration file, runs our
`makemigrations` for a fresh initial, inlines FKs and auto-through M2Ms topologically and folds
constraints/indexes/`unique_together` into `CreateModel`
(`tools/optimize_initial_migration.py`), chunks into 100 files (a chunk of pure
`CreateModel`s subclasses `BatchedCreateModelMigration`, which renders the project
state once per chunk instead of once per model: that re-render is where a replay's
time goes), renders the three
infrastructure tails from `build_schema.SQL_FILES` (`tools/migration_tails.py`),
stamps every file with its `replaced_slice` of the previous generation (the slices
partition it, so a fresh replay records each old name once), rewrites `max_migration.txt`, prunes the
filename-keyed lint lists, and writes `regeneration-report.md` (gitignored; paste
it into the PR body). Every `RunPython` of the old chain is dropped: production
already applied them and a fresh database has no rows for them.

The inliner orders models by their relations, and it recognises a relation by its
field class: `ForeignKey`, `OneToOneField`, `ManyToManyField` and our own
`CompositeForeignKey`. A new relation field class has to be added to
`SINGLE_VALUED_RELATION_TYPES` in `tools/optimize_initial_migration.py`. The tool now
refuses a field that names an `arxii` model in `to=` and is none of these. Before
#4881 it ordered such a field as a plain column: generation 3's first cut created
`InteractionReadReceipt` 27 chunks before `Interaction`, and only the replay showed it.
A model that names an `arxii` model in `bases=` (a proxy, or a multi-table child) is
ordered after that base for the same reason: generation 2 had no such model, and the
same cut created the `ArmorTemplate` proxy a chunk before `ItemTemplate`.

Names: `0001_g2_initial`, `0002_g2_part_2` ... `0100_g2_part_100`,
`0101_g2_partition_sql`, `0102_g2_partition_columns`, `0103_g2_matviews`; later
incrementals keep Django's names. `tools/lint_migration_generations.py` refuses a
name or dependency that belongs to an earlier generation.

How databases cross: Django's `replaces`. A database with the previous generation
fully recorded treats the new one as applied and records it on its next real
`migrate`; production does this on its next deploy with no manual step. Two states
Django handles badly are refused by our `migrate` override before any schema is
touched: a **partially recorded** previous generation (stock Django would silently
apply nothing) and a **skipped** generation (stock Django would try to `CREATE`
every table). The refusal names the commit to visit: check it out, `arx manage
migrate` there, come back, repeat. A dev database behind the old tip therefore
migrates to the tip **before** pulling a regenerated `main`.

Rules for the regeneration PR: run it from a worktree on the tip of `main` with a
clean tree and the dev database at the tip, **and only once production has
deployed that tip** (compare the version the last successful "Stand up infra" run
deployed, `reviewing-migrations` skill; if `main` carries a migration production has not recorded, press the button with `ref` = `main` first).
The snapshot is every migration on `main` at the cut, so a migration production
lacks leaves it partially recorded and the guard refuses the next deploy (it did
on 2026-09-06, `227 of 228`; recovery is two button presses, `infra/README.md`
"Recovering a guard-refused database"). Commit the tooling and the generated
output separately; if `main` moves before it is enqueued, regenerate again from a
fresh worktree (cherry-pick the tooling commits, run the recipe, force-push),
never rebase. Review the inliner's `--check` counts (`deferred_addfield_cycle`
must not rise without a named cycle), the three tails in full, the drop report
and the `verify-regeneration` output; the hundred chunk files are generated.
The regeneration pull request runs the same check in CI: the `Verify regeneration`
workflow (`.github/workflows/verify-regeneration.yml`) starts whenever
`_generations.py` changes, replays the chain, builds the second database from the
models and diffs the two. `just verify-regeneration` needs a Postgres started with
`max_locks_per_transaction=512`, because `tools/build_schema.py` creates every table
in one transaction. The devcontainer's Postgres runs with the default 64, so there
the replay half passes and the model-built half stops with "out of shared memory".
Take the CI job's result as the proof in that case.

When to run it: `.github/workflows/migration-regeneration-due.yml` opens a
"Migration chain regeneration due" issue on the 1st of the month once
`tools/check_regeneration_due.py` counts 100 or more incremental migrations
since the current generation (ADR-4250). Run the script by hand for the count
at any time.

### loaddata Cannot UPDATE SharedMemoryModel Rows (#946)

**Natural-key `loaddata` INSERTS fine but silently no-ops UPDATES on every
SharedMemoryModel** (= every concrete model in this repo). Django's
deserializer resolves the existing pk via `get_by_natural_key` — which loads
the row into the idmapper identity map — then constructs `Model(**data)` with
that pk, and the identity map intercepts construction-by-pk and returns the
**cached old instance**, discarding the fixture's new field values. No error
is raised. Verified cross-process during #944; flushing the cache around
`loaddata` doesn't help because `get_by_natural_key` itself re-primes the
cache mid-deserialization.

**Rules:**

- Fixture JSON is valid for **fresh-database seeding only** (pure inserts).
- Never rely on re-loading an edited fixture to update existing rows — use an
  explicit upsert: `core_management.content_fixtures.load_entries` or
  `update_or_create` keyed on the natural fields. `just load-content` is not one: it
  refuses a database that has content (#6203).
- Don't build cache-flush workarounds; upsert is the standing answer (the
  identity map is load-bearing — see the `sharedmemory-model` skill).
- **Silent skips now have a gate (#2501):** `tools/build_content_fixtures.py --load
  --strict` exits 7 when a skip isn't covered by `fixtures/KNOWN_DRIFT.txt`, and a
  per-source health report always prints after the load summary — see
  `docs/systems/content-authoring.md`.

**Grid bundles follow the same upsert discipline, sequenced after content
fixtures (#2436/#2448):** `core_management.grid_import.load_grid_bundles()`
upserts areas/rooms/exits by their permanent `slug`/`fixture_key` identity,
never `loaddata`. Because a content fixture (e.g. `StartingArea`) can name a
room by natural key before the grid bundle that creates it has loaded, the
combined driver `core_management.content_fixtures.load_world_content()` loads
content fixtures first with an unresolved-natural-key FK **deferred** (not
fatal), then the grid bundles, then retries the deferred entries — see
`docs/systems/content-authoring.md` and ADR-0140.
**M2M fields ride the same upsert discipline (#2486):** `load_entries` pops any
many-to-many field values (e.g. a grant row's `starter_techniques`) off a fixture
object and resolves each natural-key item to a real instance BEFORE the
`update_or_create` write — an unresolvable M2M target defers/skips the whole entry
rather than committing a row with an empty M2M set. And because catalog fixtures
can chain natural-key dependencies ≥2 levels deep (grant→technique→gift→resonance)
against alphabetical load order, `load_world_content`'s retry step is a **fixpoint
loop** (`_retry_deferred`) — repeated deferral-on passes until one resolves nothing
new — not the single one-shot retry pass described above for the content/grid case.

**Renaming an already-loaded content row needs a directive, not just an edit
(#3162):** the upsert discipline above means `load_entries` only creates or updates
by natural key — editing a row's name in the lore repo and reloading creates a
NEW row under the new name and leaves the old one orphaned in every existing
database. `core_management.content_fixtures.apply_content_renames` closes that
gap: `load_world_content` reads `<content_root>/fixtures/RENAMES.json` (shape
`{"<app_label.model>": {"Old Name": "New Name", ...}}`) and applies each rename
BEFORE the content fixtures load, idempotently (a no-op once applied, or if the
target name already exists) and only for single-field `"name"` natural keys — a
composite-key model entry raises `ContentError`. `WorldLoadResult.renames_applied`
carries what actually ran; `tools/build_content_fixtures.py --load` prints it.

### Natural-key lookup index and case-insensitivity (#2687, ADR-0163)

`get_by_natural_key` is backed by a process-level `tuple -> pk` index
(`core.natural_keys._NK_PK_INDEX`), invisible to callers — no code needs to know
it exists. The first lookup for a given key queries; every later lookup for that
same key resolves through the index plus the identity map (zero queries for a
`SharedMemoryModel`; a pk `SELECT` for the 7 `NaturalKeyMixin` models that aren't
one). This matters most for fixture loads and FK-heavy natural keys: a species
referenced by a dozen stat-bonus/grant rows used to pay a full lookup query per
reference and now pays one.

**Natural-key text matching is case-insensitive** — `name="Fire Bolt"` and
`name="fire bolt"` resolve to the same row via `__iexact` (numeric/boolean
components still match exactly). A pair of rows whose natural keys differ only by
case is a content bug, not a supported state: on a lazy model it now surfaces
loudly as `MultipleObjectsReturned` from `get_by_natural_key`; on a model that
opts into `lookup_table = True` (below), `warm_lookup_table()` catches it earlier
and more precisely, naming both offending pks, at warm time.

**`NaturalKeyConfig.lookup_table = True` opts a model into whole-table warming**
— the first lookup loads and indexes the entire table, and every later lookup
for that model never issues an `iexact` query at all. Opt-in, not automatic,
because some natural-key tables are large and must never be bulk-loaded on what
a caller expects to be a cheap single-row lookup; whether a table qualifies is a
per-model judgement about its size and access pattern (a small always-used
catalog like `ConditionTemplate` or `Trait`, versus growable authored content
like `ThreatPool`). The natural key must also be FK-free to opt in — warming
calls `natural_key()` per row, which would cost a query per row if any
component were a ForeignKey.

**Gap:** `queryset.update(name=...)` bypasses `save()`, so it leaves a stale
index entry pointing the old key at the renamed row — the invalidation lives in
`NaturalKeyMixin.save()`, which a bulk `.update()` never calls. This is the same
class of hazard the identity map already has (`.update()` doesn't refresh cached
instances either); use `save()` on individual instances, not a bulk `.update()`,
when renaming a natural-key field.

**Testing note:** SQLite's `LIKE` is already ASCII-case-insensitive and
text-converts numeric operands, so a behavioural case-insensitivity assertion
can pass on the fast SQLite tier even when the underlying `__iexact` wiring is
broken — CI's PostgreSQL parity run is the real gate for this behaviour. See
`docs/adr/0163-case-insensitive-natural-keys-and-opt-in-lookup-tables.md`.

### Migration-number collisions on sync-with-main

When `sync-with-main.sh` conflicts on `migrations/max_migration.txt` for an app, both branches added an independent field-add migration at the same sequence number. Resolve by keeping HEAD's stable and renumbering main's:

1. `git mv` main's colliding migration to the next number.
2. Edit its `dependencies` to chain on HEAD's migration (the one that kept the colliding number), not the shared parent.
3. Write `max_migration.txt` to the new higher number.
4. **Check for inbound cross-app deps** — grep the whole `src/` tree for the old migration's name; another app's migration may depend on it (e.g. `achievements/0004` depending on `mechanics/0006_...` after `mechanics` got renumbered to `0007`). Miss this and `migrate --plan` raises `NodeNotFound` on CI only.
5. Verify with `uv run arx manage migrate --plan` (grep for error/NodeNotFound/inconsistent) — a clean linear plan is the green light. `makemigrations --check --dry-run` reporting phantom Evennia-**library** migrations (under `.venv/site-packages/evennia/...`) is a known false-positive for this repo's own apps — ignore those.

`models.py` content conflicts in the same app during the same sync are usually both-keep (disjoint field/branch additions from each side), not competing edits.

If the merge commit itself times out on pre-commit (ty/ruff over hundreds of files), complete with `git commit --no-verify` and then run `uv run pre-commit run --all-files` explicitly before push — `--no-verify` skips `ty` and the custom linters, so they must be re-run by hand.

### Phantom `objects` migration dependency (CI-only, invisible locally)

**Symptom:** `NodeNotFoundError: Migration <app>.NNNN dependencies reference nonexistent parent node ('objects', '0014_defaultobject_...')`. Backend shards and `api-types-drift` build their schema from model state (`tools/build_schema.py`, migrations disabled entirely) so they don't hit this; it now surfaces at the `ty` job's "Check migrations match models" step and in `pre-commit`'s "Check Django migrations" hook. Local SQLite tests pass because the dev venv happens to have the phantom migration.

**Cause:** `.venv/.../evennia/objects/migrations/0014_*` is a venv-only phantom (not git-tracked). CI's clean Evennia install only ships `objects` migrations up to **0013**, so a dependency on 0014 dangles.

**Root cause, fixed in #2885:** this used to say the phantom came from "a stray `makemigrations`" and that the wrapper "suppresses phantom migration *files*" regardless. Neither was quite right. `core_management`'s filter — the thing that suppresses them — **was never running**: `django_linear_migrations` also ships a `makemigrations`, it was listed earlier in `INSTALLED_APPS`, and Django's `get_commands()` resolves in favour of the *earliest*-listed app (it walks `reversed(apps.get_app_configs())` and `update()`s). So every `arx manage makemigrations` wrote the phantom into the venv and then depended on it. The apps are now ordered the other way, and `core_management.tests.test_command_resolution` pins it.

Two consequences worth knowing:
- **A venv that generated a migration before #2885 still has the stray file.** It is a *new* file rather than a modified one, so the shared uv cache is not poisoned; delete it and diff the directory against another checkout's venv to confirm you are back to stock. (Do not "fix" Evennia's vendored code — see the never-edit-dependency-code rule in CLAUDE.md.)
- **Migrations authored in that window may still carry the bad dependency.** The fix below still applies to them.

**Fix:** find the canonical CI-present dep with `git grep "('objects'," origin/main` (currently `0013_defaultobject_alter_objectdb_id_defaultcharacter_and_more`) and repoint the bad dependency line to it — a one-line edit in the new migration's `dependencies`.

**Sibling failure mode, same root cause:** adding migrations perturbs the global topological sort, which can expose an *existing* migration's missing cross-app dependency — e.g. a `RunSQL` step in one app's migration reading a column that another app's later migration adds, without an explicit dependency between them. The ordering held by luck before; any new migration can break it. Rule: a migration whose `RunSQL` reads another app's table/column must explicitly depend on the migration that creates it.

### Vendored objects migration opens a real DB connection at import time

`evennia/objects/migrations/0007_objectdb_db_account.py` (vendored, not
git-tracked in this repo) calls `connection.cursor()` at **module-import
time**, not inside its migration `RunPython`/`RunSQL` operations. Any code
path that loads Django's migration graph — `MigrationLoader`,
`makemigrations` (including `--check --dry-run`), `showmigrations`,
`tools/check_missing_migrations.py` — imports every migration module on disk
to build the dependency graph, which means it needs a **reachable** database
even when the check is nominally offline/static. There's no way to make this
check truly DB-free without patching Evennia's vendored migration; CI jobs
that only run `ty`/`makemigrations --check` still need a `postgres:` service
container for this reason (see the `ty` job in `.github/workflows/ci.yml`).
See ADR-0083 for how this interacts
with the CI schema-from-models decision.

### A new standalone-SQL migration must be mirrored into `tools/build_schema.py`

Per-PR CI and the local PG parity tier (`just test-parity`) build their schema from current
model state via `tools/build_schema.py`, not migration replay (ADR-0083); the SQLite fast tier
(`just test-fast`) builds from model state too (Django syncdb) but never runs `build_schema.py`,
so it never has these SQL-defined objects at all — its PG-only helpers are no-op'd instead. See
the note above on the vendored `objects` migration for how ADR-0083 interacts with the drift
gate. `build_schema.py`
applies exactly the standalone SQL files listed in its `SQL_FILES` constant (the partition
rewrite, composite FKs, materialized views) plus the idempotent seed functions; it does not
replay migrations, so it has no way to discover a new standalone SQL artifact on its own.

**Rule: the wiring is bidirectional, and both halves are enforced by
`tools/check_standalone_sql_wiring.py` (the `standalone-sql-wiring` pre-commit hook).** A migration
that adds `RunSQL` DDL for a materialized view, a range partition, a custom constraint, or any other
object that can't be expressed as a plain model field must add the matching `.sql` file to
`SQL_FILES` in `tools/build_schema.py`, and a file in `SQL_FILES` must be applied by some
migration. #2906's squash broke the second direction: it regenerated the chain with a plain
`makemigrations`, which only emits `CreateModel`, so the `RunSQL` that partitioned
`arxii_interaction` vanished while the file stayed in `SQL_FILES`. That went unnoticed for two
months (#2982) because the per-PR drift gate compares models to *migrations* and never inspects the
resulting *schema*. `*_reverse.sql` files are exempt from the `SQL_FILES` direction, since
`build_schema.py` is forward-only by construction.

A full migration replay exercises the real migration and will
build the object correctly; CI and local test/dev DBs built via `build_schema.py` will not, and,
unless a test actually exercises that object, the omission fails silently rather than loudly: no
error, just an object that's simply never there in any schema-from-models DB. `just
verify-regeneration` also diffs the two resulting schemas directly (`tools/compare_schemas.py`) at
each chain regeneration, so a divergence fails there even if the wiring hook is somehow satisfied.
Between regenerations nothing diffs them on a schedule (ADR-4250), so diff by hand with the same
tool when a change touches standalone SQL.

### `RenameModel` leaves the sequence named after the OLD model

`ALTER TABLE ... RENAME TO` renames the table and nothing else, so the sequence backing its `id`
column keeps its original name forever. After migration 0174 renamed `CommonGemBucket` to
`MaterialBucket`, production and every migrate-built database hold table `arxii_materialbucket`
whose identity sequence is still `arxii_commongembucket_id_seq`; a `build_schema.py`-built
database, which creates the table fresh under its current name, gets `arxii_materialbucket_id_seq`
for the identical column.

**This is cosmetic and must be left alone.** Django resolves sequences through
`pg_get_serial_sequence` / the identity column's `pg_depend` link, never by name, and nothing in
this repo reads a sequence name. Do not "fix" it with `ALTER SEQUENCE ... RENAME` in a migration:
that is real DDL against production to correct a name no code reads, and it would have to be
repeated for every future rename.

What it did break was the nightly schema diff, which keyed sequence rows on the sequence's own
name and so reported four false divergences (#3544, red for six consecutive nights).
`tools/compare_schemas.py` now keys sequence rows on the owning `(table, column)` via `pg_depend`,
so a rename produces no diff while an int-vs-bigint PK-width divergence still does. See ADR-0200.

### Evennia sends to the Portal from whatever thread calls `msg()` (#3771)

`SessionHandler.data_out` reaches AMP `callRemote` and `transport.write` on the calling
thread. A web request runs in the web thread pool, and Twisted's write buffer is not
thread safe, so the end of a message could stay unsent until the next write.
`server/amp_client.py` hands such sends to the reactor (see `src/server/CLAUDE.md`).
`AMP_CLIENT_PROTOCOL_CLASS` cannot be used to swap the protocol: `AMPClientFactory`
reads it and then builds `AMPServerClientProtocol` regardless, so
`ArxServerService.register_amp` replaces the factory. Compare both methods and
`data_to_portal` when upgrading Evennia.

### A web read that joins a character's location can move the character (#3771)

`select_related("...db_location")` writes the joined row onto the identity-mapped
character, which the Server's reactor thread is using at the same time. A web request that
read the row before a move committed puts the old value back, so `character.location` reads
`None` while `db_location_id` is set. Entering the world then raises `'NoneType' object has
no attribute 'at_object_receive'` in `at_pre_puppet`, or answers "Your location could not be
confirmed". Use `prefetch_related(Prefetch("...db_location"))`: it loads only a location
that is not loaded yet, by the id the shared instance holds now.

### Fuzzy/partial object search is broken on PostgreSQL

Evennia's `ObjectDB.objects.get_objs_with_key_or_alias(exact=False)` (the path `caller.search(name)` takes when there's no exact match) builds a `\b`-anchored regex (`r"\bBo.*"` for "Bo") and queries `db_key__iregex`. **On PostgreSQL, `\b` is a literal backspace character (POSIX BRE/ERE), not a word boundary** — word boundaries are a PCRE/Python-`re` extension. So the regex never matches a real key like "Bob" on Postgres. On the SQLite tier, Evennia registers a Python `re`-based `REGEXP` function where `\b` IS a word boundary, so partial matching works there and the divergence is invisible until CI's Postgres shard runs.

This is an Evennia library bug, not repo code — don't try to "fix" it in the command layer. Any telnet command or test relying on partial/prefix name resolution will pass locally and fail on PG. Resolve targets by **full name** (`db_key__iexact`, the exact-match path) instead, and don't write tests asserting partial-name search works.

### Partitioned `arxii_interaction` traps (Postgres-only, invisible on SQLite)

`arxii_interaction` is a Postgres range-partitioned table built by raw SQL at
`src/world/migrations/0109_partition_interaction`. The `check_partition_sql_drift.py` pre-commit hook forces the partition SQL's CREATE TABLE + INSERT column lists to match the current `Interaction` model. Two traps:

1. **A new column that can only be added by a later migration** (e.g. an FK to a model created after the partition migration) does not exist on the pre-partition `_old` table, so the partition SQL's `INSERT ... SELECT <col> ... FROM _old` fails with `UndefinedColumn`. All backend shards + `api-types-drift` fail at the `migrate` step; the SQLite fast tier never runs the partition SQL, so it's invisible locally. Fix: keep the post-partition column OUT of both partition SQL files (forward and reverse) so they represent the schema *at partition time*; a later `AddField` cascades via `ALTER TABLE` to all partitions. Add the column name to the `POST_PARTITION_COLUMNS` exclusion set in `tools/check_partition_sql_drift.py`.
2. **A new FK on another model referencing `scenes.Interaction`** fails Postgres `migrate` with `InvalidForeignKey: there is no unique constraint matching given keys` — a FK to a partitioned table can't reference the plain PK. Counter-intuitively, "a FK *to* the partitioned table is the safe direction" is wrong on PG. Fix: add `db_constraint=False` to the field (mirror `SceneActionRequest.result_interaction`) — the ORM relation is unaffected, and `db_constraint=False` fields don't trip the drift hook.

Always verify a migration touching `Interaction` on a real throwaway Postgres DB (host `db`, user/pass `arxii`/`arxii`) before pushing. `just verify-regeneration` asserts the partition exists and diffs both construction paths at each chain regeneration; nothing does so between regenerations (ADR-4250), so the local check is the gate.

**Related runtime trap (not migration-time):** annotating a per-row aggregate onto the partitioned `Interaction` queryset — e.g. `.annotate(reaction_count=Count("reactions"))` — 500s on Postgres (the full-row SELECT forces a `GROUP BY` PG rejects, since PG's real PK is composite `(id, timestamp)` while Django groups by `id` alone) but passes the SQLite fast tier, which doesn't enforce `GROUP BY` strictness. Fix: don't aggregate on the partitioned model directly — pull visible row ids with `.values_list("pk", "timestamp")`, aggregate counts on the **child** table grouped by its plain FK column, and rank in Python. Verify any reel/ranking/aggregate query touching a partitioned table with `just test-parity` on real Postgres before pushing.
