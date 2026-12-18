# Conditions glossary

**ConditionTemplate**:
The authored definition of a condition (e.g. Burning, Frozen) — its category, duration and stacking rules, progression flag, removal rules, and combat settings. The reusable blueprint from which active instances are created.
_Avoid_: status definition, effect type, buff/debuff (for the template)

**ConditionInstance**:
A single active condition on a target (character, object, or room), carrying runtime state: current stage, stacks, severity, remaining duration, source, and suppression. The materialized application of a `ConditionTemplate`.
_Avoid_: active status, applied effect, buff (for the runtime row)

**ConditionStage**:
One step in a progressive condition (`ConditionStage`), ordered within its template, with its own rounds-to-next, resist check/difficulty, and severity multiplier. A condition advances stage-by-stage as rounds elapse.
_Avoid_: phase, level, step

**self_shakeable**:
A boolean on `ConditionCategory`: the character may shake the category's conditions off herself with `breakfree` (and be helped by `rally`) without them altering her behaviour. Resonance Conflict's category sets it. Separate from `alters_behavior`, which drives `in_control`, consent and form revert. Read through `breakable_condition_filter()`.

**alters_behavior**:
A boolean flag on `ConditionCategory` marking conditions that change how a character BEHAVES (compulsion, charm, fear, rage) rather than only their capabilities or stats. It is the consent gate: a behavior-altering effect on another PC requires that PC's consent; pure capability/stat effects do not. Every behavior-altering condition a cast lands, whether a vow perk's, the technique's own or the caster's signature's, is a **Nudge** that takes its consent after the cast, and the cast never waits for it (#5347, ADR-5347-C). The canonical behavior-altering category is `Control`, seeded with `alters_behavior=True`, and the fury `Berserk` condition belongs to it. Distinct from `sets_allegiance` (below): `alters_behavior` is the PC-consent gate and is never read to derive an NPC's side; before #4091 a name match stood in for the allegiance read, which `sets_allegiance` replaced.
_Avoid_: is_mental, is_control, hostile (the flag is about behavior-change, not harm)

**sets_allegiance / Hold strength** (#4091, ADR-4091):
`ConditionTemplate.sets_allegiance` names which effective allegiance (ally of the
caster, turned, or neutral/calm) a condition puts its bearer on while it holds;
blank means no allegiance effect. Read by this field, never by the condition's
name, so renaming the row changes nothing. **Hold strength** is the derived
difficulty of breaking that hold by force: severity points
(`charm_strength_points`, severity times a tuning constant) plus the hold's own
caster's opposition (`caster_opposition`, #5093: her full check total, or her level's
baseline for a hold she put on herself), the same term `attempt_break_free` already uses. The bearer itself never rolls to shake an allegiance hold off
(`attempt_break_free` refuses outright); only a PC's settle action or a PC's
blow against the held NPC can end it, both reading hold strength to decide how
hard it is.
_Avoid_: charm strength (informal; "hold strength" is the canonical term since
the same mechanism also grades a turn or a calm, not only a charm), charm level

**Settle / Settle pool** (#4091, ADR-4091):
**Settle** is the one `ActionTemplate.settles_allegiance = True` social action
(key `settle`) anyone present may take against a held NPC to end an allegiance
hold on purpose, as an alternative to striking it or waiting it out.
**Settle pool** is `ConditionTemplate.settle_consequence_pool` (or a
`ConditionStage`'s own override, which replaces the template's pool at that
stage): the authored `ConsequencePool` graded across tiers that decides how the
NPC settles (stays fond, changed, wary, and so on). The same settle pool also
grades a successful break-under-harm roll; settling and breaking are two routes
into the same graded ending, never two separate result tables.
_Avoid_: resolve, pacify, calm down (informal narration; "settle" is the
specific action name)

**Settled round / Settle round effects** (#4120, ADR-4120):
A **settled round** is a `ROUNDS` condition whose round counter was converted, when combat
ended, into a real-time `expires_at` (`settle_round_effects`, paced by
`SettleConfig.settled_seconds_per_round`, with `last_settled_tick_at` marking its last tick). Its
harm then ticks through `apply_clamped_chronic_damage` and can never wound, down or kill. Not the
#4091 **Settle** action (`settles_allegiance`), which ends an allegiance hold on purpose: use
"settle round effects" for the conversion and "settle" alone only for the social action.
_Avoid_: freeze, convert-to-time (informal), AFK timer, fast-forward

**Until used / spent** (#4584):
A condition whose template has `default_duration_type = UNTIL_USED` ends when it is used, not
after a time. **Spending** is `spend_condition_use(instance)`: a full removal through the
shared teardown (CONDITION_REMOVED, stories hook, trigger-cache refresh), a no-op for an
instance already gone or a template that is not `UNTIL_USED`. What counts as a use: a nonzero
check term that fed a real roll (`spend_contributing_conditions`; previews and
`collect_check_modifiers` never spend), a reactive ward's successful fire (a fizzle is not a
use), a grace stopping a knockout, a seeded marker's flow having run.
_Avoid_: consumed, charges, expired (that is the time-based end)

**Held breath**:
A condition that lasts only while its bearer holds her breath (`ConditionTemplate.holds_breath`):
a smoke form, being underwater. Its rounds come from her breath check's outcome
(`BreathHoldConfig`, `BreathHoldDurationAward`); it ends when she takes a breath (`take_breath`,
telnet `breathe`) or a `breaks_held_breath` condition lands (a coughing fit); if it runs out on
its own, `breath_runs_out_condition` lands (Drowning) (#4741). A bearer whose level in the condition's
`breathed_with` capability (water breathing for being underwater) is above 0 rolls no breath check and
never has the runs-out condition laid (`breathes_it`, #5350, ADR-5350-B).
_Avoid_: breath meter, air supply (there is no separate pool; the rounds are the hold)

**conceals_from_perception**:
A boolean flag on `ConditionCategory` marking conditions that make the bearer imperceptible to others (invisibility, magical concealment, stealth). Aggregated by `is_concealed()`; `can_perceive()` composes it with per-observer detection state (`ConditionInstance.detected_by`) and co-location. Distinct from `grants_intangibility`: incorporeal is not the same as unseen. The OOC player-transparency guarantee this powers is a separate, unconditional mechanism (ADR-0083), not gated by this flag's detection contest.
_Avoid_: is_invisible, is_hidden, is_stealthed (the flag is about perceptibility, not any one source of it)

**DoT**:
Periodic damage dealt by a condition (`ConditionDamageOverTime`: damage type, base damage, scaling, tick timing). Acute DoT ticks per combat/scene round, on NPC opponents as well as PCs (an opponent's tick goes through `apply_damage_to_opponent`, #4572); long-term (chronic) DoT is flagged `is_long_term`, skipped by the per-round tick, and advanced instead by the daily chronic-effect batch with a non-lethal clamp. `tick_timing` defaults to `END_OF_ROUND` (the convention — shieldable by Succor, ticks in combat and scene rounds); `START_OF_ROUND` is a deliberate, guarded opt-in for unpreventable top-of-round damage that is intentionally un-shieldable and currently inert in non-combat scene rounds (#1762 — see `docs/systems/conditions.md`).
_Avoid_: damage tick, bleed, poison (for the general mechanism)

**Capability effect channel**:
The condition effect that adds to or subtracts from a target's capability level (`ConditionCapabilityEffect.level_tenths`: signed tenths of a level, the level floored at zero, plus `scales_with_severity` — honoured by all three value-aggregating readers as of #2708, ADR-0169). It governs what a character CAN do — movement, flight, casting — distinct from check or resistance modifiers.
_Avoid_: ability modifier, stat effect

**Agency oracle** (`get_effective_capability_value`; note `get_all_capability_values` is NOT part of it —
that bulk dict feeds the availability oracle's condition-source enumeration and deliberately excludes
technique grants):
The "can this character do X right now" answer — innate level + `CharacterModifier` contributions
(distinctions/species/equipment) + condition contributions + pull grants, floored at zero. It adds nothing
for a known technique (#5503, ADR-5503): a technique gives a capability only by being cast, through an
action the availability oracle offers or a cast's applied condition. Consumed by requirement/gate checks (`technique_performable`, mission `challenge_options_for_character`,
positioning/battle movement gates, predicates, vitals awareness). Distinct from the **availability oracle**
(`get_capability_sources_for_character`, `world.mechanics.services`), which enumerates every *source* of a
capability (including prerequisite-gated `TechniqueCapabilityGrant` rows) for "what could grant this."
**One-oracle merge (#2504), reversed by #5503:** the agency oracle once folded known-technique grants
(ADR-0144, superseded by ADR-5503). It no longer does. `TraitCapabilityDerivation` does not fold into it
either (availability-only, intentional).
**Capability magnitude curve (#2708, ADR-0169):** `get_effective_capability_value` keeps an optional
keyword-only `action_ctx: PullActionContext | None` param, unread since #5503 removed the technique term it
fed. The ambient power figure that curves each `TechniqueCapabilityGrant` is now the availability oracle's
preview (`_get_technique_sources`); `TRAIT`-kind threads stay dark there (no way to know which
trait, if any, is in play from a bare read). Full detail: `docs/systems/conditions.md`'s "Capability
magnitude curve" section.
_Avoid_: "the capability system" (there are two oracles, not one; name which)

**Check effect channel**:
The condition effect that modifies check rolls (`ConditionCheckModifier`: per-check-type modifier value, optionally scaling with severity), folded into a check's extra modifiers by the modifier seam. Since #3384 it also reaches an opposing entity with no `CharacterSheet` (an ephemeral `CombatOpponent`) via `opponent_condition_opposition`, folded into `level_opposition`.
_Avoid_: roll bonus, skill modifier

**Resist-check gate**:
The apply-time gate (`ConditionTemplate.resist_check_type` / `resist_difficulty_level`)
that lets a target roll to resist a condition being applied at all, distinct from
the damage-axis `ConditionResistanceModifier`. The target's own check (folded
through the existing check-modifier seam, so a permanent `ConditionCheckModifier`
from a species/gift/item can make resistance effectively total) beats the
difficulty to resist; `resist_check_type=None` (the default) means unconditional
application, unchanged from every pre-existing condition. Mirrors the removal-side
`cure_check_type` gate in shape.
_Avoid_: immunity flag, is_immune, saving throw

**Resistance effect channel**:
The condition effect that modifies damage resistance (`ConditionResistanceModifier`: per-damage-type modifier, null = all types). Resistance is math, not binary immunity — intensity minus resistance gives the net value. Distinct from the **Resist-check gate**, which resists condition *application* via a check, not damage via a flat modifier — both express "math, not boolean" but on different mechanisms.
_Avoid_: armor, immunity, soak

**TreatmentTemplate**:
The authored definition of a treatment — its name, applicable target condition or pending alteration kind, check type, costs (resonance, anima), whether it requires a bond thread, and optional backlash. The reusable blueprint used by `get_treatment_candidates` and `perform_treatment` when a PC treats another PC's condition or pending magical alteration.
_Avoid_: cure template, heal type

**Damage interaction**:
An authored `ConditionDamageInteraction` row that fires when a conditioned target takes a specific damage type — amplifying (`damage_modifier_percent` > 0), dampening (< 0), consuming (`removes_condition=True`), or transforming (`applies_condition` set) the condition. Wired into the combat damage path after all soak/resistance/armor (#2018). Narration fires only on transitions (removal/transform), not on every-hit modifiers — a pure damage modifier is silent math.
_Avoid_: elemental reaction, status effect combo (for the damage-axis interaction)

**capability level** (#5350, ADR-5350-B):
A capability is a level on the one check curve, counted in tenths of a level: `CapabilityType.innate_level_tenths` (10 is level 1, the unimpaired mortal), `ConditionCapabilityEffect.level_tenths` (-10 is one level down) and `LightingCapabilityEffect.level_tenths`. `get_effective_capability_level` adds them, plus the point sources (`CharacterModifier`, thread grants, a pull, the best carried item) read as a level, and floors at 0; `get_effective_capability_value` reads that level back as check points. Level 0 cannot be attempted and a level above 0 can; the check sets how hard it is. Blocking is emergent from magnitude, never a flag (ADR-0164 D2): an effect negative enough takes the level to 0. A level the CHECK rows do not reach is an error, and a level below 0 mirrors the one above 0 (ADR-5350-C). Replaces the **capability ladder** of ADR-0164 (0 blocked, 5 unimpaired mortal, uncapped above); the old `innate_baseline`, `ConditionCapabilityEffect.value` and `power_per_doubling` columns are unread and wait for their drop (ADR-5350-H).
_Avoid_: capability ladder (the retired scale), capability percentage, capability boolean (magnitude on the curve is the only mechanism)

**way of perceiving** (#5350):
A capability an `Application` marks `way_of_perceiving`: any source of it above level 0, after the room's lighting, satisfies `look` and shows the ordinary view, as sight does (`HasWayOfPerceiving`, `mechanics.services.perceiving_applications`). Distinct from the **perception** capability below.
_Avoid_: sense (as a code term), third eye

**awareness** (CapabilityType):
The foundational passive sense-gate every character has (`FoundationalCapability.AWARENESS`, `world/conditions/constants.py`) — required by ~all techniques, zeroed by Unconscious via a potent-block `ConditionCapabilityEffect`. Its `innate_level_tenths` is authored content, not a code constant: 10 (level 1, the unimpaired mortal) is the intended value, and a foundational capability with no row reads as that level — see `docs/systems/conditions.md`'s "Capability levels on the check curve" section. Distinct from **perception** (below): awareness is "can you sense anything at all," not "how well." See ADR-0143 for the canonical capability vocabulary this belongs to.
_Avoid_: using "awareness" and "perception" interchangeably — they are separate `CapabilityType` rows with different innate levels and different roles.

**perception** (CapabilityType):
The active, supernormal-sensing capability from the affordance matrix (`docs/architecture/capability-challenge-content.md`) — `innate_level_tenths=0` (granted by techniques/gifts, not innate), used for Application eligibility (e.g. Scout, Detect, Analyze, Spot) rather than as a baseline sense-gate. A character can have full `awareness` (conscious, sensing normally) with zero `perception` (no supernormal detection). See ADR-0143.
_Avoid_: awareness, sense, detection (as a synonym for the granted capability specifically)

**hazard prompt / hazard response** (#2846, ADR-0179):
The hazard-generic player-response layer (`world.conditions.hazard_prompt` +
`HazardResponseState`) for an environmental-hazard condition entering a damaging
stage: prompt once (websocket `hazard_prompt` + telnet text), count
sweep-observed damage instances, auto-flee via the hazard's own callback after
the configured unanswered count (never the first — nothing is instantaneously
lethal). Player answers are the `hazard_endure`/`hazard_retreat` actions.
_Avoid_: sunlight-specific framings (the sun supplies only the refuge logic and
thresholds); "AFK eviction" (it is a safety guard, not idle policing).

**sneak stance / unseen presence** (#3288, ADR-0228):
The mundane-stealth producer of the Concealed condition — `world.stealth.services`
applies/strips sneak-sourced instances (discriminated by
`source_description="sneaking"`; magical concealment is never that module's to
touch). "Unseen presence" is the mandatory identity-free OOC disclosure of ANY
occupant hidden from the viewer: the `has_unseen_presence(room, viewer)` check (read by
the web panel, the scene badge, the scene page and the telnet room text) plus the
anonymous arrival echo on every kind of arrival (#5534). Disclosure is one-way —
arrivals always announce, departures are silent. Concealment rolls are per room
per visit. A hider *reveals* themself to chosen people (`reveal_to`,
`sneak/reveal`): their sheets join the concealment's `detected_by`.
_Avoid_: "hide" (that is the OOC presence-privacy toggle, `CmdHide`); "invisible"
(implies the magical producer); any mechanic that conceals *presence* rather
than *identity*.

**intensity per round / feeding condition** (#4739):
`ConditionStage.intensity_per_round`: the intensity a stage adds to its bearer's combat
engagement at each round opening (one `CONDITION_FED` surge per player character for the
sum over their active conditions; see **Feeding Condition** in the combat glossary). A
condition feeds only at a stage that sets it, so a stageless emotion gets a stage. Only a
success or a choice may give one: a surge band on a failed roll may not carry it.
_Avoid_: emotion intensity percent (the deleted `get_condition_intensity_percent_modifier`),
rage, mood. Not the build rate below, whose category is named `condition_intensity_percent`.

**Build rate** (#5381):
A character's percent on how fast one condition builds on her: the total of her modifiers on
the `condition_intensity_percent` target linked to that condition. It scales every amount of
severity the condition gains through `apply_condition`, `bulk_apply_conditions` and
`advance_condition_severity`, once, rounding up; decay is never scaled. A total of -100 or
lower means the condition gains nothing on her and never lands, which is how a card makes a
character one a condition never lands on while "Everything is math" stays true.
_Avoid_: immunity flag, resistance (that is damage types), intensity (that is combat's
per-round number above).

**Fade rate** (#5579):
A character's percent on how fast one condition fades on her: the total of her modifiers on
the `condition_fade_percent` target linked to that condition. It scales what the daily fade
job (`decay_all_conditions_tick`) takes off the condition's severity, rounding up, and
nothing else that reduces a condition reads it. A total of -100 or lower means the job takes
nothing, so the condition never fades on her.
_Avoid_: permanent flag, duration override, decay immunity.

**Penalty percent** (#5381):
A character's percent on the check penalties one condition gives her: the total on the
`condition_penalty_percent` target linked to that condition. -50 halves each penalty, -100 or
lower leaves none; a bonus is never scaled.

**Condition percent target** (#5381):
A `ModifierTarget` in the build rate, penalty or control category. It names its condition
through `target_condition`, never by sharing its name, so a renamed condition keeps its lever.
_Avoid_: matching a lever to a condition by name.

**Designation / designated condition** (#4122, #4739):
A nullable FK on a config singleton that says which `ConditionTemplate` *is* a condition the
code has to find (Soulfray, Audere, Audere Majora, Berserk, Bleeding Out, Plummeting,
Surrounded, Rally's success condition). Code reads the designation, never the name, so staff
rename the row freely; unset means the mechanic does nothing and the Required content
dashboard lists it. Seeds make the row under a `*_SEED_TEMPLATE_NAME` and fill only an unset
designation. _Avoid_: canonical name, magic name, the "Berserk row" (say the designated
Berserk condition).

**Vulnerability** (#4802):
A condition a character carries that control-loss triggers hang off, such as Lycan blood on every
lycan or a curse. A character without it never rolls its triggers. It is an ordinary
`ConditionTemplate`, not a new model. _Avoid_: weakness, trigger condition, curse (a curse is one
kind of vulnerability).

**Control-loss trigger** (`ControlLossTrigger`, #4802):
An authored row on a vulnerability that rolls a check when something fires it (the moon's pull,
a wound crossing a health threshold, the condition entering a stage) and applies the
`ControlLossBand` for the outcome: an engagement shift, a condition such as Berserk, a forced
form. The moon is one trigger row, never a special case. _Avoid_: moon check, rage trigger,
loss-of-control event.

**Compulsion** (`Compulsion`, #4802):
An authored block on a condition in an `alters_behavior` category: what it wants (attacking an opponent, or, since #5347, working a resonance into her magic: `CompulsionWant`), the roll to go against it, the actions it forbids with each one's extra
difficulty, and a `CompulsionResistBand` per roll outcome (acts freely, acts strained, the
compulsion acts). It never refuses an action: anything other than what it wants rolls the
resist check. NPCs never roll. Not the corruption **Compulsion** of `world/magic/AGENT_GLOSSARY.md`
(#5177), which is a display name on a corruption condition plus one penalty condition and never
reads this model. _Avoid_: lock, forced action, declaration lock, mind control
(that is the condition, not the compulsion).

**Nudge** (#5347, ADR-5347-C):
A condition in an `alters_behavior` category that a cast offers its target: a healer's vow perk riding a heal, a charm technique's own condition, or a thread perk on the caster's technique thread. The rest of the cast lands at once; the nudge waits for the target to accept or decline it. The offer line names which part of the cast offers it (`NudgeSource`: technique, thread perk or vow). _Avoid_: consent request (that is a `SceneActionRequest` waiting for its target).

**Held nudge** (`ConditionInstance.awaiting_consent`, #5347):
A **Nudge** that has been applied to another player character and is held suppressed until she answers. Accepting lifts the hold, and declining removes the row and keeps the rest of the cast, a heal included. A nudge on an NPC, or on the caster herself, is never held.

**Band** (`ControlLossBand`, `CompulsionResistBand`, #4802):
One row per check outcome saying what that outcome does. A better outcome may never be worse for
the character. Same idea as the surge `DegreeBand` in the combat glossary. _Avoid_: tier,
result table.

**Break Free** (the word for people, since 2026-12-06):
What players and staff read for a character fighting off a condition that has a hold on them.
Until then the word was "struggle", which now names only a kind of personality quirk (the
quirks glossary). The owner and TehomCD agreed the change, and the player's action was already
called Break Free. The code names keep the old word (`ConditionStruggleBand`,
`struggle_outcomes.py`, `struggle_situation`, `struggle_bands`). Every string a person reads is
built from `BREAK_FREE_WORDS` in `constants.py`, the model's own Meta names included
("Condition Break Free Band", in an admin history line and on a delete confirmation). _Avoid_: struggle, struggling, in any
text a player or a staff member reads for this meaning.

**Break Free meter** (#5353, ADR-5347-E; "struggle meter" in the issue's own words):
A condition's own severity, read as how hard it grips her. Break Free, a Rally and treatment
move it down by amounts staff author, a worsening result moves it up, and at zero she is free.
The web card draws it as a bar against `severity_scale`; telnet states it after each attempt.
No code name carries the word: it is `severity` and `severity_scale`.
_Avoid_: struggle meter (in text for people), grip points, hold meter, a second meter beside
severity.

**Break Free roll** (#5353, #5354; the code name still says `struggle`, as in
`struggle_situation`):
A roll she makes against a condition, or a friend makes for her: Break Free, Rally, the resist
as a condition is laid, a pact's resist, feeding restraint and a Compulsion's resist. Each
passes `struggle_situation`, so vow perks reach it, and each turns its outcome into an effect
through a row staff author per outcome (`BreakFreeOutcomeAward`, `RallyOutcomeAward`,
`ApplicationResistAward`, `FeedingRestraintAward`, or the condition's own **Break Free band**).
_Avoid_: struggle roll (in text for people), resist roll (for the whole family), save.

**Break Free band** (`ConditionStruggleBand`, #5347, ADR-5347-G; the code name still says
`struggle`):
One condition's own row for one outcome of a Break Free roll: what Break Free at that outcome
does to it, and the share of her burn reach a failed resist forces into a cast (for a resonance
Compulsion on the condition, or a corrupting place condition at its second stage). Read before
the general rows; a place condition with none eases only on a Critical Success or a Rally.
Staff author the rows in the "Break free outcomes" inline on the condition's admin page.
_Avoid_: struggle band (in text for people), compulsion band (for these columns), place table.

**Rally** (#2706, #2015, #5353, ADR-5347-D):
The one action by which a friend helps her against what grips her, in a scene or a fight. One
roll, one row per outcome; in a fight it is the round's action and also inspires, surges and
steadies her; outside a fight it rolls at once, once a scene round or else once a minute per
condition (`last_rally_attempt_at`). One Rally eases every hold on her (#5347), a place condition
by one level. _Avoid_: combat rally,
scene rally (as two things), steady plan.

**Sight** (#5403, #5423, ADR-5423-A):
A magical sight: a capability (`SightCapability`: aura sight, scar sight, perk sight, true sight)
that a condition grants at a value, so its bearer reads more of others on a look or a study. Any
condition can grant one (a cast, worn gear, a species benefit, a perk), and a thread grant counts
too. Each `SIGHT_POINTS_PER_LEVEL` adds a success level to the reading; at 0 a sight reads nothing
of its kind. A look never uses a sight up. Not the same as **Disguise sight** (forms glossary),
which eases the look roll against a disguise, or as Primum sensing, which is an effect of a check.
_Avoid_: grant (for one kind of sight; the `SightGrant` tick boxes were removed in #5423), detect
magic.

**Aura veil** (#5423):
The capability that opposes aura sight: each level of it lowers a viewer's reading of the bearer's
aura. _Avoid_: aura shield, aura block.

**Revealed by** (#5423):
The capability a condition category needs a study to hold above 0 before it can find a hidden
condition of that category, or an enchantment a worn item gives (`ConditionCategory.revealed_by`).
Blank means plain eyes and skill can find it. _Avoid_: detection type.
