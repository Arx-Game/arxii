# Testing: three layers, not coverage

The suite protects three things, in this order (#3657, ADR-3657):

1. **Journeys.** For each thing a player or staff member is trying to do, one
   test that drives it on the seam they reach it by and asserts what the game
   told them. `src/integration_tests/harness.py` (`JourneyCase`) is the one
   harness: `telnet()` types a line through the real command handler, `web()`
   runs a registry action through `dispatch_player_action`, `api_as()` is a
   REST client acting as a character, `watch()` / `assertTold()` read what each character
   was told, and `connect_session()` / `session_frames()` give an account a
   browser (`websocket`) or MUD (`telnet`) session and read what was pushed to
   it in the form the Server puts on the wire (channel frames and lines go to
   account sessions, not characters).
   Journeys are PostgreSQL-only by construction.
2. **Fuzz.** Malformed, hostile and boundary input at those same seams, generated
   by Hypothesis (`src/integration_tests/fuzz/`, profiles `ci` and `dev`).
3. **Cross-system integration.** The cases where one system's change breaks
   another (a flow firing on an event, a service crossing an app boundary),
   kept because no per-app suite can see them.

New work gets a journey for each thing a player does and a Hypothesis property
for each rule. A unit test is written in one case only: as the evidence of a
bug fix, failing before the fix and passing after it. That test is marked
`@tag("regression")`, its docstring begins `Regression for #<issue>.`, and it
stays. An existing unit test is removed when the PR names the file and line of
a journey or property test that asserts the same rule with the same expected
value. Where none does, a property or a journey is written first, from the
spec, the docstring or a ruling, and then the unit test goes (#5471, ADR-5471).
A stale unit test that a journey or property already covers is deleted, not
repaired.

## Rows every test database already has

Every test database is created with the level, modifier, damage and anima rows, the opponent
tier templates, the effort modifiers and the location stat limits already in it
(`seed_test_database()` in `src/core/testing.py`), so a test changes the existing row instead
of creating a second one, and deletes rows only when it is about a missing one.

## The files here

| File                               | What it is                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Who edits it                                                                           |
| ---------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------- |
| `journeys.md`                      | The curated list of stories the suite protects: seam, covering test, gaps                                                                                                                                                                                                                                                                                                                                                                                                                                                | people, in tandem with the change (CLAUDE.md "Docs Are Directives")                    |
| `journey-inventory.md`             | Every surface the registries know (actions, commands, API routes, frontend routes) and the tests naming it                                                                                                                                                                                                                                                                                                                                                                                                               | nobody: `uv run python tools/journey_inventory.py > docs/testing/journey-inventory.md` |
| `ledger/<app>.csv`                 | The confirmed ledger for an app, written in its removal tranche: the tool's columns plus `confirmed` (the grade a person settled on) and `note` (why, and which journey covers a removal). These files record the hand grades made before ADR-4248; a removal is now shown by naming the journey or property test that replaces it (ADR-5471). A package ruled on over several tranches (`commands.csv`, `actions.csv`) carries every module; a row with an empty `confirmed` is still the tool's proposal, not a ruling | the tranche's PR                                                                       |
| `ledger/removed-tests-<group>.csv` | The removed tests of one cleanup pull request (#5697) whose list is too long for a pull request body: each old test, the assertion that replaces it and the value both expect. Line numbers are those of the day it was written                                                                                                                                                                                                                                                                                          | that pull request                                                                      |

## Where the browser specs run

The Playwright specs in `frontend/e2e/` fall into four groups, and each runs in one place (#5156):

| Group          | What it is                                                                                                                                                                                           | Where it runs                                                                                                                                                             |
| -------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Fixture-backed | The production build served by `vite preview`, with REST and the socket answered by each spec's own fixtures (`e2e/support/gameHarness.ts` for the play page)                                        | CI's `frontend-e2e` job on every PR that changes `frontend/`, through `e2e.fixture.config.ts`; locally `pnpm build && pnpm test:e2e:fixtures`                             |
| Live server    | Specs that talk to a running server on :4001, listed one per line in `frontend/e2e/live-specs.txt`                                                                                                   | `real-test.yml`, after it seeds a throwaway database; locally `--config e2e.backend.config.ts`                                                                            |
| Run by hand    | Live-server specs whose seed the real-test workflow does not write, listed in `frontend/e2e/manual-specs.txt`                                                                                        | nowhere automatically                                                                                                                                                     |
| Evidence       | `frontend/e2e/evidence/`, one-off specs that take the pictures of a changed screen, each answering the API with its own fixtures; the older ones that need a server are listed in `manual-specs.txt` | CI's `frontend-e2e` job runs the ones a PR adds or changes, through `e2e.evidence.config.ts`, and links one page with their pictures in the job summary (#5745, ADR-5745) |

`tools/new-player-walk.sh <source-database>` runs one of the hand-run specs, the new player's whole road (`e2e/new-player-walk.spec.ts`). It copies a restored production database already on the dev Postgres, migrates the copy, presses every default row on it, starts the server and walks. The placeholder rooms and missions come from migration 0227 (#5747). The source is never written to, and the copy (`npwalk_<time>`) is left for you to drop. It is red until the road is whole: the failures listed at the end are what the game cannot do yet.

A new spec is fixture-backed unless it is added to one of the two list files, so a spec that needs a server has to be listed or the fixture job will fail it. A fixture has to carry every field the serializer always sends: a missing list (`techniques` on a dodge plan, `harvest_offers` on an opponent, `carries` on an item) is read as `.length` or `.find` and takes the page down to the error screen. The play page's header widgets (the unread badge, the ritual inbox) do the same when their load fails, which is why the harness answers them.

### Pictures of a changed screen

A PR that changes a screen adds or changes a spec in `frontend/e2e/evidence/`. The spec
answers the API with its own fixtures and saves each picture with
`page.screenshot({ path: testInfo.outputPath('name.png') })`; `ci-pictures-5745.spec.ts`
is the smallest example. A test that saves none gets one picture of its last screen. CI
keeps the page for 30 days, and nobody uploads a picture. To see the page before a push:

```bash
pnpm --dir frontend build
cd frontend && pnpm exec playwright test --config e2e.evidence.config.ts <name>
# then open frontend/test-results/evidence-pictures.html
```

A spec there that needs a server goes in `live-specs.txt` or `manual-specs.txt` like any
other. CI then takes no picture of it, and it does not satisfy the `frontend-screenshot`
check.

## Recipes

```bash
# One app's journeys, fuzz and units on the parity tier (journeys are PG-only):
just test-parity integration_tests
HYPOTHESIS_PROFILE=dev just test-parity integration_tests.fuzz   # hunt harder, locally

# The mechanical first pass over an app's test modules (stderr: the summary):
uv run python tools/test_ledger.py world.conditions --csv docs/testing/ledger/conditions.csv

# Regenerate the inventory after adding an action, command, route or journey:
uv run python tools/journey_inventory.py > docs/testing/journey-inventory.md

# What no journey reaches (design input, never a gate; runs weekly on main too):
just coverage-journeys

# Which test group notices each small change to one function (never a gate):
just mutate src/world/magic/services/primum.py --functions points_to_power \
    --kept integration_tests.fuzz.test_primum_curve_fuzz \
    --units world.magic.tests.test_primum_math
```

## The ledger rubric

`tools/test_ledger.py` proposes one of these per module. A grade alone does not
remove a test: the named replacement does.

| Layer    | Means                                                                                                                                                                                                                                      | Kept                                                                                                                 |
| -------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------- |
| `J`      | drives the real seam (`JourneyCase`, `execute_cmd`, `dispatch_player_action`) and asserts what the player saw; a pre-harness journey that calls `Cmd.func()` by hand is `J` too, with a note to move it                                    | yes                                                                                                                  |
| `F`      | Hypothesis at a seam                                                                                                                                                                                                                       | yes                                                                                                                  |
| `X`      | reaches two or more other `world.*` packages' services                                                                                                                                                                                     | yes                                                                                                                  |
| `U-keep` | a unit test no journey is known to cover; the default when the signals are quiet                                                                                                                                                           | until a journey or property that asserts the same rule and value is named                                            |
| `R`      | `builtin` (Django or DRF behaviour), `shape` (dict, queryset or instance shape), `dup` (a named journey already asserts the outcome), `mock-pinned` (the assertion is that a mock was called), `smoke` (factory builds, `__str__`, `Meta`) | no, once the replacing test is named (`dup`) or the test is shown to check only Django, a shape, a mock or a factory |

A removal PR lists, for each removed test, the file and line of the journey or
property test that asserts the same rule with the same expected value, and the
`test-layer-reviewer` agent checks each one. A replacement that asserts a
different value, or only that a row exists, does not count. "A journey covers
it" with no file and line is a finding, and "nothing calls it" is never the
reason.

## Mutation run

A mutation run answers one question about one source file: for each small
change to the code, which tests notice. `just mutate` (`tools/mutation_run.py`,
cosmic-ray underneath) makes one change at a time, such as `<=` to `<` or
`- 1` to `- 2`, runs two groups of tests against it, and restores the file. The
caller names both groups: `--kept` for journeys, properties and cross-system
tests, `--units` for unit tests. Each of the two takes one or more test labels.
The driver does not guess which test belongs where.

The report (`.mutation/<file>/report.md`, with `changes.csv` and
`unit_tests.csv`) sorts every change into one of three lists:

- **Guarded:** a kept test failed. A marked regression test counts here too.
- **Units only:** only a unit test failed. This is what removing those unit
  tests would leave unguarded.
- **Unguarded:** no test failed.

How to use it:

- **To check a removal when the named replacement is in doubt** (optional since
  ADR-5471; a removal needs only the named replacement), see whether the tests'
  rows in `unit_tests.csv` read `kept_missed` 0. The Primum curve is the worked
  example: 11 of 69 changes were caught only by four unit tests, three
  properties written from the docstrings brought that to 0, and the four tests
  went (#4248).
- **To strengthen a property**, read the unguarded list. Each line is either a
  change that cannot alter behaviour, which a person marks by reading it, or a
  missing rule. State a missing rule from the spec, the docstring or a ruling,
  never from what the code returns. A surviving change that no written rule
  covers is a question for the maintainer. An unguarded change can also be a
  rule the property states and its generator never reaches in 50 examples; pin
  that boundary with `@example`, or give the generator an arm of small values.
- **Choose the kept group widely.** With six journey modules the journeys caught
  2 of the 14 changes unit tests catch in `apply_condition`; with all 27 modules
  that name the function they caught 9.

What it cannot tell you: whether a test asserts the right value. A test that
pins a wrong number still fails when the code changes. The expected value still
has to come from a spec, a docstring or a ruling.

Limits. Each change costs one test start-up per group (12 to 19 seconds on
SQLite; 50 to 250 seconds for a journey group on Postgres), so narrow a run with
`--functions` or `--lines`, and use `--sample N` on a large function. A run goes
one at a time, and it changes the source file on disk while it runs: do not
commit, push or run other tests in that worktree until it exits. A run whose
kept group includes journeys passes `--tier postgres` and runs locally, after
`just build-test-schema`; it is for the session that is retiring those unit
tests, one function per run. It never runs in CI: one function takes 30 to 100
minutes on Postgres.

## Writing a journey

```python
from integration_tests.harness import JourneyCase


class AGreetingReachesTheRoom(JourneyCase):
    def test_the_room_hears_it(self) -> None:
        room = self.make_room("The Lantern")
        ysmay = self.make_player("Ysmay", room=room)
        hobb = self.make_player("Hobb", room=room)
        self.watch(hobb)
        told = self.telnet(ysmay, 'say Good evening.')
        self.assertIn('You say "Good evening."', told)
        self.assertTold(hobb, 'Ysmay says "Good evening."')
```

The expected lines come from the spec, the issue or the demo, never from the
code's own output. Assert the line the player needs next, not only the row
that changed (the `running-tests` rule: never assume player omniscience). A
command that raises fails the test with its own exception; the handler's
"there was an error" line is never a pass.

## One scenario, many variations

When many rules act on one situation, a journey per rule rebuilds the same world
dozens of times and drifts from its siblings. Build the situation once and vary it.

- **One scenario, built once.** The base class builds the world in
  `setUpTestData`, so the database does the setup once for the whole class.
- **A variation changes one piece inside the test's own savepoint.** A test binds a
  tank to a different vow, points the boss at another attack, forces a roll or swaps
  a piece of gear. Django rolls the change back when the test ends, so nothing is
  rebuilt and nothing leaks into the next test.
- **The class holds primary keys only.** A model instance held on the class outlives
  the test that changed it, and the idmapper hands the same cached object to every
  later test. Store `pk` values and re-fetch by key in an accessor method.
- **Flush the idmapper on the last line of `setUpTestData`.** Building the scenario
  warms the identity map with instances the tests must not reuse. Call
  `flush_cache()` from `evennia.utils.idmapper.models` so every accessor reads the
  row from the database.
- **Opening the situation is a separate step from building it.** The build leaves the
  world one step before it begins (a fight at round 0), and a method such as
  `open_fight()` takes the step. A variation can then run a pre-fight step first.
- **A bug's failing-first test is a variation of the scenario.** Tag it
  `@tag("regression")` and begin its docstring `Regression for #<issue>.` A unit
  test that repeats what the scenario already covers is not written.

The worked example is the boss fight: `BossFightScenarioCase` in
`src/integration_tests/test_boss_fight_scenario_journeys.py`, built from
`BossFightScenarioFactory.create_full` in `world/combat/factories.py`. It holds a
boss with three phases, a break bar and a lieutenant; one threat entry per attack
shape; three tanks, each sworn to a vow of one defense style; a character with no
threads or covenant; and a caster with a thread, resonances to burn and an Ultimate.
Its accessors are `boss()`, `tank(style)`, `unthreaded()`, `caster()` and
`threat(kind)`.

## Start from the shared situation

Most tests in one area need the same starting rows. Each area keeps one builder that makes
them, and a test starts from that builder and changes only what it is about.

- **Combat: `make_fight`** in `world/combat/test_helpers.py` (#5584). It returns a `Fight`
  that holds an encounter in its first declaring round, the player characters seated in it
  with health, and the opponents. `make_fight()` is one character against one opponent.
  A test names only what it varies: `make_fight(pcs=2)`, `make_fight(opponents=0)`,
  `make_fight(status=RoundStatus.BETWEEN_ROUNDS, round_number=0)`, or
  `make_fight(pcs=[sheet])` when it built a character itself, and
  `make_fight(opponent_fields={"tier": OpponentTier.BOSS})` for an opponent of one kind. The two scenario factories
  in `world/combat/factories.py` start from it too.
- **A combat test class gets its fight from `FightSetup`**, the mixin beside the builder.
  `class MyTests(FightSetup, TestCase)` starts every test with a fight, and a test reads
  `self.fight`, `self.encounter`, `self.participant`, `self.sheet` and `self.opponent`.
  The class never calls the builder, so a change to how a fight is built changes no test.
  A class whose fight differs states the difference once, as the builder's keywords:
  `fight_options = {"pcs": 2, "opponents": 0}`. A row the fight needs is stated the same
  way, as a FactoryBoy declaration:
  `{"escalation_curve": factory.SubFactory(EscalationCurveFactory, start_round=2)}`. A
  class's own `setUp` calls `super().setUp()` and then adds to the fight. A class that
  wants one fight for all its tests sets `fight_once_for_class = True`; the mixin then
  builds the fight in `setUpTestData`, and the class's own `setUpTestData` calls
  `super().setUpTestData()`. That shared fight is held on the class as model instances,
  so it suits tests that only read it; a class whose tests change the fight keeps the
  default and gets a new fight per test. A test that needs one more fight calls
  `self.new_fight(round_number=3)` and names only what differs from the class's fight.
  Call `make_fight` directly only when no fight is shared by the class's tests, or when
  the fight seats a character the test made first.
- **Frontend: the `make*` builders** in `frontend/src/test/utils/*Fixtures.ts` (#5682).
  Each builds one object the server sends: `makeEncounter`, `makeInteraction`,
  `makePlayerAction` and so on. It returns a complete object and takes an `overrides`
  argument, so a test writes `makeParticipant({ health: 4 })`. The default has the type the
  page itself uses, so a new required field is one compile error in the builder's file.
  `frontend/src/test/utils/README.md` says how to find them and how to add one.
- **Do not copy the builder into a test file.** A private `_make_encounter` or
  `_make_vitals` helper is the sign: 41 combat test files each had one before #5584. When
  the builder cannot make what a test needs, add a keyword to the builder so the next test
  has it too.
- **Do not restate a default.** `CombatEncounterFactory(status=RoundStatus.DECLARING,
round_number=1)` repeats what the builder already gives. A reader then cannot tell
  which values the test depends on, and a change to the default has to edit every copy.
- **Take an expected value from the rows the test built.** Compare with
  `fight.opponent.max_health` or with a constant the test names once, such as
  `LOCK_LEVEL`. A bare number typed into the assertion is a copy of a rule that lives
  somewhere else, and it breaks when that rule is tuned.
- **A new area gets its builder when its second test file needs the same rows.** Put it
  in the package's `test_helpers.py` and name it here.
- **A web request made as a character: `self.api_as(character)`**, from `ApiClientMixin` in
  `web/api/test_helpers.py` (#5683). It returns a REST client signed in as the account
  playing that character, and every request the client sends names the character, as a
  browser tab's do: `self.api_as(self.character).get(url)`. `JourneyCase` has it already. Any
  other test class lists the mixin first: `class MyTests(ApiClientMixin, APITestCase)`. The
  character needs a current tenure (`RosterTenureFactory`), and `api_as` raises an error when
  nobody plays them. When a test holds a sheet, it passes `sheet.character`. A class whose
  tests all act as one character sets `self.client = self.api_as(self.character)` in `setUp`.
  - `self.api(account)` is the same client with no character named, for a test of an account
    that has none or of the saved selection. `self.api()` is signed out.
  - Write the `X-Character-ID` header by hand only to test the header itself: one that names
    a character the account does not play, an unknown id, or a signed-out request. Before
    #5683 each test file wrote it by hand, in one of three spellings, so #5643 had to edit
    105 test setups when it changed how a request names its character.

Two kinds of test are not written. A test that pins a query count fails whenever a
feature adds a query, and performance is tracked by audits instead. A test that only
checks that one function calls another repeats the code. Write either one only where a
mistake would lose data.
