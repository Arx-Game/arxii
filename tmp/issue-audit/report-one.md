# Report one: issues assigned to the owner or marked in progress

Judged against `origin/main` at `07645a655` (26 December 2026).

| Issue | Title | Verdict | Why, in one line |
|---|---|---|---|
| #4073 | Epic: Arx 1 GM rulings as Arx 2 systems | OUT OF DATE | The issue body describes work by clusters; the owner dropped that on 12 October |
| #4077 | Where player-submitted action kinds land | OUT OF DATE | It sorts the cluster list that the same ruling dropped |
| #2236 | Production deployment checklist | PARTLY | Phase 2 is done; six repository items and the human items are left |
| #5492 | Backup retention: switch on deletion | PARTLY | Copies run and R2 is repaired; both delete switches are still off |
| #5680 | Seed the level tables once | PARTLY | Step 1 is in main (#5688); the redundant calls are still in 247 test files |
| #5743 | AI tells: almanach, roster, front pages | PARTLY | Fonts and many words are done; the middle dots are not |
| #3410 | Backup immutability (Object Lock) | NOT STARTED | Both providers are still pinned to versions without it |
| #5675 | Staff journeys for the builder pages | NOT STARTED | Nothing in main; a nearly complete branch exists, continue it |
| #5676 | Trim the vitals unit tests | NOT STARTED | Nothing in main; a complete branch exists and fixes a live bug, continue it |
| #5681 | One way to build a check result | NOT STARTED | Nothing in main; the branch is sound but conflicts in 21 files |
| #5682 | Shared frontend builders, part 1 | NOT STARTED | Nothing in main; the branch conflicts in 20 files |
| #5684 | INDEX.md becomes a short index | NOT STARTED | INDEX.md is longer than before; three branches hold only the first half |
| #5691 | One function for every harm | NOT STARTED | Nothing in main; the branch holds the first of the two pull requests |
| #5698 | Shared frontend builders, part 2 | NOT STARTED | Nothing in main; a branch conflicts in 4 files, continue it |
| #2892 | Author the WeaponClass grid | OWNER'S WORK | Admin work; a button now makes eight classes |
| #4065 | Epic: Arx 1 translation pipeline | OWNER'S WORK | The three children are closed; the pilots and closing are the owner's |
| #4138 | Content for charm, Soulfray, languages | OWNER'S WORK | Admin work; a button now makes most of the rows |
| #4389 | Factory leftovers in production | OWNER'S WORK | Admin work; a button now makes most of section 1 and the category moves |
| #4499 | Check-type cleanup | OWNER'S WORK | Needs a ruling, and four rows it lists as unused are now used |
| #4563 | Place Tradition techniques on Paths | OWNER'S WORK | Admin work only |
| #4437 | Follower pacts | NEEDS DESIGN | How a named follower holds a cause against his master is open |
| #4438 | Spirit companions | NEEDS DESIGN | Which gift binds a ghost, and by what roll, is open |
| #4440 | Pact triggers and situational options | NEEDS DESIGN | Which triggers, situations and commitments are wanted is open |
| #5428 | How hard it is to ask an NPC | NEEDS DESIGN | The issue lists five open points and no rule |
| #5841 | A mission's fight goes on | NEEDS DESIGN | On hold: what an absent character does is open |

**Read these first.** Two unfinished branches hold fixes for bugs that are live on main:

1. #5676: the knockout, death, wound and wake checks lose a percentage point at some health values (`src/world/vitals/services.py:274`, `:302`, `:414`, `:2026`).
2. #5675: the distinction paste does not notice some edits made between the check and the confirm (`table_digest` in `src/web/admin/distinction_builder/paste.py`).

And one warning: do not delete the check types "Melee Attack", "Ranged Attack", "Physical Defense" or "Insight" on the strength of #4499. The code uses them now.

**About the branches.** All nine start from the same commit, `dfb1e91b7` (23 December). Main has had 39 merges since, 1,194 commits when every merged branch is counted. "Conflicts" below come from a trial merge into today's main.

# OUT OF DATE

## #4073 Epic: Arx 1 GM rulings as Arx 2 systems

- The body's unit of work is a cluster of rulings, and its process is six steps for each cluster.
- What replaced it is the closing comment on #4075, by the owner on 12 October 2026: "The epic's scope is now magic only, and picking clusters by volume has been dropped (owner ruling, 2026-10-05). [...] each piece of work starts from a real example and rebuilds it as an Arx 2 experience". This ruling is on GitHub only. I found no file in the repository that records it.
- Children: #4074 closed as done, #4075 closed as not planned, #4076 closed as done, #4077 open.
- What would settle it: the owner rewrites the body to the new direction, or closes the epic. There is no code task in it.

## #4077 Where player-submitted action kinds land

- It takes the cluster list of #4074 and gives each kind a home. The ruling above dropped work by clusters and limited the scope to magic.
- The output was a table for the owner to review, not code.
- I am less sure here than for #4073: the ruling does not name #4077. The owner can settle it in one word: close, or keep for magic kinds only.

# PARTLY

## #2236 Production deployment checklist

In main, beyond the boxes already ticked:

- **Freshness of the newest dump (Phase 0.6, still unticked).** The heartbeat now alerts when a backup or offsite job has had no success for 36 hours: `infra/ansible/roles/offbox_alerting/templates/arxii-heartbeat.sh.j2:58-80`, limit in `infra/ansible/roles/offbox_alerting/defaults/main.yml:15`. The planner also fails on an old dump: `infra/ansible/roles/backups/files/arxii_backup_retention.py:232-243`. It came with #5490. Together with the failure alerts this box is done.
- Object Lock is #3410, and the retention switch is #5492.

Left for an agent:

1. **Dump more often than once a day.** `backups_window: "03:30"` in `infra/ansible/roles/backups/defaults/main.yml:8` feeds one `OnCalendar` line in `roles/backups/tasks/main.yml:92`. Afterwards: four dumps a day, the offsite copy after each one (`roles/offsite_replication/defaults/main.yml:5`), and a heartbeat limit to match. Check that the retention planner still keeps the right weekly and monthly copies with four dumps a day. Prove it with `infra/scripts/acceptance.sh` and the planner's tests. About 6 files.
2. **Schedule the restore rehearsal.** `.github/workflows/rehearse.yml` has no `schedule`, and GitHub shows no run of it at all. First a person runs it once by hand. Then add a monthly schedule and an alert when it fails. 2 files.
3. **Write the runbook for moving the database to the LLC account.** `infra/README.md` has none. Steps are in the issue, Phase 0.6. 1 file.
4. **Smoke test after a production deploy.** `infra/scripts/smoke.sh` is only called by `infra/scripts/rehearse.sh:367-370`. Afterwards: `standup.sh` runs it at the end and the button shows its result. 2 or 3 files. The parts with a real signup and email stay manual.
5. **Show backup success on the ops dashboard.** The Technical Health panel (`src/web/admin/tuning/tech_health.py`) says nothing about backups. The success stamps are files on the server, so the task has to decide how the web process reads them. 3 or 4 files.
6. **Terms of Service and Privacy Policy pages.** There are none in `frontend/src/pages/` or in `App.tsx`. An agent can build the pages and links; a person must supply the text. About 4 files.

Left for a person: all of Phase 0, 0.5 and 1 except the ticked box, the weekly copy outside both clouds, an outside probe of the web address and the telnet port (a setting at a monitoring service), two-factor and second owners on every account, the first dress rehearsal, and the content check on production.

## #5492 Backup retention

- Done: the Linode check passed on 18 December (comment on the issue). The R2 copy bug is fixed by #5573 (`8e5a8c8f1`), and that commit was in the green deploy of 19 December. The lost quotes in the R2 check are fixed too: `justfile:480`.
- Both switches are still off: `infra/terraform/prod/variables.tf:95` and `:101`.

Left, in order:

1. **Agent with production read access:** run `just backup-retention-check r2`. It has not been run since the fix, as far as the issue shows.
2. **Owner:** send the test alert, and make the throwaway bucket.
3. **Agent:** the trial run of 3 to 4 days in `infra/README.md`, "Rehearsing the Linode rules". It waits for step 2.
4. **Agent, ready now:** correct the log line. `describe()` in `infra/scripts/r2_backup_lifecycle.sh:101` prints `prefix "null"` when a rule comes back without a prefix. It must say that the rule covers the whole bucket. The issue wants this in the Linode switch pull request, together with `backup_retention_expiry_enabled = true`. 2 files.
5. **Owner:** merge and deploy. At least 30 days later the token change, and then the same for R2.

No branch exists.

## #5680 Seed the level tables once for every test database

In main through #5688 (`14ca3be02`):

- `seed_test_database()`: `src/core/testing.py:119`
- called for the fast tests: `src/server/conf/sqlite_test_runner.py:281`
- called for Postgres: `tools/build_schema.py:126`
- the sentence for test authors: `docs/testing/README.md:34-38`

Left:

1. **Remove the redundant seed calls.** Outside the folders the issue leaves alone, 247 test files still hold about 435 lines that define or call `seed_modifier_value_tables`, `seed_damage_levels` or one of the smaller functions they are built from (`src/world/seeds/modifier_values.py:340-575`). Afterwards no test class calls them, except a test about the seed function itself or a test that emptied the table first.
   - Keep `seed_check_scale_config()` (`modifier_values.py:434`): `seed_modifier_value_tables()` does not call it.
   - Keep the calls in tests that run on `TransactionTestCase`, which empties the tables.
   - `src/integration_tests/live_seeds.py` seeds a real server, not a test database. Leave it.
2. **Delete `seed_damage_levels()`** (`src/world/combat/test_helpers.py:193`) once nothing uses it. It also flushes the cache, so check that no test relied on that.
3. **Say in the pull request what folding in `ensure_level_ladder` and `CheckSystemSetupFactory` would take.** The issue asks for this.

Size: about 250 files with a line or two each. That is over the 50-file limit of ADR-5804, so it needs several pull requests (combat first, then the journeys, then the rest) or an exception by the owner. Proof: full CI. No branch with this second step exists. Build it fresh. Do it after the branches of #5681 and #5676 are in, because they touch many of the same files.

## #5743 AI tells on the almanach, the roster and the front pages

No branch exists. Other pull requests did part of it:

- Fonts: #5735. Labels that speak to the player: #5626. The shared parts it waits for are in main: `.section-label` in `frontend/src/index.css:442` and `frontend/src/components/LabelParts.tsx`. They came with #5739.
- Words: the plain-English passes #5925 and #5926 touched the codex, buildings, mail and the front page.
- Small capital labels are gone here, except two in buildings.

Left:

1. **Middle dots.** About 50 lines of shown text in 25 files under `frontend/src/almanach/`. The largest are `definer/DefinerAlmanach.tsx`, `front/FrontPage.tsx`, `document/HouseDocument.tsx` and `definer/RecordSoFar.tsx`. Also `home/ScenesChapter.tsx:49,75`, `home/hall/WorldBand.tsx:61`, `orgs/pages/OrgPage.tsx:184,274,320`, `orgs/pages/DossierPage.tsx:83`, `help/HelpEditor.tsx:88`, `buildings/components/ComfortSection.tsx:49` and `realms/pages/RealmPage.tsx:247`. Two facts side by side use `LabelParts`. A joined string (`.join(' · ')`) becomes a comma list or parts. The pantheon pages have 18 more, but they are staff pages and belong to the staff area of #5627.
2. **Two small capital labels:** `buildings/components/ComfortSection.tsx:56` and `buildings/components/RoomNode.tsx:53`.
3. **One full read of the text in the area**, for lines that say nothing and titles that repeat the page. I did not read every string, so I cannot say how many remain. The almanach had no pull request of its own.

Size: about 35 files and their tests. Proof: before and after pictures, `pnpm typecheck`, the changed tests, and a search for the dot that finds only comments. An agent can build it now.

# NOT STARTED

## #3410 Object Lock on both backup buckets

- Not there: `infra/terraform/modules/object_storage/main.tf:16-25` and `modules/r2_offsite/main.tf:14` both say so. The pins are still `~> 2.20` (Linode) and `~> 4.40` (Cloudflare).
- One sentence of the issue is wrong today: R2 has no versioning (`infra/README.md:1067`).
- No branch exists.

Tasks:

1. Find out whether a newer Linode provider has the setting. I could not reach the provider registry from here. If it does not, use the S3 API. The issue text on #2236 says Linode needs the lock when the bucket is made, so this probably means a new bucket and moving the dumps.
2. Raise the Cloudflare provider from 4.x to 5.x in its own pull request, with a plan that destroys and replaces nothing. About 8 files: the `versions.tf` files, the zone, DNS and R2 modules, and the lock file.
3. Add the lock to both buckets, the check in `infra/scripts/acceptance.sh`, and replace the "Known gap" text in `infra/README.md:1065-1088`. About 5 files.
4. Try to delete a locked file in each bucket and show that it fails. Then restore from both copies.

It waits for the owner: the lock mode, the length, and running it on real accounts. The length must fit #5492, whose rules delete daily dumps after 14 days and weekly ones after 56 (`infra/r2/backup-lifecycle.json`). Agree on both together.

## #5675 Staff journeys replace the builder page unit tests

- On main: all 15 test files are there, with 413 tests. None of the new journeys is.
- **Branch** `origin/chore-5675-test-cleanup-staff-journeys-replace-the`: 3 commits, 47 files, +4,009 and -8,151 lines. It has ten new journey modules, a shared case in `src/integration_tests/builder_pages.py`, and it deletes all 15 old files. The last commit is marked WIP.
- It also fixes a real bug. `table_digest` in `src/web/admin/distinction_builder/paste.py` compares only some columns, so an edit to a player line, a description, a heading or the figure mark is written unchecked. This is live on main.
- Trial merge: 2 conflicts. `docs/testing/journeys.md` has two spots. `test_being_service_builder.py` gained one test on main after the branch began.
- **Continue the branch.** The builder pages have barely changed since.

Tasks:

1. Merge main. In `journeys.md`, keep main's wording "Finish the Glimpse".
2. Keep the new test `test_a_faded_condition_is_not_counted_as_active`. It is marked as bug-fix evidence, so ADR-5471 says it stays. Move it into the new being service journeys.
3. Run the journeys in CI. They need Postgres, so I did not run them here. A number may have to change, because test databases now start with the level rows (#5688).
4. Write the list the issue asks for: every removed test with the file and line that replaces it, or the reason. It can go into `docs/testing/ledger/`, as #5720 did.
5. Think about sending the paste fix first, as its own small pull request with its failing test.

Size: 47 files, but more than 10,000 changed lines together. ADR-5804 sets 10,000, so split it by page or ask the owner.

## #5676 Trim the vitals unit tests

- On main: `src/world/vitals/tests/` still has 313 tests, the number the issue counted.
- **Branch** `origin/chore-5676-cleanup-trim-the-vitals-unit-tests-to-ru`: 5 commits, 43 files, +1,868 and -3,874 lines. 237 tests go and 76 stay. It adds five property modules, a journey module, and the rows in `docs/testing/journeys.md`. It looks complete; only the pull request is missing.
- It also fixes a bug that is live on main. `int((0.57 - 0.5) * 100)` is 6, not 7, so a blow of 57% of maximum health is rolled as 56% (`src/world/vitals/services.py:274`, `:302`, `:414`, `:2026`).
- Trial merge: 2 conflicts, both in tests that the branch removes (`test_retire.py` and `test_round_tick_succor.py`).
- **Continue the branch.** I merged it into main in a throwaway folder and ran it on SQLite:
  - the 75 remaining vitals tests pass;
  - the dreaming, growing old, health bound, wound share and who-may-die properties pass;
  - 4 of 5 tests in `src/integration_tests/fuzz/test_dying_difficulty_properties.py` fail. The cause is #5688: the level tier rows are now always there. With `LevelTier.objects.all().delete()` after `seed_doubling_ladder()` in `setUpTestData`, all 5 pass. With that line and without the branch's fix, 4 fail again, so the tests do prove the bug.
  - The new journeys need Postgres. I did not run them.

Tasks:

1. Merge main, and settle the two conflicts by taking the branch's side. The main-side edits only changed expected text and numbers in tests that go.
2. Add the line above to the property test.
3. Open the pull request with the list of removed tests. The commit message promises that list, but I found it nowhere on the branch, so it has to be written.
4. Remove the one redundant `seed_damage_levels()` call the branch adds.

Size: 43 files.

## #5681 Every test builds its check result with make_check_result

- On main: `recordable_check_double` and `make_check_double_recordable` are still in `src/world/checks/test_helpers.py:34` and `:49`, used by 15 other files. About 41 test files still fake a result on one line, and there are more that set the fields line by line. `make_check_result` (`:62`) has not gained the new values. The README does not state the rule.
- **Branch** `origin/chore-5681-cleanup-every-test-builds-its-check-resu`: 2 commits, 191 files, +915 and -2,291 lines. Both old helpers are gone, `make_check_result` takes `total_points` and `effective_roll` and refuses an outcome at another level, and the README has the rule. It covers all four steps of the issue.
- Trial merge: 21 conflicts. In 8 of them main has deleted the test file, so the answer is to delete it. The other 13 are small edits. After the merge no file uses the old helpers.
- **Continue the branch, soon.** Every new test pull request makes the merge harder.

Tasks: merge main; settle the 21 files; search again for fakes, because main gained tests since; list in the pull request each fake that stays and why; full CI. Size: about 185 files with small edits. That is over the 50-file limit of ADR-5804, so either the owner allows it or it goes in by folder, with the two helpers deleted in the last part.

## #5682 Shared frontend builders for combat, scenes, checks, actions and accounts

- On main: `frontend/src/test/utils/` has only `playerActionFixtures.ts`. For example, 9 test files still have a private builder for `Interaction` and 7 for `EncounterDetail`. Six browser specs in `frontend/e2e/` have their own `NYX` constant.
- **Branch** `origin/chore-5682-test-cleanup-one-shared-builder-per-serv`: 4 commits, 123 files, +2,246 and -5,181 lines. It adds `accountFixtures`, `checkFixtures`, `encounterFixtures`, `interactionFixtures` and `sceneFixtures`, moves the tests over, and changes both documents. It looks finished as of 24 December.
- Trial merge: 20 conflicts, 9 of them in the combat tests. After the merge about three combat files still have private builders, because main wrote new ones.
- **Continue the branch.** The builders are the hard part and are right. For each conflicted file, take main's version and apply the builder again, so no newer test is lost.

Tasks: merge main; settle the 20 files; type check the builders against today's generated types; move the private builders that main added; compare test names and counts before and after, which is the proof the issue asks for. I did not run the frontend tests. Size: about 125 files, over the limit of ADR-5804. A split by object works: accounts and checks, then scenes, then combat.

## #5684 INDEX.md becomes a short index

- On main: `docs/systems/INDEX.md` has 13,208 lines. It had 12,898 when the issue was written, and about 200 commits touched it since the branches began. The root `CLAUDE.md:286-288` still tells agents to update it for every model and endpoint. Combat, vitals, missions, buildings, GM, NPC services, journals, relationships, tidings, currency and agriculture have no document of their own.
- **Three branches**, none of which shortens `INDEX.md` by a line. They only move facts out into the system documents, step 2 of the issue:
  - `origin/chore-5684-documentation-cleanup-index-md-becomes-a`: 16 commits, 16 files. New `combat.md`, `gm.md` and `npc-services.md`; changes in magic, covenants and houses. 3 conflicts.
  - `origin/chore-5684-docs-b`: 19 commits, 23 files. New `vitals.md`, `currency.md`, `agriculture.md`, `journals.md`, `relationships.md`, `tidings.md` and `buildings.md`; the last one is marked WIP. 4 conflicts.
  - `origin/chore-5684-docs-c`: 5 commits, 7 files. New `evennia-extensions.md`; changes in mechanics, worship and flows. No conflicts.
- **Continue them, but check the facts again.** Many of the described rules changed on 24 to 26 December.

Tasks:

1. Merge the three branches into one, then main. Settle 7 files: `combat-resolution-loop.md`, `covenants.md`, `magic.md`, `action_points.md`, `items.md`, `scenes.md`, `trade.md`.
2. For each new or changed document, compare it with what main changed in the matching `INDEX.md` section since `dfb1e91b7`, and with the code. Finish `buildings.md`.
3. Write `missions.md`, which no branch has. Go through the 109 headings of `INDEX.md` and check that each has a home.
4. Cut `INDEX.md` to one or two lines and a link for each system.
5. Repoint the references. 52 files name `systems/INDEX.md`.
6. Last commit, alone: the sentence in the root `CLAUDE.md`.

Size: about 45 documents, and far over 10,000 changed lines because of what leaves `INDEX.md`. Steps 1 to 3 can go in first, by system. Cutting a section as soon as its document is in keeps the two from drifting apart again.

## #5691 One function for every way a character is hurt

- On main: there is no `deal_harm`, no `Harm` and no `src/world/vitals/harm/`. All ten places still make the two calls themselves: `battles/resolution.py:1347`, `battles/services.py:507`, `combat/services/damage/damage.py:459` with `combat/services/npc/npc_action.py:277`, `combat/services/sent_flying/sent_flying.py:197`, `magic/services/effect_handlers.py:598`, `vitals/services.py:2634`, `fatigue/services.py:689`, `areas/positioning/plummet.py:273`, `mechanics/effect_handlers.py:574` and `:623` (all under `src/world/`).
- **Branch** `origin/refactor-5691-cleanup-one-function-for-every-way-a-cha`: one commit marked WIP, 115 files, +1,879 and -1,841 lines. It holds the first of the two pull requests: the package `harm/`, all ten places moved, both promised tests (every kind of harm meets a rule; a landing softened to nothing rolls no death check), and the documents.
- Trial merge: 4 conflicts, all small. In `src/world/vitals/services.py` they are two import blocks. The code that the branch moved into `harm/injuries.py` did not change on main in a way git could not merge. After the merge one new test on main still calls the old function: `src/integration_tests/test_a_fight_goes_on_journeys.py:2753`.
- **Continue the branch.** The design is still right on today's main.

Tasks:

1. Merge main and settle the 4 files. Change the one new test.
2. Read `harm/injuries.py` line by line against today's `process_damage_consequences` (`src/world/vitals/services.py:1121`). This code decides who dies, so do not rely on git alone.
3. If #5676 goes in first, carry its rounding fix along. Both change `vitals/services.py`.
4. Full CI. The journeys must pass with nothing they expect changed. I did not run them.
5. Second pull request, on top of the first, not begun: poison each round, traps, vehicles that break up, and harm that waits so that somebody can step in pass the same `Harm` on, instead of passing the cause beside it.

Size: 115 files for the first, over the 50-file limit of ADR-5804. About 57 of them are tests. The owner would have to allow it, because the two old functions cannot stay beside the new one for long.

## #5698 Shared frontend builders for magic, items and stories

- On main: none of the builders. For example, 10 test files have a private builder for `Thread` and 8 each for `ItemInstance` and `GMTable`.
- **Branch** `origin/chore-5698-test-cleanup-shared-builders-for-magic-i`: 2 commits, 123 files, +2,114 and -3,428 lines, the last one WIP. It adds 12 builder files, from `threadFixtures.ts` to `worldBuilderFixtures.ts`.
- Trial merge: only 4 conflicts, in the ritual and table tests.
- **Continue the branch.** It is the easiest of the large ones to bring in.

Tasks: merge main and settle the 4 files; finish the move, because some test files still define their own builder or a thin wrapper around the shared one (search for functions that return `Thread`, `ItemInstance`, `GMTable`, `WorldBuilderRoom`, `VisibleOffer` or `RitualWithSchema`); add the list to `frontend/src/test/utils/README.md`, which the branch has not changed for this; type check; compare test names and counts. I did not run the tests. Size: about 125 files, over the limit of ADR-5804, and easy to split by object.

# OWNER'S WORK

## #2892 WeaponClass grid

- For a person: create the classes that are wanted, and set the class on each weapon template.
- New since the issue was written: the admin page "Create the missing default rows" has a group "Weapon classes" with eight rows: the three known ones, and Light blade, Great weapon, Polearm, Crossbow and Throwing blade (`src/world/seeds/default_rows/named_rows.py:382-391`). The numbers of the five new ones are marked "proposed". It does not set the class on any weapon.
- The repository cannot show whether the button was pressed. No code is left.

## #4065 Epic: Arx 1 translation pipeline

- The three children #4066, #4067 and #4068 are closed. Their comments say that the results are in the private content repository, which I cannot see from here.
- "Done when" also asks for one character pilot and one GM-rulings pilot. The character pilot #4070 is open. The rulings pilot #4075 was closed as not planned.
- For the owner: run or drop the character pilot, then close the epic. No code is left here.

## #4138 Content for charmed enemies, Soulfray stages and languages

For a person: press the button for the groups below, then check and tune the rows. All of the code is there. The button page did not exist when this list was written, and it now covers most of the list:

| Item | What the button does | Where |
|---|---|---|
| 1a, 1c, 1d | Group "Holds" gives Charmed and Calm the break check Persuasion, if it is empty | `src/world/seeds/default_rows/magic_rows.py:369-382` |
| 1f | The same group makes the Settle action | `magic_rows.py:383-399` |
| 2b | "Soulfray stage pools" makes a pool for each of the five stages | `condition_rows.py:587-645` |
| 2d | "Audere Majora thresholds" makes levels 5, 10, 15 and 20 | `magic_rows.py:403-428` |
| 3a, 3b | "Languages" makes the category and one target for each language | `play_rows.py:262-276` |

Still by hand:

- **2c, one stage that can kill.** The button's pools never kill (`condition_rows.py:588`).
- 3c, the condition that grants a language.
- 1g, how long each charm lasts.
- The optional items 1b, 1e, 3d, 3e and 3f.
- The names and texts that the button writes as PLACEHOLDER.

The Required content rows named in the issue exist (`src/web/admin/tuning/required_content.py:4321-4377`, `:5267`, `:5465`, `:5476`, `:6341`).

## #4389 Factory leftovers in production

For a person: press the group "Factory leftovers", then write the texts and delete the junk rows. That group (`src/world/seeds/default_rows/corrections.py:241-318`) covers:

- **Section 1, all five items:** the five conditions last until cured, the stage timers are cleared, and the Oathbound buffs move to "Buff" and are no longer negative.
- **Section 3, half of one item:** "PropertyCategory0" is renamed to "Condition Effect".
- **Section 4, the first item:** the 11 conditions move to their real categories, and "Cooldown" is made.

A row that no longer holds the listed old value is left alone. Still by hand:

- Section 2: every text.
- Section 3: the four descriptions.
- Section 4: deleting the 13 test templates, the 12 "Corruption Twist" templates and the empty categories. The button never deletes.
- Section 5: when each system starts.

I cannot see from here whether the button was pressed. No code is left.

## #4499 Check-type cleanup

What the owner has to do: decide which rows go, and which of Lockpick and Lockpicking stays. But the list is partly out of date:

| Row | Today on main |
|---|---|
| Melee Attack, Ranged Attack | **Used.** A Strike rolls them by name: `src/world/combat/constants.py:193-194`, since #4869 on 1 November. Do not delete. |
| Physical Defense | **Used by the default rows.** Three conditions lower it: `src/world/seeds/default_rows/condition_rows.py:106`, `:176`, `:204`, `:206` |
| Insight | **Used by the default rows** as the check that reads a standoff: `src/world/seeds/default_rows/system_rows.py:225` |
| Initiative, Magic Attack, Magic Defense, Magic Control, Acrobatics | Still named nowhere in the code. |
| Anima Restoration | Still named only by its seed: `src/world/magic/seeds_checks.py:53`, `:66`, `:100` |
| Mental | Still made without traits: `src/world/dreams/conditions.py:102` and `:171`. "Concentration" is now used elsewhere as the focus check: `pressure_rows.py:261` |
| Lockpick, Lockpicking | Still two: `src/world/checks/constants.py:339`, and `src/actions/definitions/doors.py:370` with `src/world/seeds/investigation_checks.py:35` |

Code left, once the owner has decided. No branch exists.

1. Merge the lock checks. The issue suggests keeping Lockpick: `doors.py:370` reads `SECURITY_CHECK_TYPE_NAMES[SecurityCheckKind.LOCKPICK]`, and `investigation_checks.py` stops making the other one. Show that picking a lock still works with a journey. 3 or 4 files. The row on production is changed only after the deploy, or lockpicking says it "isn't available right now".
2. Give Mental its traits, or point the two dream conditions at Concentration in `src/world/dreams/conditions.py`. 1 or 2 files.
3. If Anima Restoration goes, take it out of `seeds_checks.py` and its test. 2 files.

## #4563 Tradition techniques on Paths

- For a person: choose the Paths for each Tradition technique in the Path Gift Grant form.
- The dashboard row the issue names exists: `src/web/admin/tuning/required_content.py:5220`. The button group "Path grants" can make some of the grants themselves (`src/world/seeds/default_rows/magic_rows.py:244-250`), but it does not choose techniques.
- No code is left, unless staff ask for the "Paths" box on the technique page that the issue offers.

# NEEDS DESIGN

## #4437 Follower pacts

- **Open question:** how does a named follower come to hold a cause against his master, and what does the last stage look like in play? The issue says this must be "agreed with #4121's design". #4121 is closed. Causes exist for creatures in a fight, and a player can choose one for their own character (`src/world/standoffs/models.py:947`), but a named NPC cannot hold one toward one person.
- Also open: how much affection a period asks for, and what the follower owes in return.
- Nothing of it is built. A pact still needs a being (`src/world/pacts/models.py:97`), a commitment can only be owed by the holder (`clean()` of `PactOfferCommitment`), the commitment kinds are favor and custom (`src/world/pacts/constants.py:14-15`), and an asset has no turned status (`src/world/assets/constants.py:49-52`). The code comments leave room for it on purpose.

## #4438 Spirit companions

- **Open question:** which gift lets a character bind a ghost, and what do they roll or pay?
- Also open: how strongly the dead person's regard counts, and what help a spirit gives outside a fight.
- Nothing of it is built. `SPIRIT` is a reserved word with no behavior (`src/world/companions/constants.py:12-21`), and `Companion` has no link to a dead person (`src/world/companions/models.py:238-288`).

## #4440 Pact commitments that trigger on their own

- **Open question:** which triggers, situations and new commitment kinds does the game want first? The issue gives examples and no list.
- Nothing of it is built. A condition's triggers are installed for the whole condition, and the admin offers no stage for them (`src/world/conditions/models.py:571`, `admin.py:436`), although a trigger can already hold one (`src/flows/models/triggers.py:124`).
- One change since the issue was written: a situational perk no longer needs a covenant role (`src/world/covenants/models.py`, `covenant_role`, may be empty for a thread perk). A second source of perks therefore already exists as a pattern to follow.

## #5428 How hard it is to ask an NPC for something

- **Open question:** what tells the game how much a character minds a request: the act, their interests, the relationship, or a number written on the request?
- The issue lists four more open points and says that a session with the maintainer comes first. The code still works as described there: affection and conflict give a word, and the word is read at the target's level (`src/world/scenes/social_difficulty.py:102-221`).
- It has the label status:in-progress, but no branch and no comment show any work. The label could go.

## #5841 A mission's fight can go on when a player drops out

- **Open question:** what does an absent character do in the fight, and with which of their magic?
- The owner put it on hold on 25 December for exactly this reason. Nothing of it is in main: there is no "Go on without them" on the web or in the server code, and `_nobody_left_to_wait_for` still waits for a fighter who is away (`src/world/combat/services/encounter/readiness.py:176-179`).
- The duel, which the issue leaves out, was handled separately in #5852.
- It too has the label status:in-progress while on hold.

---

I was given 25 issues and judged 25.
