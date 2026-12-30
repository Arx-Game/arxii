# Checks glossary

**CheckType**:
A named, database-defined check (Stealth, Diplomacy, Composure, Penetration) composed of weighted trait contributions and weighted aspect relevances, grouped under a `CheckCategory`. It is the staff-authored "kind of test" that `perform_check` resolves.
_Avoid_: skill check, roll type, test

**CheckRank**:
The level someone is acting at (#5093). A `CheckRank` row holds only the rank number and its name; rank N starts at level N's CHECK baseline (`ModifierLevelBaseline`) plus its tier bonus (#6080), rank 0 starts at 0, and rank -N starts at minus rank N's start, so that an easy difficulty word at a low level has a
rank to land on (#5405). Both the roller's points and the target difficulty are converted to ranks with band positions, and the fractional rank difference selects the chart and how far it slides. Shown with its number: Expert (rank 6). The ladder ends at the top baseline level; a rank with no `CheckRank` row is named "Rank N".
_Avoid_: tier, grade, rank band

**Band position** (#4601):
How far a total sits through its check rank's band, as a share: with the seeded baselines, 40 points is Competent (rank 3), 75% toward rank 4. 0 at the rank's own threshold; 0 at the top rank. Both the roller's total and the difficulty have one (`world.checks.slide.band_position`), and result text shows it ("Master (rank 10), 38% toward Rank 11").
_Avoid_: progress, fraction of a rank, partial rank

**Slide** (#4601):
How a check's odds move inside a band. The rank difference is fractional (roller band position minus target band position); the roll uses chart `lo` (the whole part) slid that share of the way toward chart `lo + 1`, over the "at least X" chances of chart `lo`'s own outcomes. An outcome the next chart has and this chart lacks counts as this chart's nearest outcome by success level, so nothing new appears: everything shifts toward the better outcomes the chart already has, and Critical Success (2) first appears at difference 0. `world.checks.slide.slide_chart`; one d100 roll plus a fraction inside the face.
_Avoid_: blend (the owner's first word; "slide" is the term), interpolation, chart mix

**Own standing** (#4551 decision 7, #4601):
A side's check total without modifiers: traits, skills, specialization, level points, path aspect, capabilities, perks, effort, fatigue, strain and soulfray, against the target's difficulty without the modifiers on it. Modifiers are everything else gathered for the roll (conditions, equipment, distinctions, scene, fashion, relationships, favor, caller bonuses) and the defender's conditions in `level_opposition`. The taper never tapers own standing. The chart reads own standing and modifiers together; nothing in the engine keeps them apart since #4723.
_Avoid_: base total, unbuffed total, raw total

**Hopeless pin** (#4601, removed by #4723, ADR-4723-A):
A withdrawn rule. It held a check on the chart its own standing landed on when that chart had no Success (1), whatever the modifiers. The owner reversed it: big effects make the impossible possible. A check's chart now comes from both full totals, modifiers included, so enough buffs lift it off charts -7 and -8; buffs short of the next rank only slide it, and the slide never shows an outcome its chart lacks. "Impossible" describes the odds at the current total, not a wall. Outcome guarantees are still capped at the landed chart's best outcome.
_Avoid_: hopeless clamp, impossible lock, cap

**ResultChart**:
A 0–100 outcome table selected by the rank difference between roller and target. After the effective roll is taken it maps the roll to a `CheckOutcome`. Fifteen charts run from -8 to +6; every "at least X" chance is non-decreasing as the difference rises, and charts -7 and -8 have no Success (1) (the impossible zone, listed to the player as Impossible). A difference below -8 resolves to chart -8.
_Avoid_: difficulty table, roll table, success table

**CheckOutcome**:
The named result of a check (Success, Catastrophic Failure) with a numeric `success_level` from -10 to +10. It is the resolved verdict a chart yields for a roll — consumers branch on success_level, not on raw roll numbers (which are never exposed).
_Avoid_: result, degree of success, outcome tier

**Lift** (#5381):
Moving a roll's result up one or more tiers after it lands and after the outcome guarantees (`perform_check(outcome_lift=)`, `world.checks.outcome_tiers.lifted_outcome`). A reverie buys a lift of one. A lift climbs the whole `CheckOutcome` table by `success_level`, never the roll's chart, and stops at the top tier.
_Avoid_: reroll, bump, upgrade, boost (a boost is a modifier before the roll)

**Lifted tiers** (#5381):
The two `CheckOutcome` tiers above Critical Success: Spectacular Success (3) and Inhumanly Successful (4), `LIFTED_OUTCOME_LEVELS`. No seeded chart rolls them. A table keyed on a tier needs no row for them: a tier above Critical Success with no row reads the nearest lower success tier that has one (`nearest_tier_row`).
_Avoid_: super critical, epic success, canonical tiers (those are the five a chart rolls)

**Aspect**:
A broad character archetype (Warfare, Subterfuge, Diplomacy, Scholarship) that grants bonuses to matching checks. Players see aspect names as flavor; the weights linking a CheckType to an aspect are staff-only mechanical values, sized by the character's most recent path and a share of one level's width at her level.
_Avoid_: archetype tag, talent, domain, house aspect (a house's authored choice is a *charter question* and its answer a *facet*, #4532; "aspect" is this check-side archetype only)

**Aspect lever** (#4827):
A distinction's `+N` on an Aspect, an effect on the Aspect's own aspect-category `ModifierTarget` (`target_aspect`), added by the modifier seam to every check that weights the Aspect, times the check's aspect weight. Not the path aspect bonus (which is path weight x check weight x one level's width); it needs no path, and with no size its N is tenths of a rank at the holder's level.
_Avoid_: aspect bonus (that is the path term), aspect modifier category as a stat

**Composure**:
A seeded social CheckType — resisting social pressure through force of will (willpower-weighted) — resolved when a defender actively resists a social action. Distinct from the Composure Stat (the Social-category trait it draws on).
_Avoid_: willpower check, resolve, resistance (for the named CheckType)

**rollmod**:
A flat per-character roll modifier summed from the character sheet's and the controlling account's `rollmod` values, added to the d100 before clamping to 1–100. A staff/debug lever, returning zero when the relations are absent.
_Avoid_: luck, roll bonus, fudge

**Level points** (#2707, ADR-0166):
`CheckScaleConfig.level_share` (seed 0.5) times the CHECK baseline at the character's level
(`level_points(level)`, #5093) plus the level's tier bonus — a guaranteed term summed
into every `perform_check`'s `total_points`, sourced from
`get_character_path_level`. Additive to the aspect bonus, never a replacement for it: a
character whose Path matches the check's authored aspects still gets both. Unlike the
aspect bonus, it never depends on an authored `CheckTypeAspect` existing.
_Avoid_: level bonus, level modifier (both imply optional; level points are unconditional)

**Authored difficulty level** (#5093):
How staff author a difficulty: a level, never points. A standalone difficulty is a `*_level`
column read as that level's CHECK baseline plus its tier bonus through `difficulty_points(level)`
(a level-N lock is rolled at the strength a level-N NPC stands at; level 0 is no difficulty).
A setting that counts levels above a scene or an opponent is not such a column: there 0 means
that scene's or opponent's own level (#5405). An increment on
top of another difficulty, or per step, is a `*_tenths` column read as tenths of one level's
width through `difficulty_step_points(tenths, at_level)`.
_Avoid_: difficulty points (authored), point difficulty

**Level opposition** (#2707, ADR-0166):
The PASSIVE half of an opposed check's difficulty, via `level_opposition(check_type, *,
level, character=None)`: an NPC's difficulty is its level's CHECK baseline (the start of rank
N, #5093) plus the level's tier bonus, plus — when a `character` is given — the acting check's aspects scored against the
*defender's* Path (each match a share of one level's width) and the defender's active condition
modifiers at their derived value, so a debuff lowers the NPC. A player character who is the
obstacle (`is_player_character`) does not come through here: she counts as her full check total
(`compute_obstacle_rating`).
Used when the defender is not spending a check of their own (an authored lock, a ward, a
combat attack against a `CombatOpponent`). Deliberately exclusive with resist increment
(below) — a call site uses one or the other, never both, since resist increment already
carries the defender's level points internally.
_Avoid_: opposed difficulty (too generic — this names the specific level-plus-aspect
helper), passive resistance (that's the general concept; "level opposition" is this
function specifically)

**Resist increment** (#2707, ADR-0166 — updated: now a full rating, not trait points):
The ACTIVE half of an opposed check's difficulty, via `compute_resist_increment
(defender_character, resist_effort_level)`: the defender's full pre-roll rating on the
Composure `CheckType` (trait, specialization, aspect, and capability points, via
`compute_check_rating` — NOT perk points, since `compute_check_rating` takes no
`situation_ctx` and `_situational_perk_check_bonus` short-circuits to 0 without one,
deliberately, to avoid the side-effect perk-firing announcement a difficulty
computation must never trigger) plus the effort-level modifier, clamped >= 0. Before
#2707 this summed only weighted Composure trait points, silently dropping
specialization/aspect/capability points and the defender's level.
Used when the defender IS actively resisting with a check of their own (e.g. a social
action). Deliberately exclusive with level opposition (above).
_Avoid_: resistance rating (use "resist increment" for this specific helper's return
value), Composure score (the CheckType is Composure; the increment is its rating plus
effort, not a raw trait value)

**Perception Check** (#2997):
The single canonical roll for "does this character notice something is off" —
`resolve_perception_check(observer_sheet, *, level, word=DifficultyChoice.NORMAL,
specialization=None, scene=None, ease=0, silent=False)`
(`perception_services.py`), resolving the seeded stat-only "Perception" `CheckType`
(PERCEPTION primary stat) through `perform_check_with_modifiers`; `silent` records no Legend,
awards no development points, announces no vow perk and spends no once-only bonus (#5403). Every perception-gated mechanic
(dreamside noticing, an illusion tell, a disguise tell) calls this one seam rather
than minting its own roll or a flat probability. **ADR-0033 boundary:** a passed
check may reveal that something is amiss, never identity — identification stays
clue-driven (PERSONA_LINK), never an automatic roll. Distinct from Search (stat +
Investigation skill, the deliberate-investigation action's own check) and
Identification (intellect + Investigation, the "recognize who's under the mask"
check, `world/seeds/investigation_checks.py`) — both keep their own compositions.
The caller names a level and a
difficulty word (#5405); no point values are kept for it. Root cross-app framing: root `AGENT_GLOSSARY_MAP.md`'s
"Perception" section.
_Avoid_: awareness roll, spot check, notice check.

**CheckTypeCapabilityModifier** (#2505):
A curated, staff-authored `(check_type, capability, weight)` row — the only path by which a
character's `conditions.CapabilityType` value reaches a check's point total. No row means the
capability oracle is never even called for that check (curated gate, not a zero-weight default).
Contribution is `weight * effective_capability_value`, summed across a check's rows and truncated
toward zero once via `_capability_point_allocation`, shared by the roll path
(`_calculate_capability_points`) and the provenance path (`_capability_contributions` in
`collect_check_modifiers`) so the two can never drift apart. Author at most one channel per
condition/check pair — see `docs/systems/checks.md`'s authoring guardrail — to avoid a condition
double-counting through both a direct `ConditionCheckModifier` and an indirect
`ConditionCapabilityEffect` routed through a weighted capability.
_Avoid_: capability bonus, capability check link, inferred capability check

**Check call** (#3295):
A GM's room-visible request that named target(s) roll a specific authored `CheckType`
at a specific `DifficultyChoice` band — modeled as one `CheckCall` row (the check +
band + scene + calling GM's persona) plus one `CheckCallTarget` row per target
(`status` PENDING/ANSWERED/DECLINED). The GM never rolls anything; each target
answers (one tap, dispatches the bound self-check) or declines (quiet, no
mechanical force) on their own. Distinct from `InvokeCatalogCheckAction`'s ad-hoc
GM invocation (#2118), which rolls immediately against a target the GM picks and
never creates a call/prompt.
_Avoid_: check request, GM check prompt (the row IS the prompt — "prompt" alone
undersells that it's a structured, catalog-bound object with its own targets and
states)

**Check proposal** (#3295):
A player's (or GM's) structured suggestion for a new `CheckType` the catalog is
missing — `name`/`intent`/`suggested_traits_text`/`situation_text`, routed to the
staff inbox as a `CheckProposal` row (`world.player_submissions`,
`SubmissionCategory.CHECK_PROPOSAL`) and never a live catalog write. The catalog-only
ruling's escape valve: when nothing fits, propose instead of inventing a freeform
stat/skill/difficulty combination on the spot. Adoption — staff authoring the real
`CheckType` row — is a separate, manual act; resolving the proposal (adopt/decline
with `review_notes`) never auto-creates it. Distinct from `CatalogSuggestion`
(#2127, `world.gm`) — the GM scenario-catalog's own freeform-text suggestion kind,
which this deliberately does NOT reuse (structured columns, no JSON, and scoped
to any player, not just GMs).
_Avoid_: check request (confusable with "check call" above), catalog suggestion
(that name is already `CatalogSuggestion`, a different model)

**Resolution wheel** (#924, #3807, rewritten by #5373):
The two-level wheel a client draws for a resolved check (`world/checks/theater.py`). The upper
wheel is one slice per success level of the roll's chart, sized by the chart's bands; the lower
wheel is the outcomes authored at the level it landed on. It lands on the resolved success level
and the selected outcome, and it is drawn as a flat proportional disc. Whether it spins is one
rule (`should_spin`), and it reaches everyone who can see the roll's Interaction, or the roller
alone when the roll has none.
_Avoid_: prism, roulette prism (the pre-Part-C frontend shape, since replaced),
roulette wheel alone (ambiguous with the older equal-weighted consequence-pool spin)

**Check card** (#5373):
What a screen shows about a check before it is rolled: the check's name, its difficulty word and
rank gap, one row per success level with its chance and the outcomes that can follow, a "can
kill" mark where a result can end a character, and the modifier lines as size words. It is the
`CheckCard` that `describe_check` returns and `CheckCardSerializer` sends.
_Avoid_: difficulty indicator (the retired grade of a check), check preview, odds panel

**Difficulty word** (#5373, #5405):
The name of the result chart a check is read on: Trivial, Easy, Normal, Hard, Daunting,
Harrowing or Impossible with the seeded charts. It is shown with the rank gap, never as a number
of points. A GM, an author or a rule picks one of the first six (`DifficultyChoice`), and
`gm_word_difficulty(word, level)` turns it into points at a level: each word is a fixed rank gap
from that level, so it leads to the same result chart at every level.
_Avoid_: difficulty number, DC, difficulty class, grade, band (a band is one outcome's range inside a chart)

**Rank gap** (#5373):
The whole number of ranks between the roller's standing and the check's difficulty, positive in
the roller's favour (`chart_difference` of the check's standing, the `rank_difference` of the chart
the roll is read on). It is stored on a recorded roll as `ConsequenceOutcome.rank_gap` and shown
beside the difficulty word, as `Hard (-1)`.
_Avoid_: difficulty number, rank difference (the engine's name for the same quantity before the slide), delta

**Favor (modifier source)**:
`ModifierSourceKind.FAVOR` (#4333): the labelled line an invocation of a being's favor adds
to the check it was declared on, "<being>'s favor (invocation: <outcome>)", worth the
INVOCATION `FavorOutcomeAward` for the invocation check's outcome tier. It changes a result
only when it moves the total across a rank threshold. Shown only in the acting player's
breakdown, never in a room line.
_Avoid_: "pull" (a thread pull's flat bonus), "boon"

**Extra trait term** (#4450, ADR-4450):
An `ExtraTraitTerm(trait, weight)` a caller adds to one roll through `extra_traits=`, on top of the check type's own `CheckTypeTrait` rows. It scores like one more row (value times weight, through the conversion table for the trait's type), earns check-based development once per roll, and counts as involved for capability and thread matching. A system uses it to put a skill into a roll without authoring a check type per character and skill. A term may also carry a stat (#5394, ADR-5394): the magic check adds each stat of the roller's Path this way, and a stat override replaces a roll's one stat whether that stat is a row or a term.
_Avoid_: bonus skill, injected trait, synthetic check type (the rejected alternative)

**Modifier level** (#4594, ADR-4594-A):
The level a modifier counts at. A technique's buff or debuff takes it from its cast: the
effective power picks a `CastPowerLevel` row and the outcome shifts it by a
`CastOutcomeLevelShift` row; the `ConditionInstance` keeps it as `modifier_level`. It is the
buff's own level, never the bearer's or the target's. A worn item takes it from its quality
(#4628): the `QualityTier.modifier_level` of the best worn instance of its template (the **item
level rows**). A distinction is the one source that counts at its **holder's** level (#4638,
`CharacterSheet.current_level`); scene surroundings count at the level staff author on the
`SceneCheckModifier` row.
_Avoid_: buff tier, power level (power is the cast's number; the level is what it resolves to),
item tier (the tier is the quality; the level is what it counts at)

**Modifier size** (#4594, ADR-4594-A):
How big a modifier is for its level, from the `ModifierSize` ladder: Minor, Moderate, Large,
Exceptional (placeholder name), Paramount (placeholder name, reached only through a vow's size
step). Authored on `TechniqueAppliedCondition.modifier_size`: a technique that only buffs is
Large, one that also does something else is Minor or Moderate, narrow use is one step higher.
Also authored on `ItemCheckModifier.modifier_size` for a worn item's check bonus (#4628),
`DistinctionEffect.modifier_size` for a distinction's (the size at rank 1; a later rank takes the
size its `DistinctionEffectRankSize` row names, never a multiple, #4660) and `SceneCheckModifier.modifier_size` for scene surroundings (#4638).
_Avoid_: magnitude, strength, small/big buff

**Value table** (#4594, ADR-4594-A, #5093):
What a modifier of each size is worth at each level, in its lane's units (check points for the
check lane, stored stat units for the stat lane; damage points, check points and percentage points
for the damage, to-hit and partial protection lanes, #4876). It is derived: the size's **size
fraction** times one level's width, with a `ModifierValue` row at exactly that level and size as
an override. The value is a magnitude; the authored modifier keeps its sign.
_Avoid_: buff table, modifier curve

**Size fraction** (#5093):
A `ModifierSizeFraction` row: how much of one level's width a modifier of a size is worth in a
lane (Large 0.5 is half a level). A modifier's value is its size fraction times the level width,
rounded half up and never below 1; a vow's size step is the gap between two sizes' fractions times
the width. A size with no fraction has no derived value.
_Avoid_: size share, size multiplier

**Level width** (#5093):
The gap between one level's baseline and the next: `level_width(level, lane)` in `world.checks.modifier_values`. At or above the top authored level it reuses the top row's width. It is the unit a bonus is sized in (a share of one level), and the width of a rank band on the check lane, except the last rank before a tier starts, which is wider by the tier's points.
_Avoid_: level step, rank size

**Level tier** (#5093):
A tier of levels that starts with a jump in power: a `LevelTier` row (start level, bonus in points). Seeded at level 3 (0 points, so no jump) and levels 6, 11, 16, 21 and 26 (24 points each). Staff set each row separately. Not the same as a rank or an outcome tier.
_Avoid_: level band, power tier

**Tenths of a rank** (#6099, ADR-6099):
The unit staff type a bonus or penalty in when it has no size: 4 is 40% of a rank at the level
of whoever rolls (`bonus_points`). Stat and skill points are not a bonus; they add to the total.
_Avoid_: flat modifier, flat bonus, points

**Tier bonus** (#5093):
The sum of the bonus points of every level tier a level has reached (`tier_bonus(level)`). Added in full, never multiplied by the level share, to a character's level term, an NPC's opposition and every staff-set difficulty level; it does not change a level's width. Rank N starts at level N's baseline plus its tier bonus (#6080), so level 6 against level 5 is one rank apart, as level 5 against level 4 is.
_Avoid_: tier jump points, level bonus

**Level baseline** (#4594):
The `ModifierLevelBaseline` rows: the typical total a character of each level reaches in a lane.
Staff read a modifier value against it, as a share and, on the check lane, as the share of the
rank band that total sits in. One level's width is the step between two rows.
_Avoid_: expected total, par

**Taper** (#4594, ADR-4594-A, #4551 decision 1):
In one roll, each further modifier of the same source kind on the same lane counts less: largest
first, the k-th at `max(ratio^(k-1), floor)` of its value (the owner's light taper: 7/8, never
below 2/3), bonuses and penalties in separate piles. Set by `ModifierTaper` rows; a kind with no
row never tapers. The character's own standing and a vow's step are never tapered, nor the
equipment walk's vow terms (covenant role, covenant level, vow stat scaling), which ride as the
walk contribution's `vow_part` (#4628).
_Avoid_: diminishing returns (too broad; ADR-0158's vow-keyed grouping is a different rule),
stacking penalty, soft cap

**Lane** (#4594, #4551 section 5.5):
One kind of quantity a modifier can change (`ModifierLane`). The check lane and the stat lane
(#4726, ADR-4726-A: a buff to a stat, in stored units, applied wherever the stat is read) exist,
with the to-hit, damage and partial protection lanes (#4876). Six pool and cap lanes (#5093:
anima pool, fatigue level bonus, soul tether scene cap, Hollow maximum, outfit trickle,
techniques per gift) hold only per-level baseline rows in their own units. Later lanes (cast
power, soak, healing and more) add a choice and rows to the same tables.
_Avoid_: channel, track

**Niche** (#4386):
A kind of check that defines a character, so that being bad at it would undermine their appeal (a scholar's research, a duelist's fencing). A niche has two halves: easier odds (a check-bonus modifier on the check type's own target) and botch immunity. It is never a tag on the sheet; it comes from a source the character holds.
_Avoid_: specialty, focus, signature check

**Botch immunity** (#2536, #4386; ADR-0152, ADR-4386):
A guarantee that a check cannot land on a botch (Critical Failure, `success_level <= BOTCH_SUCCESS_LEVEL_MAX`); a raw botch is raised to the chart's least-bad non-botch result, normally Failure, and counts as a Failure in every respect. It has two sources sharing one floor in `_apply_outcome_guarantees`: a covenant vow perk of kind `BOTCH_IMMUNITY` (needs a situation context, announced to the room), and a positive total on a `botch_immunity` modifier target scoped to the check's category or type (any rolled check, not announced; the roller's breakdown shows "Cannot botch: <source>"). `is_botch_immune` answers the second.
_Avoid_: can't fail (it can fail), fumble protection, crit-fail shield

**Level share** (#5424, ADR-5424-B):
What a sized modifier is worth to its holder, as a fraction of one level (`level_share`). A size is a percent of a level's width at the modifier's own level, so a modifier of a low level is worth less to a holder of a higher one. _Avoid_: bonus points, flat amount

**Size ladder** (#5424):
The named sizes a modifier can have, each a percent of one level: Trace 1, Tiny 3, Slight 6, Minor 12, Small 18, Moderate 25, Sizable 37, Large 50, Major 75, Full 100, Great 150, Huge 200, Massive 300 (`ModifierSize`). Staff author up to Major; larger sizes are reached only through a vow's size step. The names are placeholders. _Avoid_: tier, magnitude, strength

**Level term** (#5424):
One part of a level total, with a label, a signed number of levels and the kind of source it came from (`LevelTerm`, gathered by `collect_level_terms`). A breakdown lists the terms, and the levels add. _Avoid_: bonus line, modifier line (a modifier is the source, a term is what it adds to a level total)

**defenseless** (#5350, ADR-5350-D):
A target that cannot defend itself: awareness is level 0, or movement and limb use are both level 0 (`cannot_defend`, `world.combat.services.defenselessness`). A blow at it makes no attack roll and lands as a critical hit. A ranged attack at a target on the shooter's own position lands the same way. Read from capabilities alone, never from a name or a flag.
_Avoid_: helpless, immobilized (a condition that may or may not carry the capability rows)

**level table** (#5350, ADR-5350-C):
The authored rows of one lane (CHECK, HEALTH, damage) read by level. Every level the table is asked for must have a row (a missing one raises `ModifierConfigError`), and a level below 0 reads as the level of the same size above 0.
_Avoid_: ladder (the retired capability ladder), curve (the shape those rows draw, not the rows)
