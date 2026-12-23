# Combat

Combat is the turn-based fight between player characters and the opponents a GM, a
technique or a mission puts against them. An encounter runs in rounds: every player character
declares, then the whole round resolves at once. This doc covers how a fight starts and ends,
what a character can declare, how attacks and boss fights work, and how intensity and control
move during a fight.

Code: `src/world/combat/`. Game logic lives in the service functions under
`world/combat/services/`, which `world.combat.services` re-exports.

Related docs:

- `docs/architecture/combat-resolution-loop.md` has the resolution loop with its diagrams,
  wind-ups, sustained actions, movement and reach, cover, NPC tactics, and the battle map.
- `docs/systems/COMBAT_DEFENSES.md` has damage, armor, the defense roll, dodging, area
  attacks, guarding with Interpose, barriers, and strike-back.
- `docs/systems/areas.md` has positions and Ramparts.
- `docs/systems/conditions.md` has conditions, compulsions and designated conditions.
- `docs/systems/magic.md` has technique casting, Fury, and the damage identity lanes.
- `docs/systems/covenants.md` has vows, their added effects and their situational perks.
- `src/world/combat/AGENT_GLOSSARY.md` defines the terms.

## Encounters

### How a fight starts

A hostile cast starts an encounter, or joins the one already under way in the scene
(`cast_seed.seed_or_feed_encounter_from_cast`). An encounter accepts new casts while it is
declaring or between rounds. A new one is a moderate-risk party fight with the default
escalation curve. A player character who is the target of the cast stands in it as an
Elite-tier opponent that mirrors them. The seeding also asks for the risk acknowledgement,
refuses a caster the GM has removed from the fight, and activates the scene's stakes, leaving
out quietly any stake a boundary blocks. A Technique Entrance seeds a fight the same way; see
"Technique Entrance" in `magic.md`.

A character who is not fighting is seated when their harmless cast lands on an ally who is
already embattled (`seat_caster_for_benign_intervention`, ADR-0119). Seating adds no opponent,
locks no stakes and declares no action, because the cast has already resolved.

Some facts about the start are recorded on the encounter when it is created, and covenant
perks read them:

| Field | Meaning | Who sets it |
|---|---|---|
| `opened_from_parley` | The fight broke out of a talking scene. It stays true for the whole fight. | A hostile cast that creates an encounter in an active scene with no battle behind it, and a standoff that either side breaks |
| `initiated_by_pc_side` | Who struck first. Blank means unknown or neither side, and a perk that asks for one side never holds on a blank. | True from a hostile cast that creates the fight; true or false when a standoff breaks |
| `on_chosen_ground` | The room holds a prepared ground whose preparer is present (`chosen_ground.compute_on_chosen_ground`). It never changes afterwards. | A hostile cast, a lethal duel, and a battle place. A player duel never sets it. |
| `is_champion_duel` | A champion duel within a battle. | `world.battles` only |

`CombatOpponent.affinity` types a generic NPC that has no aura. A perk about the attacker's
affinity reads that field first and the attacker's `CharacterAura` only when it is blank. The
NPC attack's defense roll is the one defense check that passes the attacker to the perk
resolver (`resolve_npc_attack`, ADR-0153 and ADR-0154).

### Who is in the fight

A fighter has one participant row per encounter. Leaving or fleeing and then coming back
reactivates the same row, so what the fight recorded about them carries over. A participant a
GM removed returns only when a GM adds them. Joining records the character as a scene
participant.

### Round pace

The encounter's pace decides when a round resolves. Under the Ready pace it resolves as soon as
every active participant has readied an action (`maybe_resolve_on_ready`). Under the Timed pace
a sweep resolves it on a clock, and switching to Timed during declaration restarts that clock.
Changing risk or stakes does not rescale opponents already on the field. The GM sets the pace,
the escalation curve and the other settings through `update_encounter_settings`; clearing the
curve also removes its room triggers. The curve catalog is readable only by GMs and staff.

### How a fight ends

`complete_encounter` is the one way an encounter completes, whether a round ends it or a GM
does. An encounter is over when no hostile opponent is still standing (opponents who were won
over do not count, and allied summons do not block the end) or when no player character can
act. A GM ending the fight marks it abandoned, which skips aftermath rules and counters.

`beat_wiring` decides which story beat, if any, a finished fight grades. It grades at most one:
the encounter's own `story_beat` while that beat is still unsatisfied, else the scene's running
beat when the beat is itself the fight. A fight with neither grades nothing. A fight that was
fled or abandoned never grades a beat, and a mission's deed encounter grades the mission route
instead.

## Opponents

### Allegiance

`CombatOpponent.allegiance` is stored as Enemy or Ally, and only summons and companions are
stored as allies. A charm, a turn or a calm never writes the field: the side an opponent is
really on is worked out from its active conditions (ADR-4091).
`combatants_hostile_to(actor)` returns the participants and opponents hostile to an actor by
that effective side. An allied summon attacks enemy opponents
(`CombatOpponentAction.opponent_targets`), and its blows skip the player survivability
pipeline.

### Level

A level typed by a GM wins. A blank level is the named character's own level, else the level of
the creature template or companion kind, else the scene's level, else 1
(`resolve_opponent_level`). A typed level is held to the GM's rank limit
(`check_level_refusal`). A spell's summons do not follow this: a summoned ally is level 1.

### Adding and removing

`add_opponent` scales health from the opponent's tier when no `max_health` is given. Passing
`max_health` turns that off: the opponent gets no soak and no phases. Naming an existing
character or persona as the opponent asks the custody gate when an account is acting.

`spawn_from_creature_template` puts a bestiary entry on the field with its phases and break bar.
GMs reach it through the `spawn_creature` action, telnet `encounter spawn`, and the bestiary
catalog (`/api/combat/creature-templates/`). The catalog is for GMs and staff and shows no
phase or break bar details, so browsing it does not spoil a boss.

`remove_opponent` is a GM pulling an opponent from the fight. It marks the row Removed, grants
no legend or loot, breaks any engagement lock and fizzles the opponent's wind-ups, and can
complete the encounter. Opponent rows are never deleted.

### Morale

An opponent's morale is a pool that the fight drains. A faltering opponent skips the threat
entries marked `requires_steady`, and a broken one retreats (ADR-4609). Some tiers have no
morale of their own, and they resist rather than being immune.

### What players see

The opponent payload gives GMs and staff the boss's phase count, damage multiplier, break bar,
vulnerability rounds and morale. Everyone else gets only the booleans for an enraged boss and a
broken wall, which the room has already been told.

## Declaring and resolving a round

A participant has one action a round. Every declaration writes it through
`upsert_round_action`, which also drops any object action or volatile target declared earlier
in the round. An object action counts as the round's declared, ready action.

Starting a round resets the per-round reaction and dodge counts, refills barrier pools, ticks
the escalation curve and dissolves mentor bonds that the adjusted character has outgrown.

The stakes of an encounter can feed it too. A `StakesEscalationModifier` row for a stakes level
adds intensity on each escalation tick, surges once, and names a default curve that a new
encounter at that level takes when nobody chose one.

When a round resolves, a compelled character's resist roll comes first, then boss windows are
held, then NPCs choose their actions. The round then starts (upkeep is paid and combos are
detected), passive abilities fire, everyone acts, declared object actions and clashes resolve,
the break bar is assessed, and the round's conditions tick. Under the Timed and Manual paces the
room is told the name of a player character who declared nothing. See
`combat-resolution-loop.md` for the loop in detail.

A few declarations have their own rules:

- **Use an item** takes the round's action. The character must be holding the item, and the
  declared target is passed to the item's use.
- **Succor** always names one ally. There is no "any ally" form.
- **Interpose** may name an ally or guard anyone, and may carry a protective technique the
  character knows. A redirecting technique declares where the saved damage goes: an opponent,
  an object, or away when neither is given. Soulfray consent for a reaction is given here,
  because a reaction fires during someone else's action and cannot stop to ask.

## Strikes

### The basic Strike

Any character can attack an opponent with no technique, using one equipped weapon or their bare
hands (`declarations/strike.py`). Each equipped weapon is a choice, including a natural weapon
that a gift grants. A ranged or thrown Strike reaches anywhere in the room; any other reaches
the striker's own place or the next one.

The striker rolls to hit with the check type for the weapon's kind
(`STRIKE_CHECK_TYPE_BY_ARCHETYPE`), using that weapon's stat, never the strongest weapon
equipped. A hit then rolls impact against the target's toughness, and the damage comes from the
damage level (see `COMBAT_DEFENSES.md`). "Strike: base damage" modifiers add to every landed
Strike. Bare hands add only the modifiers scoped to bare hands on top of that. A landed Strike
wears the weapon.

Each roll is kept with what it showed at the time (the skill rating, stat and weapon), and the
breakdown is served only to the roller's own account and to staff.

A character can also Strike a thing in the room. That is the impact roll alone against the
thing's toughness.

### Thrown and enchanted Strikes

A one-handed melee weapon marked `can_be_thrown` is offered twice: held and thrown. A thrown
Strike uses the Thrown Attack check, the thrown stat, ranged reach and the wind penalty, and
deals only the "Strike: thrown damage" share of the weapon's part.

A technique that enchants a strike (`Technique.enchants_strike`) can only be cast into a
Strike. The order is: pay the cast, make the technique roll, add the technique's to-hit line to
the hit roll, roll the hit, then deal damage (`declarations/enchanted_strike.py`). The cost is
paid on every attack, and a failed technique roll still pays and leaves a plain Strike. The
weapon's part and each typed part are slices of one damage level, and each meets the target's
toughness for its own type. The Strike's impact roll never scales a typed part's level, and the
technique roll never scales the weapon's.

### Missing builds intensity

Intensity helps attacks. An attack is anything aimed at an opponent or a volatile object, or a
joust pass (`is_attack_on_opponent`). The "Intensity: to hit per point" value times the
character's combat intensity is added to the attack roll, and the same figure helps the defense
and toughness rolls and damage and healing. A missed attack raises intensity, at most once a
round, and the room is told nothing about it (`record_miss_intensity`).

## Techniques in a fight

### Choosing a destination

A technique that makes a wall, moves a target or otherwise needs a place declares it with the
cast. `position_target_shape` says whether it takes one place or a pair. The place must be in
the encounter's room and within the technique's reach. The chosen places are stamped on the
condition before `CONDITION_APPLIED` fires, so reactive handlers can read them in the same
event. A web cast outside combat has no picker for this.

### Volatile objects

A volatile object is one whose property has a detonation. It can be set off by a guardian's
redirected blow, by a successful object action, or by a technique cast at it, and all three go
through `detonate_volatile_object` (ADR-4154-A). Only active enemy opponents at the object's
place are caught; player characters and allies are not. A technique can be cast at an object
only when a capability the technique itself grants applies to it and the technique reaches the
object's place. In a fight, an object action needs the character at the object's place or one
step away. Setting an object off spends it.

### Vow added effects

`VowAddedEffectFiring` records each firing of an added effect that is limited to once a round or
once a fight. A firing is recorded only when a cast lands, and a cast bounced by a ward does not
count. See "Vow added effects" in `covenants.md`.

## Damage

An attack on an opponent goes through `apply_damage_to_opponent`, and one on a player character
through `apply_damage_to_participant`. `COMBAT_DEFENSES.md` describes the pipeline. Three rules
apply on top of it:

- **Condition interactions.** A condition on the target can raise or lower damage of a type, or
  be consumed or changed by it. The summed percentage on an opponent is limited to
  `ENEMY_LANE_CAP_PERCENT` each way, and the room is told only when a condition is removed or
  transforms. See "The Damage Identity" in `magic.md`.
- **Execute.** A damage profile can scale a hit by the health the target was already missing.
- **Bounced damage.** `bypass_pre_apply=True` skips Rampart, the pre-damage triggers and
  guardians. Reflected and redirected damage uses it so that a bounce cannot start another one.

Wind lowers the roll of a ranged or thrown attack made in a windy room, and adds the same amount
to a player character's defense against an NPC's missile attack (`wind_penalty`, ADR-0129).

A Rampart over the target's place takes its chip first. While a ward clash is holding that
Rampart, the clash's progress is the Rampart's integrity.

## Reactive costs and upkeep

Reactive conditions cost anima. `drain_reactive_upkeep` takes each one's per-round upkeep from
whoever cast it, at the start of the round. When the payer cannot pay, the ward lapses and the
payer, the bearer and the room are told. A participant with no anima row is skipped altogether,
including any ward an ally cast on them. When the caster consented to Soulfray for that ward and
can still act, the ward holds, the pool goes into deficit and Soulfray builds (ADR-0255). A
reactive fire follows the same consent rule.

A condition whose category grants intangibility makes its bearer block nobody's way
(`is_intangible`). It does not stop attacks from targeting them.

## Mounted combat

A mount is a companion plus the Mounted condition, which gives no bonus by itself (ADR-0126).
The rider dismounts by choice, on leaving the encounter, or when the companion falls.

- **Charge** needs the Mounted condition and a target at least one place away and within the
  "Charge: reach" effect. The rider moves onto the target and then attacks as usual, with the
  charge's to-hit and damage effects added. A lance doubles the base values only, so it never
  cancels a penalty.
- **Joust** is for a duel between two mounted characters who both carry a lance. Each rolls
  once, and the gap between the success levels decides the pass. The winner deals a damage level
  read at a narrow or a decisive grade, mitigated by the loser's toughness. A decisive pass also
  unhorses the loser. A tie hurts neither side, and a lost pass counts as a miss. Each side's
  roll is a deliberate cast that a place can resist.

A lance used off horseback takes `LANCE_UNMOUNTED_PENALTY`.

## Boss fights

### The break bar

A boss's break bar is worn down by what the party does in a round (ADR-0160). Six kinds of act
feed it: damage, a combo, a critical hit, winning a lock clash, a new behavior-altering
condition on the boss, and newly suppressing one of its lieutenants. Each player character
counts once per kind per round, and a kind and effect type the fight has not seen before counts
extra. A combo adds its bonus damage. `BreakBarContribution` is the record.

A lieutenant (`CombatOpponent.reinforces` names its boss) divides the round's wear while it is
still acting freely. An idle, broken, controlled or locked lieutenant does not. A round that
wore the bar at all always wears it at least one unit, so lieutenants slow the break but never
prevent it.

The bar's threshold is never set below a floor based on the number of Soulfray stages, so a
boss fight lasts long enough for casters to reach Soulfray (`minimum_break_bar_threshold`).
When the bar breaks, the room celebrates the contributors it could see helping.

A boss also resists a parley's decisive calm by one success level.

### Phases

A boss advances a phase when its health falls to the phase's trigger. The new phase swaps its
threat pool and soak and resets probing, and the room is told the phase's description.

### Holding the window

A boss whose vulnerability window is open, and that a player character holds with a lock or
that is charmed, turned or calmed, plans no attack that round. Under a party lock the window
also stops counting down (`services/boss/window_hold.py`).

## Intensity and control

### Dramatic surges

Every burst of intensity goes through `apply_dramatic_surge`, which needs a combat engagement
for this encounter and records a `DramaticSurgeRecord` so that one cause surges once. An
escalation curve sets the amounts. Surges come from an ally falling or in mortal peril, a hated
foe, high stakes, a boss's phases and break, a missed attack, a companion's fall, an
emotional condition, a GM, and the rolled causes below. A GM's stated reason is stored and never
told to the room. `docs/architecture/runtime-modifiers-audere.md` covers escalation and surges.

### Rolled surges

A taunt, a Rally, a hurt bonded ally and digging deep raise intensity through a roll with
degrees of success (ADR-4737). Each needs a `SurgeTuning` row with bands, which the
default-rows button creates. With no tuning, no band or no escalation curve, nothing happens.
The hurt-ally cause also needs its flow and trigger definition, which the same button makes.

The rules staff should know:

- A better outcome must never give less than a worse one (`surge_bands.validate_surge_bands`).
  An outcome with no band of its own uses the nearest worse band.
- A band worth nothing (no intensity, control change or condition) writes nothing and leaves the
  round's chance open. One with only control or a condition is recorded but not announced.
- A rolled cause surges once a round for each person who caused it.
- A player character's taunt of another is resisted by the target's own roll, against the
  taunter's rating. An authored NPC taunt entry affects player characters only.
- A Rally's own roll picks the band, and a successful Rally also gives the ally free dig deeps.
- A bystander sees the narration of a surge and nothing about the roll.

### Digging deep

Digging deep is an immediate act: once a round, during declaration, with a combat engagement and
an escalation curve (`dig_deep.dig_deep`). It spends a free dig deep if the character has one,
else fatigue, and a failed roll still costs. It may name one of the character's resonances, and
that kindled strength raises the result. The offer is sent only to the character's owner.

### Fury

A character can surrender control for intensity on a cast. See "Fury" in `magic.md`. A fight
and Fury use whatever engagement the character already holds, so a challenge or mission
engagement counts.

### Emotional conditions

A condition stage with `intensity_per_round` feeds its bearer's intensity at the start of each
round, when the encounter has an escalation curve. Which conditions feed is that field, never a
name, and NPCs are never fed. The character is told privately.

### Losing control

A compelled player character whose action is not an attack rolls to resist when the round locks
(`compulsion.py`, ADR-4802). The result lets the action go ahead, lets it go ahead at a penalty,
or replaces it with an attack. An idle compelled character attacks. NPCs never roll. A charge, a
joust, a waiting strike and a cast at a volatile object count as attacks; an attack declared
together with a Rally does not. Leaving the fight and changing back from another form roll at
once, and a failed roll waits until the next round, or the compulsion's retry time outside a
fight. When several compulsions apply, the most severe governs.

An ally who declared a Rally on the character can steady a failed first roll with a second one,
if the ally can act, is not compelled, holds the steadying capability and has the anima. The
ally with the biggest bonus is the one who does it. The compulsion's own rows are described in
`conditions.md`.

The participant payload carries the compulsion card for its owner only. Rosters and ally
pickers show the persona a character presents, so a disguise holds, and a mask with no portrait
shows none.

### Social maneuvers

`SocialManeuverConfig` names the check type for Taunt, Demoralize and Parley and the conditions
a successful Rally and Taunt leave. Nothing is found by name, and an unset entry means that part
does nothing. A scene Taunt and a fight Taunt are one action (ADR-5328): a landed taunt leaves
the Taunted condition through `apply_taunted`, with a severity taken from the roll's success level.
A player character who fails to resist a taunt carries it too.
