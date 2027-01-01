# Combat

Combat is the turn-based fight between player characters and the opponents a GM, a
technique or a mission puts against them. An encounter runs in rounds: every player character
declares, then the whole round resolves at once. This doc covers how a fight starts and ends,
what a character can declare, how attacks and boss fights work, how duels work, and how
intensity and control move during a fight.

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
- `docs/systems/companions.md` has mounts and what a fallen companion costs.
- `src/world/combat/AGENT_GLOSSARY.md` defines the terms.

## Encounters

### How a fight starts

A hostile cast starts an encounter, or joins the one already under way in the scene
(`cast_seed.seed_or_feed_encounter_from_cast`). An encounter accepts new casts while it is
declaring or between rounds. A new one is a moderate-risk party fight with the default
escalation curve. A player character who is the target of the cast stands in it as an
Elite-tier opponent that mirrors them. The seeding also records the caster's risk
acknowledgement, refuses a caster the GM has removed from the fight, and activates the scene's
stakes, leaving out quietly any stake a boundary blocks. A Technique Entrance seeds a fight the
same way; see "Technique Entrance" in `magic.md`. A duel with both its fighters takes nobody
else, so a hostile cast in its scene is refused unless both ends of it are the duelists.

A duelist's own body, and the body a cast at a player put in the fight, are opponents so that
others can hit them. No round action can take a fighter's own body as its opponent
(`refuse_own_body`, asked by `upsert_round_action`), and an area cast leaves the caster out (`aoe_opponent_candidates`).

A player character struck by the cast that opened the fight reads "You were attacked." and may
join (`may_join_after_attack`). The same offer goes to one struck in a fight already running.

A hostile cast at a character who would be pulled into a high-risk fight without having
acknowledged the risk waits for that character to accept, before anything is seeded
(`encounter_requiring_risk_acknowledgement`).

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
GM removed returns only when a GM adds them. A beaten fighter is out for good: they can neither
rejoin nor cast a hostile technique into that fight. Joining records the character as a scene
participant.

### Round pace

A duel between two players, and any fight in a scene with no GM, opens its own rounds and is put
on the Ready pace when round one opens (`fight_goes_on_by_itself`), unless staff pressed Begin
Round or had already set another pace. The GM opens the rounds of
every other fight, and the default pace is Timed.

Under the Ready pace a round resolves once every fighter who can act is ready or busy with a
longer technique or ritual (`maybe_resolve_on_ready`). It also waits for the player whom the
opening cast struck until they join, unless everybody else flees or holds a ritual. Under the
Timed pace a sweep resolves it on a clock, and switching to Timed during declaration restarts
that clock. "How a fight goes from round to round" in `combat-resolution-loop.md` has the flow.

Changing risk or stakes does not rescale opponents already on the field. The GM sets the pace,
the escalation curve and the other settings through `update_encounter_settings`. The curve catalog is readable only by GMs and staff.

### How a fight ends

`complete_encounter` is the one way an encounter completes, whether a round ends it or a GM
does. An encounter is over when no hostile opponent is still standing (opponents who were won
over do not count, and allied summons do not block the end) or when no player character can
act. A duel ends by its own rules; see [Duels](#duels). A GM ending the fight marks it abandoned, which skips aftermath rules and counters.

`beat_wiring` decides which story beat, if any, a finished fight grades. It grades at most one:
the encounter's own `story_beat` while that beat is still unsatisfied, else the scene's running
beat when the beat is itself the fight. A fight with neither grades nothing. A fight that was
fled or abandoned never grades a beat, and a mission's deed encounter grades the mission route
instead.

Completing a fight does the same work whichever way it ends:

- An abandoned fight skips the aftermath rules, the opponents' aftermath pools, the defeated
  companions and the counters. It still narrates, cleans up and sends the digest.
- A boss or hero killer at the party's average level or above is a notable foe. It pays one
  legend deed to everyone in the clash (`legend_settlement.settle_notable_foes`).
- Every ritual or technique still being held is broken, and nothing is refunded. A wind-up an
  opponent had not finished is left behind unresolved.
- A companion that fell in an EXTREME or LETHAL fight draws from the defeat pool. See
  "Resolving the defeat" in `companions.md`.
- Each participant who is active, fled or beaten gets a private digest of what the fight changed
  (`aftermath.py`). The participant payload carries the same digest to the owner, the scene's
  GM and staff, and hides a secret story beat from the owner. "Aftermath digest delivery" in
  `combat-resolution-loop.md` has the windows it reads.

## Duels

`DuelChallenge` is the one handshake for both kinds of duel (`duels.py`). Accepting it creates
the encounter. Declining or withdrawing it creates nothing.

- **Between two player characters.** `create_pvp_duel` seats both and gives each a passive
  mirror opponent that the other attacks. It can never be lethal. The rival's blows land on
  the mirror's health and never on the player's own. The server marks the viewer's own body
  (`is_viewer`), as it does for the body a cast at a player puts in a fight. The fight panel still
  shows that row, but offers it as no target, and does not offer the rival as somebody to
  protect. The rival's blows lower the body, and recoil or exhaustion lowers the character, so a
  duelist's own Health bar shows the lower one. For the rival the page knows the body's health
  alone and shows that. The map draws each player once. `duelSides.ts` answers which side every
  row is on.
- **A player a cast struck.** Once they join, they have a seat and a body too. The panel offers
  the body as a target and the seat as somebody to guard and heal, because their friends may
  join to help them. A cast's blows lower the body and an NPC's lower the character, and
  either can beat them, so the Health bars show the lower one. Another player is not sent the
  character's health, so for them the seat shows no bar. The map draws one token, an
  enemy to everybody else. The panel knows the viewer's own body by
  `is_viewer`, and that of anybody else by the `persona_id` on both rows. So the map draws
  another player who changes face mid-fight twice again, rather than tying the faces together.
- **A companion or a summon** is stored as an ally (`allegiance`), whoever it belongs to. The
  panel lists it under Allies, but in a duel only the viewer's own (`belongs_to_viewer`, from
  the server).
- **Against a significant NPC.** A GM proposes it (`create_lethal_duel_challenge`), and only the
  targeted player's own accept opens the lethal fight. A GM can never force a lethal fight on a
  character. The opponent must be Elite, Boss or Hero Killer tier
  (`SIGNIFICANT_NPC_TIERS`), and the proposal is held to the GM's danger limit. The player still has to acknowledge the lethal risk before acting.
- **A champion duel** in a battle has no challenge, because the champion chooses to fight. It
  calls `create_lethal_duel` directly. See `battles.md`.

A challenge is between the faces worn when it was sent. The inbox and telnet `duel` name those
faces, and the inbox sends a duellist's sheet id only to a viewer who may link the face. The
web proposal is `POST /api/combat/duel-challenges/propose_lethal_duel/`, open to staff and to
the scene's GM or owner. A finished scene refuses it, and refuses a new encounter
(`POST /api/combat/`). Telnet is `encounter duel`.

A duelist who yields loses (`yield_duel`). In a duel between two players, when the other
player is away, the same control ends the duel with nobody winning (`end_duel_without_winner`):
the fight is marked abandoned, so no aftermath rules or counters run, and staked beats take
their withdrawal branch.

One scene can hold several encounters. The web scene page shows the newest one that is not
completed and offers a chooser when there is more than one.

## Opponents

### Allegiance

`CombatOpponent.allegiance` is stored as Enemy or Ally, and only summons and companions are
stored as allies. A charm, a turn or a calm never writes the field: the side an opponent is
really on is worked out from its active conditions (ADR-4091).
`combatants_hostile_to(actor)` returns the participants and opponents hostile to an actor by
that effective side. An allied summon attacks enemy opponents
(`CombatOpponentAction.opponent_targets`), and its blows skip the player survivability
pipeline.

An opponent aims its blows when the round begins and makes them in its own turn. When it holds
a blow that could land on a player character, its side is read again in that turn
(`_rows_its_side_allows`). An opponent that was charmed, turned or calmed in between does not
land that blow. A calmed opponent that held such a blow does nothing for the round. A calmed
opponent that held only a move plan, such as battering a barricade, still carries that plan
out, because its side is not read. A charmed or a turned one keeps its move and any blow aimed
at another opponent; the dropped blow is not aimed at someone else that round, and no line is
printed for it. The same holds for a wind-up: one aimed at a player or at a place comes to
nothing when it comes due ("{name}'s wind-up loses its target and comes to nothing!").

### Level

A level typed by a GM wins. A blank level is the named character's own level, else the level of
the creature template or companion kind, else the scene's level, else 1
(`resolve_opponent_level`). A typed level is held to the GM's rank limit
(`check_level_refusal`). A mission's opponent line with no level of its own takes the mission's
level in place of the scene's (`spawn_opponent_lines`). A spell's summons do not follow this
order: a summoned ally is level 1, and a being's avatar takes the party's average level.

### Adding and removing

`add_opponent` scales health from the opponent's tier when no `max_health` is given. Passing
`max_health` turns that off: a stat that is not passed takes a plain default (no soak, one
action a round), and no phases are made. Naming an existing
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

### Displays of power

An earned display shakes the enemy opponents who witness it: their morale falls once per
caster and move, and allied NPCs take heart (spectacle, ADR-4147, `combat/spectacle.py`).
The kinds (`SpectacleKind`) are Audere entry, a Crossing, an ultimate, a critical technique
and an action that removes a large share of the enemy side's health. A caster in Audere or
Audere Majora counts extra levels (`check_level_bonus` on the threshold rows) when the hit
is compared with the opponent's level, and an ultimate never fails
(`floor_ultimate_check`).

`SpectacleConfig` (one row, made with working defaults) holds the hits and thresholds,
`SpectacleRecord` the once-per-move memory, and `SpectacleReactionLine` the staff-authored
flavour that plays when no GM runs the scene (Required content entry
`spectacle-reaction-lines`). All three have admin pages. Combat and Audere post the lines
after commit (`deliver_spectacle`), only to those who saw the caster when the cast was
concealed (#5618). A casting press in a standoff returns them with the press result (see
[standoffs.md](standoffs.md#display-of-power-and-morale-4147)). Each opponent and standoff
group shows a public `morale_state`.

### What players see

The opponent payload gives GMs and staff the boss's phase count, damage multiplier, break bar,
vulnerability rounds and morale. Everyone else gets only the booleans for an enraged boss and a
broken wall, which the room has already been told.

## Declaring and resolving a round

A participant has one action a round. A declaration of that action writes it through
`upsert_round_action`, which also drops any object action, volatile target or technique wind-up
declared earlier in the round. A Rally rides beside the action and does not go through it. An
object action counts as the round's declared, ready action.

Starting a round resets the per-round reaction and dodge counts, refills barrier pools, ticks
the escalation curve and dissolves mentor bonds that the adjusted character has outgrown.

The stakes of an encounter can feed it too. A `StakesEscalationModifier` row for a stakes level
adds to the fight's intensity on each escalation tick, surges once, and names the curve of a fight
at that level when nobody chose one and none is suggested for its kind.

When a round resolves, a compelled character's resist roll comes first, then boss windows are
held, then NPCs choose their actions. The round then starts (upkeep is paid and combos are
detected), passive abilities fire, everyone acts, declared object actions and clashes resolve,
the break bar is assessed, and the round's conditions tick. Under the Timed and Manual paces the
room is told the name of a player character who declared nothing. See
`combat-resolution-loop.md` for the loop in detail.

A few declarations have their own rules:

- **Use an item** takes the round's action. The character must be holding the item, and the
  declared target is passed to the item's use.
- **Succor** always names one ally; there is no "any ally" form. It shelters that ally from a
  hazard's tick, and scene rounds use the same grading (`mechanics/succor_shared.py`). A clean
  shelter stops the whole tick, a partial one stops the succorer's "Succor: partial protection"
  share of it, and a failure stops nothing.
- **Interpose** may name an ally or guard anyone, and may carry a protective technique the
  character knows. A redirecting technique declares where the saved damage goes: an opponent,
  an object, or away when neither is given. Soulfray consent for a reaction is given here,
  because a reaction fires during someone else's action and cannot stop to ask.

- **Mark** (`declare_mark`) points out an opponent for covenant-mates. It is free and does not
  take the round's action (ADR-0003). There is one mark per participant per round, and marking
  again moves it. Everyone who can read the encounter sees the marks. The only rule that reads
  them is the vow situation `TARGET_IS_MARKED_BY_ALLY`.

### Combos

`scan_round_combos` lists the combos taking shape in the round's declarations and marks each
slot as filled or open. A partly filled combo is listed only when an active player character in the
fight knows it, so the party can see what is missing while the round is still open. A combo
nobody knows appears only when every slot is filled and the combo can be discovered in combat.
Upgrades are checked again at resolution, so a changed target or a contributor who can no longer
act loses the rider.

### Round order and NPC plans

Combatants act in order of speed rank. A combatant's turn-order conditions move them earlier or
later, for player characters and opponents alike (`effective_speed_ranks`).

Resolving a round selects actions for the NPCs if nobody has, and then plans any opponent still
lacking a plan, so no opponent stands idle. An opponent moves on the battle map and then
strikes. Melee reach is real for both sides. "Movement and reach", "Cover, the waiting strike and
grounding" and "NPC tactics and the progress guarantee" in `combat-resolution-loop.md` have the
rules. Movement by capability, held ground and the map drawing are in `areas.md`.

## Wind-ups and held actions

Both sides can commit to something that lands in a later round. The flows are in
`combat-resolution-loop.md`; these rules matter to whoever authors them.

**An opponent's wind-up** is a threat entry with `windup_rounds` above 0. It creates a
`PendingOpponentAttack` in place of this round's action.

- `windup_telegraph` may use `{opponent}` and `{target}`. The line always names a target: if the
  text has no `{target}`, a clause naming it is added. Blank text uses a generic line.
- A vow role with `calls_out_windups` calls one wind-up per round automatically. A player
  character who damages a winding-up opponent weakens the attack, twice as much when it was
  called out. Enough hits cancel it.
- The vow situations `ENEMY_WINDUP_UNDERWAY` and `ENEMY_WINDUP_CALLED_OUT` hold while an
  opponent in the fight has a wind-up that has not landed.
- Every viewer of the encounter sees the pending attacks, soonest first, on the web and in bare
  telnet `combat`.

**A player character's held action** is a technique with `windup_rounds`, or a ritual whose
check config has `sustained_rounds`. It is a `SustainedAction`.

- Holding it takes the character's action. A Rally is refused from the declaring round until it
  lands, and every other new declaration (a maneuver or a flight included) from the next round.
  In the declaring round a technique wind-up can be replaced and a ritual cannot. A Concentration roll
  made once, at declaration, sizes a pool of damage (`roll_sustained_absorption_budget`).
  Hits wear the pool down, and the commitment breaks when
  the pool is spent. Components and anima are not refunded.
- A ritual performed with arguments resolves at once, because a held commitment cannot store
  them (ADR-0007).
- A ritual performed while something else is already held also resolves at once.

A threat entry or a technique may carry `hit_narration` and `miss_narration`, the first sentence
of the outcome line. Both must use `{actor}` and `{target}`, and blank text uses the default.

### Thrown through the air

A threat entry with `sends_flying` that damages a player character applies the Sent Flying
condition (ADR-0162). Anyone holding an Interpose for that character catches them with no roll,
which counts as one of the catcher's reactions. An uncaught character is resolved at the end of
the round: they go over the edge if the room has a chasm, and otherwise take half the damage
again. The vow situation `ALLY_SENT_FLYING` holds while a covenant-mate in the fight is in the
air. The condition is seeded by the `combat` seed cluster.

## Guarding and reactions

`COMBAT_DEFENSES.md` describes dodging, area attacks, Interpose, standing guards, the healer's
reactive save, barriers and strike-back. Reactions have no cap. Each one in a round makes the
next one's roll harder.

The `reactive_challenges` seed cluster creates the Interpose, Succor, fall-catch and redirect
content. No cluster seeds the Defend passive technique (`ensure_defend_content`), because the
technique is authored content.

## Conditions in a fight

Combat reads a condition's effect by its fields, never by its name, and for both sides:
drawing attacks, turn order, damage over time, barriers and reflection, provoke, standing
guard, strike-back, knockout grace and once-only use. The table in "Condition effects combat
reads" in `conditions.md` says what each field does. A provoke or a standing guard applied in
one round first works in the next, so give it at least two rounds.

## Strikes

### The basic Strike

Any character can attack an opponent with no technique, using one equipped weapon or their bare
hands (`declarations/strike.py`). Each equipped weapon is a choice, including a natural weapon
that a gift grants. A ranged or thrown Strike reaches anywhere in the room; any other reaches
the striker's own place or the next one.

The striker rolls to hit with the check type for the weapon's kind
(`STRIKE_CHECK_TYPE_BY_ARCHETYPE`), using that weapon's stat, never the strongest weapon
equipped. Where the striker's combat style fits the Strike, the style's hit stat replaces the
weapon's and the style's skill adds. A hit then rolls impact against the target's toughness, and the damage comes from the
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
round, and the room is told nothing about it (`record_miss_intensity`). A successful technique
that deals no damage is not told as a miss.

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

The encounter payload lists the volatile objects with the presented names of the enemies each
would catch. A character who can be set off is named by the face they wear, in the payload and
in the room's lines. A viewer whom the object id would tell who is under the face gets a persona
id instead, and sends that back to target them (#5403). Telnet is `apply <capability> to
<object>` and `cast <technique> at <object>`.

### Vow added effects

`VowAddedEffectFiring` records each firing of an added effect that is limited to once a round or
once a fight. A firing is recorded only when a cast lands, and a cast bounced by a ward does not
count. See "Vow added effects" in `covenants.md`.

## Damage

An attack on an opponent goes through `apply_damage_to_opponent`, and one on a player character
through `apply_damage_to_participant`. `COMBAT_DEFENSES.md` describes the pipeline. Three rules
apply on top of it:

- **Condition interactions.** A condition on the target can raise or lower damage of a type, or
  be consumed or changed by it. The summed percentage on any target is limited to
  `ENEMY_LANE_CAP_PERCENT` each way, and the room is told only when a condition is removed or
  transforms. See "The Damage Identity" in `magic.md`.
- **Execute.** A damage profile can scale a hit by the health the target was already missing.
- **Bounced damage.** `bypass_pre_apply=True` skips Rampart, the pre-damage triggers and
  guardians. Reflected and redirected damage uses it so that a bounce cannot start another one.

Wind lowers the roll of a ranged or thrown attack made in a windy room, and adds the same amount
to a player character's defense against an NPC's missile attack (`wind_penalty`, ADR-0129).
The amount is half a rank, one rank or two ranks at the shooter's own level (#6099).

A Rampart over the target's place takes its share of a hit first. While a ward clash is active on
that Rampart it takes no share, because the clash wears it down: the clash's progress is the
Rampart's integrity.

## Reactive costs and upkeep

Reactive conditions cost anima. `drain_reactive_upkeep` takes each one's per-round upkeep from
whoever cast it, at the start of the round. When the payer cannot pay, the ward lapses and the
payer, the bearer and the room are told. A participant with no anima row is skipped altogether,
including any ward an ally cast on them. When the caster consented to Soulfray for that ward and
can still act, the ward holds, the pool goes into deficit and Soulfray builds (ADR-0255). A
reactive fire asks a different question. In a fight it reads the payer's own
`dodge_into_soulfray` setting, which is on by default. Outside a fight it reads the consent
stored on the ward.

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

A lance used off horseback takes `LANCE_UNMOUNTED_PENALTY`, one rank at the attacker's own level.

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

A boss whose vulnerability window is open, and that the party holds with a sustained lock clash or a
clash-lock condition (not an engagement lock) or that is charmed, turned or calmed, plans no attack that round. While the boss is held in any of
these ways its window does not count down (`services/boss/window_hold.py`).

### Engagement locks

An `EngagementLock` pairs one player character with one opponent for a duel inside the fight.
While it is active, that opponent targets only that character. A lock forms when a character's
threat passes the opponent's `auto_lock_threshold`. `combat engage <opponent>` raises the
character's threat past it, so the lock forms at the next NPC selection. It breaks on the
opponent's defeat or removal, on `combat disengage`, or when the character flees.

A second character who damages a locked opponent interferes. The attack resolves normally, the
lock stays, the lock's `break_in_consequence_pool` fires and the locked character surges. This
happens once per pair per encounter only when the encounter has an escalation curve. Without a
curve the pool fires on every such hit, so author it to be safe to repeat.

## Intensity and control

### Dramatic surges

Every surge goes through `apply_dramatic_surge`, which needs a combat engagement for this
encounter and records a `DramaticSurgeRecord` so that one cause surges once. An
escalation curve sets the amounts. Surges come from an ally falling or in mortal peril, a hated
foe, high stakes, a boss's phases and break, a missed attack, a companion's fall, an
emotional condition, a GM, and the rolled causes below. A moment that belongs to the whole fight
(`FIGHT_WIDE_KINDS`: a fall, a blow that could kill, a mortal peril, a hated foe, high stakes, a boss's
phase, enrage or break, a GM's beat) goes through `lift_the_fight`, which raises
`CombatEncounter.intensity`, the number every fighter shares and an Audere asks for (ADR-6136). The
other causes raise one character's own.

How fast a fight climbs, and how much each moment adds, is its curve: `CombatEncounter.curve`
(ADR-6175). That is the `EscalationCurve` its GM picked, or the one `suggested_curve` works out
each time it is read. What the fight decides in its story comes first, then a boss in it, then a
duel (`EscalationCurve.suggested_for`), then the default curve of its stakes level. Rounds,
knockouts and boss moments stop at the curve's `ceiling`. A blow that could kill, a character
starting to bleed out and a GM's beat (`BIG_KINDS`) always count in full, and raise the ceiling by
as much for the rest of the fight (ADR-6186). A character who is struck down and bleeds out counts
once, for the bigger of the two, and a fight has one GM's beat. A non-lethal story never reaches what an Audere asks
for. Only GMs and staff are sent the curve's name, because it can say what the fight decides. Before
round one the encounter's `gm_climax` tells the story's Lead GM what the fight decides, or what is missing, unless a GM picked its curve. A GM's
stated reason is stored and never told to the room. `docs/architecture/runtime-modifiers-audere.md` covers escalation and surges.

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
- When the surged player made the roll (a taunt, a dig deep, an ally's hurt), the room's line
  carries that roll and everyone the line reaches can read it. The cause line and the surge's
  figures are shown only to the surged player, GMs and staff.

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
or replaces it with an attack. An idle compelled character attacks. The compulsion never aims at
a fighter on the characters' side, nor at a struck player who has not joined. NPCs never roll. A charge, a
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
does nothing. Taunt, Demoralize and Parley are rolled against the target's Composure. A mindless target adds a
large resistance and is not immune.

- **Rally** takes only the social action, beside a physical or mental action, and resolves after
  the rallier's main action. A social action, a whole-round maneuver or a held commitment takes
  its place. "One Rally, in a scene or a fight" in `conditions.md` says what it rolls.
- **Demoralize** drains morale.
- **Parley** is allowed only against a faltering or broken opponent, or one whose persona thinks
  well enough of the character. A success moves the NPC's disposition, a decisive success also
  calms it (a boss needs one level more), and a
  critical success against a broken opponent makes it give up.
- **Taunt** draws the opponent's attention to the taunter.

A scene Taunt and a fight Taunt are one action (ADR-5328): a landed taunt leaves
the Taunted condition through `apply_taunted`, with a severity taken from the roll's success level.
A player character who fails to resist a taunt carries it too.

## Web and telnet access

Telnet uses `combat` and `strike`; `encounter` is the GM's command. The web uses `/api/combat/`
and, for maneuvers with no route of their own, the generic action dispatch with a `combat_*`
registry key. Both reach the same actions.

A web page reloads the fight when it changes. A telnet player is sent a line of text instead, and
browser sessions do not get that line. Each fighter reads that the fight has begun and that each
later round has begun (`begin_declaration_phase`). A player whom the opening cast struck reads how
to join. A challenger reads that the duel was accepted (`accept_challenge`).

While the fight goes on, `look` puts "(fallen)" after a beaten opponent's name
(`fallen_opponents`). Each body keeps the rows this reads (`cached_opponent_rows`), so a second
look asks the database nothing. The body made for an opponent is deleted when the fight ends,
unless it has a character sheet (`delete_ephemeral_npc`). A won-over opponent's body may stay a
little longer (`won_over.py`). Code that only reads a character must therefore never create a
character sheet.

| Who | May do |
|---|---|
| Any signed-in account | List and read the encounters of scenes it may view (staff see all), and list its own duel challenges |
| A character in the scene's room | Join |
| A participant | Declare, ready and use the maneuver routes. Staff get no bypass and must be added first. |
| Staff, or the scene's GM or owner | Create an encounter, or propose a lethal duel |
| Staff, or the scene's GM | Run the encounter: rounds, adding and removing, settings and ending |

A player's request acts for one character's seat, the one in that tab, never for another
character of the same account.
