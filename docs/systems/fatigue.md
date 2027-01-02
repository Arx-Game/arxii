# Fatigue System

Three pools of fatigue for each character (physical, social, mental), what an action costs
them, and how the fatigue comes back. Fatigue is shared with combat and magic, which charge
it and read its zones.

**Source:** `src/world/fatigue/`

This document covers capacity, cost and recovery as #5381 left them. The collapse sequence
(`resolve_fatigue_collapse`, `attempt_endurance_check`, `attempt_power_through`,
`apply_exhaustion_damage`), technique fatigue (`apply_technique_fatigue`) and the action
pipeline (`action_pipeline.py`) are described by their docstrings and by `checks.md`,
`magic.md` and `combat.md`.

---

## Models

| Model | Purpose | Key fields |
|-------|---------|------------|
| `FatiguePool` | One row for a character, sharing the character sheet's key (`related_name="fatigue"`) | `physical_current`, `social_current`, `mental_current` (fatigue counts up from 0, and may pass capacity); `last_sleep_wipe_ic_date` (the in-character date of the last Sleep wipe, empty until the first). `get_current(category)`, `set_current(category, value)` |
| `FatigueConfig` | Singleton at pk 1, read through `get_singleton()`, which returns the field defaults without saving on a database with no row | `stat_multiplier` (10), `willpower_multiplier` (3): the stat terms of capacity. `regain_percent` (30): the share of capacity a regain gives back. `rest_ap_cost` (25): what a Rest costs |

Removed by #5381: `FatiguePool.well_rested`, `rested_today`, `dawn_deferred` and
`FatigueConfig.well_rested_percent` (migration `0122_fatigue_recovery_schema`). Rest no
longer changes capacity, and nothing wipes fatigue on a schedule.

The presence rule for social fatigue is `SocialFatiguePresenceRule` in `world/distinctions/`
(see `distinctions.md`).

## Constants (`constants.py`)

`FatigueZone` (Fresh under 41 percent of capacity, Strained under 61, Tired under 81,
Overexerted under 100, Exhausted at 100 and above), `ZONE_PENALTIES`, `EffortLevel`,
`EFFORT_COST_MULTIPLIER`, `MIN_FATIGUE_COST` (1),
`FATIGUE_ENDURANCE_STAT` (stamina, composure, stability), `COLLAPSE_RISK_ZONES`, and
`REGAIN_INTERVAL_IC_HOURS` (8). The pools are the `ActionCategory` values
(`actions.constants`).

## What effort and tiredness do to a roll (#6099)

Both are a share of a rank at the roller's own level, turned into points by
`own_level_points` (`world/checks/services.py`), so they weigh the same at every level. A bonus
reads the rank above that level and a penalty the rank below.

- `effort_check_modifier(effort_level, level)` reads the `EffortCheckModifier` row, a percent of
  a rank. The seeded rows are -30, -10, 0, 20 and 40.
- `get_fatigue_penalty(sheet, category)` reads `ZONE_PENALTIES`, tenths of a rank: 0 while
  fresh, then -1, -2, -3 and -4.

---

## Capacity

`get_fatigue_capacity(sheet, category) -> int` and `get_fatigue_capacities(sheet,
categories=all three) -> dict[str, int]`:

```
endurance stat points x stat_multiplier
+ willpower points x willpower_multiplier
+ the FATIGUE_LEVEL_BONUS lane's baseline at the character's level
+ the pool's capacity lever          (never below 0 in total)
```

A stat's points are its stored value divided by 10, rounded down. The capacity lever is a
flat number on the target `fatigue_capacity` / `physical`, `social` or `mental` (ruling 62:
a card may raise capacity). The three targets are found in one query, which returns nothing
while staff have authored none, so every capacity read costs that one query. A capacity
read never reads or creates a `FatiguePool`. Endurance, in the owner's words, is capacity
minus fatigue (ruling 54); no function is named for it.

`get_fatigue_percentage`, `get_fatigue_zone`, `get_fatigue_zone_readonly` (creates no row),
`get_fatigue_penalty`, `fatigue_room` and `get_full_status(sheet, *, pool)` all read
capacity this way. `get_full_status` returns one block for each pool (`current`, `capacity`,
`percentage`, `zone`) and nothing else: the `well_rested` and `rested_today` keys are gone,
from it and from the vitals payload (`VitalsFatigueSerializer`). The vitals payload
(`GET /api/vitals/<id>/`, `CharacterVitalsSerializer`) also carries `rest_ap_cost`, read
from `FatigueConfig`, so a page prints what a Rest costs without a number of its own.

## What an action costs

`fatigue_cost_for(sheet, category, base_cost, effort_level) -> int` is the one place a cost
is priced: `base_cost` times the effort multiplier, at least 1, then scaled by
`fatigue_cost_percent(sheet, category)`, and never below 1. `apply_fatigue(sheet, category,
base_cost, effort_level)` charges exactly that. The resonance gain charge
(`world/magic/services/gain_fatigue.py`) reads the cost before charging it. `add_fatigue_points`
adds points as they stand, with no scaling (the crashout uses it).

`fatigue_cost_percent` adds percentages:

| Part | Where staff author it | Read by |
|------|----------------------|---------|
| The general lever | target `fatigue_cost` / `fatigue_cost` (#4394) | every pool |
| The pool's own lever | target `fatigue_cost` / `physical`, `social` or `mental` (Shy is +50 on `social`) | that pool |
| The presence rule | a `SocialFatiguePresenceRule` row on a card the character holds | the social pool only (`social_presence_percent`) |

The two lever targets are found in one query (`lever_totals`). With no lever and no rule
authored, a cost is the number it was before any of this existed.

**The presence rule.** One row for a card holds four signed percents on the cost:
`percent_alone`, `percent_per_other`, `least_percent`, `most_percent`. The percent for a
moment is `percent_alone + percent_per_other x others`, held between least and most
(`SocialFatiguePresenceRule.percent_for(others)`).

| Card | Its sentence | alone | for each other | least | most |
|------|--------------|-------|----------------|-------|------|
| Extrovert | 10% less for each other character present, up to 90% | 0 | -10 | -90 | 0 |
| Introvert | 50% less with nobody else or one other, 40% less with two, down to nothing beyond five | -60 | 10 | -50 | 0 |

Shy's +50 and a 50 percent cut add to 0, so they cancel. `others_present(sheet)` counts
every other character in the character's room that has a sheet and is being played at that
moment, an NPC a GM is playing included: `played_sheets_in_room(room)`
(`world/roster/services/npc_lending.py`), less the character herself. The room is where her
object stands (`sheet.character.location`). The room is counted only for a character who
holds a card with a rule. A cover story's card is not read. Rank does not multiply a rule.

## How fatigue comes back

Three ways (#5381 rulings 55 to 61, ADR-5381-G). Nothing else recovers fatigue except an effect that
calls `recover_fatigue(sheet, category, amount)` (food and drink, a servant's ambience, a
ritual bond).

| Way | Rule | Function |
|-----|------|----------|
| The regain | Every 8 in-character hours each pool gets back `FatigueConfig.regain_percent` (30) of its capacity, rounded down | `regain_fatigue(sheet)`, run for every character by `tasks.fatigue_regain_task` |
| Sleep | The first Sleep of an in-character day wipes all fatigue, when the character is not in a fight. Any other Sleep only sleeps | `wipe_fatigue_on_sleep(sheet) -> bool`, called by `SleepAction` |
| Rest | Costs `FatigueConfig.rest_ap_cost` (25) action points, wipes all fatigue, has no daily limit, leaves capacity alone | `rest(sheet) -> RestResult`, called by `RestAction` (at home, not in combat) |

**A pool's regain percent** changes all three for that pool.
`fatigue_regain_percent(sheet, category)` adds two readings of the target `fatigue_regain` /
`physical`, `social` or `mental`: the card lever (`get_modifier_total`) and the active
conditions that carry a `ConditionModifierEffect` on that target
(`get_condition_modifier_total`). `recovered_fatigue(amount, percent, current)` scales the
amount by `100 + percent` percent, drops a part of a point, and holds the result between 0
and what the pool holds. So a total of -100 or lower gives nothing back and never adds
fatigue, and fatigue never goes below 0. A wipe (`wipe_fatigue`) gives each pool back all it
holds, scaled the same way: at -25 a quarter of the fatigue stays, at -100 all of it.

**Dismay is content, not code.** Ruling 66: while Dismay is on a character she regains 25,
50 or 100 percent less mental fatigue, at the regain, Sleep and Rest. Staff author that as a
`ConditionModifierEffect` on each of Dismay's three levels (Alas -25, Alack -50, Woe -100),
on the target `fatigue_regain` / `mental`. A level's `severity_multiplier` scales a row on
that level, so each level keeps 1.0. The Required content row `dismay-slows-mental-regain`
lists it as missing until the target exists and the linked Dismay condition, or one of its
levels, has a row on it. The reduction is read for every pool in the same way, so a
condition or a card with a row on the physical or the social regain target slows that pool.

**The regain task.** `fatigue.regain` is registered in `world/game_clock/tasks.py`
(`_register_fatigue_tasks`) with `FrequencyType.IC` and an interval of 8 hours. It runs for
every `FatiguePool` row that holds any fatigue, in a scene or out of one (the wipe it
replaced was put off for a character in a scene; the regain is not). An in-character task is
due when 8 in-character hours have passed since its last run, so:

- with no clock, or a paused one, it does not run;
- a clock jumped forward by any length runs it once, and each character gets one regain;
- a clock set to an earlier date with ages kept re-stamps every task, so the next regain is
  8 in-character hours after the new date (`game_clock/CLAUDE.md`, "Task stamps").

Its first run on a database happens at the first tick that has an in-character time.

**The Sleep wipe.** `wipe_fatigue_on_sleep` compares today's in-character date
(`get_ic_now().date()`) with `FatiguePool.last_sleep_wipe_ic_date`. When they differ and
the character is not in a fight (`world.magic.services.perks.in_a_fight`: an active fighter
in a combat encounter or a battle), it wipes and stores today's date. The dates are compared
for difference and not for "earlier", so a clock set back does not hold the wipe until the
calendar passes the old date. A Sleep in a fight wipes nothing and does not use up the
day's wipe. A Rest does not use it up either, and neither does a Sleep whose Sleeping
condition did not land (`SleepAction` calls the wipe only for a character who is asleep). On a game with no clock there is no
in-character date and Sleep wipes nothing. A character asleep across midnight is not wiped
by the date changing: the wipe happens when the Sleep action runs.

**Rest.** `rest()` spends the action points first and wipes after; with too few points it
returns "Not enough action points. Resting costs 25 AP." and changes nothing. Its result
line is "You rest and feel refreshed." The surfaces are `RestAction`
(`actions/definitions/fatigue.py`), telnet `rest` (`commands/fatigue.py`) and
`POST /api/fatigue/rest/` (`RestView`).

**On the web.** The game's Status panel (`frontend/src/status/components/StatusPanel.tsx`)
has Rest, Sleep and Wake under its fatigue line (#5381). Rest is `RestButton`
(`frontend/src/fatigue/components/RestButton.tsx`) and prints the cost the vitals payload
carries (`rest_ap_cost`), never a number of the page's. Each of the three runs its
registry action (`rest`, `sleep`, `wake`) for the tab's character over that character's
socket, and the panel shows the server's line for the outcome, a refusal included ("You
can only rest at home.", "Not enough action points. Resting costs 25 AP."). A successful Rest
or Wake also writes that line in the feed; Sleep does not, because the Sleeping
condition writes its own (#6277). The page is
not told whether the character is asleep or whether the day's Sleep wipe is used, so all
three are always offered. No web page calls `POST /api/fatigue/rest/`: that view rests the
account's selected character (`selected_character`), which is not always the character
the tab is playing, so the panel goes through the socket and the unused web hook for the
view was removed.

---

## Levers (`world/mechanics/constants.py`, `levers.py`)

| Category | Targets | Unit | Reader |
|----------|---------|------|--------|
| `fatigue_cost` | `fatigue_cost` (every pool), `physical`, `social`, `mental` | percent | `fatigue_cost_percent` |
| `fatigue_regain` | `physical`, `social`, `mental` | percent, from a card or a condition | `fatigue_regain_percent` |
| `fatigue_capacity` | `physical`, `social`, `mental` | flat points | `get_fatigue_capacities` |

Every name is in `LEVER_TARGETS` with a plain reading in `levers._READINGS`. Staff create
the targets with the Modifier target list's "Create the missing lever rows" button (#5581);
`world.seeds.levers.ensure_lever_targets` creates them on a dev or E2E database. A target
nobody authored reads as 0.

## Tests

- `integration_tests/fuzz/test_fatigue_capacity_and_collapse_properties.py`: capacity, zones,
  cost, the collapse sequence on its three paths, regain and wipe percentages, and who counts
  as present.
- `integration_tests/fuzz/test_fatigue_recovery_properties.py`: the presence rows, Shy and a
  50 percent cut, and "a wipe or a regain never takes fatigue below 0".
- `integration_tests/test_recovering_fatigue_journeys.py`: the journey "recover fatigue"
  (PostgreSQL tier), with the regain task on the in-character clock.
- `world/fatigue/tests/`: the strain and difficulty numbers of the two collapse checks, the
  REST gate, and a Sleep that does not land.
