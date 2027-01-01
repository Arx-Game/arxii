# Combat Defense Composition

Three defense modes layer in the damage pipeline. They compose — they are not
mutually exclusive. A character in plate with a force-field still rolls a defense first: a
Success or better avoids the hit (#5424), and a hit that lands meets the barrier pool and then
her toughness.

## Defense is the target's toughness (#5424)

A hit is mitigated once, by the target's toughness, and nothing else subtracts flat soak or
resistance from it. The pipeline is in `world/combat/services/damage_level.py`:

- The attacker gathers a damage level: the level its own check rating reaches, the
  technique's `damage_size`, the equipped weapon's level and every boost (pulls, kindling,
  burned resonance, covenant and charge terms, fight intensity and every line of the cast's
  power ledger: a vow's perks, a touchstone, a price, an affinity edge, the surroundings and the
  rest, ADR-5671).
  The rating is turned into a level once (`attacker_base_level`, which a heal's level shares). A
  check ladder with no rows, or a rating past its top row, raises `ModifierConfigError`, never
  reads level 0: `Action.run` logs it and refuses in the shared line, and the Required content
  probe lists the row above the highest level a character holds.
- A hit has one damage level however many damage parts it has. The base, the boosts and the size
  of every part count once (`DamageGatherer.levels`), the damage is read from that range once,
  and each part takes the slice its own size earns. A part keeps its own damage type, so it meets
  the toughness and resistance of that type alone. A hit of one part reads its own level.
- The hit's one impact roll is made against the target's toughness averaged across the parts'
  damage types, each weighted by the slice of the hit it takes, so the order the parts were
  authored in never changes the roll (`hit_toughness`).
- An impact roll against the target's toughness sets the grade. The attack's grade is the
  floor: a critical attack gives at least a Success, a Success gives at least a Partial
  Success.
- The damage is read inside the staff-set range for that level, at a fraction taken from the
  impact roll, then cut by `mitigation_percent(damage_level - toughness)`.
- A player character's toughness is its own level, worn armor, covenant terms and conditions.
  An NPC's is its level, tier offset, the extra levels its creature template's resistance
  profile gives against the damage type, its conditions and its soak. A vulnerability window
  lowers it by a full level share.
- Resistance and soak are toughness, the same way for every target (`toughness_level`). The
  damage-type resistance a creature's conditions carry (a vulnerability is negative) and a
  character's gift-thread resistance are points. `resistance_levels` turns them into a signed
  share of a level at the holder's own level width (`points_to_level_share`), so the same
  number counts for less against a higher level. A resistance the check ladder cannot place (no
  baseline rows, or points past the top authored level) raises `ModifierConfigError`, never reads 0:
  `Action.run` logs it and answers with the shared "cannot be done now" line, and the Required
  content probe for the check level baselines lists the largest authored resistance the ladder
  ends before. A page read (the combat detail, the vitals page) answers 200 instead: it logs the
  same line once and reports the status as `unknown` (`derive_status_for_a_page`). An opponent's `soak_value` (and its boss phase's)
  becomes a share of a level the same way, and so do the points a condition adds on the
  toughness check type and the level points of a character's own level: each raises
  `ModifierConfigError` where the ladder cannot place them, and the probe lists the largest soak and
  toughness condition the ladder ends before. Nothing subtracts a resistance or a soak from the
  damage afterwards.

The three authored effect fields are read as levels (#5424). `ignores_soak` gives the hit no
mitigation (`resolve_impact(..., ignores_toughness=True)`). `resistance_shift` takes that many
points, read at the target's level width, off the target's toughness for the hit
(`resistance_shift_levels`). `bypasses_wards` skips the barrier pool for the hit
(`wards_bypassed`, a context variable `absorb_pool` reads). All three are wired in
`TechniqueResolver._mitigated` and `apply_damage_to_opponent(bypass_wards=...)`.

**A flat amount with no damage level goes through toughness too.** A damage-over-time tick, a
reflected or redirected blow, a strike-back, a fall, a detonation, an interception and a combo
rider each call the damage services with `flat=True` (the DoT tick for a player, a
character's fall in `_apply_fall_impact` and a resolved trap or place harm in
`apply_resolved_damage` call `mitigate_flat_damage` themselves). Exhaustion strain is not a
blow but a cost the character pays, so `apply_exhaustion_damage` stays unmitigated. The amount becomes the level whose range holds it
(`level_of_damage_amount`) and meets the target's `toughness_level` and mitigation
(`mitigate_flat_damage`). Nothing is immune: the amount is mitigated, never refused. The
player character's damage service still applies thread damage reduction, condition resistance
and position cover, and worn armor wears when it stood in the way (`wear_armor_that_stood`).

## Damage pipeline

```
NPC attack (damage level from the NPC's level and ThreatPoolEntry.attack_size, #5424)
  → defense roll           Success or better avoids the hit; no conditions apply (#5424)
  → toughness roll         the defender's own impact roll, capped by the NPC grade (#5424)
  → barrier pool           absorbs, the defense roll sets the leak (#5424)
  → Rampart interception   position-covering barrier chips first      (#2209)
  → DAMAGE_PRE_APPLY       barrier absorb_pool, reflect, DEFEND halve (#1584)
                           (Guardian reactions also resolve here, after
                            the target's own DAMAGE_PRE_APPLY trigger band)
  → on-hit consequence     fires threat entry's on_hit_consequence_pool
  → thread DR              flat subtraction                           (#1175)
  → armor wear             the pieces that stood in the way wear      (#5424)
  → health
```

Since #5424 the toughness mitigation is applied where the damage level is known (`resolve_impact`
and `npc_blow_damage`, before the blow reaches these stages), so a player character's armor
and resistance and an opponent's soak and resistance no longer subtract flat amounts here. The paragraph below describes
which pieces count as covering a damage type, which toughness and the wear step still read.

**Armor stands only against the damage types it covers (#5026, owner ruling, ADR-5026-B).**
This holds on every hit in the game, player and NPC, Strike and technique, on both seams
(`apply_damage_to_participant`, `apply_damage_to_opponent`). Every worn piece stops a
Physical hit (untyped damage is Physical, #4742); a hit of another type meets only the pieces
whose `ItemTemplate.also_protects_against` lists that type (`_equipped_armor_soak_pieces`,
`is_physical` in `world/combat/services/equipment/armor_soak.py`). The resonant pool (covenant
role, facets, mantles, motif, covenant level) stands against every type. An ordinary NPC's
`soak_value` stops Physical only (its other protections are resistances); a walled opponent
(`has_wall` in `world/combat/services/damage/soak.py`: Boss or Hero Killer tier, or any
opponent with a probing threshold) keeps its soak against every type, and damage gets past
that wall only the way it did before: probing, combos whose `bypass_soak` is set (they ignore
toughness: `ignores_toughness`), `wall_breaker_combo` and the break bar's vulnerability window,
which zeroes soak and lowers toughness by a level. `target_soak_of`
reads the soak for the hit's own type, so a "target's soak" damage input agrees.

## A form's resistance is paid per blow (#5066 decision 18)

A resistance condition a technique she cast put on herself, one of that technique's own
authored applied conditions (a smoke form), is not a standing
buff: each blow it softens in `apply_damage_to_participant` is a `use_technique` cast of that
technique (`world/combat/services/damage/form_resistance.py`, `cast_forms_for_blow`), paid
through the deficit and Soulfray path behind her "dodge even into Soulfray" answer and never
lethal for an away player. The roll scales the condition's authored resistance for that blow
(`scaled_strength`: failure 0, bare success the authored amount, +50% a level by default); the
difference rides `resistance_shift`. `paid_per_blow` excludes a passive's condition (source
description `PASSIVE_SOURCE_PREFIX`), the condition a price inflicts on its payer, and
anyone else's ward, and a condition a covenant vow's added effect applied while riding her
cast (it carries the cast technique as provenance but is not the technique's own condition,
`_is_technique_own_condition`): those stay flat and free. So do covenant role defenses and
every thread's standing tier-0 bonus she is not pulling: they are her baseline, always there
(maintainer, 2026-11-11), and nothing charges anima or rolls for them per blow. Damage-over-time ticks, hazards and battle damage read
even the form flat, because only blows are cast (maintainer ruling 2026-11-11). The points a form's roll
does not soften (`blow_form_shift`) are added to the blow's `resistance_shift`, so the form is
part of the toughness the blow meets, for a blow of a damage level and a flat one alike. Revisit note: if per-blow payment makes barrier and mitigation types too
weak against swarms, pay them by damage absorbed instead.

## The defense roll and the toughness roll (#5424)

The PC rolls a defense check against an NPC blow (`resolve_npc_attack`,
`world/combat/services/npc/npc_attack.py`). An NPC never rolls.

- **Sourced from:** `ThreatPoolEntry.defense_check_type` (nullable FK to
  `CheckType`). When null, the attack has no defense roll and lands as a hit of its own
  damage level.
- **Default seed:** `Melee Defense` CheckType = `agility (1.00) + Melee Combat
  (1.00) + weapon specializations (owned-only)`. Seeded by
  `world.seeds.combat_checks.seed_combat_check_content()`.
- **Avoiding the hit.** A defense roll of Success or better (`DEFENSE_AVOIDS_HIT_LEVEL`) avoids
  the hit: no damage and no conditions. The old multiplier thresholds are gone.
- **A hit that lands.** Missing by one step counts as an NPC Success and missing by two or more
  as an NPC crit (`npc_attack_grade`). That grade caps the defender's own toughness roll
  (`toughness_ceiling` and `cap_check_outcome`): an NPC Success caps it at Success so it cannot
  crit, and an NPC crit caps it at Partial Success so the damage level does not drop. A cap
  never lifts a roll, so it never helps the defender the way a floor would. The roll is made
  against the blow's damage level on the toughness lane, and its grade lowers the blow's damage
  level by `impact_share`. The blow is then read inside its range at the middle (an NPC never
  rolls) and mitigated by `mitigation_percent(damage level - toughness)` (`npc_blow`).
- **Boosts on each roll.** Fight intensity (`intensity_defense_contribution`), the vow's role and
  level bonuses, the round's pulls and, for toughness, worn armor are modifiers on the defense
  roll and on the toughness roll (`roll_boost_contributions`); each counts once. NPC defense
  never ramps with intensity.
- **Modifier seam:** `resolve_npc_attack` routes the defense check through
  `collect_check_modifiers` — fashion, covenant-role, equipment, and condition
  modifiers all apply to defense, exactly as they do for offense.
- **Opposed difficulty (#2707, ADR-0166):** the defense check now carries a real
  `target_difficulty` instead of a flat 0 — `world.checks.services.level_opposition`
  scores the attacking `CombatOpponent.level` (and its aspect match against the
  defending PC's Path) against the roll, so a level-20 opponent's attack is
  structurally harder to evade than a level-2 opponent's identical attack, not just
  bigger-hitting. Offense checks are opposed the same way, in the reverse direction (the
  acting PC's roll is opposed by the *target's* level). The penetration check was removed
  by #5424 (ADR-5424-B). See
  `docs/systems/checks.md`'s "Opposed checks" section for the shared helper and its
  deliberate exclusivity rule.

## Dodging and area attacks (#4676, slice 4 of #4651)

**The automatic dodge [BUILT & WIRED] (#4676, #5066, ADR-5066).** A character dodges an NPC
attack that carries a defense check when one of her capability sources matches an
`Application` with `dodges` set (`source_matches_application`: the application's capability,
held above its innate baseline, carrying its required effect property), or a Phase Step ward is
on her (`world/combat/services/reactions.py`, called from `resolve_npc_attack`). A technique
matches by its own `Technique.properties`, so a `teleport` technique that grants `traversal`
dodges by blinking on any gift. Each dodge is one use of that source
(`make_dodge` through `use_movement_source`, `world/combat/services/movement_use.py`):

- **With a technique** it is a `use_technique` cast of it: the technique's own anima cost, paid
  through the deficit and Soulfray path (never skipped for lack of anima), its own cast check
  rolled unopposed with the round's related FLAT_BONUS pulls, and its power plus related
  INTENSITY_BUMP pulls. The roll sets the use's strength (`scaled_strength`: the grant's
  `calculate_value` at that power, plus `MovementConfig.strength_per_success_level_percent` per
  success level above a bare success; a failure gives none and the dodge does not go off).
  The strength is added to her defense roll and, through `reach_for_strength`, sets how far she
  may land; a roll that falls short of her planned landing dodges in place.
- **With anything else** (trained ability, a condition, species, a distinction) it costs
  `MovementConfig.dodge_fatigue_cost` physical fatigue and its value is the bonus.
- **A Phase Step ward** keeps its own payer rule (`_try_spend_reactive`, #2208). Outside an NPC
  attack (a trap, a fall, a blast with no attacker's roll) it no longer avoids the hit free: once
  paid, the bearer rolls the melee defense check at the hazard's level
  (`_hazard_defense_avoids`) and a Success or better avoids it (#5424).

Two answers protect her. With `CombatParticipant.dodge_into_soulfray` off, a technique dodge that
would overspend her anima or deepen her Soulfray does not go off and costs nothing; the Soulfray
check-in on her turn asks her to set it (`world/combat/services/dodge_check_in.py`). And an
automatic dodge is never lethal for a player who is not connected: the cast runs non-lethal.
Each reaction she has already made this round takes `MovementConfig.reaction_difficulty_step`
tenths of a rank at her own level off the roll (`reaction_penalty`, #6099), and each anima-paid dodge after the first costs a rising extra
step of its own anima: a Minor share of its base, then a Moderate one, then a Large one, up the
size ladder (`ramp_surcharge`, #5424; clamped to the anima she has); there is no cap. The defense roll's "Dodge" line names the
source, its roll, strength, anima and any Soulfray (`dodge_label`). With no MovementConfig row
the field defaults apply.

**Auto-pull for defense [BUILT & WIRED] (#5066).** With `CombatParticipant.auto_pull_defense` on,
the first time she is attacked in a round with no pull of her own, her saved defensive pull
(`defense_pull_tier`) is committed before a technique dodge rolls
(`world/combat/services/auto_pull.py`). It pulls every thread, of any resonance, that relates to
the dodge and is not already working for her on the defense roll, each paid from its own
leading resonance (maintainer ruling 2026-11-11; the thread's payer defaults to it, #5123); when nothing is left it commits and charges
nothing.

**The same power on her turn [BUILT & WIRED] (#5019, #5066).** A source matching an application
with `way_of_moving` Blinks (and no `dodges`) moves her on her turn, past walls and enemies, for
one hop (`MoveToPositionAction` blinks when walking cannot reach the place: `blink_source_to`,
`_blink` in `actions/definitions/positioning.py`). It is one use of that source like a dodge: a technique blink
is a cast of it, in a fight or out of one, and its roll's strength sets which places she can
reach; she lands on her choice when it is in reach, else at the reachable place nearest it, and a
failed roll leaves her in place, paid. Too little anima never stops her: the cast overspends into
Soulfray. It is not a reaction, so it does not make her later dodges that round harder. Another
source pays physical fatigue in a fight and nothing outside one. Staff need no blink capability:
a technique marked `teleport` that grants `traversal` reaches the Blink applications; see
`docs/systems/areas.md` "Blinking".

**The dodge plan.** `CombatParticipant.dodge_enabled` and `dodge_landing`, set while
declaring through `combat_dodge` (`DodgePlanAction`; telnet `combat dodge [<place>|here|off]`;
web Your Turn "If you're attacked this round"). A landing must be a place one of her dodge
sources reaches at its standing strength (`dodge_landing_options`, through `reach_for_strength`
and `reachable_landings(current, reach, way=...)`: in place; a neighbouring place, two places or
anywhere in the room; a blinking or phasing source crosses walls within reach, a flying one adds
the air above an unroofed place). A dodge whose defense roll avoids the hit
(`DEFENSE_AVOIDS_HIT_LEVEL`) moves her there (`force_move_to_position`); otherwise she stays.
With no landing she dodges in place, and an away player, who sets nothing, dodges in place too.
Whether to dodge is a stance held across the fight (#5424): `begin_declaration_phase` no longer
turns dodging back on, and it clears only the landing and the count of reactions. The web panel
asks for confirmation when she drops the stance in a lethal fight, and combat never pauses for
it. The settings below stand for the whole fight.

Beside it sit her standing dodge settings (`dodge_settings`, `DodgeSettingsAction` in
`actions/definitions/dodge_settings.py`; telnet `combat dodgewith <technique>|default`,
`combat dodgedefault <technique>`, `combat autopull <tier>|off`, and
`accept|decline dodgesoulfray` for the check-in): which technique answers her dodges in this
fight (`dodge_technique`; unset falls back to her saved `CharacterTechnique.default_dodge`, at
most one per character, then her strongest source), `dodge_into_soulfray`, and the auto-pull
with its saved tier. The participant payload's `dodge_plan` carries all of it
(`techniques` with each one's `cost_line`, `technique_id`, `into_soulfray`, `auto_pull`,
`auto_pull_tier`, `soulfray_check_in`) and reaches its owner only. `has_magic` is true when any of
her sources is magic (`reactions.is_magic_source`, the same test `choose_dodge` uses when the
magic switch is off); the panel shows "No magic in defense" and "Defend even into Soulfray"
only then.

**Area attacks.** `ThreatPoolEntry.covers_place` hits everyone in the target's place
(`world/combat/services/npc/area_attacks.cover_place`, run before reach in
`_resolve_npc_action`). A wound-up one fixes its place when telegraphed
(`PendingOpponentAttack.covered_position`, copied to `CombatOpponentAction.covered_position`
at maturation) and the encounter payload's `pending_attacks` names it, so the map tints the
place and Your Turn warns whoever stands there. Only leaving escapes it: walking out on her
turn, or a dodge whose landing is outside the place (that dodge, once its defense roll avoids
the hit, takes no damage). With no landing outside, she does not dodge it (no cost) and
takes the plain defense roll.

**Guarding and catching.** Interpose and the Sent Flying catch count as reactions too, with
no cap; interpose's roll takes the same penalty. A guardian's repeat answer in one round
resolves a fresh Interpose challenge instance (`world.mechanics.reactions._fresh_reaction_instance`),
since a character resolves one instance once.

## Rampart interception (position-anchored barrier)

A `Rampart` (#2209) covering the target's `Position` chips first — upstream of every
personal defense above, and before `DAMAGE_PRE_APPLY` even emits.

- **Handler:** `apply_rampart_interception` (`world/combat/services/`), called at the top
  of `apply_damage_to_participant` and `_resolve_opponent_pre_apply`.
- **Content seed:** `ensure_rampart_content()` in `world/magic/effect_palette_content.py`
  (Stone/Wind/Fire/Thorn elemental profiles).
- **Scope:** position-anchored, faction-blind (ADR-0109) — covers everyone standing there,
  not a single bearer. See `docs/systems/areas.md`'s "Rampart — Living Barriers" section
  and ADR-0125 for the full model + firing-order detail.

## Guardian interpose precedence (declared and standing)

A hit on a PC ward is answered by at most one guardian. `_try_interpose`
(`world/combat/services/damage/interception.py`) tries, in order:

1. **Declared Interpose naming the ward** (`CombatRoundAction`), by participant id.
2. **Standing guards** (#4584, ADR-4584-A): a `source_guards_bearer` condition on the ward
   makes its source a guardian (`guardians_by_target`, oldest condition first), if she is
   an active participant, is not the ward, and **declared no Interpose this round**. A
   guardian with a declaration (naming this ward, another ward, or anyone) is tried only
   through it, so she is never tried twice for one hit. A guard cast on its own bearer never
   interposes.
3. **Declared guard-anyone Interpose**, by participant id.

All three reach the same tail, `_attempt_guardian_interpose`, so a standing guard counts
as one of her reactions this round (each one makes her next roll harder by
`MovementConfig.reaction_difficulty_step`, no cap, #4676) and against
`ABSORPTION_CAP_PER_MOMENT`, and pays interpose fatigue
(physical, very low effort: she declared nothing to read an effort from). She still takes
her own turn.

**Mundane and technique guardians.** A mundane guard rolls the better-rated of her real
reaction approaches (Reflexes or Melee Defense). A success stops the blow, a partial success
stops her "Interpose: partial protection" share of it (50 percent to start), and a failure
stops nothing. A guard who declared a protective technique rolls her own cast check instead
and pays anima, not fatigue. If she cannot pay and did not consent to Soulfray, nothing is
rolled or charged and the blow lands. With consent she fires anyway, into deficit, and
accrues Soulfray. A blinking technique that blocks cleanly also moves the ward to the
guardian's place. A redirecting technique sends the amount it saved to the declared opponent
or object, and sends it away harmlessly when that destination is no longer valid. A redirect
into a volatile object sets it off.

**Summons.** A guard also covers an allied summon, but only through a guard-anyone
declaration, because a declaration can name only a participant.

**Interpose fatigue rises per reaction [BUILT & WIRED] (#4810).** A mundane interpose
(declared or standing) charges its first cost, `INTERPOSE_BASE_FATIGUE_COST` x the effort
multiplier (floored at 1), times `(1 + step x reactions she already made this round)`, with
the step `MovementConfig.reaction_difficulty_step` (`interception.rising_reaction_cost`).
The effort scaling comes first so the floor cannot swallow the rise: a declared interpose
and a standing guard are both very low effort, and scaling after the rise floored all three
of 3, 9, 15 to 1. With the defaults a first, second and third interpose cost 1, 3 and 5 at
very low effort and 3, 9 and 15 at medium. A technique interpose
pays its anima as before. A guardian who cannot act (`can_act`: knocked unconscious, though still
ACTIVE) is never tried, whether she declared or stands guard: one knocked out after she declared
rolls nothing, pays nothing and is told nothing (`_attempt_guardian_interpose`). She catches no
ally sent flying either. An unavailable guardian falls through to the next; an attempt, even
a failed roll, ends the search. Standing guards cover PC wards in combat only: not an ALLY summon
ward, and not Sudden Harm outside combat. Absorb, reflect, blink and strike-back stay
outside both budgets (ADR-0161). A guard laid in round N holds from round N+1.

**What a guard rolls against (#5424).** The guard's roll is made against the striker's level
plus its tier's offset (`blow_difficulty_points`), so a stronger attacker is harder to answer.
A blow with no opponent behind it (a trap, another character) keeps the Interpose challenge's
authored difficulty. A shelter roll (Succor) against a hazard meets the level whose damage
range holds one tick of it (`hazard_difficulty_points`). The character's combat style skill
adds to interpose and succor rolls while the style counts (`reaction_style_fit`).

A standing guard that is declined by either budget uses the same private decline line as a
declared one (`_narrate_reaction_declined`, below).

## Defense styles: evasion, barrier, mitigation (#4809, slice 5 of #4759) [BUILT & WIRED]

`world.covenants.defense.defense_style_for(character)` returns a `DefenseResolution`
(`style`, `armor_share_tenths`). Both come from the character's `CombatStyle`
(`CharacterSheet.combat_style`); with no style, `style` is None and all armor counts (the
behavior before #4759). Until #4975 a character with no style fell back to the engaged
vow's `CovenantRoleDefenseProfile`; that table is gone (ADR-4975).

- **Armor share.** The combat style's share scales the best worn armor's toughness
  (`_armor_toughness_levels`), and only pieces that cover the hit's damage type count (ADR-5026-B,
  above). The share reaches ALL worn armor, both compatibility buckets.
- **Evasion** defends through the automatic dodge, unchanged except for the rising anima cost
  above. The dodge stays capability-driven for every style (#4651 decision 2: movement reads
  capabilities, never their source), so evasion's difference from the others is its lower armor
  share and the avoided hit: an avoided hit applies no conditions.
- **Barrier.** A barrier defender's defense roll does not avoid the hit; it sets what leaks past
  her pool. The pool's maximum is the barrier-pool lane at the barrier's level
  (`barrier_pool_max`) and it refills `ConditionTemplate.barrier_refill_percent` of that each
  round (`refill_barrier_pools`, called from `begin_declaration_phase`). A critical defense roll
  deflects the blow free: no damage and no anima. Any other result lets the pool absorb what it
  can hold, but a share of what it would absorb leaks, 30 percent on a Partial Success, 15 on a
  Success and 60 on a failure (`BARRIER_LEAK_PERCENT_*`, `resolve_barrier_hit`). What gets past
  the pool meets toughness. Anima is charged only when a blow reaches the pool, once per blow,
  through `_try_spend_reactive`, which reads the participant's `dodge_into_soulfray` when she is
  in a fight. A scattered attack lets the pool refill between blows; focused fire empties it.
- **Mitigation** (stored `gear_soak`). The armor and vow toughness mitigates every hit that
  lands, and a landed hit applies its conditions, which an evasion defender's avoided hit does
  not. The old leak percent (`mitigation_leak`) is gone: armor is part of toughness.

`resolve_npc_attack` hands the barrier's answer to the damage pipeline through the
`BARRIER_ANSWERED` context variable (`barrier_answered`), so `absorb_pool` does not absorb the
same blow a second time, entered beside `dodge_roll_active`. Journeys:
`src/integration_tests/test_defense_style_journeys.py` and
`src/integration_tests/test_boss_fight_defense_journeys.py`.

## The healer's reactive save [BUILT & WIRED] (#4810)

`world/combat/services/damage/reactive_save.py`, called last in
`_run_pre_apply_interceptors` (after interposes and companion defense). When a blow's
pre-damage amount would drop a PC from above the knockout line to it or below, the first
ACTIVE participant of the same fight (by participant id) who can act, shares an active
covenant with her, holds an engaged vow with a `CovenantRoleTechniqueSpecialty` for
`TechniqueFunction.MEND` (resolved role or its anchor) and knows a technique tagged Mend,
and can pay, softens it. The gate is that capability, never a vow name; holding it is the
opt-in, as a dodging power is (no per-round toggle). The blow is cut to leave the ally
one point above the knockout line, by at most `MovementConfig.reactive_save_max_cut` percent
(default 50) of the blow. It is a reaction: `record_reaction` counts it, it
takes nothing from her declaration, it counts against `ABSORPTION_CAP_PER_MOMENT`, and it
costs `MovementConfig.dodge_anima_cost x (1 + reaction_difficulty_step x reactions_used)`
anima (non-lethal: she must hold that much). Both sides get a private line. "Would drop"
reads the amount before thread reduction, resistance, armor and cover, which run later.

## Barrier (force-field absorb)

A `DAMAGE_PRE_APPLY` interceptor drains a `ConditionInstance.absorb_remaining`
buffer.

- **Handler:** `absorb_pool` (`world/magic/services/effect_handlers.py`,
  priority 10). Mutation-only — overflow still lands.
- **Content seed:** `ensure_force_field_content()` in
  `world/magic/effect_palette_content.py` (Aegis Field).
- **Scope:** SELF — the trigger filter fires when `payload.target == bearer`.
- **Barrier defenders (#5424):** against an NPC blow the defense roll sets the leak and
  `resolve_barrier_hit` runs the pool (see "Defense styles" above). `absorb_pool` still serves
  every blow with no defense roll (a hazard) unless the blow was already answered or the
  technique `bypasses_wards`.
- **Cost:** flat `reactive_anima_cost` billed to the applier (ADR-0118 reactive-costs); an
  instance with `soulfray_consented` (#3573) pays into deficit through `deduct_anima` and
  accrues Soulfray on every fire, so a caster can hold a ward for an ally past zero anima
  at their own soul's expense.

## When a defense does not fire (#3574, ADR-0271)

Every reactive protection that fizzles, lapses or is declined keeps its mechanical
no-op shape and narrates it. Private lines go through
`world.scenes.interaction_services.narrate_privately` (Narrator whisper, WS + telnet);
room lines go through `_broadcast_commitment_line` (combat, WS + telnet) and never carry
numbers.

| Event | Where | Who is told |
|---|---|---|
| Technique-guardian cannot pay `reactive_anima_cost` | `_narrate_technique_interpose_fizzle` (`world/combat/services/`) | guardian (private, names the unguarded ally); room (soft line) |
| Reaction declined by `ABSORPTION_CAP_PER_MOMENT` | `_narrate_reaction_declined` (`_attempt_guardian_interpose`, `_try_catch_sent_flying`), declared or standing guard | guardian only (private) |
| Ward lapses at upkeep | `_narrate_upkeep_lapse` (`drain_reactive_upkeep`) | payer (private, why); bearer if different (private, that); room |
| Standing ward's caster is short of anima | `_narrate_reactive_fizzle` (`world/magic/services/effect_handlers.py`, from `_try_spend_reactive`) | payer (private, why); bearer if different (private, that); room only inside an encounter |

The Guard panel (`YourTurn.tsx`, `guard-unaffordable-hint`) warns a guardian before the
round when their anima is below the selected technique's fee and Soulfray consent is off.

## Strike-back (answers after the hit lands)

Not part of the pre-apply pipeline: once a hit has landed on a PC and `DAMAGE_APPLIED` is
emitted, `_answer_with_strike_backs` (`world/combat/services/damage/damage.py`) calls
`strike_back` for each of the bearer's wards with `retaliation_damage` or
`retaliation_condition` (#4584). It only answers an NPC (`CombatOpponent`) attacker, pays the
ward's `reactive_anima_cost` (a fizzle is narrated per the table above), and its damage
counts as duel interference and probing as rampart retaliation does. A successful strike is
not narrated (known gap). It is outside both reaction budgets.

## Mitigation (toughness + thread DR)

- **Toughness:** armor and the vow's toughness terms set the player's toughness
  (`damage_level.toughness_level`), against which every blow's damage level is mitigated once.
  Armor counts only against the damage types it covers (ADR-5026-B), scaled by the combat
  style's `armor_share_tenths`. A duel mirror's blow counts the duelist's armor.
- **Thread DR:** `apply_damage_reduction_from_threads`
  (`world/magic/services/threads.py`). Subtracts a survivability baseline derived from thread
  investment, after the toughness mitigation.
- **Armor soak (retired as a live subtraction):** `apply_equipped_armor_soak` remains only for
  its own tests; no live blow reads it for damage any more (#5424).
  See `docs/systems/covenants.md`'s "Defense styles + gear compatibility through the combat
  style" for detail.
