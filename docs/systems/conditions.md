# Conditions System

[Challenge meters](challenge-meters.md) describes authored severity movement, grip stages, and shared ownership with combat locks (#5495).

Persistent states on targets (characters, objects, rooms) that modify capabilities, checks, and resistances. Supports progression through stages, damage-over-time, stacking, and condition-condition/damage interactions.

**Source:** `src/world/conditions/`
**API Base:** `/api/conditions/`

---

## Enums (constants.py)

```python
from world.conditions.constants import (
    DurationType,                  # ROUNDS, UNTIL_CURED, UNTIL_USED, UNTIL_END_OF_COMBAT, SCENE, INGAME_TIME, PERMANENT
    StackBehavior,                 # INTENSITY, DURATION, BOTH
    DamageTickTiming,              # START_OF_ROUND, END_OF_ROUND, ON_ACTION
    ConditionInteractionTrigger,   # ON_OTHER_APPLIED, ON_SELF_APPLIED, WHILE_BOTH_PRESENT
    ConditionInteractionOutcome,   # REMOVE_SELF, REMOVE_OTHER, REMOVE_BOTH, PREVENT_OTHER,
                                   # PREVENT_SELF, TRANSFORM_SELF, MERGE
    Allegiance,                    # ENEMY, ALLY_OF_CASTER, NEUTRAL, TURNED
    CHARM_CONDITION_NAME,          # "Charmed"
    CALM_CONDITION_NAME,           # "Calm"
)
```

## Types (types.py)

```python
from world.conditions.types import (
    ApplyConditionResult,        # success, instance, message, stacks_added, was_prevented, ...
    DamageInteractionResult,     # damage_modifier_percent, removed_conditions, applied_conditions
    CapabilityStatus,            # value, condition_contributions
    CheckModifierResult,         # total_modifier, breakdown
    ResistanceModifierResult,    # total_modifier, breakdown
    RoundTickResult,             # damage_dealt, progressed_conditions, expired/removed_conditions
    InteractionResult,           # removed, applied
    CapabilitySummary,           # values (dict[str, int])
    EffectLookups,               # effect_filter, instance_by_condition, instance_by_stage
)
```

---

## Models

### Lookup Tables (SharedMemoryModel - cached)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `ConditionCategory` | High-level groupings (damage-over-time, buff, debuff, etc.) | `name`, `description`, `display_order`, `alters_behavior`, `self_shakeable`. Helpful or harmful is not the category's. Each `ConditionTemplate` carries its own `is_negative` (#5568): whether the condition is harmful to its bearer. It sets the colour of the bearer's row and the tone of the line they are told, and it is what a ward's reaction condition and the `only_negative` option of `clear_all_conditions` check |
| `CapabilityType` | Actions that conditions can restrict/enhance | `name`, `description`, `innate_level_tenths` (default 0; 10 is level 1, the level every character starts from before modifiers and conditions; #5350, ADR-5350-B), `breathable_conditions` (reverse of `ConditionTemplate.breathed_with`) |
| `CheckType` | Check types that receive bonuses/penalties | `name`, `description` |
| `DamageType` | Damage types for dealing/resisting | `name`, `description`, `resonance` (OneToOne to `mechanics.ModifierTarget`), `color_hex`, `icon` |

### Condition Templates (SharedMemoryModel - cached)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `ConditionTemplate` | Condition definition (e.g., Burning, Frozen) | `name`, `category`, `description`, `player_description`, `observer_description`, duration settings, stacking settings (`max_stacks` above 1 means the condition stacks; there is no separate flag since #5559), removal settings (`cure_check_type`/`cure_difficulty_level`), apply-time resist-check (`resist_check_type`/`resist_difficulty_level`, #1738), combat settings (`turn_order_modifier`, `draws_aggro`, and the #4584 reactive fields `forces_attack_on_source`, `source_guards_bearer`, `prevents_knockout`, and #4759's `spares_source`: an NPC carrying it spares the condition's source and that source's wards, read by NPC targeting since #4811), `sight_text` (what a study reads of this condition on its bearer, #5403, #5423; a sight itself is a capability effect, see "Magical sight"), reactive-effect settings (`reactive_anima_cost`, and the strike-back trio `retaliation_damage`, `retaliation_damage_type`, `retaliation_condition`, #4584), the five authored reactive lines (`retaliation_narration`, `guard_narration`, `provoke_narration`, `grace_narration`, `spent_narration`, #4587, see "Narration of reactive moments"), display settings, allegiance settings (`sets_allegiance`, `allegiance_break_check_type`, `settle_consequence_pool`, #4091, see below) |
| `ConditionStage` | Stage of a condition. A condition with stage rows starts a new instance at the first one; there is no separate flag since #5559 | `condition`, `stage_order`, `name`, `observer_description` (#5563, what others see while the bearer is in this stage; empty uses the template's. `ConditionInstance.observer_clause` gives that answer, and the Status line of a look and the observed-conditions endpoint both read it), `rounds_to_next` (the round timer that moves a bearer on to the next stage; it never moves a bearer into a stage that has a `severity_threshold`, which is entered when severity reaches it, #5566), `resist_check_type`, `resist_difficulty_level`, `severity_multiplier`, `settle_consequence_pool` (#4091, overrides the template's pool at this stage), `intensity_per_round` (#4739, intensity this stage adds to the bearer's combat engagement each round; default 0. `clean()` refuses a positive value when a `SurgeDegreeBand` with an outcome below success level 1 carries the template - emotional conditions come only from a success or a choice; the Required content row `emotional-condition-on-failure-band` lists stored violations, and `world.combat.surge_bands.validate_surge_bands` refuses the band side in the admin; combat feeds it at each round opening through `world.combat.condition_surges.apply_condition_intensity_surges`, one `CONDITION_FED` surge per player character for the plain sum over active, unsuppressed, unresolved instances, ADR-4737 amendment) |

**Charm / Calm content (#1590).** The `Charm` `ConditionCategory` (`alters_behavior=True`) and
`Charmed` / `Calm` templates are seeded idempotently by `ensure_charm_content()` in
`world.conditions.charm_content`, aggregated via `ensure_conditions_content()`. A new Calm row
is described "Calmed down and no longer aggressive." (the owner's wording, #5381); the seed
never rewrites a row that exists, so on a database that already holds Calm staff change the
description in the admin. The Calm condition is not the Calm action: the action
(`RestoreSenseAction`, key `restore_sense`, typed `calm <character>`) talks a Berserk
character down and applies no condition; see "Calm" below.
`alters_behavior` is the PC-consent gate (ADR-0024's PC consent gate does not apply to an NPC
target, since charm on an NPC alters a non-player's behavior). See ADR-0058 for the two-tier
NPC disposition model.

**Discovery (#5373, ADR-5373-C).** `ConditionTemplate` takes the `DiscoverableContent` mixin, so it has a
nullable `discovery_achievement` (migration `0497`; null means the condition is not discoverable). An
outcome that applies a condition whose discovery achievement has no discovery yet is shown as hidden on
a check card and its wheel. When a character first gains the condition, `_fire_condition_discovery`
(`world/conditions/services.py`) fires the discovery for the target's sheet when that sheet can earn
achievements, else for the fallback character's sheet (the roller), else for nobody. See "One check
display" in [checks.md](checks.md).

**Allegiance fields (#4091, ADR-4091, amending ADR-0059).** `ConditionTemplate.sets_allegiance`
(blank, or an `Allegiance` value other than `ENEMY`) names the effective allegiance a condition
puts its bearer on while it holds; it is read by this field, never by the condition's name, so
a renamed row changes nothing. A condition that sets it must also carry
`allegiance_break_check_type` (the check a PC rolls to break the hold by harming its bearer,
`clean()`-enforced) and may carry `settle_consequence_pool` (graded results when the hold is
settled or broken; a stage's own `settle_consequence_pool` replaces it at that stage). The
`Allegiance` enum derived from these fields (`world.npc_services.allegiance
.effective_allegiances`) feeds NPC targeting and the victory check; see the Combat system doc's
Allegiance entries and ADR-4091 for the full decision. **Authoring note:** an allegiance
condition's `observer_description`, same as any other condition's, surfaces on telnet `look`
(`CharacterState.get_display_allegiance`, #4091) alongside the hold's stage, source and
time-to-fade, so filling it in changes what a bystander sees of a charmed/turned/calmed NPC's
Status line, not only its own sheet. `CHARM_CONDITION_NAME`/
`CALM_CONDITION_NAME` remain as historical-snapshot literals (the data migration and the
sample-content seeder); no runtime code reads them. Parley's decisive calm picks the
`sets_allegiance = neutral` template with the lowest pk (REQUIRED dashboard row
`allegiance-calm-condition`). A hold whose condition has no `allegiance_break_check_type`
(missing content; `clean()` blocks it in admin) skips the break roll and logs one warning: the
hold persists rather than the round erroring, and the REQUIRED `allegiance-break-check` row
names the condition. Batched allegiance reads (`allegiance_instances_for`) ignore a hold past
its `expires_at` before the lapse sweep removes it.

**Settled round effects (#4120, ADR-4120) [BUILT & WIRED].** Rounds tick only inside combat, so a
`DurationType.ROUNDS` condition that outlived its fight used to freeze (and a ROUNDS charm never
carried an `expires_at` for the lapse sweep to see). Now `cleanup_completed_encounter` calls
`settle_round_effects(targets)` right after `expire_end_of_combat_conditions`: every other unresolved
`ROUNDS` instance with a round count on the encounter's participants and opponents (players and
persistent NPCs alike) gets `expires_at = now + rounds * SettleConfig.settled_seconds_per_round`,
`last_settled_tick_at = now` and `rounds_remaining = None` (idempotent: a converted row has no
round count), except the acute perils (Bleeding Out, Plummeting; the templates
`VitalsConsequenceConfig` designates, listed by `acute_peril_hand_off_condition_ids`, #4739), which keep their scene-round hand-off and stay ROUNDS rows.
That is a **settled round**. A `ROUNDS` condition that a technique cast puts on a character outside
a combat encounter is converted at once by the same rule (`_start_cast_clock`), so a two-round buff
lasts two settled rounds. Casting one whose stacks add duration again there adds its rounds to the
time left. One that waits for its bearer's consent gets its full time when she
accepts. One laid without a cast, or one that holds allegiance, keeps its round count. Then:

- **Tick and expiry (`settled_effects_tick`, cron `conditions.settled_effects`, one minute,
  `CronPhase.CLEANUP`).** Converted rows past `expires_at` come off through `remove_condition`
  (full teardown); allegiance rows are left to `lapsed_allegiance_sweep`. Each survivor with a
  full `settled_seconds_per_round` elapsed deals one tick of its template's non-long-term
  `ConditionDamageOverTime` (same `_round_dot_damage` as the combat tick, any `tick_timing`),
  one tick per run, later runs catch up. A target owned by an active round is skipped (the round
  tick advances it).
- **Edges.** The settled tick skips a target with no character sheet, so a persistent NPC without
  a sheet converts and expires but never takes settled damage (nothing lethal can happen to it).
  If combat restarts on a converted row, `rounds_remaining` is None so the duration countdown
  skips it and the wall clock keeps running; the combat DoT ticks it during the fight and the
  settled tick skips that target. A converted row stays active and keeps applying modifiers for
  up to one tick (a minute) past `expires_at`, until `settled_effects_tick` removes it. The hourly
  `batch_condition_expiration_cleanup` excludes ROUNDS templates, so only the settled tick (and the
  lapse sweep for allegiance rows) removes a converted row. Applying the condition again
  (stacking or refresh) returns the row to round-based accounting like a fresh application:
  `expires_at`, `last_settled_tick_at` and `lapse_warned_at` clear and `rounds_remaining` takes the
  incoming rounds.
- **Never lethal.** Settled damage goes only through `apply_clamped_chronic_damage`, never
  `deal_harm`: health stays strictly above the knockout floor, so a settled
  effect cannot wound, down or kill, present or AFK. The clamp is unconditional; no `is_afk`
  helper exists because nothing consumes one. Acute perils (Bleeding Out, Plummeting) are not
  part of this lane and keep their scene-round hand-off.
- **Allegiance lapse (`lapsed_allegiance_sweep`).** A hold with a played charmer
  (`source_character` with an account) gets one "is fading" line when it enters the last
  `SettleConfig.lapse_warning_seconds` before `expires_at` (stamped in `lapse_warned_at`). At
  lapse the sweep auto-rolls the template's `allegiance_break_check_type` for the charmer
  (`perform_check` at `charm_strength_points` difficulty, a PLACEHOLDER) and ends the hold
  through `end_allegiance_with_pool`. A hold with no played charmer, or no check type (logged),
  is removed plainly. No encounter opens and nothing attacks (ADR-4091 Decision 21 stands;
  whether a lapsed NPC turns hostile is #4121). This supersedes Decisions 17/18 and the "no roll
  at lapse" clause of 21 only for a PC charmer.
- **`SettleConfig` (singleton pk=1, `get_settle_config()`, admin, REQUIRED dashboard row
  `settle-config`).** `settled_seconds_per_round` (default 300, paced in minutes because player
  turns take minutes), `lapse_warning_seconds` (default 300, the warning lead window before
  expiry) and `sight_seconds` (default 300, how long a magical sight lasts outside a fight,
  #5403). All are untuned defaults until staff author them.

**Magical sight (#5403, #5423, ADR-5423-A) [BUILT & WIRED].** A sight is a capability on the
capability ladder (`SightCapability` in `conditions/constants.py`): `aura_sight`, `scar_sight`,
`perk_sight`, `true_sight`, and `aura_veil`, which opposes aura sight. Any condition grants one
at a value through a `ConditionCapabilityEffect` row, so a technique's cast, a worn item's
`ItemWornCondition`, a species benefit condition or a perk's condition can all put a sight up;
a thread's passive capability grant counts too. A condition with such a row is a sight
(`is_sight`). The five `CapabilityType` rows are content, found by name; a missing row reads as
0 everywhere, and the Required content dashboard lists them (`sight-capability-types`). Every
`SIGHT_POINTS_PER_LEVEL` (5, a placeholder) of a sight adds one success level to a reading
(`sight_levels`). The four `sight_reads_*` tick boxes and `types.SightGrant` were removed in
#5423; their values on placeholder content were deliberately discarded. A cast still stamps
`ConditionInstance.cast_success_level`, and the template's `sight_text` is what a study of it
reads.

| Function (`conditions/sight.py`) | Purpose |
|----------|---------|
| `sight_values(sheet) -> SightValues` | The five sight values up now: the capability's innate baseline, the conditions up on her (each effect scaled as `get_capability_status` scales it) and her thread grants. A pure read from cached rows, so a repeat read makes no query. A distinction modifier or a carried item's direct grant on a sight is not read here. |
| `sight_values_by_sheet(sheets)` | The same for several sheets, their conditions read in one query. |
| `sight_levels(value)` | The success levels a value adds to a reading. |
| `is_sight(template)`, `sight_condition_q(prefix)` | Whether a condition raises a sight, as a check and as a filter. |
| `is_up(instance, now)` | Suppressed, resolved and expired instances are left out. |

No look uses a sight up (#5423 supersedes that part of ADR-5403-B): it lasts as long as its
condition.

**What reveals a category (#5423).** `ConditionCategory.revealed_by` (nullable FK to
`CapabilityType`) names the capability that must be above 0 for a study to find a hidden
condition of that category, or an enchantment a worn item gives. Blank means plain eyes and
skill can find it. A condition is hidden from others when it is not `is_visible_to_others` and
either a worn item gives it, its category alters behaviour, its category has `revealed_by`, or
it holds a corruption resonance. `subtlety_tenths` conceals it from a study by one success
level per full level, and a caster's opposition above the bearer's level adds to that
(`world.forms.services.study.condition_concealment`). See `appearance_and_identity.md` for
studying.

How long a cast sight lasts: outside a combat encounter it gets a real-time expiry of
`SettleConfig.sight_seconds` at once (a scene round does not keep a round count), and
`settled_effects_tick` removes it. Cast inside an encounter it keeps its round count until the
fight ends, when `settle_round_effects` gives it `sight_seconds`. A later cast that puts a sight
up replaces the earlier cast sights: a recast of the same condition takes the new success level,
stacks and size, and cast sights of other conditions are removed. A worn or lasting sight (no
cast) stays, sights that one cast puts up stay together, and a cast that applies no sight removes
none.
What a sight reads is composed in `world/magic/services/sight_reading.py` (see `magic.md`).
A technique that applies a sight is a perception technique whether or not staff tag it with the
`PERCEPTION` function (`magic/services/technique_functions.py`), so casting it counts as a
perception cast for vows and covenant perks.

**Lines told about a persona (#5403).** `conditions/line_filler.py` is the one parser for text
typed with words in braces: `persona_line_problem(text)` at save time,
`fill_persona_line(text, name, pronouns=None) -> str | None` at read time and `line_pieces`
underneath. A persona line takes `{name}`, `{they}`, `{them}`, `{their}` (capitalised forms
too) and verbs such as `{touches}`, which agree with the nearest subject slot before them. The
text is parsed and never `str.format`-ed, and a filled line is never sent through
`msg_contents` or a funcparser. `reactive_narration` shares the parser.

**One refusal for every template with words in braces** (owner ruling on #5505, 2026-12-11).
`line_filler.unknown_keyword_problem(keywords, more="")` makes the sentence "Braces are reserved
for keywords. Valid keywords: {name}, {deeds}" from a template's own list, in that list's order.
Every validator that refuses a word in braces it does not fill uses it, never a sentence of its
own: persona lines (`persona_line_problem`), reactive condition lines (`reactive_line_problem`),
entry lines for rooms, areas and Mage Scars (`narrative.ambient_content.entry_line_problem`),
covenant perk announce lines (`covenants.perks.constants.announce_placeholder_error`) and action
attempt phrases (`actions.attempt_phrases.validate_attempt_phrase`). A brace that is not closed
counts as braces around no keyword, except in a persona or reactive line, which says how to
write a literal brace.

### Condition Effects (Abstract base: `ConditionOrStageEffect`)

Effects use mutually exclusive FKs: `condition` (all stages) OR `stage` (stage-specific). Exactly one must be set.

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `ConditionCapabilityEffect` | How a condition affects a capability | `capability`, `value` (additive integer; negative reduces, positive enhances), `scales_with_severity` (inherited from `ConditionOrStageEffect`; honoured by all three readers as of #2708 — see "Capability magnitude curve" below) |
| `ConditionCheckModifier` | How a condition modifies checks | `check_type` OR `check_category` (exactly one; category targets all checks in a category, including per-character magic checks — #2697), `modifier_value`, `scales_with_severity` |
| `ConditionResistanceModifier` | How a condition modifies damage resistance | `damage_type` (null = ALL), `modifier_value`, `scales_with_severity` (#4728: multiplies by the instance's `effective_severity`; unset rows are flat, with no stage-multiplier fallback, because stage rows are authored per stage. One rule, `scaled_resistance_value`, read by the damage seam through `CharacterConditionHandler.resistance_modifier` and by `get_resistance_modifier`) |
| `BreathHoldConfig` / `BreathHoldDurationAward` | The breath check, and held-breath rounds per check outcome tier (#4741) | singleton `check_type`, `target_difficulty`; award `outcome_tier` (one-to-one), `rounds`. Read by `breath_hold_rounds` |
| `ConditionDamageDealtModifier` | How a condition changes its bearer's OUTGOING damage of one type (#4742) | `damage_type` (required; a type with no row is unchanged), `modifier_percent` (-75 = a quarter), `scales_with_severity` (same rule as resistance, `scaled_damage_dealt_percent`). Read by `scaled_outgoing_damage` (PC technique profiles, combo riders, joust, NPC attacks) through `ConditionHandler.damage_dealt_percent` |
| `ConditionResonanceEffect` | Resonance a condition (or one stage) pushes into its bearer's aura, or corruption it accrues, paid once after the condition has held for a number of rounds, and then the condition ends (#5347) | `resonance`, `action` (`ResonanceEffectAction`: `PUSH_AURA`, `ACCRUE_CORRUPTION`), `amount` (at least 1), `rounds_to_take_hold` (at least 1; it has no `scales_with_severity`); `_apply_resonance_effects` counts `ConditionInstance.rounds_held` at each round end, pays through `grant_resonance(source=CONDITION_EFFECT)` or `accrue_corruption` when the count reaches `rounds_to_take_hold`, then calls `remove_condition`; Break Free before that pays nothing; nothing is paid outside a round |
| `ConditionDamageOverTime` | Periodic damage from a condition | `damage_type`, `base_damage` (a flat amount a tick turns into the damage level whose range holds it, #5424), `scales_with_severity`, `scales_with_stacks`, `scales_with_level` (`base_damage` is then the damage at level 1, and it grows with the instance's `modifier_level` as the damage ranges do), `tick_timing` (after combat, a settled ROUNDS row ticks these through the non-lethal clamp, see "Settled round effects") |

#### What a stack does (#5647) [BUILT & WIRED]

The condition's `stack_behavior` says what its stacks do. With `INTENSITY` or `BOTH`, every
effect row above counts once for each stack: three stacks of a -5 penalty are -15. With
`DURATION` a stack only adds rounds, and each row counts once however many stacks there are.
`ConditionTemplate.effect_stacks_at(stacks)` is the one place that decides it, and
`ConditionInstance.effect_stacks` is the same answer for a live instance.

- **Who reads it:** `scaled_check_modifier`, `scaled_resistance_value`,
  `scaled_capability_effect_tenths`, `scaled_condition_effect_value` and
  `scaled_damage_dealt_percent`. The summary at `GET /api/conditions/character/summary/`
  calls the same functions as the rolls, so it gives the number a roll uses. No screen shows
  that summary yet; the player's own list shows each condition's stack count.
- **Sized buffs:** the value-table number and the caster's vow step both count once for each
  stack.
- **Severity and stages:** each stack multiplies the number that severity or the stage already
  gave. An application keeps the higher severity and never adds to it, so a stack is not
  counted twice. A declared feeling is the exception: each level raises its severity and its
  stacks together (`magic.md`, "A declared mood kindles"), so a row on a feeling's condition should
  not also tick `scales_with_severity`.
- **Damage each round** has its own `scales_with_stacks` box on the row and does not read
  `stack_behavior`.
- **The maximum:** a first application gives the stacks the technique names
  (`TechniqueAppliedCondition.stack_count`), and every application stops at `max_stacks`.
- **Botch immunity** (`get_condition_modifier_total(..., unscaled=True)`) ignores stacks,
  because it is either on or off.
- **Prices:** `de_valuation.modifier_effect_shift`, `dot_per_round` and the team damage
  percent (`technique_power_eval._team_lane_valuation`) price the stacks one application
  gives, up to `max_stacks`.
- **A sight cast again** (#5403) takes the new cast's stacks in place of the old ones.

#### DoT tick timing (`DamageTickTiming`) — #1762

`tick_timing` decides *when in a round* a `ConditionDamageOverTime` fires. **`END_OF_ROUND`
is the convention and the model/factory default** (poison, sunlight) — use it unless you
have a specific reason not to.

| Value | When it fires | Notes |
|-------|---------------|-------|
| `END_OF_ROUND` | After the round's actions resolve (`status == RESOLVING` in combat; the only tick scene rounds fire) | **Default.** Shieldable by Succor/Interpose; ticks in both combat and non-combat scene rounds. |
| `START_OF_ROUND` | Top of the round, during `DECLARING`, *before any action resolves* | Deliberate "unpreventable top-of-round damage" opt-in. **Intentionally un-shieldable** by Succor/Interpose (no ally has acted yet). **Inert in non-combat scene rounds** — the scene-round lifecycle only ever ticks `timing="end"` (`scenes/round_services.py`); no `timing="start"` path exists outside `combat/services/:begin_declaration_phase`. A hazard that needs to actually damage in scene rounds would have to build that scene-round START tick first. |
| `ON_ACTION` | When the bearer takes an action (`process_action_tick`) | — |

Choosing `START_OF_ROUND` is guarded: `world/conditions/tests/test_tick_timing_guard.py`
locks the `END_OF_ROUND` defaults and fails if authored DoT content ships `START_OF_ROUND`
without being listed (with justification) in that test's `ACKNOWLEDGED_START_OF_ROUND_HAZARDS`.

### Condition Interactions

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `ConditionDamageInteraction` | What happens when a conditioned target takes damage | `condition`, `damage_type`, `damage_modifier_percent`, `removes_condition`, `applies_condition`, `applied_condition_severity` |
| `ConditionConditionInteraction` | How two conditions interact | `condition`, `other_condition`, `trigger`, `outcome`, `result_condition`, `priority` |

#### When two conditions meet (#5854) [BUILT & WIRED]

A row belongs to `condition` and names `other_condition`. The trigger says which arrival fires it:

| Trigger | Fires when |
|---------|------------|
| `ON_SELF_APPLIED` | `condition` arrives on a bearer of `other_condition` |
| `ON_OTHER_APPLIED` | `other_condition` arrives on a bearer of `condition` |
| `WHILE_BOTH_PRESENT` | the second of the two arrives, whichever it is |

| Outcome | What the bearer is left with |
|---------|------------------------------|
| `PREVENT_OTHER` / `PREVENT_SELF` | the named condition does not arrive; checked before the other outcomes. It never removes one already there, so under "while both" it only acts when the named one comes second |
| `REMOVE_SELF` / `REMOVE_OTHER` | the named one goes. Under the two "applied" triggers only the one already there goes; under "while both" either can |
| `REMOVE_BOTH` | neither |
| `TRANSFORM_SELF` | `result_condition` in place of `condition`; `other_condition` stays |
| `MERGE` | `result_condition` only |

`_process_interactions_from_context` decides it for `apply_condition` and `bulk_apply_conditions`
alike, highest `priority` first. A row that takes the arriving condition ends the pass: the result
has `success=False`, no instance, and a `message` saying why. The arrival has passed its
pre-apply event and resist roll by then.

A result condition is applied by `apply_condition` after the arrival is finished, so it has its
own pre-apply event, resist roll, duration, triggers and player lines, and it is listed in
`applied_conditions`. It takes the highest severity of what it replaces and that row's source
(the arriving one on a tie). The build rate does not scale that severity again, though a rate
that takes the condition to nothing keeps it off. Each row fires at most once for one
application, its result chain included. A technique cast holds a behaviour-changing result for
the bearer's consent like any condition it lands. What the row took off is gone when it fires,
so declining the result does not bring it back.

A condition that worn gear or a place gives (`source_item`, `place_room`) never merges or
transforms, on either side of a row: its giver takes it off again and would not find the result.
A held result names the cast that asks as its source, never whoever laid the stronger half.

A transform or merge row with no `result_condition` does nothing, and the admin refuses to save
one. A condition a row takes off sets off what any other removal does (`_after_removal`):
`CONDITION_REMOVED`, the stories hook, and a death that the condition was deferring. That runs
last, after the arriving condition and any result have landed.

### How a condition ends [BUILT & WIRED]

`end_conditions(instances)` (`world/conditions/services.py`) is the one way a whole condition
comes off. Removal by name or in bulk, a spent ward, rounds or time running out, the hourly
cleanup, unpaid upkeep, a used-up barrier and a dissolved Soul Tether all call it. Code never
calls `delete()` on a `ConditionInstance` or a queryset of them to end one.

It deletes every row first. Only then does it do what follows each one: open treatment offers
end and their healers are told, stories are told once for each character, `CONDITION_REMOVED`
is sent, the room is refreshed for a concealing condition, and a death the condition held back
comes due. A loop that finds conditions one at a time collects them and calls it once after the
loop. When nothing follows, the queries do not grow with the number of conditions.

A row that takes a condition off as another arrives (above) deletes it there and runs the same
after-effects (`_after_removal`) once the arrival is finished.

A condition that fades to severity 0 is not deleted. It keeps its row with `resolved_at` set,
and it is over everywhere. `look`, the conditions lists, the fight panel and rolls leave it out,
and its flows do not run. A death it held back comes due at the fade, once, when no other
condition still holds it (ADR-4098).

`world.conditions.services.in_force_q()` is the filter for that, and
`world.conditions.handlers.is_active_at` is its Python form. `get_active_conditions`, the
`obj.conditions` handler and the batched readers all use one of them. A new read of
`ConditionInstance` rows uses them too, or filters `resolved_at__isnull=True`.
`get_active_conditions(include_faded=True)` is for a caller that reuses or clears a faded row
(`remove_condition`, pacts, places).

Applying a faded condition again starts it like a new application on the same row: every column
goes back to what a new row holds, its meter opens again (`meters.start_over`), then the first
stage, the new stacks and time, and its bearer is told. A concealment that starts again is
pierced by nobody yet. A grip starts again for any captor. One that somebody still holds stays
theirs, and another captor's cast leaves it where it stands. An authored stage step
(`advance_condition_stage`) and a failed aging check apply a faded condition again in the same
way. `advance_condition_severity` brings it back where it is: its stacks stay and its stage
follows the new severity.

The hourly cleanup (`conditions.expiration_cleanup`) ends timed conditions one bearer at a time
and logs a failure, so a broken flow keeps only that bearer's conditions for the next run.
Each turn reads that bearer's rows again under `select_for_update` and ends only those still
expired, so a condition applied again meanwhile is kept.

### Gear conditions (#5074) [BUILT & WIRED]

A condition an item gives its wearer (`ItemWornCondition`, see items.md "Worn conditions") is
an ordinary `ConditionInstance` with `source_item` set, applied by
`reconcile_worn_conditions` through `apply_condition(..., source_item=item)`. A capability
a gear condition gives stays on the condition (`ConditionCapabilityEffect`, raising or
lowering, wherever the condition comes from): it is a different thing from a capability an
item gives directly, which is an `ItemCapabilityGrant` (items.md "Capability grants",
#4445, owner ruling 2026-12-11). What a use of such a power costs
(`world/combat/services/movement_use.py`, `gear_condition_with_cost`, #5066 decision 17
changed for gear): a condition whose template sets `reactive_anima_cost` above zero charges
it on every use of a movement or dodge power the condition gives, in a fight or out of one, through
`deduct_anima` and `accumulate_soulfray`, never refused and whatever the dodge plan's
Soulfray box says. With no cost set the use pays physical fatigue as any other non-technique
source. Wards, absorbs, reflects and interposes keep their fizzle rule; gear conditions keep
`upkeep_anima_per_round`, and a lapse follows the dispel rule (stays off until she puts the
item back on).

### Runtime State (models.Model)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `ConditionInstance` | Active condition on a target | `target` (FK to ObjectDB), `condition`, `current_stage`, `stacks`, `severity`, `applied_at`, `expires_at`, `rounds_remaining`, `stage_rounds_remaining`, `cast_success_level` (#5403: how well the cast that applied it succeeded; empty when no cast applied it; stamped on apply and on a later cast through `bulk_apply_conditions(..., cast_applied=)`), `rounds_held` (rounds counted at a round end for a condition with a resonance effect row), `source_character` (FK to ObjectDB, a keeper per #4217: the body that applied it, and an ephemeral combat mook has no sheet yet is a real, death-permitting source), `source_technique`, `source_item` (#5074: nullable FK → `items.ItemInstance`, `SET_NULL`: the worn item that gave this condition; set only by `reconcile_worn_conditions`, which touches only conditions gear owns; the serializer shows the item's name to the bearer only), `source_vow` (#2643: nullable FK → `covenants.CovenantRole`, `SET_NULL`: the applier's engaged-vow anchor at apply time; drives vow-keyed diminishing returns on the bounded team-damage-percent lane, see `docs/systems/magic.md`), `place_room` / `place_scene` (#3771: nullable FKs to the room that laid a place condition or Fortified condition and the scene running then; set only by `magic.services.place_conditions`, which removes such a condition when its bearer leaves; never shown to players), `source_description` (#3554: rendered to the bearer in `ConditionDetailModal` and to every viewer of a visible condition in the `ConditionBadge` tooltip; `gm_apply_condition` broadcasts a GM's note as a Narrator OUTCOME line, target-only when the template is not `is_visible_to_others`; the WebSocket payload goes to the room, or to the target alone when hidden or when the GM has no location, and the text send is the telnet companion; a sheetless target is named by its key and a hidden condition on one records nothing), `is_suppressed`, `suppressed_until`, `awaiting_consent` (#5347: a behaviour-changing condition a cast landed on another player character, from the technique itself, the caster's signature or a vow perk, held, suppressed, until its bearer answers `nudge accept` or `nudge decline`; a decline removes only a held row; the cast never waits for it; `world/conditions/consent.py`, ADR-5347-C), `resolved_at`, `abandoned_since_round` (#1479: round at which a downed bearer's acute peril was held/abandoned; cleared when a hostile party drives again), `last_settled_tick_at` (#4120: set when a ROUNDS row is settled, advanced by `settled_effects_tick`), `lapse_warned_at` (#4120: once-only fading warning stamp), `pending_rally_bonus` (a rally's bonus to the next break-free, consumed on use), `rallied` (#4887: an ally's rally landed on this instance; kept for its life, and an Audere talked-down self held by this condition may change back once it is set. Its one writer is `world.conditions.services.record_rally_landed(instance)`, called by both the conditions `rally` action and the combat Rally maneuver (`world.combat.services.declarations.rally`) on success; both aim through `rally_target_instance(target)`, the worst breakable condition the target is aware of), `modifier_level` / `modifier_size` (#4594: nullable; stamped by a cast from a sized `TechniqueAppliedCondition` through `BulkConditionApplication`; with both set, the instance's check modifiers read the value table, see "Sized check modifiers" below), `modifier_vow_level` / `modifier_vow_tenths` (#4747: nullable; the caster's vow thread rung (`thread_rung`, whole steps of 10 thread levels, #5091) and her matching specialty's share in tenths, stamped at cast when her engaged vow specializes in the technique's function; each sized modifier adds one size step at that level times tenths / 10, untapered; null or 0 tenths means no step) |
| `HazardResponseState` | Player-response tracking for an environmental-hazard condition (#2846, ADR-0179) | `condition_instance` (O2O, CASCADE — lifecycle rides the instance), `prompted_at`, `last_health_snapshot`, `damage_observations`, `responded_at`, `endured_until`. Service layer: `world.conditions.hazard_prompt` — `ensure_hazard_prompt` (prompt once: `hazard_prompt` websocket message + telnet text), `observe_hazard` (count sweep-observed health drops; fire the per-hazard `flee` callback after the configured unanswered count — never the first), `mark_endured` (an answer that counts until `endured_until`, #5712)/`mark_responded`. Hazard-generic: sunlight supplies its refuge logic from `world.species.sun_refuge`; player answers are the `hazard_endure`/`hazard_retreat` actions. |

**A source is named by face (#5403).** `ConditionInstance.source_persona` records the face the
source wore when the condition was laid. `control_loss.condition_source_name` is the name players
read, and the allegiance, won-over and reactive lines use it. A row with no recorded face reads the
face worn now.

---

## Key Methods

### Service Functions

```python
from world.conditions.services import (
    # Core operations
    apply_condition,               # Apply with stacking/interaction handling (atomic)
    apply_condition_once,          # Apply unless an unresolved instance is already there
                                   # (a species gift's condition, a card's granted one, #5381)
    remove_condition,              # Remove condition (optionally just one stack / incl. suppressed)
    remove_conditions_by_category, # Remove all in a category
    clear_all_conditions,          # Bulk removal with filters
    expire_end_of_combat_conditions, # Sweep UNTIL_END_OF_COMBAT conds on targets at combat end
    expire_scene_scoped_conditions,  # Sweep SCENE-duration conds on targets at scene end (#2514)
    settle_round_effects,          # Convert ROUNDS rows to real-time expires_at after combat (#4120)
    settled_effects_tick,          # Cron: clamped non-lethal DoT + expiry of settled rows (#4120)
    get_settle_config,             # SettleConfig singleton (#4120)

    # Queries
    get_active_conditions,         # QuerySet of active instances on target
    has_condition,                 # Bool check for specific condition
    get_condition_instance,        # Get single instance or None

    # Modifier queries
    get_capability_status,         # CapabilityStatus (value + breakdown)
    get_capability_value,          # Int value for a single capability
    get_all_capability_values,     # dict[str, int] for all capabilities
    get_check_modifier,            # CheckModifierResult (total + breakdown)
    get_resistance_modifier,       # ResistanceModifierResult (total + breakdown)
    get_turn_order_modifier,       # Int modifier to initiative (one sheet)
    get_aggro_priority,            # Int priority for targeting (one sheet)
    turn_order_modifier_by_target, # {ObjectDB pk: total} for many targets in one query (#4572)
    aggro_priority_by_target,      # {ObjectDB pk: total} for many targets in one query (#4572)
    get_condition_modifier_vow_contributions, # Per-instance (source_vow_id, name, value) rows for a ModifierTarget (#2643)
    priced_percent_severity,       # Apply-time percent severity priced vs the landing target's level (#2643)
    scaled_condition_effect_value, # One ConditionModifierEffect's contribution on one active instance (#4090); a derived amount (#4878) on its bearer; `inputs` carries the soak of the opponent hit (#4892)
    active_condition_instances_by_sheet, # Pure-read get_active_conditions sibling, many sheets at once (#4090)
    # obj.conditions.current() (#5403): the same pure read from the object's handler, which
    # keeps every row and filters by suppression and expiry in Python on each read, so a
    # repeat read costs nothing and time alone moves a row out. Every ConditionInstance write
    # (save, delete, a queryset or cascade delete, a rolled-back delete, an admin import) pops
    # the target's handler (parent_cached_rows); passes_concealment_check and concealed_from read it
    # too, and read who detected each row from its cached_detections. detected_by's table is
    # the explicit through model ConditionInstanceDetection (state-only migration 0156), so
    # add/remove/set/clear, the admin inline and cascades all pop that list.
    condition_modifier_totals_by_sheet, # Batched get_condition_modifier_total across many sheets (#4090)

    # Round processing
    process_round_start,           # Start-of-round DoT and effects
    process_round_end,             # End-of-round DoT, duration countdown, progression
    process_action_tick,           # On-action DoT

    # Damage interactions
    process_damage_interactions,   # Handle condition reactions to damage (wired into combat #2018)

    # Suppression
    suppress_condition,            # Temporarily disable effects (no rounds: until lifted)
    unsuppress_condition,          # Re-enable effects
    # A suppressed condition takes no part in any rule. Applying it again lands on the
    # held row (stack or refresh) and it stays suppressed. Once suppressed_until has
    # passed it is in force again for every reader (in_force_q / handlers.is_active_at).

    # A card's percent on one condition (#5381); each takes (character_sheet, condition)
    get_condition_build_rate_percent_modifier, # How fast the condition builds on the character
    get_condition_penalty_percent_modifier,    # How hard its check penalties land on the character
    get_condition_control_percent_modifier,    # Control loss rate; no rule reads it yet
    severity_at_build_rate,        # The build rate arithmetic: (amount, percent) -> amount gained
    has_condition_property,        # Does an active condition (or its current stage) carry a named Property
    set_stage_from_severity,       # Put an instance at the stage its severity reached, after a first application (#5381)

    # Treatment (player surface)
    get_treatment_candidates,    # Discover which treatments can target which effects
    perform_treatment,             # Apply a treatment to reduce severity/tier
)
```

### Applying a Condition

```python
from world.conditions.services import apply_condition

result = apply_condition(
    target=character,
    condition=burning_template,
    severity=2,
    duration_rounds=5,
    source_character=attacker,
    source_technique=fire_bolt,
    modifier_level=level_of(attacker),
)
# result.success, result.instance, result.was_prevented, result.removed_conditions
```

**The strength a source passes along (#6100, ADR-6100).** `modifier_level` and `modifier_size`
say how strong the condition is, and the caller works them out. Nothing here asks what kind of
source it was. `world.scenes.level_services.level_of(source)` gives an acting body's level (its
opponent row in an open fight, else its sheet). A consequence effect uses
`ResolutionContext.strength_level` when the resolution sets one (a used item's quality, a dream, a
mishap), else the level of whoever causes it. With no level passed, a condition that changes a
check takes the level of the bearer's scene. With no size passed, its severity is the size. A
condition that another one leads to takes the first one's level and size.

### A condition's texts, by moment (#5560) [BUILT & WIRED]

Each text has one moment (ApostateCD, 2026-12-15: "I want split by moment").

| Text | Moment | Who reads it | Sent or read by |
| --- | --- | --- | --- |
| `ConditionTemplate.player_description` | The condition lands on a character | The bearer | `tell_condition_landed`, called for every new instance; the hazard prompt (`hazard_prompt.py`) |
| `ConditionStage.description` | The character rises into that stage | The bearer | `tell_stage_reached`, from the severity gain (`_emit_stage_advanced`), the round tick and `advance_condition_stage` |
| `ConditionTemplate.description` | A player looks the condition up | Any player who can see the condition | `ConditionInstanceSerializer.description`, shown by the condition box (`ConditionDetailModal`), which the "Conditions" row opens; a technique's effect summary (`technique_effects.condition_payload`) |
| `ConditionTemplate.observer_description` | Someone looks at the bearer | Onlookers and the bearer | The Status line of a look |
| `ConditionTemplate.sight_text` | Someone studies the bearer with a sight | The one who studies | `world/forms/services/study.py` |

Rules of the two lines (`world/conditions/services.py`):

- **First time, then each stage.** A new instance tells the player description, and so does
  an instance that had faded to nothing and is gained again. A stage's
  description is told when the instance rises into that stage, including a new instance
  whose severity has already reached a stage. Applying the condition again (stack or
  refresh), a gain that stays in the same stage and a fade into a lower stage tell nothing.
- **Who is not told.** A bearer who is not aware of the condition (`is_aware`), a
  condition held for the bearer's answer (the line is told when she accepts,
  `consent.answer_condition_consent`), a condition a place laid (the place tells its own
  line in its own tone, `world.magic.services.place_conditions._lay`), and the stages of a
  clash lock. These are read when the transaction commits (`_send_condition_line`), so a
  caller that marks the instance after applying it is respected.
- **How it is sent.** One private message to the bearer on commit, with the frame a place's
  line uses (`condition_change_message`): the web draws it red for a condition in a negative
  category and green otherwise, and reads the bearer's conditions again.
- **A first stage below its points.** A new instance of a staged condition starts at its
  first stage whatever its severity. That stage's line is told only when the severity has
  reached the stage's threshold, or the stage has none. A caller that counts in points
  moves the instance afterwards (`set_stage_from_severity`), and the stage it rises into
  tells its line then.
- **Not covered.** A stage set directly by `world/vitals/services.py` (bleeding out,
  surrounded) and a corruption condition made by `world/magic/services/corruption.py` do not
  go through these seams and tell nothing here.

### Resisting Application (#1738)

When `condition.resist_check_type` is set, `apply_condition`/`bulk_apply_conditions`
roll the *target's* check against `resist_difficulty_level` before creating the instance.
Success (SL > 0) means the target resisted — no instance is created, and the result
carries `message="resisted"`. `resist_check_type=None` (the default) means
unconditional application. Resistance strength comes from the existing check-modifier
seam: a permanent condition (e.g. a species benefit condition, see
`SpeciesGiftGrant.benefit_condition` in the species system doc) carrying a
`ConditionCheckModifier` for the resist check type raises the target's roll —
"math, not a boolean," per ADR-0073's tenet extended to the condition-application
axis.

### A card's percent on a condition (#5381, #5579, ADR-5381-B, ADR-5381-C) [BUILT & WIRED]

A card can change three things about one condition for the character who holds the card:
how fast the condition builds, how hard its check penalties land, and how fast it fades
(#5579). All are percentage points, and percentages from several cards add before
anything is scaled.

**The lever names its condition by a link.** A lever is a `ModifierTarget` in one of the
four condition percent categories (`CONDITION_PERCENT_CATEGORY_NAMES` in
`world/mechanics/constants.py`: `condition_intensity_percent` for the build rate,
`condition_penalty_percent`, `condition_fade_percent`, `condition_control_percent`) whose `target_condition` FK is
the `ConditionTemplate`. The target's name plays no part, so renaming a condition keeps
its lever. A condition has at most one target in each category (a partial unique
constraint), `clean()` requires the link in these categories and refuses it in every
other, and the Required content row `condition-percent-targets-linked` lists a target
with no link. Staff make a condition's build rate, penalty and fade rate targets with the
Condition template list's "Create card levers" action (#5581,
`world.mechanics.lever_rows.create_condition_card_levers`), which sets the link. `ModifierTarget.get_for_condition(category_name, condition_id)` answers
from a cached map, so a condition nobody wrote a lever for costs no query. The total is
`get_modifier_total` on that target, the walk every lever uses.

**Build rate.** `_built_severity(target, condition, amount)` scales an amount of severity
by the bearer's total, and three functions call it, each once for one gain:
`apply_condition` and `bulk_apply_conditions` for an application, and
`advance_condition_severity` for a later gain. Every caller of those three is therefore
scaled, and nothing is scaled twice (`imbibe` applies the first dose and advances each
later one). `decay_condition_severity` never reads it. The result rounds up
(`severity_at_build_rate`), the rule a resisted share already follows, so a gain at any
rate above -100 lands at 1 or more. At a total of -100 or lower the gain is 0: an
application fires no `CONDITION_PRE_APPLY`, rolls no resist, makes no instance and
returns `success=False` with `message="does not build"`, and an advance adds nothing.
A bearer with no character sheet has no cards and takes the full amount. A caller that
reads `result.instance` handles the case where there is none: Soulfray's first accrual
returns a result that adds nothing (`_handle_soulfray_accumulation`), and a crashout
(`world.quirks.check_context.run_crashout`) builds the next condition.

A caller that sets the severity to an exact value worked out elsewhere passes
`apply_build_rate=False` to `apply_condition` or `advance_condition_severity`. The callers
that move a condition to a value held in another counter pass it: hunger (Ravenous,
`magic/services/appetites.py`), sunlight (`species/services.py`), a place's stage
(`magic/services/place_conditions.py`), a compulsion's stage (`magic/services/impulses.py`)
and a stage's on-entry aftermath condition (`on_entry_assocs`). A lever on one of
those conditions would otherwise make it overshoot, or never reach, the value it mirrors.
A gain that is an amount to add (a crashout's Dismay, a drink's dose, harm, a helper's
backlash, the corruption condition, a covenant rite's buff) is scaled like every other. Severity written without those three functions is not
scaled: the first corruption instance and the Soul Tether Active instance (created
directly), Frailty's later growth with age (`world/vitals/aging.py`; its first
application goes through `apply_condition` and is scaled), and each step of a fall
(`world/areas/positioning/plummet.py`).

**Fade rate (#5579).** `_passive_fade(target, condition, amount)` scales what the daily
fade job takes off a condition by the bearer's total on the condition's
`condition_fade_percent` target. `decay_all_conditions_tick` (the `conditions.decay_daily`
job, every 24 real hours) is its one caller: the job scales the condition's
`passive_decay_per_day` and then calls `decay_condition_severity` with the result. The
arithmetic is the build rate's (`decay_at_fade_rate` calls `severity_at_build_rate`), so
+100 doubles the daily amount, the result rounds up, and only a total of -100 or lower
takes it to 0. At 0 the job leaves the instance alone and counts it in
`DecayTickSummary.fade_held`, so the condition never fades on that bearer: Somehow Always
Spotless is one authored row of -100 on Spotless's fade target. A condition that fades by
1 a day still fades by 1 at -50, since the share rounds up. `decay_condition_severity`
itself never reads the fade rate, so a rally, a struggle, a treatment, anima recovery, a
pact or a place's stage reduces the condition as before, and a condition that runs out on
a timer (`expires_at`) is not held either. A bearer with no character sheet has no cards
and fades at the full amount.

**The stage of a first application.** `apply_condition` starts a new instance of a
staged condition at its first stage whatever the severity. `advance_condition_severity`
and `decay_condition_severity` place the stage by the stages' `severity_threshold`: the
stage with the highest threshold at or below the severity, and no stage
(`current_stage` empty) below the lowest. `set_stage_from_severity(instance)` applies
that same rule (`_new_stage_for_severity`) to an instance as it stands and returns the
stage. A caller that adds points to a condition counted in points calls it right after a
first application lands; the crashout is the one caller
(`world.quirks.check_context._build_condition`), so a first crashout's 2 Dismay is below
Alas's 10 and at no level. A move up fires the stage-entry event, aftermath and triggers
as a gain does, with no advancement resist; a move to no stage fires
`CONDITION_STAGE_CHANGED` as a fade does. A condition none of whose stages has a
threshold moves by time and is left alone. `apply_condition` itself is unchanged.

**Penalty.** `_check_modifier_for_target` scales each check penalty a condition gives its
bearer by the bearer's penalty percent for that condition (`world.mechanics.levers.scale_by_percent`
applied to the size of the penalty): -50
halves it, +100 doubles it, and -100 or lower leaves none. A bonus the condition gives is
never scaled and a penalty never turns into a bonus. The roll's breakdown shows the
scaled number. The percent is read once per condition instance, and only for an instance
that reaches the check being rolled.

**Control.** `get_condition_control_percent_modifier` finds its lever by the same link.
No rule reads it yet.

### Damage Interactions (#2018)

`process_damage_interactions(target, damage_type)` is called from
`apply_damage_to_opponent` and `apply_damage_to_participant` after all
soak, resistance, and armor reductions. It applies the `damage_modifier_percent`
as a final multiplier on net damage, and may consume (`removes_condition=True`)
or transform (`applies_condition` set) the condition.

**Narration rule:** The synergy beat fires only on condition transitions
(removal or application). A pure damage-modifier interaction with no
transition is silent math — this prevents spam while keeping dramatic
moments visible. Authored `narration_snippet` text is used when present;
otherwise a deterministic fallback is composed.

**Enemy-side bound (#2643):** the summed `damage_modifier_percent` across every
matching `ConditionDamageInteraction` row is clamped to
`±combat.constants.ENEMY_LANE_CAP_PERCENT` (default 50) in
`world.combat.services._apply_condition_damage_interactions` before it multiplies net
damage — the clamp bounds only the live application; the unclamped sum still reports
on the returned `DamageInteractionResult`. See `docs/systems/magic.md`'s "The Damage
Identity" section for the sibling bounded percent lane (the ally-buff side) and
ADR-0158.

### Held breath (#4741, ADR-4741-A) [BUILT & WIRED]

A condition that lasts only while its bearer holds her breath: a smoke form, being underwater.
Four fields on `ConditionTemplate` (admin fieldset "Held Breath"):

- **`holds_breath`** - on application (single and bulk, new or refreshed) the bearer rolls
  `BreathHoldConfig.check_type` at `target_difficulty` (`breath_hold_rounds`), and the outcome
  tier's `BreathHoldDurationAward.rounds` replaces the authored or technique-supplied rounds
  (`_rounds_for_application`). No configured check, no outcome, or no row for that tier falls
  back to the condition's own rounds. `clean()` requires a Rounds duration. The countdown is the
  ordinary ROUNDS one, in combat and settled out of combat.
- **`breath_runs_out_condition`** - applied when the hold expires on its own, in combat
  (`_process_duration_and_progression`) or settled (`settled_effects_tick`), through
  `_breath_ran_out`. Never applied when she breathes. Underwater -> Drowning.
- **`breathed_with`** (#5350, ADR-5350-B) - the `CapabilityType` that breathes what the condition
  holds out (water breathing for being underwater). `breathes_it(target, template)` is true when
  the bearer's effective level in it is above 0. For such a bearer the condition still lands and
  still ends, but `_rounds_for_application` makes no breath roll and `_breath_ran_out` applies
  nothing, so a water breather is never drowned. Unset means nobody breathes it: a smoke form costs
  every bearer her breath. Species water breathing arrives as a benefit condition carrying a
  capability effect (`SpeciesGiftGrant.benefit_condition`), so it reaches this level like any
  other condition. `breathed_with` is SET_NULL, null and blank; staff set it on the water
  conditions in the admin (no row is authored by the code).
- **`breaks_held_breath`** - when this condition lands (its resist roll failed or absent), the
  bearer breathes: `take_breath` ends every held-breath condition on her. A Coughing condition
  with a resist check is a coughing fit she can roll to avoid.

`take_breath(target)` is the one way a hold ends early; `TakeBreathAction` (key `take_breath`,
always succeeds, no roll), telnet `breathe`, and the web Status panel's "Take a breath" button
(the vitals payload's `held_breath` list) all reach it.

**Cough after casting is authored, not coded.** A permanent condition on her (her mage scar)
carries a reactive trigger on `TECHNIQUE_CAST` filtered `{"path": "caster", "op": "==",
"value": "self"}`, whose flow calls `flow_apply_condition` with `target="@payload.caster"` and
`condition_name="Coughing"`. Any other event works the same way.

### Incorporeal and untyped damage (#4742, ADR-4742-A) [BUILT & WIRED]

- **Untyped damage is Physical.** `resolved_damage_type(damage_type)` returns the given type, or
  `VitalsConsequenceConfig.physical_damage_type` when it is empty (set by migration 0311 and the
  survivability seeder; code never looks Physical up by name). Every damage seam calls it at
  entry: `apply_damage_to_participant`, `apply_damage_to_opponent`, `apply_resolved_damage`,
  `deal_harm` and
  `CombatTechniqueResolver.plan_profile`. So Physical and all-types resistance rows, cover,
  property bonuses, damage interactions and Physical's consequence pools all meet weapon hits.
  With no Physical row configured (an empty database) untyped damage stays untyped.
- **Incorporeal is resistance, never untargetability.** `ConditionCategory.grants_intangibility`
  (`is_intangible`) is read only by held ground: an incorporeal PC blocks nobody. NPC picks and
  area casts include her. Her protection is a severity-scaled Physical
  `ConditionResistanceModifier` on the form's condition, so a hit below it does nothing and an
  overwhelming hit lands the difference.
- **Riders need a hit that survives resistance.** In `apply_damage_to_participant` the on-hit
  pool (knockback) fires only when damage remains after thread damage reduction and resistance;
  armor soak and cover still allow it. Sent flying already needs `damage_dealt > 0`. Grapples
  and grips are resisted by degrees through the condition's own resist roll
  (`_application_lands_percent`) plus the form's check modifiers on that roll.
- **Her own strikes.** `ConditionDamageDealtModifier` rows change the bearer's outgoing damage
  of one type by a percent, through one seam, `scaled_outgoing_damage(attacker, amount, type)`:
  PC technique profiles (end of `_profile_damage`), PC combo riders and joust strikes, and NPC
  attacks (`npc_attack`, `npc_action`) all call it. Battle failure damage and falls are not
  strikes and do not. A smoke form with
  Physical -75 and no Fire row hits a quarter as hard with plain steel and at full strength with
  a Fire profile.

### Bounded-Percent Lane Pricing (#2643)

`priced_percent_severity(*, effective_power, target)` computes an apply-time severity
for a percent-lane condition (authored `value=1` + `scales_with_severity=True`),
priced inversely against the landing target's level:
`clamp(round(effective_power * PCT_PER_POWER_TENTHS / 10 / max(1, target_level)), 1,
TEAM_BUFF_LANE_CAP_PERCENT)`. `target_level` resolves generically — a PC target reads
`CharacterSheet.current_level`; a `CombatOpponent` target reads its pseudo-level from
`combat.constants.OPPONENT_TIER_LEVEL`. Wired into the shared
`world.magic.services.condition_application.apply_technique_conditions` seam — see
`docs/systems/magic.md`'s "The Damage Identity" section for the full lane composition
(vow-keyed stacking, the clamp, the execute ramp) and ADR-0158.

### Capability levels on the check curve (#5350, ADR-5350-B) [BUILT & WIRED]

A capability is a level on the one check curve, counted in tenths of a level. This replaces the
#2704 ladder (ADR-0164: 5 an unimpaired mortal, 0 blocked, uncapped above), which is
superseded in part.

| Column | Reads as |
|--------|----------|
| `CapabilityType.innate_level_tenths` | The level every character has before conditions: 10 is level 1, the unimpaired mortal. Granted and specialty capabilities leave it 0. |
| `ConditionCapabilityEffect.level_tenths` | Levels the effect adds, signed: -10 is one level down, +5 half a level up. |
| `LightingCapabilityEffect.level_tenths` | What the room's felt lighting adds, per lighting and capability. |
| `CapabilityPowerConfig.power_per_level` | Power that adds one level to a technique or thread grant. |

`get_effective_capability_level` is the one sum, and every source adds points (owner ruling
2026-12-16: "Every source of a capability adds points, and the total is turned into a level
once"). The conditions' `level_tenths` and the room's lighting tenths are turned into points by
`capability_points_for_tenths` (a negative number is the mirror of the positive one); the
`CharacterModifier` rows, thread grants, a pull and the best carried item already are points. The
sum is read once, by `capability_level_from_points`: the innate level plus
`world.checks.levels.points_to_level` of the sum, floored at 0. A penalty past the
table's top row counts as the top row, because the level stops at 0 anyway (#5664: asleep and
unconscious together take 40 levels of awareness); a bonus past it is still an error. A sheetless opponent
(`capability_level_from_conditions`) runs through the same function. Because the curve is not a
straight line, a condition of +1 level next to 5 points of distinction reads as the level 15
points reach, not as one level plus half a step. `get_effective_capability_value` reads
that level back as check points with `capability_value_at_level`, so "above 0" still means "can
attempt" and `HasCapability(name, minimum=1)` is unchanged. A level that needs a CHECK row the
table lacks raises `ModifierConfigError` (ADR-5350-C).

**A repeat read costs no query (#5350).** Every act declares a capability need, so the sum runs on
every say and every step. Each term comes from a list kept in memory: the active conditions from
the character's condition handler (`character.conditions.current()`), each condition's and stage's
effect rows from the template's `cached_capability_effects`, and the `CharacterModifier` rows from
the sheet's `cached_modifiers` (`PrunedCachedProperty`, filled in one query with the target
joined in). A modifier's `expires_at` is compared on every read, never cached. Writers drop the
lists: a `ConditionInstance` write drops the handler (`PopsParentRowsMixin`); a
`ConditionCapabilityEffect` write drops its owner's `cached_capability_effects`
(`related_cache_fields`); a `CharacterModifier` save, delete, bulk create, queryset delete or a
cascade from its `ModifierSource` drops the sheet's `cached_modifiers`
(`CharacterModifier.parent_cached_rows`). Nothing is torn down on a read: a lapsed in-game-time
condition is left out of the sum, and its teardown stays with the next `get_active_conditions` read.

**Blocking is arithmetic, never a flag.** A condition effect negative enough to take the level
to 0 blocks the capability; a smaller one only lowers it. Staff author the number and no tier
names exist in code. See ADR-0164 D2, which stands.

**Old columns.** `CapabilityType.innate_baseline`, `ConditionCapabilityEffect.value` and
`CapabilityPowerConfig.power_per_doubling` were copied at "5 old points are one level"
(`0205_capability_levels_expand`, `0206_capability_levels_copy`). Nothing reads them. They stay
one release and the drop waits on branch `5350-contract-capability-columns` (ADR-5350-H).

The `world.checks` app's `CheckTypeCapabilityModifier` reads the level through a different lens
for a check roll: the levels the capability stands above or below its innate level, as points at
the holder's level (`capability_points_from_innate`). See `docs/systems/checks.md`, "Authoring
guardrail" and "Weight calibration".

**Foundational capabilities.**
`SPEECH`, `SIGHT` and `HEARING` are foundational too (#5350, `FoundationalCapability`,
  seeded by `ensure_foundational_capabilities` at one level, 10 tenths). Acts declare the
  capability they need (`Action.needs`, `HasCapability`): `say`, `whisper` and `mutter` need
  speech, `get`, `give` and giving coins need limb use, walking an exit and `travel` need
  movement, `look` and `look_at_item` need sight; `pose`, `emit` and `ooc` need none. A
  foundational capability no `CapabilityType` row names reads as the innate level
  (`FOUNDATIONAL_CAPABILITY_NAMES`), as `can_act` already reads a missing awareness row, so an
  unseeded database refuses nobody; the Required content panel lists the missing rows. A
  refusal is the shared line "You are not able to do that." plus one reason per foundational
  capability, never a number: "Doing that needs awareness.", "Moving needs mobility.",
  "Handling things needs working hands.", "Speaking needs a voice.", "Looking needs sight.",
  "Following speech needs hearing." (`RefusalReason.NEEDS_*`, picked by `HasCapability` from the
  capability's name); any other capability reads "<Act> needs <capability>.". `look` and
  `look_at_item` declare `HasWayOfPerceiving(sight)` (#5350): sight, or any capability an
  `Application` marks `way_of_perceiving` (`mechanics.services.perceiving_applications`) above 0
  after the room's lighting, so any sense satisfies `look` and shows the ordinary view. Half a level of speech still speaks, since capability gates the attempt
  and the check sets how hard it is. Hearing is read by `speech_band_for`
  (`world/species/language_services.py`), see `docs/systems/species.md`.

### Lighting lowers a capability by degrees; a flight ward has a level (#5350) [BUILT & WIRED]

`get_effective_capability_level` adds one more term to the innate level and the conditions:
`world.locations.capability_effects.lighting_level_tenths(room, capability)`, the
`LightingCapabilityEffect.level_tenths` (tenths of a level, unique per lighting and capability)
for the room's felt lighting (`felt_exposure(room, stat_key=StatKey.LIGHTING)`, which already
shelters lighting behind walls). Dim light can take half a level off sight and pitch dark the
whole level because staff author those rows; a capability or a lighting with no row is not
moved, and a level below 0 floors at 0. A flight ward is `PositionEdge.flight_ward_level`: the
aerial mirror carries it to the air over the edge and `flight_passes(edge, flight_level)` lets a
flier through only when `flight_level - ward > 0`. A character's flying level is the best
effective level among the capabilities of her flying sources (`traversal.flight_level_of`); a
creature or a character with no flying source of her own flies at `baseline_flight_level()`, the
innate level of the MOVEMENT capability row (`innate_level_tenths` 10 reads as level 1); a missing
MOVEMENT row is a configuration error, listed on the Required content page.

### Capability magnitude curve: power adds levels (#2708, ADR-0169, reshaped by #5350, ADR-5350-B) [BUILT & WIRED]

Two independent things changed on top of the capability levels above: (1) condition
capability effects now honour a severity flag that previously existed but was silently
ignored, and (2) both the technique-grant and thread-passive-grant magnitude formulas
became power-driven curves instead of flat/linear arithmetic. See
`docs/adr/0169-capability-magnitude-curves-geometrically-with-contextual-power.md` for
the full decision record, the rejected alternatives, and the stark-power design intent.

**Severity now honoured (fix, not a new feature).** `ConditionCapabilityEffect
.scales_with_severity` (inherited from the shared `ConditionOrStageEffect` abstract
base, migration `conditions/0007`) always existed as a column, but before #2708 every
reader of `ConditionCapabilityEffect` ignored it. Now all three value-aggregating
readers honour it identically — `effect.level_tenths * instance.effective_severity` when the
flag is set, else the pre-existing `effect.level_tenths * current_stage.severity_multiplier`
fallback for a staged condition (never both — `effective_severity` already folds the
stage multiplier in):

- `get_capability_status` (single-capability read, `condition_contributions` breakdown)
- `get_all_capability_values` (bulk read; the availability oracle's source-enumeration
  consumer)
- `conditions.views._aggregate_capability_effects` (the character-summary API endpoint)

**Technique capability grants: power adds levels.**
`TechniqueCapabilityGrant.calculate_value(*, effective_power=None, config=_UNSET)`
(`world/magic/models/techniques.py`) takes `base_value` as check points, reads it as the level
those points reach, adds `intensity_multiplier * power / power_per_level` levels, and reads the
result back as points (`grant_points_from_power`, `capability_levels_from_power` in
`world.magic.services.capability_curve`):

```
value = value_at_level(points_to_level(base_value) + intensity_multiplier * power / power_per_level)
```

when a `CapabilityPowerConfig` singleton (`world/magic/models/power_config.py`, pk=1) exists.
With **no config row** the curve is off and `calculate_value` returns the additive shape
(`base_value + intensity_multiplier * power`): staff turn the feature on by tuning a row into
existence. `intensity_multiplier` is the grant's sensitivity; a grant at the default `0` is flat.
The curve never returns less than `base_value`; impairment stays the conditions layer's job (a
negative `ConditionCapabilityEffect`). The old doubling (`2 ** (... / power_per_doubling)`) is
retired.

**Thread-passive tier-0 CAPABILITY_GRANT rows curve the same way**, via
`ThreadPullEffect.capability_grant_value` (new field, #2708; default `1` reproduces the
pre-#2708 flat grant) and `CharacterThreadHandler._passive_capability_grants_cache`
(`world/magic/handlers.py`), sensitivity = `thread_level_multiplier(thread.level)`. When
several owned threads grant the same capability, the fold is **MAX**, matching the
technique-grant fold (ADR-0034 individuation) — stacking never sums. **This is a
different mechanism from the paid-pull CAPABILITY_GRANT path** (`resolve_pull_effects`,
tiers 0-3, feeding `CombatPull`) — see `docs/architecture/resonance-threads.md`'s §5.4
step 3 note for the disambiguation; that path still treats CAPABILITY_GRANT as binary,
gated only by `min_thread_level`.

**Where the `power` figure comes from.** A technique grant counts only when the technique
is cast (#5503, ADR-5503): the cast's own power ledger sets the value
(`TechniqueCapabilityGrant.calculate_value(effective_power=ledger.total)`, in
`world.mechanics.technique_casts.cast_for_roll` and `world.combat.services.movement_use`).
Before the cast, the availability oracle's `_get_technique_sources`
(`world.mechanics.services`) previews and ranks a grant at an ambient power of
`technique.intensity + context_free_power + contextual_thread_power(...)` —
`CharacterThreadHandler.context_free_power` (character-level + globally-scoped
condition/character modifiers, `technique=None`) plus
`CharacterThreadHandler.contextual_thread_power(ctx)` (batched tier-0 `INTENSITY_BUMP`
from threads `_anchor_ambiently_active` confirms are genuinely engaged). **Deliberately
excludes combat's `effective_power`** (spec decision 9) — a character's capability
standing must not flicker based on whether combat happens to be running right now.

**Ambient activation — the passive sibling of the pull predicate.**
`world.magic.services.resonance._anchor_ambiently_active` is the demonstrable-activation
gate for a thread's contextual power contribution — the passive counterpart to
`_anchor_in_action` (the paid-pull predicate). The two are deliberately **separate
functions**, not one function with an `ambient=` flag: `_anchor_in_action` lets a player
*assert* involvement for anchor kinds with no anchor in the action graph (GIFT,
RELATIONSHIP_*) because a pull is paid for; a free passive contribution costs nothing,
so assertion is not enough — every arm of `_anchor_ambiently_active` tests real state.
Ten arms: COVENANT_ROLE (delegates to `_anchor_in_action` — engagement is already
demonstrable), TECHNIQUE, GIFT (via `_gift_in_action`, narrowed per-call to
`ctx.involved_techniques`), TRAIT, SANCTUM (character's actual current room),
RELATIONSHIP_TRACK / RELATIONSHIP_CAPSTONE (`_relationship_target_present`), FACET
(actually-worn items via `character.equipped_items.item_facets_for`), and MANTLE
(`_mantle_worn`), and ORGANIZATION (#2731: true while she is on the organization's
business, `world.societies.on_business.is_on_organization_business`; the paid pull
`_anchor_in_action` still treats an organization thread as always involved). The canonical failure this
predicate prevents: a pyromancer's fire-gift thread must never raise their ability to
climb a wall.

**`action_ctx` on the agency oracle.** `get_effective_capability_value(sheet,
capability, *, action_ctx=None)` keeps the keyword, but it is unread since #5503 removed
the known-technique term it fed (#2708 Task 8 added it). The availability oracle builds
its own ambient context from `character_sheet.character.location` alone (no traits, no
techniques), so **`TRAIT`-kind threads stay dark in the uncast preview**. A cast reads
its own power ledger instead.

**A thread may move a capability's value only if it GRANTS that specific capability** —
the curved contribution is keyed to `ThreadPullEffect.capability_grant_id`, so a
fire-gift thread can never inflate an unrelated capability's number.

### Condition effects combat reads (#4572) [BUILT & WIRED]

Every condition effect a technique can apply is read by combat for both sides of a fight,
by its field and never by the condition's name:

| Field(s) on `ConditionTemplate` | Read by | Effect |
|---|---|---|
| `draws_aggro`, `aggro_priority` | `select_npc_actions` (`_apply_aggro_conditions`), through `aggro_priority_by_target` | A PC carrying the condition has its summed priority added to its threat with every opponent when an NPC picks a target, and joins the `SPECIFIC_ROLE` preferred set beside shield-role PCs. Read at selection time only: no `ThreatRecord` is written, and an active `EngagementLock` still narrows the pool afterwards. `RANDOM`, `LOWEST_HEALTH` and `ALL` stay as authored. |
| `turn_order_modifier` (any value but 0) | `effective_speed_ranks` (`world/combat/services/combos/resolution_order.py`), through `turn_order_modifier_by_target` | Round order sorts on the combatant's base speed rank (covenant role `speed_rank`, `NO_ROLE_SPEED_RANK`, or `NPC_SPEED_RANK`) minus its summed modifier, so a positive modifier acts earlier. PCs and NPC opponents both shift. `get_resolution_order` and the encounter payload's `resolution_order` (the initiative chips) sort on the same ranks. |
| `ConditionDamageOverTime` | `tick_round_for_targets` -> `_apply_round_tick_damage` (`world/vitals/services.py`) | An NPC opponent has no sheet or vitals, so its tick damage goes through `apply_damage_to_opponent` with damage-type resistance netted once, no armor soak and no `DAMAGE_PRE_APPLY` (the same as PC DoT); defeat follows as from a hit. |
| `absorb_remaining`, a reactive trigger calling `reflect_damage` | `absorb_pool`, `reflect_damage` (`world/magic/services/effect_handlers.py`) | The barrier handlers designate their condition by field: `absorb_pool` takes the bearer's oldest active instance holding a buffer, `reflect_damage` takes an instance whose template carries a reactive trigger calling the handler. A barrier staff name anything else works. The "Aegis Field" / "Mirror Ward" name constants remain for seed content only. |
| `forces_attack_on_source` | `select_npc_actions` (`_provoking_participant_ids`, `_narrow_to_locked_or_provoker`), through `provoking_instances_by_target` (#4584) | **Provoke.** An NPC opponent carrying the condition attacks only the condition's `source_character` (the newest active instance with a source wins). An active `EngagementLock` that narrowed the pool wins over it. A source who is down, out of the fight or not a PC falls back to the opponent's normal target choice, never a skipped turn. Charmed, turned and summoned opponents ignore it (they do not target the PC side) and so does a PC bearer (PCs choose their own targets). |
| `spares_source` | `_npc_action_target_pool`, through `untargetable_participant_ids` (`world/combat/services/npc/npc_targeting.py`, #4811) | **Bound oath.** An NPC opponent carrying the condition never picks the condition's `source_character`, nor a participant whose active `source_guards_bearer` condition has that same source (her wards). It reads conditions only, never the NPC's mind, so it binds beasts and the dead too (#4759 Decision 10). It drops them from the pool before lock and provoke narrowing, so a spare beats a provoke toward the same person, while a provoke from someone not spared still narrows. If sparing leaves nobody, the NPC plans as it does with no target (it advances and writes no attack). Charmed, turned and summoned opponents do not target the PC side, so it does not apply to them. |
| category `conceals_from_perception` | `_npc_action_target_pool`, through `untargetable_participant_ids` (#4811) | **Concealed fighter.** An NPC opponent never picks a participant carrying an active concealing condition: one query for every participant, the batched form of `is_concealed`. NPCs have no sheet to record a detection on, so any active concealment hides her from them. She still holds ground (`encounter_holds` reads the unfiltered list). With everyone concealed the NPC plans as it does with no target. |
| `ConditionTemplate.properties`, `ConditionStage.properties` | `Prerequisite.evaluate` (`world/mechanics/models.py`, #4811) | **Condition kinds in target filters.** A property prerequisite counts a property an active condition grants, from its template or its current stage, as present at value 1 (one query), beside any stored `ObjectProperty`. So an AREA or FILTERED_GROUP technique limited to "bleeding" lands only on enemies a bleeding condition marks. A granted property has no magnitude, so it meets a presence check (minimum 1) and nothing above it. The vow situations `target_has_condition_property` and `enemies_with_condition_property_nearby` (`_carries_property_q`, `world/covenants/perks/evaluators.py`) read the same two fields. Staff set them on the condition's "Properties" fieldset and on each stage (#4857). The combo map (`_combo_map/property/<pk>/`, `_combo_map/condition/<pk>/`, #4891) lists, per property or condition, every authored row that lands a condition carrying it and every row that reads it; `web/admin/combo_map/sources.py` is the one list. Not every property check sees condition properties: `Character.has_property`, `PropertyDamageModifier`, `Application.target_property` and battle-unit property effects read stored `ObjectProperty` rows only. |
| `ConditionTemplate.properties`, `ConditionStage.properties` | `_get_condition_sources` (`world/mechanics/services.py`, #5066) | **Condition marks on capability sources.** Each active condition that raises a capability is its own capability source carrying its template's and current stage's properties, so it reaches an `Application` whose required effect property it carries (`source_matches_application`): a condition marked `aerial` that raises `traversal` lets her fly, and one matching a dodging application dodges, paying physical fatigue in a fight. |
| `source_guards_bearer` | `_ensure_interpose_challenges` and `_try_interpose` (`world/combat/services/damage/`), through `guardians_by_target` (#4584, ADR-4584-A) | **Standing guard.** The condition's source tries the mundane interpose on every hit on the bearer, through the shared tail `_attempt_guardian_interpose`. It counts as one of her reactions this round (no cap; a harder roll each time, #4676) and against `ABSORPTION_CAP_PER_MOMENT`, and pays interpose fatigue at very low effort, but she still takes her own turn. A guardian who declared any Interpose that round acts only through her declaration. A guardian who cannot act (`can_act`: knocked unconscious, though still ACTIVE) does not step in. A self-cast guard never interposes. PC wards in combat only. |
| `prevents_knockout` | `_process_knockout_tier` (`world/vitals/harm/injuries.py`), through `knockout_preventing_instance` (#4584) | **Grace.** The knockout roll is skipped (looked up only after the difficulty and check-type guards, so it is used only when a roll would happen). An `UNTIL_USED` grace stops one knockout and ends; a `ROUNDS` grace stops every knockout while it lasts. `CHARACTER_INCAPACITATED` still fires on entering the band. PCs only: NPC opponents have no knockout roll. |
| `retaliation_damage`, `retaliation_damage_type`, `retaliation_condition` | `_answer_with_strike_backs` in `Blow` (`world/combat/services/damage/blow.py`) calls `strike_back` for each instance `retaliating_instances` finds (#4584) | **Strike-back.** After a hit lands on a PC bearer, each ward answers the NPC that dealt it: `retaliation_damage` (typed by `retaliation_damage_type`) through `apply_damage_to_opponent`, and `retaliation_condition` laid with the ward's source as its source (not on an NPC the damage defeated). It is a hard-coded read at the damage seam, not a flow, trigger or seeded row. It answers hits on PC bearers only and strikes `CombatOpponent` attackers only (never a PC, ADR-0023). It pays `reactive_anima_cost` (a fizzle speaks, and a success tells the room `retaliation_narration`, #4587), counts as the caster's threat, as duel interference and as probing, as rampart retaliation does. |
| `default_duration_type = UNTIL_USED` | `spend_condition_use`, `spend_contributing_conditions`, `spend_conditions_by_id` (`world/conditions/services.py`) (#4584) | **Once-only.** Spending is a full removal through `end_conditions` plus a synchronous trigger-cache refresh, so a ward spent on the first hit of a round is gone for the second. See "Until used" below. |

The two batched helpers share `_active_template_sum_by_target`: one query for all targets,
keyed by ObjectDB pk, suppressed and expired rows skipped, zero totals omitted. The
single-sheet `get_turn_order_modifier` / `get_aggro_priority` are thin wrappers over them.
A new condition field or handler that combat reads must be read for both sides and by field;
the `condition-effect-reach-reviewer` agent (`tools/agents/`) checks a diff for that. The
journeys in `src/integration_tests/test_conditions_that_reach_the_fight_journeys.py` operate
all of it through a combat round. The #4584 effects have their own journey set in
`src/integration_tests/test_holding_the_line_journeys.py` (provoke, thorn ward, standing
guard, grace, once-only blessing). Concealment, the bound oath and the condition-property area
filter (#4811) are operated in `src/integration_tests/test_who_the_enemy_picks_journeys.py`.

**Timing: round N to N+1 (#4584).** `forces_attack_on_source` is read when an opponent
chooses its target, so a provoke applied by an action in round N first steers round N+1,
and a 1-round provoke ends before it is ever read. `source_guards_bearer` is bound before
the round resolves (`_ensure_interpose_challenges`), so a guard holds from the round after
it lands. Give either at least 2 rounds.

**Until used (#4584).** `UNTIL_USED` conditions end when used, through `spend_condition_use`
(which returns False and touches nothing for an already-gone instance or a non-`UNTIL_USED`
template, so a lasting condition is never spent by use):

- **A blessing's check term** is spent after a real roll it fed: every roll site calls
  `spend_contributing_conditions(breakdown)` after the roll (`perform_check_with_modifiers`
  does it itself), and a paused resolution carries `contributing_condition_ids` on its
  `PendingActionResolution` and spends them when its resume rolls. A zero term is not a
  use. `collect_check_modifiers` and previews never spend (the consider check and the
  standoff grade view call it), and an NPC's `opponent_condition_opposition` term is not
  spent by a PC's roll. `condition_contributions` records each term's
  `condition_instance_id` for this. A mechanical guard test
  (`world/checks/tests/test_spend_contributing_conditions.py`) checks that every function
  that collects condition modifiers also spends.
- **A reactive ward** (`absorb_pool`, `reflect_damage`, `blink_dodge`, `strike_back`) is
  spent after a successful fire; a fizzle (cannot pay) is not a use. An `UNTIL_USED` absorb
  barrier soaks one blow and ends through the full teardown, whatever buffer is left.
- **A knockout grace** (`prevents_knockout`) stops one knockout, PCs only.
- **A marker** (the `*_on_condition` adapters: Summoning, Phase Jump, Barricade, Force
  Grip, the Ramparts, and a zone-hazard marker through `create_zone_hazard_on_condition`) is
  spent when its `CONDITION_APPLIED` flow has run, on normal exit of
  the effect only (early returns count; an error does not spend, the apply rolls back).

**Narration of reactive moments (#4587).** Five moments that used to happen in silence now tell
the room, each with a line staff author on the condition template, beside the field that makes
the moment happen. `world/conditions/reactive_narration.py` owns the fill, the plain fallback
and the delivery:

| Moment | Field | Told when | Names it can use |
| --- | --- | --- | --- |
| Strike back | `retaliation_narration` | `strike_back` landed its answer | `{bearer}`, `{source}`, `{attacker}` |
| Guard steps in | `guard_narration` | a standing guard (`source_guards_bearer`) stopped or softened a blow (`_narrate_standing_guard`); a failed roll, a declined attempt and a declared interpose are not told | `{bearer}` (the ward), `{source}` (the guard), `{attacker}` |
| Provoked foe turns | `provoke_narration` | the provoke actually chose the foe's target as the opponents plan their round (at the start of `resolve_round`, not when the round opens): more than one target in the pool, no engagement lock winning, no companion order overriding | `{bearer}` (the foe), `{source}` |
| Grace holds | `grace_narration` | `_process_knockout_tier` found a grace and skipped the roll | `{bearer}`, `{source}` |
| Once-only spent | `spent_narration` | `spend_condition_use` ended the condition | `{bearer}`, `{source}` |

An authored line is filled by `fill_reactive_line`, which parses the text and never raises: a
stray brace, an unknown placeholder, a format spec, or a name the moment cannot supply makes
the line unusable, and the plain line is told instead (a combat round never fails on staff
text). `ConditionTemplate.clean` refuses the same mistakes at authoring time, and also a line
for an effect the template does not have. Names are the presented persona names
(`persona_names_for_sheets`), never `str(model)`. Delivery is one persisted OUTCOME row through
`broadcast_action_outcome` (pushed live to web sessions, text to telnet, so the scene log and
the live push carry the same line) to the bearer's fight. A moment hidden by design is told only
to the bearer and the source, privately (`narrate_privately`, kept in the fight's own scene when there is one): a template with
`is_visible_to_others` off, a concealed bearer or source, and any moment outside a fight (a
once-only condition spent after an out-of-combat roll). A moment whose condition a hidden cast
laid is told to those who noticed that cast (`audience_of_standing_effect`, #5659); a bearer who
missed it is told in private, and the line does not name the caster. `spend_condition_use(narration=...)`
takes `SpendNarration`: strike back and grace pass `AUTHORED_ONLY` so a plain "is spent" line
does not repeat the event they just told, and the one-shot marker adapters pass `NONE`.
A bearer or source with no sheet (an opponent) is found through its `CombatOpponent` row, which gives both its fight and its combat name (so `{source}` and `{bearer}` name a foe by its combat name, never its object key). Whether a spent line is hidden is decided before the once-only condition is deleted (`reactive_moment_hidden`), so a once-only concealing condition that is being spent is still told privately.

### Querying Modifiers

```python
from world.conditions.services import (
    get_check_modifier,
    opponent_condition_opposition,
    get_capability_status,
    get_capability_value,
    get_all_capability_values,
)

# Check modifier from all conditions
result = get_check_modifier(character, stealth_check_type)
result.total_modifier   # -20
result.breakdown        # [(frozen_instance, -10), (wounded_instance, -10)]

# Same query, but keyed directly on an ObjectDB with no CharacterSheet (#3384) --
# an ephemeral CombatOpponent. Returns the total_modifier int alone; no sign
# flip, so a penalty condition still lowers the number.
opponent_condition_opposition(opponent.objectdb, combat_attack_check_type)  # -20

# Capability value (additive, floor at 0)
status = get_capability_status(character, movement_capability)
status.value                    # 5 (sum of all condition effects, floored at 0)
status.condition_contributions  # [(slowed_instance, -5), (hasted_instance, 10)]

# Convenience: just the value
value = get_capability_value(character, flight_capability)  # 0 = can't fly

# Bulk: all capabilities at once (used by obstacle system)
caps = get_all_capability_values(character)  # {"movement": 5, "flight": 0}
```

**Sized check modifiers (#4594, ADR-4594-A).** `_check_modifier_for_target` (behind
`get_check_modifier`, `condition_contributions` and `opponent_condition_opposition`) values a
`ConditionCheckModifier` row on an instance carrying a `modifier_level` from the check lane's value table (`world.checks.modifier_values.load_value_table`, loaded once
per call and only when some active instance has a level): the table's magnitude at that level and
size (the size's fraction times one level's width, or a `ModifierValue` override at exactly that
level, #5093), with the authored row's sign, and no severity or stage scaling. The size is the instance's
`modifier_size`, else the one its `effective_severity` stands for (`_check_strength_size`,
`size_for_severity`: 1 Minor, 2 Moderate, 3 Sizable, 4 and 5 Large, 6 and up Major, #6100). An
instance with no level (laid before #6100), a zero authored value, a value of `STOPS_CHECK_POINTS`
(500) or more either way, or a size with no fraction and no override keeps the flat authored path.
The stat lane reads an explicit `modifier_size` only, since a stat is part of the base total. Nothing about the
bearer is read. `condition_contributions` puts the level and size on each CONDITION
`ModifierContribution`. `apply_condition` and `bulk_apply_conditions` stamp them through `_stamp_strength`
(after apply, before `CONDITION_APPLIED`); a re-application keeps the higher level and takes the
new size. `opponent_condition_opposition` applies the check lane's CONDITION `ModifierTaper` row
to the opponent's own pile, so a debuff pile on an NPC tapers like a buff pile on a PC.
A vow-stepped instance (`modifier_vow_level`, `modifier_vow_tenths`, #4747, ADR-4747-A) adds
(value(L, size + 1) minus value(L, size)) x tenths / 10, rounded half up, to each sized
modifier, priced by the shared `_priced_sized_modifier` and carried
as the contribution's untapered `vow_part`; `CheckModifierResult.breakdown` rows are
`(instance, value, vow_part, size)` so all three read paths (check, opponent, stat lane) carry it.

**A condition that slows fatigue recovery (#5381).** A `ConditionModifierEffect` on a target
in the category `fatigue_regain` (one target named for each fatigue pool: `physical`, `social`,
`mental`) is a percent on what that pool gets back at the regain every 8 in-character hours
and at a wipe by Sleep or Rest. `world.fatigue.services.fatigue_regain_percent` reads it
through `get_condition_modifier_total` and adds the bearer's card lever on the same target.
Dismay's three levels carry -25, -50 and -100 on `mental` this way; no code names Dismay. A
row on a stage is scaled by that stage's `severity_multiplier`, so a level whose row is meant
as written keeps 1.0. See `fatigue.md`.

**Batched reads for many sheets at once (#4090).** `active_condition_instances_by_sheet
(sheet_ids)` is the pure-read sibling of `get_active_conditions`: the same canonical active
predicate plus skipping an in-game-time instance whose `expires_at` has passed, but across many
sheets in one query and with no teardown of an expired instance (a reader must not write).
`condition_modifier_totals_by_sheet(sheet_ids, modifier_target)` is the batched sibling of
`get_condition_modifier_total`: two queries regardless of how many sheets (the active instances,
then the matching template-/stage-level `ConditionModifierEffect` rows), returning
`dict[int, int]` keyed on each sheet's pk (CharacterSheet shares ObjectDB's pk, so a
`ConditionInstance.target_id` is already the sheet pk). Both share the one scaling rule,
`scaled_condition_effect_value(effect, instance)`: `scales_with_severity` multiplies by the
instance's `effective_severity`, else a staged instance scales by its current stage's
`severity_multiplier`. `world.species.language_services.comprehension_values` is the first
caller: a listener's language comprehension is trained fluency plus
`condition_modifier_totals_by_sheet`'s bonus toward that language's `ModifierTarget`.

### ConditionInstance Properties

```python
instance.is_expired         # True if rounds_remaining <= 0
instance.effective_severity # severity * stage.severity_multiplier
```

---

## API Endpoints

### Lookup Data (Read-Only)
- `GET /api/conditions/categories/` - Condition categories
- `GET /api/conditions/capabilities/` - Capability types
- `GET /api/conditions/check-types/` - Check types
- `GET /api/conditions/damage-types/` - Damage types

### Templates (Read-Only)
- `GET /api/conditions/templates/` - List condition templates
- `GET /api/conditions/templates/{id}/` - Template detail with stages/effects
- `GET /api/conditions/templates/by_category/` - Grouped by category

### Character Conditions (Requires X-Character-ID header)
- `GET /api/conditions/character/` - Active conditions on character
- `GET /api/conditions/character/summary/` - Conditions with aggregated effects (capabilities, checks, resistances, turn order, aggro)
- `GET /api/conditions/character/observed/?target_id=X` - Conditions visible to observers. It
  answers the character's owner, staff, and a viewer in the same room who can perceive her
  (#5403, the viewer is the `X-Character-ID` character); anyone else gets "Target not found."
  A Mage Scar the viewer has not found behind clothing or a persona is left out, scar lines are
  filled with the persona's words, and an onlooker does not get a scar's name, category, stage,
  icon or colour. The rule is `magic.services.sight_reading.scars_the_eye_reads`, and the combat
  encounter payload applies it too: a viewer who may not see a fighter's hidden conditions (not
  the owner, GM or staff) reads that fighter's scars the same way, with the fighter of
  the viewer's tab as the eye.

The character reads leave out a condition the bearer does not know of (see "Unaware conditions are
hidden from their bearer").

Note: Conditions are applied through game logic, not directly through the API.

**GM fiat apply/remove (#2118, #3431)** rides the REGISTRY action dispatch seam instead
of a ViewSet: `GMApplyConditionAction`/`GMRemoveConditionAction`
(`actions/definitions/gm_adjudication.py`, keys `gm_apply_condition`/
`gm_remove_condition`) apply/remove an authored `ConditionTemplate` by fiat, gated
`IsSceneGMPrerequisite` + JUNIOR GM trust. `GMListConditionsAction` (key
`gm_list_conditions`) is the read counterpart that feeds the web removal picker —
`CharacterConditionsViewSet.observed` above is self-only and filters to
`is_visible_to_others=True`, which would hide a fiat-applied hidden condition from the
GM who applied it, so this reads the target's full active-instance set instead. Web:
`GMAdjudicationPanel`'s Condition tab (apply + Remove mode). Telnet: `gm condition
<char> condition=<name> ...` / `gm condition remove <char> condition=<name>
reason=<text>` on `CmdGMDashboard`.

---

## Treatment (player surface)

A character can treat another PC's open `ConditionInstance` or pending
`PendingAlteration` through the standard scene consent seam, using either the
telnet `treat` command (`src/commands/conditions.py`) or the web Treat panel
(`TreatActionPanel`). Both paths converge on the same backend: telnet calls
`action.run("treat_condition")`, the web endpoint dispatches the same action
key, and both create a `SceneActionRequest` that is resolved when the target
player accepts.

### Discovery

`get_treatment_candidates(helper_sheet, target_sheet, scene)` returns the list
of treatments the helper can apply to the target right now. Each candidate is a
dict carrying `treatment`, `target_effect`, `target_effect_type`
(`TARGET_EFFECT_CONDITION` or `TARGET_EFFECT_ALTERATION` from
`world.conditions.constants`), and `bond_thread`. The same scene/engagement/bond
gates used by `perform_treatment` are applied during discovery, so the candidate
list is authoritative.

`patient_here=False` asks about the patient as somebody elsewhere (#5403): they are not in the
scene, and neither their engagement nor what was tried on them in this scene counts. The web
endpoint passes it when the face asked about is not one `face_reaches`, so a face not worn is
answered as an absent person is and its scars are named by that face.

The web discovery endpoint `GET /api/conditions/treatments/?target_persona_id=N`
returns a `TreatmentCandidateResponse` envelope (`candidates` + `scene_id`).
Telnet uses the same query to prompt the helper.

### Wounds and one try per healer

A treatment can also mend health (`mend_on_crit`, `mend_on_success`, `mend_on_partial`). The mend
goes through `world.vitals.services.mend_wound`, which caps it (see [vitals.md](vitals.md)), so
`TreatmentAttempt.health_mended` can be less than the template's value. A cast heal reads its
amount from the healing range instead of `mend_on_*`. A place condition mends
nothing this way: any positive reduction moves it one level.

`TreatmentTemplate.once_per_wound_per_helper` makes the one-try rule per healer and wound, for
ever, instead of per scene. With no wound named, the guard is on the condition instance.

`is_magical_treatment` is the one test for magical treatment versus mundane first aid: a
technique drives it, or the template costs resonance or anima, or it requires a bond. The
Magical treatment skills and the mend share of the `treat` path both read it.

### Consent flow

Treatment targets another PC and therefore flows through
`create_action_request` → `respond_to_action_request`. Treatment is not
behavior-altering, so it uses the default-allow consent model: the helper sees
the target among candidates, the request is sent, and the target player chooses
ACCEPT or DENY.

### Costs

A treatment may cost resonance, anima or both. A helper short of resonance is refused. A helper
short of anima is never refused or left out of the candidates (#5023): the anima is charged after
the roll and the overspend goes through Soulfray (`charge_anima_with_soulfray`, see
`docs/systems/magic.md`, "A treatment's anima cost").

### Resolution seam

Treatment requests bypass the `ActionTemplate`/`_resolve_standard_action`
chain because treatment carries its own check/cost/reduction logic. They are
resolved by the **custom-action-resolver registry** in
`world.scenes.action_services` (`CUSTOM_ACTION_RESOLVERS`), registered for the
action key `"treat_condition"`. On ACCEPT the dispatcher checks the registry
before the standard path; the resolver calls `perform_treatment` plus
`create_interaction` and returns `None` (no `PendingActionResolution` is handed
back to the SCENE_ADAPTIVE pipeline).

The web execution path re-validates the chosen candidate pair server-side via
`get_treatment_candidates`, so a client cannot fabricate a treatment/effect
pair that evades scene, engagement, or bond gating. `get_treatment_candidates` keeps a pair
only when it passes `_treatment_preflight`, the one gate sequence `perform_treatment` also
runs (type, parent, bond, scene, engagement, duplicate), so no offer is made that the accept
step would refuse. A pair that is not a candidate is refused with the reason
`treatment_refusal(...)` reads from the same gates: the exception's own `user_message` (for
example `TreatmentParentMismatch`), returned as the response's `detail`. The general "not
available" line is only for a pair no gate refuses, such as an effect that is not the
patient's or is already settled. A `TreatmentError` raised when the patient accepts answers
400 `detail` (telnet: the command's own error) and the offer stays pending (#5363).

See ADR-0048 for the rationale behind the custom-action-resolver registry.

### When the treated condition goes away (#4475)

A treat request points at the `ConditionInstance` it offered to treat, and play deletes
instances (healing to nothing, expiry, decay, waking, a successful removal check, a
bulk clear, combat upkeep). The FK is `SET_NULL`, and the request snapshots
`target_condition_template` and `target_condition_name` the first time it is saved
with an instance, so the scene's treatment history still says what was treated.
`ConditionInstance.delete()` calls
`world.scenes.action_services.settle_treatment_requests_for_condition` first, so every
removal path is covered: a request still `PENDING` or `ACCEPTED` becomes `EXPIRED`
(the wound is gone, nothing left to treat), a `RESOLVED` one keeps its status, and any
request without a snapshot (written by the previous release during a deploy) gets one.
Queryset `.delete()` and parent cascades skip the override; they still pass (SET_NULL)
but leave an open request unsettled. `SceneActionRequest.treatment` stays PROTECT
(staff-authored template); `thread_used` (threads are retired with `retired_at`, never
deleted) and `target_pending_alteration` (status-driven, never deleted by play) stay
PROTECT.

---

## Design Principles

- **Everything is math**: No binary immunity. Intensity - Resistance = Net Value. A
  character a condition never lands on (#5381) is still math: her build rate for it totals
  -100 or lower, so every gain comes to 0, and a card worth +50 on the same condition
  brings the gains back at half. No flag on the character or the condition says "immune".
- **Bidirectional modifiers**: Conditions can be good or bad depending on context.
- **Abstract base effects**: `ConditionOrStageEffect` uses mutually exclusive FKs for condition-level vs stage-specific effects.
- **Batch queries**: Views aggregate effects in 3 queries instead of N per condition type.

## Concealment: presence is always announced (#1225, #3288, #5534) [BUILT & WIRED]

A category with `conceals_from_perception` hides *who*, never *that* (ADR-0228, ADR-5534).

- **The marker.** `has_unseen_presence(room, viewer)` is True while the room holds someone
  the viewer cannot perceive (`concealed_from`): never the viewer himself, never a hider who
  let the viewer see him. A viewer of `None` has detected nobody. It is the one source for the web room panel, the scene badge, the
  scene page and the telnet room text, and it never says who. It reads each occupant's cached
  condition rows (one query for the room the first time).
- **Every change pushes.** Every path that applies, removes, suppresses, restores, decays or
  expires a concealing condition calls `_refresh_room_if_concealing`, which drops the
  target's cached rows and re-sends `room_state` to the room. (It replaced #1225's
  `SceneUnseenObserver` rows, which were written once where concealment began.)
- **Every arrival announces.** The `Character` move hooks announce a concealed arrival with
  the nameless line and keep a concealed departure silent, for every concealment, not only
  sneaking; see [stealth.md](stealth.md).
- **Who can see through it.** `detected_by` on each active concealing instance. Its one
  writer is `reveal_concealment_to(target, sheets)`: Search's `register_detection` and a
  hider's own `reveal_to` (letting allies see them) both use it, and every reader
  (`passes_concealment_check`, `can_perceive`, `concealed_from`) honours it unchanged. The
  list belongs to the instance, so a concealment that ends takes it with it.
- **No session is no exception.** A concealed character with no session (an NPC) is left out
  of `room_state.objects` and of the telnet "You see:" line too.

**What concealment hides, verb by verb.** `can_perceive(actor, target)` is co-location plus
`passes_concealment_check`: the actor must have detected every concealing instance on the target.

- The room contents payload and the telnet "You see:" list leave a concealed, undetected
  character out entirely (name, id and avatar).
- A typed-name search does too (`ObjectParent.get_search_result`), so every verb that resolves a
  name answers "Could not find", the same as for an unknown name, never a numbered list naming
  the hider. Looking at them by name gives that answer too. Global and `#dbref` searches,
  searches for rooms or things, and searches by staff or a GM acting as one are not filtered.
- A successful Search re-sends `room_state` to the detecting character, so the target appears at
  once.
- The global directories (`where`, `who`) use `is_concealed`, with no per-observer detection: a
  concealed character never appears, whoever asks.

[ADR-0083](../adr/0083-concealment-ooc-observer-transparency.md) covers the separate guarantee that
nobody observes a scene without the others knowing someone is there.

## Behavior-altering categories

`ConditionCategory.alters_behavior` marks conditions that change how a character
*behaves* (compulsion, charm, fear, rage) rather than only their capabilities or
stats. It is the consent signal read by `CharacterSheet.in_control` and by the cast's
condition hold: a cast that lands one on another player character holds it until she
answers (`world/conditions/consent.py`, ADR-5347-C), and the cast itself never waits. The canonical seeded behavior-altering category is
`Control` (`alters_behavior=True`), and the `Berserk` condition created by the fury
system belongs to it.

## Losing control: vulnerabilities, triggers and compulsions (#4802, ADR-4802) [BUILT & WIRED]

Involuntary control loss is one mechanism with authored rows, replacing the moon-only
Berserk of ADR-0183. Everything below is a `ConditionTemplate`-hung model in
`world/conditions/models.py`; every number is a column staff edit in admin.

- **Vulnerability.** An ordinary condition a character carries (Lycan blood, a curse).
  Triggers hang off it. A character without it never rolls its triggers.
- **`ControlLossTrigger`** (FK `vulnerability`; `fires_on` is `ControlLossFiresOn`:
  `MOON_PULL`, `WOUND_THRESHOLD`, `CONDITION_STAGE`). Shared fields: `check_type`,
  `base_difficulty`, `relief_per_level_tenths`. Moon-only fields: `min_moon_pull`,
  `difficulty_per_pull_tenths`, `relief_gift`, `relief_per_thread_level_tenths`, `relief_cap_tenths`,
  `exempt_from_level`, `impaired_willpower_drop` (the impaired threshold: condition-driven
  willpower at or below minus this value rolls even past the exempt level). Wound:
  `health_below_percent`.
  Stage: `stage` (must belong to the vulnerability). A CheckConstraint per kind enforces
  which columns each kind takes.
- **`ControlLossBand`** (FK trigger and `CheckOutcome`, unique together): what a roll outcome
  does: `intensity` and `control_change` on the engagement, `applies` (a condition, usually
  Berserk) at `severity` for `duration_rounds`, and `forces_form` (moon triggers only). A
  better outcome may never give a lower `control_change` or a higher `severity` or
  `duration_rounds` (`control_loss_bands.py`, the same monotonic rule `validate_surge_bands`
  uses; model `clean()` and the admin formsets both call it). `intensity` is exempt from
  that order: losing control trades control for power, so a worse roll may raise it. The
  trade has two rules of its own, checked band by band in the same validator (ruled
  2026-11-01, #4887): a successful band (success level above 0) may not lower Control
  (it cannot lower Intensity either, since `intensity` only adds), and a failed band
  (below 0) may not add more Intensity than the Control it takes away. A level-0 band is
  neither. The refusal names the band, for example "'Failure' is a failure, so it cannot
  add more Intensity than the Control it takes away (it has Intensity +5, Control -4).",
  and the admin inline shows it above the bands. The Required content row
  `control-loss-band-trade` lists any stored band that breaks either rule (a row authored
  before the rule, a fixture or shell edit), since that trigger's next admin save is
  refused until the band is fixed.
- **Engine** (`world/conditions/control_loss.py`): `fire_control_loss_triggers(character,
  fires_on, *, moon_pull=0, stage=None)` rolls `perform_check_with_modifiers` (so authored
  condition and equipment modifiers count) and applies the band. Callers: the moon sweep
  (`world.species.moon_sensitivity.reconcile_moon_pull`, with `moon_pull=`),
  `fire_wound_triggers(character, *, health_before, health_after, max_health)` from the
  damage service (fires on each downward crossing of the threshold within one hit; a
  killing hit and a character who cannot act (`can_act`) roll nothing; a hit into the
  knockout band rolls its triggers in `Blow.settled`, after the knockout check, so a
  character that hit knocks out rolls nothing and one who stays standing rolls), and
  `fire_stage_triggers(instance)` (with `stage=`) from
  `world.conditions.services._fire_stage_entry_triggers`, the one call every stage-entry
  path makes: the severity advance, the round tick (which drops the cached active list as
  each expired instance is deleted, so a condition that ran out this tick never counts) and
  the flow-driven
  `advance_condition_stage`. Only player characters roll, and a character already under a
  compulsion rolls no trigger of any kind (ruled 2026-10-31). Whenever a band applies a
  condition or moves intensity or control, the character and the room are told, by persona
  name (`display_name_of`). The line reads cause, roll, onset, every part from rows: the
  cause from `fires_on` and its kind's column ("Garrick falls below 50% health.", "Hollow
  curse reaches the Hollowing.", "The moon pulls at Wynn."), the roll as "<check> vs
  <difficulty>: <outcome>.", and the band's onset ("Garrick loses control: Berserk,
  severity 3, for 3 rounds · Control -6 · Intensity +4."; a zero or unset part is left
  out). Inside a combat round (the character's encounter is
  `RESOLVING`: a wound from a swing, a stage reached by the round tick) the line is one of
  the round's narration rows (`broadcast_action_outcome`), so it persists in the scene log.
  Round resolution wraps each fighter's slot in `trigger_lines_after_action`, which holds
  the rows a slot's damage sets off until the slot's own lines are out, so a wound
  trigger follows the hit that caused it on every damage path. Outside a round it goes
  out as plain text once the transaction commits.
- **`Compulsion`** (one-to-one with a `ConditionTemplate` whose category is
  `alters_behavior`; `clean()` rejects any other): `wants` (`CompulsionWant`: `ATTACK_OPPONENT`, and
  `WORK_RESONANCE` since #5347), `check_type` (the roll to go against it; distinct from
  `ConditionTemplate.resist_check_type`, which resists the condition being applied),
  `base_difficulty`, `difficulty_per_severity_tenths`, and, since #5347, `resonance` (nullable FK: the resonance a
  `WORK_RESONANCE` Compulsion presses; blank reads it from her corruption, so a monster or Mage Scar sets it).
  - **`CompulsionForbiddenAction`**: FLEE, PARLEY, LEAVE or REVERT_FORM, each with an
    `extra_difficulty_tenths`. Unique per compulsion and action.
  - **`CompulsionResistBand`**: per `CheckOutcome`, a `result` (`CompulsionResult`:
    `ACTS_FREELY`, `ACTS_STRAINED`, `COMPULSION_ACTS`), an `action_penalty` (tenths of a rank
    at the character's own level, #6099) and a `control_change`, validated monotonic by `validate_compulsion_bands`. What a Break Free roll's outcome does to
    the condition itself (its Break Free result and the share of her burn reach a failed resist forces)
    lives on the condition's own `ConditionStruggleBand` rows, below; #5347 moved those columns off this
    band. The penalty bites
    only an action that rolls: taking cover and using an item have no roll, so a strained
    cover or item use costs nothing (ruled 2026-10-31).
  - `retry_wait_minutes`: how long a character who failed to change back outside a fight
    waits before trying again (`ConditionInstance.compulsion_retry_after` holds the time).
    In a fight the wait is the rest of the round (`CombatParticipant.compulsion_attempt_round`).
  - Readers: `active_compulsion(character)` (the most severe attack Compulsion when several apply; since #5347 it
    reads only `ATTACK_OPPONENT` rows, so a resonance Compulsion never takes the round lock's charge),
    `active_resonance_compulsion(character)` (the twin for `WORK_RESONANCE` rows, read by a cast),
    `active_compulsions_for(characters)` (the same for many, one compulsion query),
    `forbidden_rows_for(compulsions)`, `has_compulsion`, `compulsion_difficulty`,
    `compulsion_summary_for` (the payload the declare screen shows). Resolution lives in `world/combat/compulsion.py`
    (see `docs/roadmap/combat.md` and [combat.md](combat.md#losing-control)).
- **Nothing is refused.** Any action stays declarable; anything other than what the
  compulsion wants rolls the resist check at the round lock. `reject_leave_if_berserk` and the
  revert refusal for a compulsion are gone: leaving and changing back roll
  (`resist_compulsion_now`). A failed roll cannot be retried at once: in a fight the next
  try is next round, outside one it waits `retry_wait_minutes`, and a try inside the wait
  rolls nothing and says when to try again. Charmed and Calm (`alters_behavior`, no compulsion) revert
  freely, and so does a character in a compulsion-forced self once the compulsion has
  ended. A `TALKED_DOWN` self Audere brought out holds her until an ally rallies her or she
  breaks free (#4887; see `docs/systems/forms.md`).
- **Seeded content.** `world/conditions/berserk_content.py` seeds Berserk's compulsion
  (wants an attack; forbids flee, parley, leave and revert) and the "Resist compulsion"
  check type. Migration `0348_control_loss_content` carries the moon's old constants into
  one moon trigger row with its bands, creates Lycan blood (blank description) only where the
  lycan grant has no drawback condition, and applies it to existing moon-bound characters.
  Required content probes `berserk-compulsion` and `moon-control-loss-trigger` list a gap;
  the moon probe also lists every holder of the lycan grant's `drawback_distinction` who
  carries no live (unsuppressed, unresolved) instance of its `drawback_condition` (the
  condition the trigger hangs on).

## Self-shakeable categories (#4732)

`ConditionCategory.self_shakeable` (default False) marks conditions the character may shake
off herself with `breakfree` (and an ally may help with `rally`) without them altering her
behaviour. Resonance Conflict is the first. It is deliberately not `alters_behavior`, which
drives `in_control`, consent and form revert. `breakable_condition_filter()` in
`world/conditions/services.py` is `alters_behavior OR self_shakeable` and is used by
`BreakFreeAction`, `RallyAction` and `process_break_free_tick`; a study that tells a bearer of a
hold it found (`study/tell`, #5423) stays on `alters_behavior`. Conditions still need a `break_free_mode` other than NONE.

## Break Free rolls reach vow perks (#5353, #5354)

**The word.** People read "Break Free" for a character fighting off a condition that has a hold
on them: the roll, its meter and a condition's own rows for it. Until 2026-12-06 the word was
"struggle", which now names only a kind of personality quirk (`docs/systems/quirks.md`). The
code names were left as they are (`ConditionStruggleBand`, `struggle_outcomes.py`,
`struggle_situation`, `struggle_bands`), and every string a player or a staff member reads is
built from `BREAK_FREE_WORDS` in `world/conditions/constants.py`, so another rename changes that
one line. The model's own Meta names are built from it too ("Condition Break Free Band", which an
admin history line and a delete confirmation show; migration 0134). Changing a model's Meta name
writes an `AlterModelOptions` migration, which ADR-5415 does not remove, so another rename also
needs `arx manage makemigrations`; that migration runs no SQL.

The Break Free rolls are Break Free itself (`attempt_break_free`), a friend's Rally (`RallyAction`), the
resist as a condition is laid (`_application_lands_percent`), a pact's resist
(`world.pacts.services._resist_rise`), feeding restraint
(`world.magic.services.feeding._restraint_overrun_percent`) and a Compulsion's resist in a fight
(`world.combat.compulsion`, and the second roll a steadying Rally gives). Each rolls through
`perform_check_with_modifiers` with `struggle_situation(character, target=...)`, the roller's own
sheet as holder and subject and her live round as the resolution, so a vow's check-bonus perk
reaches them as it reaches an attack, and her conditions, gear and rollmods reach Rally and
restraint, which used to roll bare `perform_check`. With no perk and no modifier every roll is
unchanged. Proved by `src/integration_tests/test_struggle_roll_perk_journeys.py`.

## Severity is the Break Free meter (#5353, ADR-5347-E)

A condition's own severity is how hard it grips her. Break Free results, a Rally and treatment
move it down by amounts staff author; a worsening Break Free result or a worsening source moves
it up; at zero she is free (`decay_condition_severity` resolves the instance). The web condition
card draws it as a bar (`ConditionInstanceSerializer.severity_scale`: the condition's highest
stage threshold, or its severity when higher; `SeverityMeter` in
`frontend/src/combat/modals/ConditionDetailModal.tsx`), and telnet states it after each
attempt ("Honeyed Words holds you at severity 2."). Existing severities and thresholds are not
rescaled.

- **Break Free difficulty climbs with severity.** `break_free_difficulty(instance, check_type)`
  is `break_free_difficulty_tenths` plus `break_free_tenths_per_severity` x severity (default 0)
  in tenths of a level, plus the caster's opposition. Rally reads the same difficulty.
- **What a result does.** `break_free_effect(instance, outcome, level)` reads the condition's own
  Break Free row for the outcome first (`ConditionStruggleBand`, one row per `(condition, outcome)`,
  authored in the "Break free outcomes" inline on the condition's admin page; #5347): a non-blank
  `break_free_result` (with `break_free_severity`) decides. Its `forced_burn_percent` is the share of her
  burn reach a failed resist forces into a cast, read for a resonance Compulsion on the condition and for
  a corrupting place condition at its second stage (`docs/systems/magic.md`). A place condition with no
  row follows its own rule (`struggle_outcomes.default_place_break_free`: one level toward relief only on
  a Critical Success, an ordinary success holds, a Critical Failure worsens), never the general rows.
  Every other condition falls back to the `BreakFreeOutcomeAward` row for the outcome (`result`:
  `BreakFreeOutcome` Free, Eases, Holds, Worsens; `severity_amount`).
- **Graded resists.** The resist as a condition is laid reads `ApplicationResistAward`
  (`lands_percent`: 0 blocks it, 100 lands it in full, a share between lands it at that share
  of its severity, rounded up). Feeding restraint reads `FeedingRestraintAward`
  (`overrun_percent`, in `docs/systems/magic.md`).
- **Default rows.** `world.conditions.struggle_outcomes` holds the old tables as defaults keyed
  by success level (`default_break_free`, `default_rally`, `default_application_resist`,
  `default_feeding_restraint`). `ensure_struggle_outcome_rows` writes them for every outcome
  (the `struggle_outcomes` config prerequisite), and a read that finds its outcome's row missing
  writes that default first, so a fresh database plays as before.

## One Rally, in a scene or a fight (#5353, #5354, ADR-5347-D)

`rally` (`actions.definitions.conditions.RallyAction`) is the one Rally action, reached by
telnet `rally <name>` and `combat rally <ally>[=<resonance>]` and by the fight's web client. Its
one roll is `world.conditions.rally.rally_check(ally)`: against the worst hold on her
(`rally_target_instance`), that hold's Break Free check at its Break Free difficulty; with no
hold, in a fight only, the RALLIED surge tuning's check at Normal for the scene's level. Its outcome
reads one `RallyOutcomeAward` row: `lands` (records `rallied`, #4887), `break_free_bonus` (her
next Break Free, `pending_rally_bonus`), `breaks_free_now` (she rolls Break Free at once with the
bonus), `severity_ease` (plus `MovementConfig.rally_ease_per_depth` per point of the rallier's
relationship depth with her), and in a fight `inspires`, `grants_free_dig_deeps` and
`restores_summon_morale`; the surge and the named resonance's kindling are unchanged. In a fight
the Rally is declared on the helper's social action (`CombatRoundAction.rally_target`, #3771),
rolled at resolution (`world.combat.services.declarations.rally._resolve_rally`); outside a fight
it rolls at once. Its one limit is the turn-aware Rally try below
(`ConditionInstance.last_rally_attempt_at`): one a scene round, else once a minute per condition. Against a
place condition the roll is the place's resist check at the place's difficulty. One Rally eases
every hold on her (`rally_target_instances`, worst first; owner ruling 2026-11-30), each by its own
rule: a place condition one level toward Fortified when the row lands (`rally._ease_place_hold`), any
other by the Rally row (`rally._ease_hold`); the one roll is against the worst hold, never below the
hardest place she carries. The helper reads one line (`apply_rally_to_holds`): the sentence a Rally
always used when one hold changed, else "Your Rally succeeds." and one sentence per hold; the bearer
is told once what eased among her place conditions. A Rally on a compelled ally steadies her too
(combat docs, Steadying).
## Break Free and Rally (#2706, #3771) [BUILT & WIRED]

- **Break Free.** `attempt_break_free` (which takes the name the refusal reason prints, `action_name`,
  "Break Free" unless Calm calls it) refuses a second try with the shared "That cannot be done now." and a reason
  (`attempt_refusal`): "Break Free is still on cooldown for <N> seconds." outside turns, "Break Free has
  already been tried this turn." inside a fight or scene round, which has no clock). The limit is one try a turn inside a fight or scene round, else one every
  `FREEFORM_RESIST_COOLDOWN_SECONDS` (`resist_attempt_spent`, `stamp_resist_attempt`,
  `last_resist_attempt_at`). The combat tick (`in_combat_tick=True`) has no limit.
- **Rally is limited apart.** `rally_attempt_spent` and `stamp_rally_attempt` use
  `ConditionInstance.last_rally_attempt_at`, so a Rally and the bearer's Break Free never block each
  other. In a scene round the limit is one Rally a round for each helper, kept as an `is_rally`
  declaration that costs no action. A refused second Rally reads the same refusal ("Rally is still on cooldown for <N> seconds." or "Rally has already been tried this turn.").
- **A fight takes the Rally over.** When a fight is on for the helper or the target, `RallyAction`
  declares the combat Rally instead, whatever the target carries, and ignores `condition_id`. A
  helper outside the fight joins it first (`join_and_declare_rally`); a refused join or declaration
  changes nothing. The persona menu's `rally` item then lists no condition (`rally_fight_contexts` is
  the one test both read), and the web sends the Rally without asking.
- **Aiming a Rally.** `RallyAction` (key `rally`) takes the character (telnet) or a persona id (web),
  and an optional `condition_id`, which picks the hold whose check the Rally rolls; otherwise it rolls
  against the worst. Either way it eases every hold (#5347). Outside a fight it is refused only when
  every hold has had its try, and it stamps them all. The persona menu offers a `rally` item listing the
  target's visible, breakable, known conditions (`PersonaMenuCondition`).
- **Place conditions** (`is_place_condition`, `place_test_for`; `docs/systems/magic.md` "Abyssal places
  and room charge"). Break Free rolls the place's resist and reads the same Break Free rows
  (`_place_break_free_result`), a landed Rally moves the bearer one level toward Fortified, and any
  treatment that would reduce severity moves one level at no less than the place's difficulty and tells
  helper and patient what eased. The Break Free and Rally times survive the bearer leaving and returning
  within a scene (`SceneConditionStage`).
- **Shaken off for the scene (#5347).** Breaking free of a Compulsion (Break Free, or a Rally that frees
  her) writes a Fortified `SceneConditionStage` row (`remember_shaken_off`), the same record a place
  condition's Fortified uses; corruption does not lay that Compulsion again while the scene runs.
- **Calm (#5614).** Calm lowers a condition someone wants to come down from: a berserk rage, a taunt,
  a declared feeling. Which conditions it reaches is authored: a `RemoveConditionOnCheckConfig` row on
  the `ActionEnhancement` whose `base_action_key` is `CALM_ACTION_KEY` (`restore_sense`).
  - *Another character calms her* (`RestoreSenseAction`, `calm <name>`, consent first).
    `handle_remove_condition_on_check` rolls the row's check and then asks `ease_by_band(instance,
    outcome, success_level)`: when the condition owns a `ConditionStruggleBand` row for that outcome,
    the row decides (Eases with a severity, Free, Fails, Worsens), so staff say how many levels each
    result takes off. With no band for the outcome a success removes the whole condition, as before
    (Berserk is unchanged).
  - *She calms herself* (`CalmSelfAction`, key `calm_self`, name "Calm"; telnet `calm` with no name;
    the Calm button on her conditions panel). It is a `BreakFreeAction` subclass and reuses
    `attempt_break_free(..., action_name="Calm")`: she rolls the condition's own
    `break_free_check_type` (Composure for a feeling), one try a minute or a turn, and the result comes
    from the same `ConditionStruggleBand` rows, else the general `BreakFreeOutcomeAward` rows.
    `calmable_on(actor)` lists what it reaches: conditions on Calm's removal list that she is aware of,
    with a `break_free_mode` other than NONE and a check, deepest first. Its lines are "You are calm
    again.", "You calm down a little.", "You do not calm down." and "Your feeling got deeper."; with
    nothing to calm, or a try spent, it reads the shared "That cannot be done now." (with the cooldown
    reason for a spent try).
  - Break Free does not offer a condition Calm reaches for a feeling: `can_break_free` is false and
    `can_calm` true on that row, so her panel shows one button.
- **Web.** `ConditionInstanceSerializer` carries `can_break_free`, `can_calm`, `is_feeling`,
  `feeling_reason` (her own list only: a feeling's row reads "Depth <n> of <cap>" and her reason) and
  `condition_name`;
  `OwnConditionsPanel` ("Conditions") and the combat turn show a Break Free button through
  `ConditionRow`, and `RallyDialog` opens from the persona menu (the out-of-fight Rally). A compelled
  fighter's Compulsion card names the check and carries no button of its own, so she sees one Break Free
  per condition (#5347).
- **Casting penalties.** `place_cast_scope(caster_id, affinity_id, exempt_condition_ids)` is the only
  context in which a place condition's `ConditionCheckModifier` rows count: on the bearer's own cast
  of the pairing's source affinity. Every other condition counts on every roll.
- **Condition sums outside the aggregator.** `tapered_condition_total(contributions)` sums condition
  lines through the check lane's taper, as `collect_check_modifiers(...).extra_modifiers_total`
  does; `place_condition_penalty` uses it.

## A condition that deals damage when applied (#3771) [BUILT & WIRED]

`deal_condition_harm(*, payload, damage_type)` is a flow service function (registered in
`world/apps.py`). Staff give an Until Used `ConditionTemplate` a `CONDITION_APPLIED` trigger,
filtered to `target == self` and `instance.condition.name`, whose flow calls it with
`{"payload": "@payload", "damage_type": "<damage type name>"}`. It reads the applied instance's
severity, spends the instance first, then deals that much damage through
`mechanics.effect_handlers.apply_resolved_damage(..., lethal=False)`: health stops at 1 and nobody
dies. An unknown damage type name deals nothing and is logged. Charged places harm this way
(`docs/systems/magic.md` "Abyssal places and room charge").

## Unaware conditions are hidden from their bearer (#3771) [BUILT & WIRED]

A `ConditionInstance` with `is_aware=False` is left out of these reads when its bearer is the one reading: the
`CharacterConditionsViewSet` list, summary and own `observed` read, `ConditionInstanceViewSet`, the
bearer's `look` at themselves, their own combat participant row and round summary, the combat outcome
detail rows, and the persona menu's Rally list. Staff and the encounter's GM still see it in combat.

---

## Intoxication (#2852, ADR-0184)

`intoxication_service.imbibe` is the one drink seam, fired by the `INTOXICATE` consequence effect.
Food, drink and drug items use it, and drugs are further staged conditions on the same seam
(`condition_template`).

- Each dose applies the condition or raises its severity. Alcohol is `Intoxicated`, staged Tipsy,
  Drunk, Sodden and Blackout, and it wears off on the in-character clock.
- Once severity reaches the Blackout threshold, each further dose rolls physical endurance. The
  difficulty rises with each point past the threshold. A failure drops the drinker Unconscious and
  lays Hungover. A missing check type keeps the drinker up.
- An intoxicant whose ladder never reaches that threshold can never drop anyone.
- A dose names the giver as its source only when the intoxicant can end in death (#5664).
- Hungover carries a willpower penalty, which the loss-of-control impairment checks read.

`intoxication_content.ensure_intoxication_content` seeds the rows.

## Designated conditions (#4739) [BUILT & WIRED]

Conditions the code has to find are designated on a config singleton by a nullable
`ForeignKey(PROTECT, related_name="+")`, never matched by name, so renaming the
template in admin changes nothing. Each has a lookup and a Required content row that
lists it while unset. No migration sets any of them; staff do. An unset designation
means the mechanic does nothing (no crash, no fallback to a name). Guard on `None` before
filtering a nullable column by a lookup (`filter(x_id=None)` is `IS NULL` and matches every
unset row); an `__in` list drops `None` safely. Seeds and test factories point an unset
designation at the row they just made and never overwrite one staff set; the names they make
rows under are `*_SEED_TEMPLATE_NAME` constants that game code never imports.

| Condition | Field | Lookup |
|---|---|---|
| Soulfray | `SoulfrayConfig.condition` (#4122) | `world.magic.services.soulfray.soulfray_condition_id()` |
| Audere | `AudereThreshold.audere_condition` | `world.magic.audere.audere_condition_id()` (eligibility, offer, `end_audere`, `_character_is_in_audere`, `active_ceremony`, encounter cleanup, participant `audere_state`) |
| Audere Majora | `AudereThreshold.audere_majora_condition` | `world.magic.audere.audere_majora_condition_id()` (crossing, `end_audere_majora`, mid-crossing check, check-level bonus) |
| Berserk | `FuryConfig.berserk_condition` | `world.magic.services.fury.get_berserk_template()` / `berserk_condition_id()` (fury, moon control, `is_berserk`, combat status line) |
| Bleeding Out | `VitalsConsequenceConfig.bleed_out_condition` | `world.vitals.peril_designations.bleed_out_condition_id()` (dying status, death tier, `advance_bleed_out`, `acute_peril_condition_ids()`, ally-peril surge) |
| Plummeting | `VitalsConsequenceConfig.plummeting_condition` | `world.vitals.peril_designations.plummeting_condition_id()` / `plummeting_template()` (plummet begin/advance/end, scene-round danger) |
| Surrounded | `VitalsConsequenceConfig.surrounded_condition` | `world.vitals.peril_designations.surrounded_condition_id()` / `surrounded_template()` (battle entry, RESCUE, escalation, `advance_surrounded`) |

`acute_peril_hand_off_condition_ids()` (`conditions/services.py`, Bleeding Out + Plummeting)
and `acute_peril_condition_ids()` (`vitals/peril_resolution.py`, Bleeding Out) replace the
old `*_names()` lists with the same membership. `_advance_staged_peril_condition(sheet,
condition_id, terminal_resolver)` takes the designated id. Seed helpers:
`designate_unset_peril_conditions(...)` (vitals), `ensure_audere_designations` /
`designate_audere_conditions` (magic test factories), and the Berserk seed / factory, which
make `FuryConfig` pk=1 when absent.
| Inspired (Rally success) | `SocialManeuverConfig.rally_success_condition` | `world.combat.services.encounter.config.get_social_maneuver_config()` |
| Taunted (a landed Taunt, #5328) | `SocialManeuverConfig.taunt_success_condition` | `world.combat.services.declarations.taunt.apply_taunted()` (scene resolver, fight Taunt, an NPC's authored taunt) |

Taunted lands at once, so the configuration refuses a condition whose category alters
behaviour or is not self-shakeable, one that cannot be broken free of, and one with a stage
that feeds intensity (`SocialManeuverConfig.clean`, and `ConditionStage.clean` for a stage added
later). It reaches Break Free and Rally by those same category and break-free fields, and Calm
through an authored `RemoveConditionOnCheckConfig` row on Calm's `restore_sense` enhancement
(`ensure_calm_removal`, the Berserk pattern; staff add one for the Taunted they author, and the
handler rolls only when the target holds the condition). Intimidate's own condition is a
separate staff-authored `APPLY_CONDITION` effect on its Success consequence.

## Admin

All models registered with comprehensive admin interfaces:

- `ConditionTemplateAdmin` - `sight_text` sits in the Player Descriptions section, and the form refuses braces that cannot be filled (#5403); a sight is authored as a capability effect inline (#5423). The category admin carries `revealed_by`. The inlines are the compulsion, the stages, the seven effect tables (stat modifiers, capability effects, check modifiers, resistance modifiers, damage dealt modifiers, damage over time, resonance effects), the Break Free outcomes and the two interaction tables. The admin lists its fields by hand, so a new editable `ConditionTemplate` field also needs a place in `fieldsets` (`conditions/tests/test_admin_fields.py` fails without one)
- **An effect row has one owner, and each page enters only its own** (#5555). A row in an effect table belongs to a condition or to one stage (`ConditionOrStageEffect`'s `exactly_one_target` check). The Condition template page holds the rows that apply at every stage and has no "Stage" box (`ConditionEffectInline`). A stage's own rows are entered on the Condition stage page (`for_stage(...)` builds the same table with the stage as its parent), reached by the change link on each row of the stages table; the template page lists them read-only under "Effects of each stage". Both pages use `EffectRowsFormSet`, which names a doubled row, because neither Django nor `OneRowPerFormSet` reads the tables' partial unique rules. `conditions/tests/test_admin_effect_rows.py` fails for an effect table that is missing from either page or offers the other owner. Reviewer: `tools/agents/inline-parent-constraint-reviewer.md`
- **A stored value that is no longer a choice** is shown by `ConditionTemplateAdminForm` as "Choose one. This row holds '<value>'..." and the save is refused until a choice is made (#5555). Before, the select box showed its first option and a save stored it
- `ConditionStageAdmin` - Stage management with autocomplete, and the seven effect tables for that stage's own rows
- `ConditionInstanceAdmin` - Runtime debugging with state/timing/source fieldsets
- Lookup table admins for categories, capabilities, check types, damage types
- Standalone interaction admins for damage and condition interactions

---

## Dynamic Thumbnails (#2196)

`ConditionTemplate`, `ConditionStage`, and `AlternateSelf` each have an optional
`thumbnail` FK to `Media` (renamed from `PlayerMedia`, #2408). When set, the thumbnail overrides the persona's
default in all serialization surfaces (room state, combat, character sheet).

Resolution is handled by `world.conditions.thumbnail_services.resolve_thumbnail()`,
which checks in priority order:
1. Active condition's stage thumbnail (highest `display_priority` visible condition)
2. Active condition's template thumbnail
3. Active alternate self's thumbnail, on the face the character presents now only (#4889: a
   hidden mask of the same character must not read the same picture)
4. Persona's `thumbnail` FK (skipped for a PRIMARY face while an alternate self is worn or a
   kit disguise lies over it: its own picture is the real one)
5. `ObjectDisplayData.thumbnail` fallback, skipped for a face that hides the real one: a
   non-PRIMARY persona, any persona while an alternate self is worn, or a PRIMARY face under a
   kit disguise (#5403)
6. `fallback_media` (e.g. `CombatOpponent.portrait` for persona-less NPCs)
7. `placeholder_portrait_url()` for a face that hides the real one and found no image above:
   staff's `FacePlaceholderConfig.placeholder`, else the built-in grey silhouette, the frontend's public
   file `placeholder-portrait.svg` at `BUILTIN_FACE_PLACEHOLDER_URL` (#4889; `web/urls.py` sends
   that root path to `/static/dist/` in the Django-served build)

Rows that read a persona's portrait from its text copy (poses, combat and battle lists, the
persona list) use `persona_face_url`, which ends in the same placeholder for a non-PRIMARY face.
A PRIMARY face that is presented while an alternate self is worn (a player character's too, not
only a story NPC's) shows that self's picture when the self is tied to no mask, else the
placeholder. A self tied to a mask lends its picture to that mask only. A PRIMARY face under a
kit disguise shows the placeholder too (#5403). A list that reads many faces joins
`form_state__active_fake_overlay` beside the worn alternate self, so a row costs no query.

Hidden conditions (`is_visible_to_others=False`) do not override the thumbnail
for non-privileged viewers — the same visibility gate as condition serialization.
