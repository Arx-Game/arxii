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

## Who lowers health

**`take_damage` (`health.py`) is the only function that lowers a character's health with harm that
can kill.** Every source of damage calls it. No caller writes `vitals.health` for a blow.

- It is where anima blocks the part of a blow that would take health below 0
  ([magic.md](magic.md)). Harm that another player's character caused takes no anima, because it
  can never kill a player's character.
- It returns `DamageTaken`. Callers size injuries and knockout by `dealt`, and pass
  `spare_death=got_through <= 0` to `process_damage_consequences`.
- The caller passes the same `source_character` to both functions. The rule that one player's
  character never kills another's reads it.

`take_damage` does not run the survival checks. A caller runs `process_damage_consequences`
afterwards.

The other writes to health go through `move_health`. Only the terminal write, used by the death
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

`process_damage_consequences` runs after health has moved. It runs these steps in order:

1. A dead character is skipped.
2. **Wound.** A hit of at least half of maximum health is a major wound. A smaller hit collects in
   the round's minor wound.
3. **Death**, when health is 0 or less. `spare_death` skips this step. A lethal result applies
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
(`NEVER_TO_FULL_FRACTION`, a code constant). Mundane first aid heals at most half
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
