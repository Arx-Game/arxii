# Issue audit, older half, part two: #2377 to #4565

Judged against `origin/main` at `07645a65` (26 December 2026). Read-only. No tests were run.
Paths start at `src/` unless they begin with `docs/`, `infra/`, `frontend/`, `tools/` or `.`.
No remote branch carries any of these 43 issue numbers, so there is no unfinished branch to continue.

**Totals:** DONE 0, OUT OF DATE 0, PARTLY 3, NOT STARTED 2, OWNER'S WORK 10, NEEDS DESIGN 28.

## Table

| # | Short title | Verdict | Why in one line |
|---|---|---|---|
| 2377 | Achievements backlog | OWNER'S WORK | Names, flavor and rewards are to be written; a living list |
| 2829 | Paths for stages 2 to 6 | OWNER'S WORK | The one code fix is in; the rest is authoring |
| 2831 | Author achievements in admin | OWNER'S WORK | The admin forms exist |
| 2844 | Placeholder tuning constants | NOT STARTED | The constants are still Python |
| 2986 | Gossip and rumor authoring | NEEDS DESIGN | Spec is written but not approved |
| 2998 | Gathering materials | NEEDS DESIGN | No personal gathering loop, and its rules are open |
| 3000 | Ship crew and cargo | NEEDS DESIGN | Still two numbers |
| 3064 | Player picks conversion target | NEEDS DESIGN | Fall/Redemption still reads the authored table |
| 3158 | How we take money | OWNER'S WORK | A business decision |
| 3321 | Rehearse migrations on stage box | PARTLY | Pre-migrate dump is in; the rehearsal is not |
| 3436 | Builder trigger surface | NEEDS DESIGN | No draft or approval state |
| 3536 | Player build permits | NEEDS DESIGN | Vendor and pricing rules open |
| 3537 | Public world map | NEEDS DESIGN | Visibility rule open |
| 3618 | Rackets | NEEDS DESIGN | Model and contest rules open |
| 3619 | Mysteries | NEEDS DESIGN | No Mystery model; spec questions open |
| 3620 | Family open positions | NEEDS DESIGN | Who owns a family is open |
| 3638 | Feast days and holidays | NEEDS DESIGN | What a day does is open |
| 3658 | Parallel Postgres test failures | NOT STARTED | No diagnosis; worker count ignores the cgroup |
| 3770 | Automated contests | NEEDS DESIGN | Duels exist; other formats unscoped |
| 3903 | Rumor on the sheet | NEEDS DESIGN | `rumor={null}` still hardcoded |
| 3982 | Barony regiments and levies | NEEDS DESIGN | No levy; sizing rules open |
| 3984 | House trait shapes | NEEDS DESIGN | Three shapes built, the rest need a ruling |
| 3985 | Secret Identity, Hidden Heir | NEEDS DESIGN | No distinction gate; variants open |
| 4025 | Callings in character creation | NEEDS DESIGN | Brief only |
| 4069 | Epic: Arx 1 characters | OWNER'S WORK | Private dossiers and human authoring |
| 4070 | Three-character pilot | OWNER'S WORK | Private work |
| 4072 | Background hooks table | OWNER'S WORK | Waits on the private dossiers and a review |
| 4082 | Crown vote page | NEEDS DESIGN | No page; layout open |
| 4113 | Share private sheet parts | NEEDS DESIGN | No grant model |
| 4119 | Web moderation | OWNER'S WORK | Only "should staff have a page" is left |
| 4243 | Org ledger | NEEDS DESIGN | Several ledger lines undecided |
| 4340 | Past lives in fragments | NEEDS DESIGN | Built on parts that were dropped or not built |
| 4342 | Rite outcomes | NEEDS DESIGN | Spec needs an owner example |
| 4344 | Token items | NEEDS DESIGN | Spec needs an owner example |
| 4345 | Group pledges | NEEDS DESIGN | Spec needs an owner example |
| 4357 | Three room fields | OWNER'S WORK | One developer's ruling |
| 4364 | Codex links in creation | NEEDS DESIGN | Link fix is in; what is readable is open |
| 4399 | Uncontrolled abilities | NEEDS DESIGN | Nothing built |
| 4400 | Staff record for creation | NEEDS DESIGN | Waits on the creation rework |
| 4506 | TLS trust rollout | OWNER'S WORK | Only evidence from running hosts is left |
| 4529 | Secrets surfaces | PARTLY | Sheet sections exist; notes and index do not |
| 4536 | "Unbound" and sponsorship | NEEDS DESIGN | "Patron" is not defined |
| 4565 | Gift and vow workbench | PARTLY | Vow effects and vow page built; workbench, board and player side not |

---

## PARTLY

### #3321 Rehearse migrations against a prod copy

In main:
- A dump is taken before every migrate that has work (`infra/ansible/roles/app_deploy/tasks/main.yml:312` to the migrate task at `:497`).
- `just prod-migration-check` exists (`justfile:447`).

Not in main:
- The stage-box rehearsal: restore the newest prod dump, migrate with per-migration timing, tear down, and block the deploy on failure. `infra/scripts/rehearse.sh` and `restore-rehearsal.sh` are still separate.
- `migrate --plan` in the deploy output (no hit under `infra/ansible`).

Tasks:
1. Join the two scripts into one rehearsal that reports wall-clock time per migration (about 2 to 4 files). Prove with a migration that fails on existing rows. **Waits** for three owner decisions: may player data sit on a stage box, does the gate block or advise, which deploys are gated. The owner also ruled it is for after alpha.
2. Print `migrate --plan` before the migrate task (1 file). Buildable now, but the same ruling says nothing is built now.

### #4529 Secrets surfaces

In main:
- Player Secrets section and staff panel on the sheet (`frontend/src/secrets/components/SecretsTab.tsx`, `StaffSecretsPanel.tsx`).
- Persona and story links from #4528 (`world/secrets/models.py`, `about_persona` and `story`, about lines 190 to 212), and the serializer returns their names (`world/secrets/serializers.py`, `AuthoredSecretSerializer`).
- Item anchors with `related_name="secrets_about"` (`world/secrets/models.py:235`, `:247`).
- Who-knows rows as a Django admin inline (`world/secrets/admin.py:18`).

Tasks (the issue asks for a demo before the technical spec):
1. **Notes.** No `SecretNote` exists. Add an append-only model (secret, author account, body, created_at), never player-visible, with a schema-only migration. Staff can add and list. The story's GM notes view also shows notes of secrets whose `story` is that story. Prove with an API journey: staff adds, staff reads on both, a player gets 403 or nothing. About 6 to 8 files.
2. **Panel.** `StaffSecretsPanel.tsx` shows no knowers, layers, found dates, anchors, subject-aware flag or notes. Add them from `SecretKnowledge` and task 1. About 4 to 6 files.
3. **Index.** `AuthoredSecretViewSet.list` refuses without `subject` (`world/secrets/views.py:125-139`). Add a staff-only cross-character list with filters for category, level, provenance, subject, item template, item instance, persona, story and "same link as this secret". Add `/staff/secrets`; a row opens the subject's sheet. An item's staff view lists `secrets_about`. Prove: two characters with secrets on one ring both come back from one filter. About 8 to 10 files.

### #4565 Gift and vow workbench

In main:
- Vow added-effect rows and cast wiring (#4573): `world/covenants/added_effects.py`, used at `world/scenes/cast_services.py:878` and `world/combat/services/techniques/technique_resolver.py:1674`.
- Vow page (`web/admin/urls.py:297-299`) and the display helper meant for this issue (`world/covenants/added_effects.py:270`).

Tasks:
1. **Ally target on applied conditions.** `AppliedConditionRow` (`frontend/src/magic/components/TechniquePayloadEditors.tsx:66`) and `_AppliedConditionSpecSerializer` (`world/magic/serializers.py:4043`) have no `target_kind`; the model does (`world/magic/models/techniques.py:1169`). Add it to both and to the spec dataclass. Prove by authoring a technique that conditions an ally and casting it. About 3 to 5 files.
2. **Name the vow on power lines.** `_power_term_label` still builds labels from function names (`world/magic/services/techniques.py:358`), so `vow_situational_power_term` reads "vow situational power". Carry the engaged vow's name. About 2 to 3 files.
3. **Spellbook vow section and cast picker badge.** No web code reads vow effects for a player. Show each added effect's authored text on the technique card, greyed when the vow is not engaged; badge changed techniques in the picker. About 6 to 8 files.
4. **Gift workbench.** No page exists. Build it as the demo shows, with a reworked mark on `Technique` set by saving there. Readiness must then use that mark, the Required content dashboard links move to it, and the bulk cast-template action goes. About 15 to 20 files; a likely slice of its own.
5. **Vow board.** No page exists. Grid of vow by technique function, unbacked boosts flagged, perks and resonance coverage, cast power compared at a chosen thread level. About 6 to 10 files.

---

## NOT STARTED

### #2844 Placeholder tuning constants

The admin rows moved to #5341. What is left is still Python:
- `world/tasking/spy_payouts.py:26-30` (report days, coin bands; the `RESIDUE_TRAIL_DIFFICULTY` the issue lists no longer exists).
- `world/societies/houses/constants.py:44-59` (covert window, opportunity lifetime, ambient spawn percents, boons).
- `world/societies/proclamations.py:31-32` (`_SUPPORT_PCT`, `_PROVOKE_PCT`).

Task: move these into staff-editable rows (no JSON; a small config row for the scalars, rows per band or success level for the tables), with admin. Seed today's values with a data migration separate from the schema one. Prove that editing a row changes the payout, spawn chance or reception. About 8 to 12 files. **Buildable now.** Choosing the final numbers stays with the owner.

### #3658 Parallel Postgres test failures

The worker count reads `MemAvailable` from `/proc/meminfo` (`cli/arx.py:33-41`). It does not read the cgroup's `memory.max` or `memory.current`. No diagnosis is recorded in the issue.

Tasks:
1. **Buildable now:** cap workers by cgroup headroom when those files exist (1 to 2 files). Prove with a test that fakes both files.
2. **Waits** for failure output from the two machines. Then run with `--parallel 2` and check the template-clone path and `max_locks_per_transaction`.

---

## OWNER'S WORK

- **#2377.** Owner writes name, flavor and rewards for each candidate. Code left: a firing condition for each. The issue's blocker on the framing candidate is gone: execution exists (`world/justice/sentences.py:466`, #2378 closed) and frame jobs exist (`world/justice/models.py:316`). Neither the frame candidate nor the sun candidate has a firing condition. The sun reading exists (`world/species/sun_exposure.py:52`). The owner said on 4 September that no action is wanted yet.
- **#2829.** Owner authors stage 2 to 6 paths, parents, techniques and gift pools. The code fix is done: `style`, `action_category` and `icon_name` are on the form (`world/classes/admin.py:160-165`).
- **#2831.** Owner adds reward definitions, achievements and rewards in admin (`world/achievements/admin.py:38`, `:55`, `:62`). No code left. The older fixture text in the issue is replaced by its own "Where to author" section.
- **#3158.** Owner picks a payment route when real money is first taken, after the LLC. No payment code exists, which is expected. Two small leftovers: amend #2236's donations line, and write down the closed-loop currency rule (no mention of "closed loop" in `docs/adr` or `docs/systems`; 1 file, buildable now).
- **#4069.** Owner-led dossiers and authoring in the private content repo. Its tooling dependencies #4066, #4067 and #4068 are closed. No code of its own.
- **#4070.** Owner picks three characters and runs both tracks. Any code gaps become new issues.
- **#4072.** Owner-reviewed ruling table drawn from the private dossiers. The partial homes its status section names exist (for example `DistinctionItemGrant`, `world/items/models.py:3508`). No code asked.
- **#4119.** Owner decides whether staff get a moderation page as well as typed commands. Questions 1 to 4 are in main: ban list checks at web requests (`web/banned_account.py:28-38`) and the game socket (`server/conf/sessionhandler.py:50`, `:100`), and the client no longer reconnects after boot (`frontend/src/hooks/types.ts:102-115`). If yes, a page is new work.
- **#4357.** The combat and positioning owner rules retarget or keep for three fields (`world/combat/models.py:133`, `:5229`; `world/areas/positioning/models.py:272`). Code left afterwards: three `AlterField`s or three reasoned `noqa`s, plus adding the files to the `objectdb-param` hook. About 5 to 15 files.
- **#4506.** Someone with the devcontainer and production access applies the merged mitigation and records what each check showed (`docs/operations/tls-trust.md:258-260`). Pins are in main (`mise.toml:8`, `:11`; `.github/workflows/ci.yml:119`). No code left.

---

## NEEDS DESIGN

Each entry gives the open question, then what main already has.

- **#2986.** Do the owner's proposed decisions stand (one rumor verb or two, where the `Rumor` model lives, shared or copied heat code)? No `Rumor` model; `world/tidings/` has no `models.py`; the mission RUMOR sink still raises (`world/missions/integrations/rumor_stub.py`). Settle together with #3903.
- **#2998.** Which materials are gathered where, with which skills? No forage, mine, log or skin action. Two nearby loops exist: Primum harvest (`actions/definitions/primum.py:97`, one magic substance) and domain material production (`world/items/materials_production.py:57`).
- **#3000.** How do named crew and a cargo hold behave (hiring, loss, piracy, spoilage)? Capacities are still integers (`world/ships/models.py:51-96`).
- **#3064.** Does a player's choice replace the authored table for Fall and Redemption, and what gates it? `convert_resonance` still reads `ResonanceConversion` (`world/magic/services/conversion.py:91-110`, `:260`). The single-resonance primitive already takes a target (`:114`), used by the settling rite.
- **#3436.** What holds draft, pending and approved state, and who approves? Flow writes are still staff-only (`flows/views.py:72-82`).
- **#3536.** Where is the permit sold, and what does "cost ceiling" cap? `AreaBuildGrant` exists (`world/gm/models.py:137`) and nothing outside tests and admin creates one. The `PERMIT` offer kind is for building permits, a different thing.
- **#3537.** What counts as publicly known, and is the map pre-login? Only the `warrant` lens exists (`frontend/src/world-builder/atlas/AtlasPage.tsx:86-90`).
- **#3618.** Is a racket a holding kind or its own model, and how do families contest it? No racket model, no organization-to-crime link, no extortion, blackmail, gambling or murder-for-hire crime kinds.
- **#3619.** How is a Mystery modelled, and is progress derived from codex learning? No `Mystery` model and no held-clue gate. Since filing, research projects do resolve (`world/clues/research.py:123`) and `find_clue` is the one entry point (`world/clues/services.py:43`). Still true: `research_value` is read by nothing, no RESEARCH contribution method is seeded, the setback sweep is not scheduled (`research.py:105`), and `docs/systems/codex.md:35-36` names two models that are gone (a small doc fix, buildable now).
- **#3620.** Who speaks for a family? `Family` has no owner or steward field. Staff-made `Vacancy` rows exist (`world/societies/models.py:986`).
- **#3638.** What does a feast day or realm holiday do in play? `WorshipFeastDay` exists and pays rites double. No realm link, and no tiding or event reads either feast model.
- **#3770.** Which formats come first, and how do they resolve? Player duels exist (`world/combat/models.py:5175`, `DuelChallenge`). No race, tournament or gladiatorial model.
- **#3903.** What may a stranger hear, in whose words, and does it fade? `rumor={null}` at `frontend/src/roster/pages/CharacterSheetPage.tsx:183`.
- **#3982.** How is a barony regiment sized, and how does a social roll set a vassal's share? No unit is tied to a domain, `garrison_term` is still a seam (`world/societies/houses/services.py:1114`), and there is no levy call.
- **#3984.** Typed columns on one trait row, or four small models? Built: temple and totem (`world/societies/houses/models.py:1892`), patron and Founding Day. Not built: Progenitor link, house tradition, Luxen Order pick, geas.
- **#3985.** What do the variants mint, and does `Vacancy` gain a distinction gate? `Vacancy` gates on upbringings only (`world/societies/models.py:1058`).
- **#4025.** The brief's seven questions. No calling model; `vocation` is still free text (`world/character_sheets/models.py:672`); the development-rate modifier is still a stub (`world/progression/services/awards.py:89`).
- **#4082.** Where does the page live and what does a voter see? No web page calls the crown API. Mechanics rulings are already recorded.
- **#4113.** Is the reader an account or a character, and how fine is a grant? No grant model; only the unwired tiers.
- **#4243.** Upkeep for soldiers and household, goods or coin, tariffs, and the crime ledger. A member-gated books API and page exist (`world/currency/views.py`, `frontend/src/org_books/`). One line of the issue's table is stale: holdings can produce material that pools, is collected and auto-sells (`world/items/materials_models.py:60-147`, `world/currency/services.py:956`). No per-barony view.
- **#4340.** How are fragments carried now that `Answer.mystery` and the closing rite were dropped and #3619 is not built? The spec also waits for an owner-supplied example. `Answer` belongs to a being only (`world/worship/models.py:2095`); no past-life builder. Since filing, `find_clue` is in and #4397 added GM-visible hooks (`world/secrets/services.py:154`); read that before the spec.
- **#4342.** How does `Answer` take a ritual owner, and what does each rite leave? Waits for the owner's example. Still true: consumed components are popped before dispatch (`actions/definitions/ritual.py:105`), `Answer` has no ritual owner, and the room description renders no condition line (`flows/object_states/room_state.py`, `get_display_desc`).
- **#4344.** The spec and the owner's example. Its gaps are all still real: no grant-item or grant-clue effect (`world/checks/constants.py:55-89`), no weekly limit in `world/items/services/usage.py`, clue triggers keyed to the template. The direction is concrete enough to build soon after approval.
- **#4345.** Which fragment keys, and is the role key dropped? Waits for the owner's example. No `AnswerFragment` model.
- **#4364.** Which grants can a player read inside creation, and what happens to `is_perspective`? Item 4, "link only when readable", is in main (#5719: `world/codex/views.py:136`, `world/character_creation/serializers.py:318-320`). `is_perspective` is unchanged (`world/codex/models.py:683`, `:836`).
- **#4399.** How is an ability held, triggered and later mastered? Nothing named uncontrolled or involuntary exists. The berserk compulsion is the nearest shape.
- **#4400.** One record per beginning, or the library as the record? The separate admin builders are still what exists (`web/admin/urls.py:248-265`). Waits on the creation rework; I did not settle whether that has landed.
- **#4536.** What is a "patron"? Also the final wording. Still in main: the Unbound row and drawback (`world/seeds/character_creation.py:906`), the surcharge (`world/magic/services/gift_acquisition.py:272`), and the entrance Hare tied to self-taught (`world/character_creation/magic_writer.py:497`). The premise has moved: #4457 and #5326 now require a teacher for magic skills, and that rule reads no tradition state (`world/magic/services/tradition_teaching.py`). Re-check the three training levels against it.

---

Given 43 issues (#2377 to #4565). Judged 43.
