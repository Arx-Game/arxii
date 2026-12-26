# Issue audit, newer half of part two: #4647 to #5725

Judged against `origin/main` at `07645a65` (26 December 2026). Nothing was changed. No tests were run.
The clone is shallow, so old history was not searched. Production and Sentry were not opened, so no
authored row could be checked. "The field is there" means the code can take the value, not that
staff have or have not entered it.

**Totals: DONE 0, OUT OF DATE 1, PARTLY 2, NOT STARTED 2, OWNER'S WORK 19, NEEDS DESIGN 19.**

## Table

| # | Short title | Verdict | Why |
|---|---|---|---|
| 4647 | Alpha authoring walkthrough | OWNER'S WORK | 38 boxes open, all authoring and rehearsal on production |
| 4760 | Modifier lanes still off levels | NEEDS DESIGN | No baselines ruled for the remaining lanes |
| 4779 | Staff notes on the character sheet | NEEDS DESIGN | Three questions open, no staff section on the sheet |
| 5034 | Red-team before launch | PARTLY | Some application review fixes landed, the six boxes are open |
| 5070 | Founding and exploration | NEEDS DESIGN | Unbuilt, eight calls open |
| 5103 | Family added after creation | NEEDS DESIGN | No player path, four points open |
| 5179 | Author Sineating, Mire, impulses | OWNER'S WORK | Admin values; two sub-items are obsolete |
| 5227 | What the beta reset wipes | NEEDS DESIGN | Unanswered, nothing built |
| 5229 | Author worship outcome rows | OWNER'S WORK | Code is in, rows are staff's |
| 5233 | Author worn-item conditions | OWNER'S WORK | Code is in |
| 5236 | Author reactive narration lines | OWNER'S WORK | Code is in |
| 5238 | Author charged-room band words | OUT OF DATE | #3771 replaced the fields it asks staff to fill |
| 5249 | Academy instruction bonus | OWNER'S WORK | Field is in |
| 5250 | Clock jumps and domains | NEEDS DESIGN | Pause and speed are fixed; the jump choice is open |
| 5309 | Author affinity skills and awards | OWNER'S WORK | Code is in |
| 5318 | Colour what only the player sees | NEEDS DESIGN | Needs a demo first |
| 5333 | Author marked-act content | OWNER'S WORK | Code is in |
| 5334 | Author Tradition teaching | OWNER'S WORK | Code is in |
| 5341 | Running list of production content | OWNER'S WORK | Some boxes are stale, see below |
| 5351 | Author Abyssal places | OWNER'S WORK | Code is in |
| 5355 | Author Abyss burn and edges | OWNER'S WORK | Code is in |
| 5356 | Magic tutorial and help entries | NOT STARTED | Only plan and draft branches exist |
| 5384 | Subpaths | NEEDS DESIGN | Five points open |
| 5385 | Where a technique's skill is stored | NEEDS DESIGN | No column, no ruling |
| 5386 | Magic roll beside other rolls | NEEDS DESIGN | Built behaviour unchanged, question open |
| 5402 | Author thread perks | OWNER'S WORK | Code is in |
| 5409 | Pace of relationships and threads | NEEDS DESIGN | A review by two people |
| 5410 | PostgreSQL restart window | OWNER'S WORK | Operator picks the policy, then a small Ansible change |
| 5411 | Cheer a character up | NEEDS DESIGN | Unbuilt |
| 5418 | Author level totals on a curve | OWNER'S WORK | Admin rows only |
| 5427 | Addiction and withdrawal | NEEDS DESIGN | Unbuilt, several numbers open |
| 5430 | Boon asks | NEEDS DESIGN | Unbuilt |
| 5435 | Set level settings after #5405 | OWNER'S WORK | Fields are in |
| 5440 | Write how characters look | OWNER'S WORK | Code is in |
| 5577 | Record slow web requests | NOT STARTED | Waits on TehomCD's four choices |
| 5620 | Which commands list choices | NEEDS DESIGN | Only the feel word does |
| 5621 | Cosmetics in play | NEEDS DESIGN | Design conversation not held |
| 5627 | Remove AI tells from the web client | PARTLY | Three areas and fonts done; almanach, staff pages, leftovers remain |
| 5641 | Identify before curing | NEEDS DESIGN | Four questions; Treat list still shows hidden names |
| 5645 | Author the anima ritual teacher | OWNER'S WORK | Code is in, a placeholder teacher may already be placed |
| 5658 | Sentry digest | OWNER'S WORK | Needs Sentry access |
| 5666 | Sacrifice a character | NEEDS DESIGN | Five points open |
| 5725 | Quality of trial evidence | NEEDS DESIGN | Seven points open |

---

## DONE

None.

## OUT OF DATE

### #5238 Charged-room band words, arrival hindrances, match power cap

The issue asks staff to set match power and corruption per round on each charge step, a match power
cap, and an arrival hindrance tier for each **opposed** pairing. None of that can be entered now.

- `ResonanceChargeStep` (`src/world/magic/models/resonance_environment.py:526`) has a resist
  difficulty, a kindled strength, an added share and two harm numbers. It has no match power and no
  corruption per round.
- `ResonanceEnvironmentConfig` (same file, line 289) has no match power cap.
- `ResonanceAlignmentBoonTier` (line 651) refuses any pairing that is not ALIGNED (line 701).
- What replaced it, `docs/adr/adr-3771-b-a-place-tests-casts-by-a-staged-condition-kept-for-the-scene.md`:
  an affinity pairing "names an ordinary two-stage condition and the Fortified condition", and "We
  rejected harming or corrupting a character for each round spent in the place".

The staff work that is still real (step names, starting charges, place conditions) is in #5351.
One small item is not in #5351: charging the rooms that should read as magical (item 6 here). Move
that line to #5341 before closing.

## PARTLY

### #5034 Red-team and penetration test before launch

In main: fixes from a security read of the application code. PR #5760 says it was "found in the
security read of the code before outside players join (#5034)". PRs #5823 and #5832 also name it.
No inventory, rules of engagement, findings record or launch decision was found in `docs/`.
So none of the six boxes can be ticked.

| Box | State |
|---|---|
| 1 Inventory, exclusions, rules of engagement | Not in the repo |
| 2 Application red-team | Started (the PRs above); coverage not recorded |
| 3 Infrastructure and network test, external review | Not found |
| 4 Evaluate ARTEX | Not found |
| 5 Record coverage and severity, retest | Not found |
| 6 Residual risk and go or no-go | Owner |

Tasks:
1. **Write the scope document.** New file under `docs/operations/`. Now: no list of what is in scope.
   After: every surface box 1 names is listed, with exclusions, test accounts, rate limits and stop
   conditions. Proof: the owner signs it off. 1 to 2 files. An agent can draft it now.
2. **Finish the application review against that list** and record coverage. Keep exploitable detail
   out of the public repo. Size depends on findings.
3. **Owner:** external test, ARTEX permission, and the launch decision.

No branch for this issue.

### #5627 Remove the AI tells from the web client

In main:
- Fonts replaced: `frontend/src/fonts.ts:11` (Brygada 1918 and Sofia Sans). PR #5735, merged in #5820.
- One label style: `frontend/src/index.css:442` (`.section-label`).
- One component that replaces the middle dot: `frontend/src/components/LabelParts.tsx:11`.
- Scenes and play, character creation, sheet and magic: #5694, #5705, #5722 are closed (PR #5820).
- Headings no longer address the player: #5626, closed.
- A wider plain English pass over server lines and player pages: PRs #5898 to #5913, #5925, #5926.

Still in main:
- 22 `.tsx` files still use spaced capitals: world-builder 7, missions 5, stories 4, buildings 2,
  tables, worship, quirks, missives.
- 69 non-test frontend files still have a middle dot outside comment lines: almanach 25,
  world-builder 8, stories 6, missions 6, tables 5, pantheon 3, worship 3, others 13.
- Server lines still join with a middle dot, for example `src/world/combat/surge_rolls.py:209`,
  `src/actions/target_menu.py:352`, `src/actions/definitions/worship_listings.py:53`, and several
  staff admin pages under `src/web/admin/`.

Tasks:
1. **Almanach, roster, front pages (#5743, open, assigned, in progress).** No branch with its number
   is on the remote, so ask the assignee before building. About 40 files.
2. **Staff and GM pages (area 5).** No sub-issue was found. Files: `frontend/src/world-builder`,
   `staff`, `gm`, `diagnostics`, and `src/web/admin` strings and templates. After: no spaced capitals,
   no middle dot between phrases. Proof: before and after pictures and a wording table. 30 to 50 files.
3. **Leftovers from the finished areas.** `missions`, `stories`, `tables`, `worship`, `quirks`,
   `buildings`, `missives`: use `.section-label` and `LabelParts`. About 25 files.
4. **Server lines the web shows.** Replace the dot joins named above, and update the tests that
   assert them. About 10 files.
5. **Final read** of what remains by two reviewers, as the issue asks.

## NOT STARTED

### #5356 Magic tutorial and help entries

Nothing is in main. Two branches hold unmerged drafts:
- `claude/help-final`: three markdown files of help text, including 33 magic help entries. Text to
  paste or edit, not code. Worth keeping.
- `claude/tutorial-draft`: one file, `tutorial-draft.md`, a plan for a tutorial mission with a list
  of small code gaps. Worth using as the starting point. It is a plan, nothing in it is built.

Tasks:
1. **Owner:** approve or rewrite the help text, then enter it in the Help entries admin.
2. **A card that waits for a cast should say so** (plan item 4.1). Files: `BeatCard.tsx`,
   `src/actions/definitions/mission_commands.py`, the mission resolution service. Proof: a journey
   on web and telnet. 3 to 5 files.
3. **`has_path` predicate** (4.2): `src/world/predicates/predicates.py`. 2 files.
4. **A "Thread Pulled" mission act** (4.3): `src/world/missions/constants.py`, the pull services, the
   mission editor lists, one migration. 5 to 6 files.
5. **A practice fight where burning past safe costs only the resonance spent.** The issue asks for
   this and the plan leaves it for a second mission. No switch for it was found: surplus spreads
   through `src/world/magic/services/soulfray.py`, and `without_infection_rows`
   (`services/surplus.py:331`) drops spread rows only when there is no surplus. After: in that fight
   nobody can die, nothing spreads into aura or threads, no extra corruption. Proof: a journey that
   burns past safe. 5 to 10 files. Needs a short spec first.
6. **Owner:** author the mission in admin once 2 to 4 are in.

Tasks 2 to 4 can be built now.

### #5577 Record slow web requests

Nothing is in main. No timing middleware in `src/server/conf/settings.py` (line 153 area). The
Caddy template has no `log` directive. `docs/operations/ops-access.md:184` still says
`http_requests.log` holds one line per request.

Waits on TehomCD: build one part or both, the threshold, what the proxy log keeps, and what happens
to the doc sentence.

Tasks once chosen:
1. A middleware that writes one warning line for a slow request (method, path without query,
   duration), and a check that the warning does not reach Sentry. 3 to 4 files.
2. A filtered Caddy access log without the client address, with rotation, in
   `infra/ansible/roles/caddy/templates/Caddyfile.j2`. 1 to 3 files.
3. Fix the ops doc sentence in the same PR.

No branch.

## OWNER'S WORK

### #4647 Alpha authoring walkthrough

What remains: staff author and rehearse each open box on production, one at a time.
Code that came out of it: the account recovery fix (PR #4652) is merged, so box 0.3 can be
rehearsed. Code issues it still points at are open: #4364, #4563, #4565.

| Box | State from the repo |
|---|---|
| 0.1, 0.2 | Ticked |
| 0.3 verify email and sign in | Fix merged; reset routes at `frontend/src/App.tsx:441`. Rehearsal left |
| 0.4 welcome instructions | Owner |
| 1.1 map the offering | Owner |
| 1.2 game clock and opening date | Clock exists (#4027 closed). Choosing the year is the owner's |
| 1.3, 1.4, 1.5, 1.6 origins, lineage, distinctions, Paths | Owner |
| 1.7 Traditions, and its sub-box on favored gifts | Admin fields exist (#4665 closed). Rows are the owner's |
| 1.8, 1.9 Gifts and techniques | Owner; #4565 open |
| 1.10 starting kits | Owner; #4563 open |
| 1.11 resonance and anima choices | Owner |
| 1.12 reading and instructions | Owner; #4364 open (code) |
| 1.13 rehearse submission | Owner |
| 2.1 to 2.6, 2.8 social scene content | Owner |
| 2.7 magical risk and recovery | Owner; #4138 and #4389 open |
| 3.1 to 3.6 story packet and GM rehearsal | Owner |
| 4.1 to 4.4, 4.6 to 4.8 combat, mission, Legend, level 2 | Owner |
| 4.5 achievements | Owner; #2831 and #2377 open |

### #5341 Running list of production content

What remains: the owner writes or enters each open box. 5 boxes are ticked. 67 are open and one more
is struck through. One code part is left: the three strings from #1000, now partly overtaken.

**Stale or changed boxes. Edit the issue for these:**

| Box | What changed |
|---|---|
| Switch off "Grants residence tenancy" | **Obsolete.** The field was removed (`src/world/migrations/0232_remove_startingarea_grants_residence_tenancy.py`) |
| A starting room for five cities | Partly overtaken. Migration 0233 gives blank Salvation Beginnings a placeholder starting room (PR #5893) |
| The game clock started | The pause fault it warns about is fixed (#5696, `src/world/game_clock/services.py:41`). Only starting the clock is left |
| The stat of each starting Path | No longer blocked: `Path.stats` exists (`src/world/classes/models.py:91`) |
| Uncanny color; Conditions helpful or harmful | The PRs they wait on are in main |
| `reaction_kinds.py` acclaim label | Already reworded to "Praise this story" (line 28) |
| `captivity/services.py` default cell | Description already reworded (line 39). The name "A Holding Cell" is unchanged (line 38) |
| `scenes/constants.py` label | Unchanged, still marked PLACEHOLDER (line 118) |
| A lever target for each new lever | A button now creates most rows (`src/world/seeds/levers.py`), as the 18 December comment says |

**The other open boxes, all of them, are production rows the repo cannot show:**
shame and anger effects; drunk and withdrawal; Center of Attention and Attractive; whispered social
actions; aspects on check types; 18 card effects; Generational Talent; test filler rows; Honor Walk;
starting coin and items; City Center comfort; City Center placeholder rows; action templates on
techniques; Shadowdash effects; 24 resonance descriptions; facets; Magic stage paragraph; what each
tradition trains; 22 combat style names; allowed species; two missing routes; family paths on eleven
routes; station lines; Vesperi text and codex entries; House Veyrane; families outside Umbros;
Katta's seat; Valeweep; Umbral Patron Deity options; offer lines; Appearance section; feature
qualities; goal domains (nothing to write); the personality cards and their offer lines; two outcome
tiers; Dismay; Spotless; the noticing aspect; Performance aspect row; Stealth target; build-rate
targets; social check categories; dream-side condition; presence rows; help entries for Final
Touches; attempt phrases; the Calm rename and description; readable codex entries (code side #4364);
three copy rows; the #2844 rows (14 spy tasks, exposure pool, 14 crisis types, crisis missions,
9 stances, 6 edicts; the seed file still says PLACEHOLDER, `src/world/seeds/spy_tasks.py:26`).
Withdrawal and the drink penalties also touch #5427.

### #5179 Affinities, settling, Sineating, Mire, impulses

What remains: enter the values in admin. No code part.
Fields checked and present: affinity corruption and drift range, affinity interaction rates,
`sineating_check_type`, the Mire numbers, `compulsion_condition`, impulse text, claim verb, earn and
learn rates, ritual partner fatigue, the "Anima ritual earns" rows
(`src/world/magic/admin.py:4214`), and the counters `sineater.succumbed`, `succumbed_amount` and
`broken` (`src/world/magic/services/mire_settling.py:226`).
**Stale:** the box for "Instant percent and claim percent" has no field any more (#5327 removed
claiming; #5333 says so). The claim verb now only opens a mark's private line.

### #5229 Worship outcome rows

What remains: enter award rows, intervention answer pools, the Faith category and grant, miracle
tiers and thresholds. No code part. Kinds at `src/world/worship/constants.py:127-131`; the pool field
at `src/world/worship/models.py:167`.

### #5233 Worn-item conditions

What remains: pick the magical items and author their conditions, mantle levels and anima costs.
No code part. `ItemWornCondition` at `src/world/items/models.py:2270`.

### #5236 Reactive narration lines

What remains: write the five kinds of line. No code part. Admin section at
`src/world/conditions/admin.py:592`.

### #5249 Instruction bonus

What remains: set a number on each Academy training offer. No code part.
`src/world/npc_services/models.py:1058`.

### #5309 Affinity skills and award table

What remains: all 8 boxes are admin rows. No code part. `spend_worth_floor_percent`
(`src/world/magic/models/affinity.py:203`), bonus check fields (`models/gain_config.py:60`), award
and default stat tables (`models/resonance_check.py:18,50`), `is_styleable`
(`src/world/mechanics/models.py:170`).

### #5333 Marked acts

What remains: all 11 boxes are admin rows. No code part. `WeeklyMarkReturn`
(`src/world/magic/models/gain_config.py:128`), `recorded_act_days` (`models/kindling.py:273`),
gain fatigue and claim verb on the affinity.

### #5334 Tradition teaching

What remains: all 7 boxes are admin rows, including adding the `self_teaching` target. No code part.
`taught_skills` (`src/world/magic/models/gifts.py:369`), `teaches_tradition`
(`src/world/npc_services/models.py:196`), course difficulty (`src/world/magic/models/teaching.py:44`).

### #5351 Casting in Abyssal places

What remains: all 18 boxes are admin rows. No code part found missing. Charge steps
(`resonance_environment.py:526`), `deal_condition_harm` (`src/world/conditions/services.py:2156`),
struggle outcomes with forced burn percent, reach rows (`src/world/combat/models.py:3095`).

### #5355 Abyss burn, edges, healer perks

What remains: all 31 boxes are admin rows, plus one name (the anger resonance) and one decision per
alternate self. No missing code found for the fields sampled: affinity edge
(`src/world/magic/models/power_config.py:65`), edge mitigation (line 72), safe burn
(`src/world/combat/models.py:3008`), rally ease (line 3401), bond bonus
(`src/world/conditions/models.py:2615`), "Reached by bond tier" (`src/world/magic/admin.py:3974`),
`assumption_act` (`src/world/forms/models.py:715`). Not every box was traced to its field.

### #5402 Thread perks

What remains: all 14 boxes are staff work (points table, perks, two old rows, a fresh content
export). No code part. Points read at `src/world/magic/services/perks.py:163`; `creation_point_cost`
at `src/world/magic/specialization/models.py:238`.

### #5410 PostgreSQL restarts

What remains: the operator picks a restart policy and checks it on staging. A code part is left.
Today `infra/ansible/roles/unattended_upgrades/tasks/main.yml:37` turns on a timed reboot, and nothing
there governs package-driven PostgreSQL restarts. The connection retry (PR #5414) is in main.
Task after the choice: express the policy in that role, 1 to 2 files; prove on staging that security
updates still apply and the app recovers.

### #5418 Level totals on a curve

What remains: all 5 boxes: check production rows, pick totals for levels 1 to 30, retune tier jumps,
confirm the level share. No code part.

### #5435 Level settings after the difficulty rework

What remains: all 9 boxes are admin values. No code part. For example
`src/world/vitals/models.py:235-315`, `src/world/combat/models.py:3270,4625`,
`src/world/gm/models.py:435`, `src/world/missions/models.py:654`.

### #5440 How characters look to others

What remains: all 7 boxes are staff writing. No code part. `LookOutcomeAward`
(`src/world/forms/models.py:1463`), look and sight text on perks
(`src/world/magic/models/perks.py:295-297`), sight text on conditions
(`src/world/conditions/models.py:316`).

### #5645 The anima ritual teacher

What remains: rename and set up the rows, choose the Critical Success bonus, and place the teacher.
No code part. Default rows group at `src/world/seeds/default_rows/play_rows.py:408`; the mission act
at `src/world/missions/constants.py:174`.
**Changed since filing:** migration 0227 places a `[PLACEHOLDER]` teacher and a follow-up mission, if
the lesson offer and the starting room existed when it ran
(`src/world/migrations/0227_placeholder_first_steps.py`, ADR-5747). Check production before placing a
second one.

### #5658 Sentry digest, two errors

What remains: someone with Sentry access reads ARX2-1D and ARX2-Y, checks whether a fix is deployed,
and resolves or files them (`docs/operations/sentry-triage.md`). Whether a code part exists cannot be
told from the repo.

## NEEDS DESIGN

### #4760 Modifier lanes beyond checks and stats
Open question: what is the typical amount at each level for cast power, damage over time, maximum
health, capabilities, turn order, aggro, battle command and the economy levers?
Still as described: `_apply_power_multiplier_stage` (`src/world/magic/services/techniques.py:486`),
`ConditionDamageOverTime` (`src/world/conditions/models.py:1690`), `recompute_max_health`
(`src/world/vitals/services.py:2350`). One line is stale: the HEALTH lane now has a reader, for
damage to things (`src/world/combat/services/thing_damage.py:170`), not for maximum health.

### #4779 Staff-only notes on the sheet
Open question: free notes or one slot per distinction, who reads and writes them, and do slots link
to an NPC? Today there is a staff note on the roster entry (`roster_core.py:152`, admin only) and a
*player* note on a distinction (`src/world/distinctions/models.py:880`). Neither is this.

### #5070 Founding and exploration
Open question: may players found and grow holdings on empty county pips, and by what rules (the
issue's eight calls)? `HouseState.GENTRY` still has nothing that founds it
(`src/world/societies/houses/constants.py:125`).

### #5103 Family after creation
Open question: where does a player add family, which kinds need approval, and can they become roster
characters? The primitives exist (`src/world/roster/services/kinship.py:198`); the add actions are
staff only (`src/actions/definitions/almanach.py:1732`). ADR-5102-A records the gap.

### #5227 Beta reset tables
Open question: which further tables does the reset wipe, plus the four questions on codex and clue
knowledge, leftover alpha characters, organisation books and authored clues?
`SCOPE_TABLE` is at `src/world/beta_reset/services.py:313`.

### #5250 Clock jumps and domains
Open question: when staff set a new date, do domains live through the skipped time, and does a
backward jump ever change them?
The rest is fixed: `get_ic_elapsed` (`src/world/game_clock/services.py:41`) is used by
`demography.py` (line 47) and `species/services.py:170`. The "Recent changes says which" line under
Done when waits on the same answer.

### #5318 Colour what only the player sees
Open question: which rows count as self-only, does a section opened to others lose the colour, and
what colour? Only the tone shift on the private sheet exists
(`frontend/src/character_sheets/components/sheet/SheetPanel.tsx:181`). A demo comes before a spec.

### #5384 Subpaths
Open question: what holds a Prospect with no subpath, how a found teacher is recorded, whether hidden
subpaths are listed, how stats relate to parents, and whether a character can change course?
Already there: `Path.stats` is a list (`src/world/classes/models.py:91`, ADR-5394). The 2 December
comment adds two more points (several magic skills, aspects).

### #5385 Where a technique's skill is stored
Open question: is the skill kept on the character's own technique record or as a variant of the
technique? `CharacterTechnique` (`src/world/magic/models/techniques.py:1621`) has no skill.

### #5386 Magic roll beside other rolls
Open question: what each roll decides for a weapon technique, a spell with no weapon and a social
use, and whether the weapon stat still replaces the cast stat. ADR-5394 kept the built behaviour; it
did not answer this.

### #5409 Pace of relationships and threads
Open question: does the pace of depth, tiers and relationship threads feel right together, and are
the thread cost and tier 2 gate right?

### #5411 Cheer a character up
Open question: which conditions, which action, what roll and cost, how much it eases, and whether the
target must agree?

### #5427 Addiction and withdrawal
Open question: the numbers under "Still open" and the readings the owner has not confirmed. Nothing
is built (`imbibe` at `conditions/intoxication_service.py:43` and `feed_anima` at
`magic/services/feeding.py:82` are the seams). One ruled piece also waits: the card marked "Not Yet
Implemented" in creation, which needs the card authored.

### #5430 Boon asks
Open question: how a player aims a Boon from a person, what they fill in, what the target sees and
answers, and what it does to an unpiloted NPC? The server still needs ask details
(`src/world/scenes/action_services.py:527`) and only the action panel sends them. The ruled move of
targeted social actions to the right-click menu waits on this design. PR #5790 left Boons out on
purpose.

### #5620 Which commands list the choices
Open question: how long lists are printed, and which lists give nothing away? Only the feel word sets
`lists_choices` (`src/actions/definitions/mood.py:48`).

### #5621 Cosmetics in play
Open question: which cosmetics exist and what they do in play (the issue's list).
`reset_trait_to_natural` (`src/world/forms/services/__init__.py:910`) still has no caller, as the
issue says.

### #5641 Identify before curing
Open question: which conditions need identifying, who must know, what a dispel does, and how long
knowledge lasts? The issue also says the Treat list is wrong today whatever is decided. That is still
so: `_effect_treatment_offers` (`src/world/conditions/services.py:7135`) is unchanged in that respect.
It is worth splitting out as a bug once the owner says what "identified" means for that list.

### #5666 Sacrificing a character
Open question: the issue's five points (when, what it achieves, how confirmed, who sees it, whether
it rolls). Related code: `defer_or_apply_certain_death` (`src/world/vitals/services.py:1281`).

### #5725 Quality of trial evidence
Open question: the issue's seven points. The small fix it mentions is in main (PR #5731): a forger
now rolls, and a character submits once per case (`src/world/justice/pipeline.py:354`). So "every
forgery scores 4" is stale. `expose_exculpatory` (line 393) still has no caller.

---

Issues given: 43. Issues judged: 43.
