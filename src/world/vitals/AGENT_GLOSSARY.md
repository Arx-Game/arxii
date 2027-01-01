# Vitals glossary

**Harm** (#5691):
One thing that hurts a character: how much, of what kind, and who caused it (`Harm`). Every harm lands through `deal_harm`, which lowers health, lets rules absorb some, and rolls the injuries.
_Avoid_: hit, damage event (for the value); damage (that is the amount)

**Survivability pipeline**:
The injury rolls inside `deal_harm`: permanent-wound check, death check (applies Bleeding Out, never instant death), knockout check (applies Unconscious). Each tier rolls an authored consequence pool; a missing pool no-ops the tier.
_Avoid_: damage pipeline, death system (for the whole chain)

**Lethal damage** (#5664, ADR-5664):
The part of a blow that would take health below 0, whatever dealt it. A blow that stops at exactly 0 holds none. `deal_harm` lets the character's anima block some of it on an automatic roll. What gets through takes health below 0 and leads to the death check; when nothing gets through there is no death check.
_Avoid_: fatal damage, overkill, killing blow (for the amount)

**Lethal hit** (#5664, ADR-5664):
What a "Can kill" outcome, a dream collapse or the last stage of being surrounded deals: it takes the character to 0 health and then one ordinary blow of the danger's level past 0 (`deal_lethal_hit`). It is damage like any other, so anima can block it and a death check follows what gets through. None of the three kills by itself.
_Avoid_: instant death, death outcome

**Mend fraction** (#4600, ADR-0156):
How far one mend may heal a wound, as a share of the damage the wound did (`Wound.damage_taken`). A healing technique authors it on its treatment row (`TechniqueTreatment.mend_cap_fraction`, likewise `VowAddedEffectTreatment`); mundane first aid (a treatment with no technique, no resonance or anima cost and no bond, per `is_magical_treatment`) uses `FIRST_AID_MEND_FRACTION` (0.50) through the scene `treat` path; a magical treatment there keeps the ceiling. `NEVER_TO_FULL_FRACTION` (0.75) is the ceiling no fraction passes. Each mend reads the wound's running total, so a wound never heals past the highest fraction any healer used on it.
_Avoid_: heal cap, heal percentage, mend limit (for the per-technique share)

**Wound** (#5436, ADR-5436):
One injury a heal can mend, its own record (`Wound`) with a size (`damage_taken`, the health the harm took, without any part anima blocked), a kind, the fight and round it landed in, and the running total mended on it (`health_mended_total`). It is not a condition: a major wound may link to a wound condition, a minor wound never does, and curing the condition leaves the wound. A heal names the wound it mends, and each healer gets one try on each wound.
_Avoid_: wound condition (for the record), injury row, `WoundDetails` (its old name)

**Minor wound** (#5436):
The wound that collects one character's damage below the major-wound threshold in one round of one fight (`WoundKind.MINOR`; `record_minor_damage`). It is the player-facing "Round N injuries". It is still filling during its own round, so a heal reaches it from the next round on. Damage outside a fight makes none.
_Avoid_: small wound, scratch, light wound

**Major wound** (#5436):
The wound one blow at or past the major-wound threshold makes (`WoundKind.MAJOR`), whether or not its wound check applied a condition. The whole blow is what is measured against the threshold; the wound's size is the health it took, and a blow that took none leaves no wound. Each such blow is a wound of its own and never adds to an earlier one. A passed check still leaves the wound, with no condition.
_Avoid_: permanent wound (the wound-check pool's older name)

**Healable share** (#5436):
The part of a wound a heal can still mend: `NEVER_TO_FULL_FRACTION` (0.75) of its size, less `wound_cap_shrink_per_round` (5) percentage points for each round since the end of the round after it landed, less what has already healed (`healable_left`). Read from the wound's own fight and held at that fight's last round afterwards, so it never grows back.
_Avoid_: heal cap, mend cap (for the per-wound amount that is left)

**Wake arc** (#2287):
An unconscious character's recovery loop: one Endurance check per round (`attempt_wake`), difficulty scaled to injury and easing per round and with healing, with a guaranteed wake as the ceiling: a deadline (`ConditionInstance.expires_at`), or for a knockout that a fight dealt a number of the fight's rounds (`rounds_remaining`, #5770) with a deadline behind them. The benign mirror of Bleeding Out's staged resists.
_Avoid_: recovery timer, KO timer

**Dreamside** (#2287):
Where an unconscious character's perception goes: the liminal dream room replaces their room view and they miss room broadcasts. The dead are never dreamside — a ghost watches the waking room. The dream realm proper (#2290) replaces the placeholder room. A sleeping character is dreamside only while a dreamside opening holds (below).
_Avoid_: blackout, unconscious screen

**Dreamside opening** (#5381):
An active condition that lets a sleeper perceive the dream side: its template, or the stage it is at, carries the `opens_dreamside` property (`OPENS_DREAMSIDE_PROPERTY_NAME`). A gift or a magical effect gives it. Without one, sleep is rest and the sleeper stays in the waking room. An unconscious character needs none.
_Avoid_: dream gate, dream key, "sleeping means dreaming"

**Ghost interlude** (#2287, ADR-0131):
The span between death and retire: the player keeps the puppet as a spectator (full perception, OOC/channels), IC verbs whitelisted (`DEAD_ALLOWED_ACTION_KEYS`), emit/pose bounded to recognized containers (death scene while active, IC day of death; funerals #2289 and seances #2290 later).
_Avoid_: ghost mode, afterlife (for the OOC state)

**Retire** (#2287):
The release that ends the ghost interlude: `retire_character` sets `CharacterVitals.retired_at`, the final lock — the character can never be puppeted again. Player-fired, staff-forceable (offscreen deaths), auto-fired by the `vitals.auto_retire` task after `auto_retire_days`. Distinct from `LifecycleState.RETIRED` (living retirement, undesigned).
_Avoid_: delete, archive, shelve (for the death release)

**Death-kudos** (#2287):
The capped graceful-death earning channel on account kudos: witnesses honor how the player handled the death; scaled grants (GM/staff 50%, participants 5% of lifetime XP spend) aggregate-capped at 100% of lifetime spend, with post-cap trickle floors. Window: death → retire.
_Avoid_: death XP, legacy XP, inheritance

**Certain death (deferred)** (#4098):
A death that would otherwise be immediate but is held until a narratively appropriate
moment ends, so the character keeps acting through the decisive beat instead of dying
mid-action. Soulfray's `character_loss` consequence is the first (and currently only)
source: when its death check fails and the failure pool draws a death row (#5424), under an
active `death_deferred` condition (Audere, Audere Majora) it sets
`CharacterVitals.death_certain_pending` via `defer_or_apply_certain_death` instead of
killing synchronously. Resolved by `apply_pending_certain_death` from the existing
condition-expiry seam when the LAST deferring condition ends - ordinarily the
encounter's close - backstopped at encounter cleanup; both the defer and the
resolution honor story protection. Soulfray itself can only ever reach a
`character_loss` consequence inside a combat encounter - a scene cast, a social
action, a battle, or an out-of-combat reactive spend is always non-lethal. A dispel
that removes the deferring condition mid-fight resolves the pending death right then,
not at the encounter's end - deferral is tied to the condition's lifetime, not the
encounter's.
_Avoid_: pending death (ambiguous with the pre-existing `death_deferred_pending`
CHARACTER_KILLED-suppression flag, a different mechanism), scheduled death.

**Health by level** (`LevelHealth`, #6078):
Staff's hand-typed health for each level, one row per level with a cell each for a character, a
mook, an elite and a boss. A filled character cell replaces what her class gives, and stamina
still adds to it. A filled enemy cell replaces the tier's `base_health` for an enemy of exactly
that level. A blank cell keeps the older calculation.
_Avoid_: health curve, health multiplier.

**Dying window** (`CharacterVitals.aging_death_ic_deadline`, #2756): the in-game days a
character has left once Frailty has driven their health through the aging floor. It opens
with a deadline; the death sweep resolves it when the game clock passes that deadline. A
clock jump made by staff moves the deadline by the jump's length, so the days left are the
same after as before (#5248, ADR-5248).
_Avoid_: death timer, countdown.
