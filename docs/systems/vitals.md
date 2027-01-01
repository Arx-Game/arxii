# Vitals

Vitals covers health, wounds, dying and death for any character, whatever dealt the harm.
Combat, poison, falls, traps, exhaustion and battles all go through it.

Code: `src/world/vitals/`. The folder guide, [`src/world/vitals/CLAUDE.md`](../../src/world/vitals/CLAUDE.md),
describes the models, the wound rules, the peril helpers, the wake arc, the death off-ramp and the
design invariants. This page holds how the pieces work together and what the guide does not say.

## Maximum health

`recompute_max_health` uses `CharacterVitals.base_max_health` when staff have set it, and
`derive_base_max_health` when it is null. The covenant term of the derived value counts the
character's engaged primary vow only, never a secondary vow. Recomputing never injures: it only
clamps health down to a lower maximum.

**Health by level** (`LevelHealth`, admin "Health by level") is one row per level with a cell each
for a character, a mook, an elite and a boss, typed by hand on one page (#6078). `health_at_level`
reads it at exactly that level.

- The character cell replaces the class term of `derive_base_max_health`. Stamina and the vow still
  add to it. Saving a changed cell in admin recomputes the characters of that
  level: one who was unhurt stays unhurt, and one who was hurt keeps the health she has.
- An enemy cell replaces the tier's `base_health` in `compute_opponent_stat_block`, read at the
  enemy's own level. The scene's risk and a large party still multiply it. The party's average level
  does not. A boss's break bar follows the same multiplier (`health_party_multiplier`).
- A blank cell keeps the older calculation: `ClassStageHealthRate` for a character,
  `OpponentTierTemplate.base_health` grown by the party's average level for an enemy.

## Who lowers health

**`deal_harm(sheet, harm)` (`harm/services.py`) is the only function that hurts a character.** Every
source of harm calls it: exhaustion, traps and places, an outcome that can kill, a fall, a battle,
poison and a fight. No caller writes `vitals.health` for a harm.

`Harm` (`harm/types.py`) carries the amount, the damage type and the cause. The amount is already
cut by whatever protects against it. The rule that one player's character never kills another's
reads the cause. `deal_harm` runs these steps, and no kind of harm can skip one:

1. `_lower_health` moves health. This is where anima blocks the part of a harm that would take
   health below 0 ([magic.md](magic.md)). Harm that another player's character caused takes no
   anima, because it can never kill a player's character.
2. `harm.landed(result)` runs what a kind of harm adds before the injuries.
3. `roll_injuries` runs the survival checks below.
4. `harm.settled(result)` runs what a kind of harm adds after them.

`HarmResult` says what the harm came to. `damage_dealt` is the whole harm, the part anima blocked
included, and it judges the injury: whether the wound is major or minor, and how hard its wound
check is. `health_lost` is the health the harm took, and it is the size of the wound the harm
leaves. `got_through` is what took health below 0. A harm of 0 lowers nothing and calls for no
death check, but it still rolls a knockout for a character who is already at a fifth of their
health or less.

`SparingHarm` is the kind that stops at 1 health, for a place's harm. `SparedFall` is a fall that
must not kill. A `SparingHarm`'s injury is judged by the whole harm, and a `SparedFall`'s by the
health it took. The wound either leaves is the size of the health it took.

A fight has two kinds (`world/combat/services/damage/blow.py`), and `apply_damage_to_participant`
or an NPC's attack builds them with `blow_at`:

- `FightHarm` is an attack that may never have reached the character. An evaded, cancelled or
  fully blocked attack is a harm of 0.
- `Blow` is an attack that reached them. In `landed` it tells the room's triggers that damage was
  applied, lets wards strike back, and records the defense roll. In `settled` it rolls the loss of
  control for a hit into the knockout band. This order matters: a reaction may give the character a
  condition that stops the knockout.

The other writes to health also go through `move_health`. Only the terminal write, used by the death
writers, ends a life:

| Write | Used by | Floor |
|---|---|---|
| nonlethal | a place's harm (`apply_resolved_damage(lethal=False)`), and a fall on a character who is spared or whose player is away | 1 health |
| chronic | `apply_clamped_chronic_damage` (long-term poison and the like, blood drawn for a ritual) | stays above the knockout band |
| heal | `mend_wound` | |
| cap | `recompute_max_health`, when the maximum drops below current health. It clamps and never injures | |
| terminal | the death writers | |

The arithmetic of each write, and the thresholds for the survival checks, are the rules of the
`health` meter (seeded from `world/mechanics/meters/initial_5495.json`).

## Survival checks

`roll_injuries` (`harm/injuries.py`) runs after health has moved. It runs these steps in order:

1. A dead character is skipped.
2. **Wound.** A hit of at least half of maximum health is a major wound. A smaller hit collects in
   the round's minor wound. The whole hit decides which, and how hard the wound check is. The
   wound's size (`Wound.damage_taken`) is the health the hit took, so the part anima blocked and
   the part a harm that stops at 1 health never took are not in it. A hit that took no health
   (all of it blocked at 0 health or below) still rolls its wound check and may apply a wound
   condition, but leaves no wound for a heal to mend.
3. **Death**, when health is 0 or less and some of the harm got through. A lethal result applies
   Bleeding Out and ends the run, so no knockout is rolled.
4. **Knockout**, when health is a fifth of the maximum or less. A condition that prevents knockout
   stops the roll ([conditions.md](conditions.md)).

A missing pool or check type skips its step, so an unseeded database never crashes a fight.

A round tick is one hit however many damage types it carries. Each entry is reduced on its own,
and the total is taken once. A tick that mixes another player's character's harm with anyone
else's is named to the player's character, so it cannot kill.

## Status and whether a character can act

`derive_character_status` computes dead, dying, incapacitated or alive at read time. Nothing is
stored. A page read uses `derive_status_for_a_page`: when a level row is missing from the check
ladder it logs once and answers "unknown" instead of failing or guessing.

`can_act` is the coarse gate: not dead, and awareness above 0.

## Wounds and mending

The wound rules are in the folder guide's `wounds.py` section.

`mend_wound` is called only from `conditions.services.perform_treatment`. The limit of one try per
healer per wound lives there, on `TreatmentAttempt`, not in vitals. A mend that finds no room
returns 0 and is not an error. No mend ever heals a wound past three quarters of its size
(`NEVER_TO_FULL_FRACTION`, a code constant). A wound's size is the health its harm took, so a
heal never gives back more health than the harm took. Mundane first aid heals at most half
(`FIRST_AID_MEND_FRACTION`). A healing technique carries its own fraction. Healing is never passive
or time-based ([ADR-0156](../adr/0156-double-bounded-wound-mend-the-attrition-invariant.md)).

The seeded wound conditions are Lingering Ache (a penalty to Endurance checks), Crippling Wound
(less limb use) and Bleeding Wound (damage over time). Bleeding Wound is authored but the default
wound pool does not apply it. Each has one treatment that rolls Medicine.

## Certain death and deferred death

A Soulfray result can make a death certain. `defer_or_apply_certain_death` handles it:

- A character the story protects does not die, and nothing is flagged.
- Under a condition that defers death (Audere, Audere Majora) the character keeps acting.
  `CharacterVitals.death_certain_pending` is set.
- Otherwise the character dies at once.

The pending death is applied when the last deferring condition ends, and again as a backstop when
the encounter is cleaned up. Protection is checked a second time then. An abandoned encounter
cancels the pending death instead (`clear_pending_certain_death`), before its conditions are
ended, so a GM closing a broken fight kills nobody. See
[runtime modifiers and Audere](../architecture/runtime-modifiers-audere.md).

`_mark_dead` is the single writer of death. It also updates the roster lifecycle state, opens the
estate settlement, ends marriage pacts and prompts the GM of the scene where the body lies.

## Carrying a body

A character who cannot act can be picked up by someone in the same room
(`carry_services.py`, `CarriedBody`). The carrier's movement hook brings the body along. The carry
ends on set-down, or at the carrier's next move once the carried character can act.

- A player character's body needs the `body-handling` consent category. NPC bodies are open.
- A carrier holds one body at a time.
- A downed character's belongings can be taken with `steal` only, never a plain get. Worn gear
  stays on the body, and theft consent still applies
  (`flows/service_functions/inventory.py`).

## Old age

`aging.py` runs three jobs on in-character time, registered in `game_clock/tasks.py`:

1. **Birthdays** advance `matured_years`. A skipped stretch of time is processed in full.
2. **Decline checks.** A character past their species' decline age rolls to resist. A failure or
   partial success deepens the Frailty condition, which lowers maximum health. Difficulty comes
   from biological age, never from the number of checks already made.
3. **Death sweep.** When Frailty reaches its floor, a dying window opens with a deadline. A dying
   character has no anima. When the deadline passes, the character dies.

The birthday and decline jobs skip paused characters and ageless species (the species or a
layered base species). The death sweep resolves every open dying window, paused or not. The
tuning values are on `VitalsConsequenceConfig`. A jump of the game clock moves open dying windows
with it, so a jump never kills anyone
([game clock guide](../../src/world/game_clock/CLAUDE.md)).

## Reading vitals over the web

- `GET /api/vitals/<character_id>/` answers staff, the character's player, and the GM (junior
  trust or higher) of an active scene where the character is present. Everyone else gets 404.
- `GET /api/vitals/wounds/?participant=<combat participant id>` lists a patient's wounds to those
  who share a scene or fight with the patient.
