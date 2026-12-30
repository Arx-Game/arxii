# Checks System

Database-defined check types with weighted trait and aspect composition, resolved through the rank/chart/outcome pipeline.

**Source:** `src/world/checks/`

---

## Types (types.py)

```python
from world.checks.types import (
    CheckResult,  # Dataclass returned by perform_check (no roll numbers exposed)
    ExtraTraitTerm,  # (trait, weight) a caller adds to one roll (#4450)
)
```

### CheckResult Fields

| Field | Type | Description |
|-------|------|-------------|
| `check_type` | `CheckType` | The check type that was resolved |
| `outcome` | `CheckOutcome \| None` | The resolved outcome |
| `chart` | `ResultChart \| None` | The result chart used |
| `roller_rank` | `RankStep \| None` | Roller's rank (a `CheckRank` name at its baseline threshold, #5093) |
| `target_rank` | `RankStep \| None` | Target's rank |
| `rank_difference` | `int` | Whole rank difference of the chart the roll used (#4601: the floor of the fractional difference) |
| `trait_points` | `int` | Points from weighted traits |
| `aspect_bonus` | `int` | Bonus from path aspects |
| `specialization_points` | `int` | Points from owned specializations (default 0, #1688) |
| `capability_points` | `int` | Weighted authored `CheckTypeCapabilityModifier` points (default 0, #2505) |
| `total_points` | `int` | trait_points + specialization_points + aspect_bonus + capability_points + extra_modifiers |
| `standing` | `CheckStanding \| None` | #4601: both sides' band positions and the slid chart the roll used. None on hand-built results |

### CheckResult Properties

```python
result.outcome_name   # str: outcome name or "Unknown"
result.success_level  # int: outcome success_level or 0
result.chart_name     # str: chart name or "No Chart Found"
result.rank_text      # str: "Master (rank 10), 38% toward Rank 11" (#4601, #5093)
result.target_rank_text  # str: the target's rank with number and band position
result.standing_text  # str: "<roller> against <target>", each with band position
```

---

## Models

### Lookup Tables (SharedMemoryModel - cached, rarely change)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `CheckCategory` | Groups check types (Social, Combat, Exploration, Magic) | `name` (unique), `description`, `display_order`, `is_social` (#5381, call 96: off by default, ticked by staff; a check is social when its category says so. A crashout on a social check adds its fatigue to the social pool and on any other check to the mental pool, `world.quirks.check_context.crashout_pool`; see `docs/systems/quirks.md`, "The crashout") |
| `CheckType` | Named check definition with trait/aspect composition | `name`, `category` (FK CheckCategory), `description`, `is_active`, `display_order`, `owner_sheet` (nullable FK `character_sheets.CharacterSheet`, related_name `owned_check_types` — NULL = staff/lore-authored; set on the per-character check `ensure_character_magic_check_type` synthesizes, #2724, which her anima ritual rolls and no magic check does, #5394) |
| `CheckTypeTrait` | Weighted trait contribution to a check type | `check_type` (FK CheckType), `trait` (FK Trait), `weight` (Decimal, default 1.0) |
| `CheckTypeAspect` | Weighted aspect relevance for a check type | `check_type` (FK CheckType), `aspect` (FK Aspect), `weight` (Decimal, default 1.0) |
| `CheckTypeCapabilityModifier` (#2505) | Weighted capability contribution to a check type — curated gate: only listed (check_type, capability) pairs ever move points | `check_type` (FK CheckType, related_name `capability_modifiers`), `capability` (FK `conditions.CapabilityType`), `weight` (Decimal, default 1.0) |

**Rule: a `CheckType.name` must never be duplicated across categories.** The DB
constraint is only `unique_together = ["name", "category"]`, but several call sites
look a `CheckType` up by bare name with no category filter — e.g.
`CheckType.objects.get(name="Stealth")` (`world/npc_services/guard_services.py:83`)
and `CheckType.objects.get_or_create(name=ENDURANCE_CHECK_NAME, ...)`
(`world/vitals/services.py:255`). A second same-named `CheckType` in a different
category makes those lookups raise `MultipleObjectsReturned` (or silently return the
wrong row for `get_or_create`) — treat every `CheckType.name` as globally unique in
practice, even though the schema doesn't enforce it (#2501 content-pipeline audit).

### Modifier values, size fractions, level baselines and the taper (#4594, ADR-4594-A, #5093)

Staff-tuned rows, all keyed by a `ModifierLane` column (`check`, `stat` since #4726, and the
maneuver effect lanes `damage`, `to_hit` and `partial_protection` since #4876, read by the effect
readers in `world/mechanics/effect_targets.py`) so later lanes add rows, not models. The seed's
to-hit lane is seeded with the same example Large ladder the stat lane uses, not the check lane's (see below). Models live in `modifier_models.py`, readers in `modifier_values.py`, admin
pages in `admin.py`. Example rows are in `world/seeds/modifier_values.py` (cluster
`modifier_values`); with no fraction rows a sized modifier reads its typed value as tenths of a rank.

A modifier's value is derived (#5093): its size's `ModifierSizeFraction` times one level's width
(`ModifierLevelBaseline` step) at the level it applies at, rounded half up, never below 1 while the
fraction is nonzero. A `ModifierValue` row at exactly that level and size overrides the derived
number. A Large check buff at fraction 0.5 is half a rank inside a tier (4 points on the seeded
8-point ladder). The seed writes dense baselines (levels 1-30) and five fractions for each of the
check, stat, to-hit, damage and partial protection lanes, and no `ModifierValue` rows. The check
lane's fractions are Minor 0.125, Moderate 0.25, Large 0.5, Exceptional 0.75, Paramount 1.0; each
other lane's baselines are set so its Large value lands within 1 of its old example ladder at levels
1, 6, 11, 16, 21 and 26 (stat and to-hit 3/10/16/23/30/36, damage 2/4/6/8/10/12, partial
protection 5/8/10/13/16/20), so on those lanes a level's width varies. The check lane's Large no
longer follows the stat lane's: the universality test now compares the stat lane to the to-hit lane.

Six more lanes hold only `ModifierLevelBaseline` rows, in their own units, with no fractions and
no taper (#5093): rules that were a coefficient times a level in code now read one row per level
through `level_baseline(level, lane)`. `anima_pool` is the anima maximum at a character level
(it replaced `AnimaConfig.maximum_per_level`; seeded as a steep table with a new floor at each tier, #5664); `soul_tether_cap` and
`hollow_max` are the Sinner's thread rung (10 thread levels) to the per-scene Sineating cap
before its base and to the Hollow's maximum (seeded 2 and 10 a rung, replacing the two
`SoulTetherConfig` `*_level_mult` columns); `outfit_trickle` is the factor a facet thread's rung
gives the daily outfit trickle (seeded as the rung, read at least at rung 1); `techniques_per_gift`
is the techniques a gift allows at the gift thread's depth (seeded 3 a depth, replacing
`GiftAcquisitionConfig.techniques_per_thread_level`); six rung lanes are read at a thread's rung
(`thread_rung`, 10 thread levels): `rescue_budget_thread` (hundredths of the rescue budget's
multiplier, seeded 50 a rung, replacing `SoulTetherConfig.rescue_budget_thread_mult_hundredths`),
`moon_tuning` (a moon-bound character's gift thread's tuning, seeded 10 a rung, replacing the
`TUNING_PER_THREAD_LEVEL` constant), `facet_effect_bonus` (`FacetEffectBonus.amount_tenths` is
tenths of this baseline at a facet thread's rung, seeded 10 a rung) and `vow_effect_severity`,
`vow_effect_duration` and `vow_effect_damage` (a `VowAddedEffect`'s `severity_tenths`,
`duration_tenths` and `damage_tenths` are tenths of what the lane's baseline gains between the
effect's unlock rung and the holder's vow thread's rung, seeded 10 a rung). The seeded rows give
the old per-rung numbers at every whole rung; a thread between rungs reads its whole rung, so
the rescue budget and the moon tuning, which counted every thread level, now step at each
rung. `fatigue_level_bonus` is the fatigue
capacity a character level adds on top of the stat terms and is not seeded, so it adds nothing
until staff author rows. Each strict lane raises `ModifierConfigError` with no row at or below
the level, and the "Modifier level baselines (pool and cap lanes)" content sentinel reports a
lane with a missing level. A level above the lane's top row reads the top row (seeded to 30).

One more baseline-only lane, `thread_perk_points` (#4458), is the perk points a thread has earned
at its level, read by `world.magic.services.perks` through `level_baseline(thread.level, lane)`
(see `docs/systems/magic.md` "Thread perks"). It is not seeded: staff author its rows, and the
Required content probe `thread-perk-points` fails while no row gives a thread any points. Previously
every lane was read from level 1 up, so `ModifierLevelBaseline.level` refused 0. Now the thread
perk points lane alone accepts a row at level 0 (`LANES_READ_FROM_LEVEL_ZERO` in
`world/checks/constants.py`), because a thread starts at level 0 and a row there gives a new
character's latent gift and technique threads perks to buy before any imbuing. Every other lane
is still read from level 1 or rung 1 up, because a row at 0 would stand in for every missing
level above it, so `ModifierLevelBaseline.clean()` refuses a level 0 row in those lanes (a form
check, not a database constraint). A thread level with no row at or below it earns 0 points
(`perks._earned` reads that config gap as "nothing earned" rather than raising
`ModifierConfigError`).
Fatigue capacity is `endurance stat x stat_multiplier + willpower x willpower_multiplier + the
level bonus + the pool's flat capacity lever`; the two multipliers are the `FatigueConfig`
singleton (`world/fatigue/models.py`, defaults 10 and 3, per 10 points of a stat), read without
saving a row when a database has none. Resting no longer changes capacity (#5381; see
`fatigue.md`).

| Model | Purpose | Key fields |
|-------|---------|------------|
| `ModifierSizeFraction` | How much of one level's width a modifier of `size` is worth in a lane (#5093). A size with no row has no derived value | `lane`, `size` (`ModifierSize`), `fraction` (decimal, 3 places); unique (`lane`, `size`) |
| `CheckScaleConfig` | Singleton (pk 1, `world/checks/scale_config.py`, #5093): `level_share`, the share of a level's CHECK baseline that a character's level adds to every roll (seed 0.5). Read by `level_points(level)`; staff edit the row | `level_share` |
| `ModifierValue` | An override of the derived value: what a modifier of `size` is worth at exactly `level`, in the lane's units. It covers only its own level (the step lookup is gone). A magnitude; the authored modifier keeps its sign | `lane`, `level`, `size` (`ModifierSize`), `value`; unique (`lane`, `level`, `size`) |
| `ModifierLevelBaseline` | The typical total at each level in a lane, one row per level (the seed writes levels 1-30). On the check lane these rows and the `LevelTier` rows ARE the rank ladder (rank N starts at the level-N baseline plus its tier bonus, #6080) and the gap between two levels is one level's width (#5093) | `lane`, `level` (0 allowed only in the thread perk points lane), `baseline`; unique (`lane`, `level`) |
| `LevelTier` | A tier jump (#5093): `bonus_points` added in full to every level from `start_level` up (a character's level term, an NPC's opposition, every staff-set difficulty level). Seeded at level 3 (0 points, no jump) and 6, 11, 16, 21 and 26 (24 points each) | `start_level` (unique), `bonus_points` |
| `ModifierTaper` | Which source kinds taper in a lane: each further modifier of the kind counts `ratio` of the one before, never below `floor` | `lane`, `source_kind` (`ModifierSourceKind`), `ratio`, `floor`; unique (`lane`, `source_kind`) |

Readers (`modifier_values.py`): `load_value_table(lane) -> ValueTable` (three queries: overrides,
fractions and baselines; `ValueTable.value(level, size) -> int | None` is the override at exactly
that level and size, else fraction x width, `None` with no fraction and no override, and raises
`ModifierConfigError` when a fraction needs a width the baseline rows cannot give;
`ValueTable.signed_value(authored, level, size)` signs it like the authored row;
`ValueTable.vow_step(authored, level, size, tenths)` is a vow's size step, see below),
`load_taper_rules(lane) -> dict[str, TaperRule]`
(one query), `load_baselines(lane) -> BaselineTable` (one query; `.baseline(level)` is the level's
row or the highest row below it, `.width(level)` is `baseline(level + 1) - baseline(level)`, and at or
above the top row the top row's width; both raise `ModifierConfigError`, `world/checks/exceptions.py`,
when no row sits at or below the level), `level_baseline(level, lane)` and `level_width(level, lane)`
(thin wrappers), `rank_band_share(points, at_total) -> Decimal | None` (points as a share of one
level's width at the rank `at_total` reaches). The required-content probe names a missing level.

`ModifierContribution` carries `level`, `size` and `vow_part` (the untapered vow share: the
equipment walk's vow terms, #4628, and a vowed caster's size step on a buff, #4747). `ModifierBreakdown(contributions, tapers)` counts each tapered kind's
bonuses and penalties as separate piles, largest first, the k-th at `TaperRule.weight(k-1) =
max(ratio**(k-1), floor)` of `value - vow_part`; `counted()` lists what each contribution counts
for, and `total` / `extra_modifiers_total` round once, half up. `counted_values()` gives whole numbers
summing exactly to `total` (largest remainder); `record_consequence_outcome` stores those as each
`ConsequenceOutcomeModifier.value`, so the recorded rows add up to `modifier_total`. `collect_check_modifiers` loads
the check lane's taper rules into every breakdown it returns, and
`opponent_condition_opposition` tapers an opponent's own CONDITION pile the same way. The first
sized source is a technique buff (see `docs/systems/conditions.md` and `docs/systems/magic.md`).
`ValueTable.signed_value(authored_value, level, size) -> int | None` is the shared valuation every
sized source calls: the row's magnitude with the authored value's sign, or None (keep the flat
value) when the level, the size, the authored value or the row is missing.

**A typed bonus with no size (#6099, ADR-6099).** Nothing on top of the base total is a fixed
number of points. An unsized row is typed in tenths of a rank and
`bonus_points(tenths, character, *, level=None)` turns it into points at the roller's level
(`difficulty_step_points`; `level` stands in for a bearer with no sheet). The callers are unsized
conditions, surroundings and worn items, unsized CHARACTER rows and crafted pieces on a check
target, the bond bonus on a treatment, and Rally and helper bonuses on Break Free. Effort, fatigue
zones, bond bonuses in a fight, wind and the crafting and worship bonuses are still points and
follow (#6099). What a character has as points stays points: the stat lane, specializations, capabilities, the level term, and a
modifier derived from an amount (`ModifierSourceDetail.is_derived`).

**Worn items (#4628, ADR-4628-A).** The EQUIPMENT block is the second sized source. Each worn
`ItemCheckModifier` row is annotated with `item_level`, the highest `QualityTier.modifier_level`
among the instances of its template that let it count (equipped, and attuned when the template
requires it; the annotation shares the filter's join, so a carried spare never counts). A row with
a `modifier_size` and a level reads the value table; any other row is tenths of a rank. Either
way the contribution carries `level`/`size` when sized and tapers with the EQUIPMENT pile. What the
EQUIPMENT kind covers on the check lane:

| Item path | Contribution | This slice |
|---|---|---|
| `ItemCheckModifier` (template check bonus) | `Equipped: <template>`, one per template | Sized: level from quality, value table, tapers |
| Crafted recipe modifiers and accents (`crafted_modifier_by_piece`) | `Crafted: <piece>`, one per worn piece | Tenths of a rank on the check lane (a generic `ModifierTarget` source, read by every lane through `get_modifier_total`), tapers per piece |
| Equipment walk (`equipment_walk_parts`): facet, facet crossing, mantle, mantle crossing, motif style | `Equipment & attunement` | Flat (deferred: thread passives scaled by thread level), tapers |
| Equipment walk: covenant role, covenant level, vow stat scaling | same contribution, as its `vow_part` | Never tapered (the character's vow) |
| Fashion (`fashion_outfit_bonus`) | `Fashion`, its own FASHION kind | Unchanged (flat, its own pile) |

The walk only reaches a check whose scoped `ModifierTarget` is in an
`EQUIPMENT_RELEVANT_CATEGORIES` category; the check-scoped targets authored today (category
`check` or `roll_modifier`) are not, so on those checks the walk adds nothing.

**Distinctions and scene surroundings (#4638, ADR-4638-A).** The third and fourth sized sources.

- *Distinctions.* `DistinctionEffect.modifier_size` is authored on the distinction's effect
  inline (Paramount refused). The CHARACTER block calls
  `get_modifier_breakdown(sheet, scoped_target, value_lane=ModifierLane.CHECK)`; a distinction
  row whose effect has a size reads the value table at the holder's `CharacterSheet.current_level`
  and the size its held rank names, signed like the effect's rank-1 value
  (`ValueTable.signed_value`). Rank steps the size and never multiplies the number (#4660,
  ADR-4660-A, superseding ADR-4638-A's rank ratio): `DistinctionEffect.size_at_rank` takes the
  highest authored `DistinctionEffectRankSize` at or below the held rank, else `modifier_size`
  (the rank-1 size), so a sized effect with no rank rows is worth the same at every rank, and
  `value_per_rank`/`scaling_values` scale only unsized effects. The breakdown query prefetches
  the rank rows into `DistinctionEffect.cached_rank_sizes`. Amplification
  (`amplifies_sources_by`) and immunity then apply to the table number exactly as they did to the
  flat one. The detail row, and so the contribution, carries `level`/`size` (the stepped size)
  only when the table priced it. No class level (level 0),
  no value row or no size reads `CharacterModifier.value` as tenths of a rank. The stat read passes the
  stat lane (see "The stat lane" below); every other caller of `get_modifier_breakdown` (power,
  soak, levers) passes no lane and reads flat values.
- *Source kind.* Distinction rows stay in the CHARACTER kind and taper in its pile with the other
  `CharacterModifier` rows that can reach a check-scoped target: achievement rewards
  (`ModifierSource.achievement_reward`) and form combat profiles (`form_combat_profile`), both
  tenths of a rank. Residence comfort targets only the AP-regen targets and never reaches a check.
- *Scene surroundings.* `SceneCheckModifier.modifier_level` and `modifier_size` are authored
  together on the scene admin's surroundings inline (`SceneCheckModifierInline`; a level without
  a size, or the reverse, and Paramount are refused). `_scene_check_contributions` values a
  sized row at its own level, never the roller's; an unsized row is tenths of a rank at the roller's level. The SCENE
  pile tapers, though one scene holds at most one row per check type.

**A vowed caster's size step (#4747, ADR-4747-A).** A sized condition instance whose
`modifier_vow_level` (L) and `modifier_vow_tenths` are set (stamped at cast, see
`docs/systems/magic.md`) adds, to each of its modifiers, (value(L, size + 1) minus
value(L, size)) x tenths / 10, rounded half up (`checks.types.round_half_up`) and signed like
the authored modifier, so a debuff's step is a further penalty and lands in the penalty pile.
Only the one-size-up shape is code; the values, the level and the tenths (the vow's
`CovenantRoleTechniqueSpecialty.multiplier_tenths`) are all data. The step is the
contribution's `vow_part` and is never tapered; the buff's own value (at `modifier_level`) still
tapers in its pile. L is the rung of the caster's vow thread (`thread_rung`: whole steps of 10 thread levels,
#5091), never capped by the buff's own
level. No table row for either size means no step. Paramount is reachable only this way. One
helper prices it, `conditions.services._priced_sized_modifier` -> (value, vow_part), shared by
the check lane (`_check_modifier_for_target`, `condition_contributions`), the opponent path
(`opponent_condition_opposition`) and the stat lane (`condition_target_contributions`); it reads
stored columns only, so no read gains a query. Points only: the step adds no outcome floor or
ceiling and never touches `_apply_outcome_guarantees`.

### The stat lane (#4726, ADR-4726-A)

A modifier on a stat target (a `ModifierTarget` whose `target_trait` is a STAT trait) is valued
and tapered in the `stat` lane, in stored stat units (the number the sheet shows; one stat point is
`STAT_POINT_VALUE`, 10). The lane applies wherever a stat is read: the change is in
`TraitHandler._get_stat_modifier`, so checks (inside trait points), fatigue capacity, stamina's
health term, carrying capacity and scandal all read the same buffed number. The web sheet
shows the stored, unbuffed stats (`_build_stats` in `world/character_sheets/serializers.py`).

- **Contributions.** The stat read builds the stat target's CHARACTER and EQUIPMENT
  contributions with `modifier_target_contributions(sheet, target, lane=ModifierLane.STAT)`
  (`services.py`), the same builder the check seam calls with the check lane (fashion stays in
  the check seam only), and its CONDITION contributions with
  `world.conditions.services.condition_target_contributions(sheet, target, lane=...)`: one per
  matching `ConditionModifierEffect`. A sized condition instance (`modifier_level` and
  `modifier_size` set by the applying cast) reads the stat lane's table and is not scaled again
  by severity or stage; an unsized one keeps `scaled_condition_effect_value`. A sized
  distinction effect on a stat reads the table at its holder's level and held-rank size.
  `get_condition_modifier_total` keeps its flat sum for its other callers.
- **The taper.** The total is a checks `ModifierBreakdown` with `load_taper_rules(ModifierLane.STAT)`:
  CONDITION, CHARACTER and EQUIPMENT piles, bonuses and penalties apart, the walk's vow terms
  untapered as `vow_part`. No stat-lane rows means a plain sum, as before.
- **Hot path (#552).** The value table loads only when a source is sized, and the taper rules
  only when some kind has two or more contributions, so a stat read with nothing sized and no
  pile runs exactly the queries it ran before.
- **Separate piles.** A check reads the buffed stat through its trait points; the stat lane's
  piles and the check lane's piles never share a contribution, so nothing tapers twice.
- **Seed.** `world/seeds/modifier_values.py` adds stat-lane rows. Under the seeded STAT
  `PointConversionRange` (1 point per stored unit across 1-100), a stat buff of N units moves a
  weight-1 check by N points, so the stat lane's values equal the check lane's for each size and
  level (`world/seeds/tests/test_stat_lane_universality.py` holds the relation). The taper is the
  check lane's ratio and floor for the three kinds a stat read gathers.
- **Admin.** A technique whose sized condition changes only a stat no longer gets the "changes
  no check" size warning (`applied_condition_size_warnings`); the warning now reads "changes no
  check or stat".

### The aspect lever (#4827, slice 2 of #4813)

A distinction's `+N <aspect>` is a check modifier on every check that weights that Aspect. The
effect names an aspect-category `ModifierTarget` whose `target_aspect` is the `Aspect` row (one per
Aspect; `mechanics.services.ensure_aspect_target`, called by the Aspect admin's save and by
`world/seeds/levers.py:ensure_aspect_targets`). `collect_check_modifiers`'s ASPECT block
(`_aspect_contributions`) walks the check's `CheckTypeAspect` rows and, for each Aspect with an active
target, takes `modifier_target_contributions(sheet, target, lane=CHECK)` (distinction rows, crafted
pieces, the equipment walk) with each value multiplied by the row's weight and truncated, labelled
`"<source> (<Aspect>)"`, keeping its source kind so the check lane's taper treats a card's Aspect
bonus as part of the same pile. It needs no path, and an unsized one is tenths of a rank at the
holder's level (ADR-6099): it is a different term from the path aspect bonus below (`check weight x path weight x one level's width`, #5093), which is untouched here;
#4775's rule for that term does not apply here. The rate card prices an Aspect at a roll modifier's
rate (1.5 per point), which is this shape. Reaches every roll through the seam (`perform_check_with_modifiers`,
scene actions, combat, challenges); the breakdown-only paths (`compute_resist_increment`,
`level_opposition`) see no distinction modifiers today and are unchanged. Journeys:
`integration_tests/test_aspect_lever_journeys.py`.

### Authoring guardrail: one channel per condition/check pair (#2505)

A condition can reach the same check through **two independent channels**, and
authoring both for the same (condition, check_type) pair silently double-counts
the condition's effect:

1. **Direct**: a `ConditionCheckModifier` (`world/conditions/models.py`) applies a flat
   value straight to `check_type` while the condition is active.
2. **Indirect**: a `ConditionCapabilityEffect` boosts a `CapabilityType`'s value (folded
   in by `get_effective_capability_value`, the agency oracle), and that same
   `CapabilityType` is also linked to `check_type` via a weighted
   `CheckTypeCapabilityModifier`.

If both exist for the same condition/check pair, the condition's effect lands on the
roll twice. **Author exactly one channel per condition/check pair** — pick the direct
`ConditionCheckModifier` when the effect is check-specific and shouldn't ripple to
anything else that reads the capability, or route it through the capability
(`ConditionCapabilityEffect` + `CheckTypeCapabilityModifier`) when the effect should
also show up anywhere else that capability is read (available actions, other checks).
This is the same curated-never-invented discipline as the rest of the modifier
seam — nothing here is enforced by a DB constraint; it is a review-time authoring
rule. This is independent of, and does not change, the existing `CheckType`
`(name, category)` natural-key uniqueness rule.

### Weight calibration (#2704, ADR-0164 D4)

`CheckTypeCapabilityModifier` is **authored content** — every row is a deliberate,
curated (check_type, capability) pairing, never auto-derived. `weight` is calibrated
from the intended full-impairment penalty, not picked freely. The contribution is scored
as the levels the capability stands above or below its innate level, read as points at the
holder's level (ADR-0164 D3, ADR-5350-B). A fully impaired capability with an innate level
of 1 sits one level down, so `weight 1` costs what one level step down costs on the CHECK
rows at the holder's level, and `weight 2` costs twice that. Author the weight from the
penalty you want at a stated level, and re-check it when the CHECK rows are retuned.

---

## Key Methods

### perform_check (main resolution function)

```python
from world.checks.services import perform_check

# Perform a check against a flat difficulty
result = perform_check(
    character=character,           # ObjectDB instance
    check_type=check_type,         # CheckType instance
    target_difficulty=0,           # Target points to beat (default 0)
    extra_modifiers=0,             # Bonus/penalty from caller (goals, magic, combat, conditions)
)

# Use the result
result.outcome_name    # "Success", "Catastrophic Failure", etc.
result.success_level   # -10 to +10
result.trait_points    # Points from character's traits
result.aspect_bonus    # Bonus from path aspects
result.level_points    # level_share x the level's baseline plus its tier bonus, on every check (#2707, #5093)
result.total_points    # Final total
```

### Silent rolls and the perception check (#5403)

`perform_check(..., silent=True)` (also on `perform_check_with_modifiers`) records no Legend,
makes no development awards, announces no vow perk and does not spend a once-only bonus, so a
roll the player is not told about changes nothing she can notice.

`checks.perception_services.resolve_perception_check(observer_sheet, *, level,
word=DifficultyChoice.NORMAL, specialization=None, scene=None, ease=0, silent=False)` is the one
perception check; `perception_check_type()` returns the active "Perception" CheckType or None.
The look and notice rolls call it silently (`forms.services.looks`, see `forms.md`). Staff set
the chance per hidden detail for each outcome on `forms.LookOutcomeAward`. The Required content
rows `perception-check-type` and `look-outcome-awards` report a missing check type or table.

### Outcome tiers and the lift (#5381)

A roll's result is a `CheckOutcome` tier. `world/traits/constants.py` names seven:

| Tier | `success_level` | Where it is defined |
|---|---|---|
| Critical Failure, Failure, Partial Success, Success, Critical Success | -2 to 2 | `CANONICAL_OUTCOME_LEVELS`, the tiers the seeded charts roll |
| Spectacular Success, Inhumanly Successful | 3, 4 | `LIFTED_OUTCOME_LEVELS`, the two tiers above Critical Success |

`TOP_OUTCOME_LEVEL` is 4. No seeded chart rolls the two tiers above Critical Success. A
result reaches one when it is lifted, or on a chart staff write rows for. The checks seed and
`ensure_canonical_check_outcome` create all seven on a dev or test database. On production
staff add the two rows, and the Required content row `lifted-outcome-tiers` reports them
until they exist at their levels.

**The lift.** `perform_check(..., outcome_lift=0)` moves the result up that many tiers after
it lands and after the outcome guarantees. It is 1 when the roller spent a reverie on the
roll (`docs/systems/quirks.md`, "Reveries"), and the check context is the caller that
passes it.

```python
result = perform_check(character, check_type, target_difficulty, outcome_lift=1)
```

- One tier up is the lowest `success_level` above the result's own that any `CheckOutcome`
  row holds (`world.checks.outcome_tiers.lifted_outcome`). Where several rows share that
  level, the named tier is taken.
- A lift stops at the top tier and never reaches a row above level 4. A result already at
  the top stays there.
- The lift reads the whole tier table, never the roll's chart, so a lifted result can be a
  tier its chart does not hold.
- It applies on the rolled path and on the forced-outcome test path. Development points, the
  Legend contribution and the returned `CheckResult` all see the lifted outcome.
- `0` (the default) and anything below it lift nothing and run no query.
- `perform_check_with_modifiers` and `start_action_resolution` take the same keyword and
  pass it through; `PendingActionResolution.outcome_lift` keeps it for a GATED resume.
- Who passes it: the check context (`world.quirks.check_context`, #5381). A roll path
  calls `open_check_context` before its roll and hands `opened.outcome_lift` in, with
  `opened.extra_modifiers` (the bonus of the goal the roll is about) and
  `opened.difficulty_shift` (the tag's difficulty step), then calls
  `settle_check_context` with the result. The plain scene roll, the scene action, the
  scene cast, the mission step and the combat action all do. See
  `docs/systems/quirks.md`, "The check context".

**A table with no row for a tier above Critical Success (ADR-5381-E; the rule awaits
TehomCD's confirmation).** Many tables hold one row for
each tier (an award, a share, a pool's consequences, a mission's routes). One rule covers
them, in `world/checks/outcome_tiers.py`:

> A tier above Critical Success that has no row of its own reads the nearest lower success
> tier that has one.

It never reads a higher tier and never reads a Partial Success or a failure. A tier at or
below Critical Success reads its own row or nothing, exactly as before the rule, so a table
that leaves Critical Success out on purpose still gives a Critical Success nothing. The one
exception is a botch in a pool that harms the body (see "Results that can kill").

| Helper | Use |
|---|---|
| `nearest_tier_row(rows, outcome, tier_field="outcome_tier")` | Reads a table: the tier's own row with the one query an exact lookup makes, then the nearest lower success tier's for a tier above Critical Success. |
| `tier_read_by(outcome, tiers)` | The same rule over tiers held in memory. |
| `level_read_by(success_level, levels)` | The same rule for a table keyed on the bare `success_level`. |
| `tiers_needing_a_row()` | The tiers a "this table covers every result" check asks about: the five named tiers, and any other tier up to Critical Success that a result chart lists. A result nothing rolls (a volatile object's "Detonation") needs no row (#5660). |

The rule is applied where a lifted result can land or where a check demands a row for every
tier: `select_consequence_from_result` and `should_spin`, mission routes
(`_route_graded_outcome`) and their story text, `KindledDeedAward` (earning and marking),
`FuryDegreeShare`, the cast level shift (`CastLevelTable.level_for`), `ResonanceCheckAward`,
`DriftCorrectionOutcomeShare`, `SineatingOutcomeAward` and `WorshipRiteTierAward`. A new
table keyed on a tier reads through `nearest_tier_row`, and its "every tier has a row" check
through `tiers_needing_a_row`. Other tables keyed on an exact tier still use an exact
lookup; none of their rolls takes a lift.

### extra_traits (traits added to one roll, #4450, ADR-4450)

A caller can add traits to a single roll without a check type for the combination. Most terms
are skills. A term may also be a stat (#5394): the magic check adds each stat of the roller's
Path this way, onto the shared "Magic Check" check type, which has no trait row of its own.

```python
from world.checks.types import ExtraTraitTerm

result = perform_check(
    character, check_type, target_difficulty=10,
    extra_traits=(ExtraTraitTerm(trait=skill, weight=Decimal("1.00")),),
)
```

`extra_traits` is keyword-only with an empty default (every existing roll is unchanged) on
`perform_check`, `perform_check_with_modifiers`, `select_consequence`, `compute_check_rating`,
`preview_check_difficulty` and `collect_check_modifiers`.

- Each term scores like a `CheckTypeTrait` row: the character's value times `weight`, through the
  conversion table for the trait's type (skill or stat). A trait that is on the check type and
  also a term, or in two terms, scores once per occurrence.
- Development: with an `effort_level`, each trait the roll used earns check-based development once
  per roll, however many times it scored.
- Context: the terms' trait ids join the `involved_traits` that capability scoring and TRAIT
  thread matching see.
- A paused (GATED) action pipeline keeps its terms on `PendingActionResolution.extra_traits`.
- Magic is the first caller: see `docs/systems/magic.md` ("Magical skills").

### Stat override (#2757, #2879) and a stat carried as a term (#5394)

`perform_check(..., stat_override=)` lets the calling system replace the roll's stat: a `str`
names one trait, and an `int` from 0 to 10 blends strength and agility in tenths (ADR-0182,
ADR-0189). The rule since #5394 (ADR-5394):

- The roll's stat is a STAT-type `CheckTypeTrait` row or a STAT-type term in `extra_traits`.
  Rows and terms are counted together (`_stat_trait_count_and_weight`).
- With exactly one stat, the override replaces it at that stat's own weight. The replaced
  stat, row or term, adds nothing of its own. Every skill row and every skill term still
  counts.
- With no stat, the override is the roll's only stat at weight 1.0.
- With two or more stats, the override is ignored and a warning is logged, because the
  substitution would lose a stat.

So a character on a Path with one stat who uses a technique with a mapped weapon rolls the
weapon's stat in place of the Path's stat. A Path with two or more stats keeps all of them,
and how weapons and the magic check sit together is open in #5386.

### get_rollmod (public helper)

```python
from world.checks.services import get_rollmod

# Sum of character.sheet_data.rollmod + character.account.player_data.rollmod
# Returns 0 for missing relations
rollmod = get_rollmod(character)
```

### Opposed checks — two mutually exclusive answers for the opposing side (#2707, ADR-0166)

`compute_check_rating(character, check_type, extra_modifiers=0) -> int` is the one
answer for "what does this character bring to this check, with no dice roll" — it
wraps `_compute_check_breakdown` (the same pipeline `perform_check` uses) and
returns `total_points`.

Two callers build opposed-check difficulty on top of it, and are deliberately
**exclusive** — a call site uses one or the other, never both, because an active
resistance rating already contains the defender's level points:

```python
from world.checks.services import compute_resist_increment, level_opposition

# ACTIVE: the defender spends a defence check of their own (e.g. Composure).
# Routes through compute_check_rating, so it carries the defender's full
# rating — trait, specialization, aspect, and capability points (NOT perk
# points: compute_check_rating takes no situation_ctx, so
# _situational_perk_check_bonus short-circuits to 0 rather than firing its
# announcement side effect) — plus the effort-level modifier, plus every modifier
# the defender carries on a Composure roll (#4720, ADR-4720): collect_check_modifiers
# for the Composure check, summed as extra_modifiers_total and tapered like a roll.
# A poise modifier raises it; a condition's Composure penalty lowers it. No scene
# modifiers or fashion (no scene here); nothing is spent or announced. Clamped >= 0.
increment = compute_resist_increment(defender_character, resist_effort_level="high")

# level_override (whole-branch-review fix, #2707): compute_check_rating /
# compute_resist_increment resolve level from the defender's own objectdb by
# default (get_character_path_level's CharacterClassLevel rows) -- a gap for an
# ephemeral CombatOpponent, which has none. level_override SUBSTITUTES for that
# resolved level (never adds to it) in both the level_points term and the
# aspect-bonus level scaling. None (the default) is byte-identical to before.
increment = compute_resist_increment(
    target.objectdb, effort_level, level_override=target.level
)

# PASSIVE: an NPC has a level and no points, so it opposes with its level's CHECK baseline
# (the start of rank N, #5093); plus, when a character is given, the acting check's aspects
# scored against the DEFENDER's Path, each match a share of one level's width at that level
# (their wheelhouse protects them); plus the defender's active condition modifiers at their
# derived value, so a debuff lowers the NPC. A character=None (an ephemeral NPC with no sheet)
# contributes the baseline alone. 0 at level 0 and where no baseline rows exist.
difficulty = level_opposition(check_type, level=defender_level, character=defender_character)

# A PLAYER character who is the obstacle (concealment, a held condition, a resisted social
# move) counts as her full check total, not her level (#5093): compute_check_rating plus the
# modifiers she carries on the check, counted once. Player means a sheet for which
# roster.services.activity.is_player_character holds. Every other obstacle, with a sheet or
# without (a named or story NPC, a mission opposition sheet), is an NPC and counts as its
# level's baseline through level_opposition.
# compute_resist_increment is this on the Composure check plus the effort modifier.
difficulty = compute_obstacle_rating(caster, check_type, level_override=None)
# A hold's caster adds caster_opposition(instance, check_type) (world/conditions/services.py):
# her full total, or her level's baseline when she put the hold on herself.
```

**Card terms on a social check (#5381).** Two card levers reach a social check. The
TARGET's cards add difficulty tiers inside `social_target_difficulty`
(`social_defense_tiers`, the `social_defense` levers: `tier` on every social check against
the holder, `subtle_tier` only when the caller says the action is subtle, `trusted_tier`
only when the target holds a live thread anchored on their own relationship toward the
actor). The function takes the keyword `subtle` (default False): the scene path passes it
for an action whose template defaults to a whisper, however it is delivered, the combat
verb roll passes it for Demoralize and Taunt (`SUBTLE_SOCIAL_MANEUVERS`), and standoffs
leave it False. The terms are added before the function's one bound (never below 0), and a
target with no sheet reads none. The ROLLER's card raises their rank
(`social_rank_shift`, the lever `check_rank` / `social`) on a check whose category
`is_social`: `_compute_check_breakdown` passes it to `resolve_standing(...,
roller_rank_shift=)`, which moves the roller's band position whole ranks
(`shifted_position`) before the two sides are compared, so the roll, the preview and the
check card agree. The roll's points are unchanged, and no modifier line is added: the
raised rank shows where the rank is shown. A check type's target named `allure` or
`majesty` also carries one EQUIPMENT line for what a card's gear percent adds
(`gear_percent_bonus`, see `mechanics.md`, "Levers").

`social_target_difficulty` (`world/checks/social_target.py`, #4145) is the one difficulty
function for a character acting socially on a character. It returns a `SocialDifficulty`
(difficulty, actor-side contributions, eased bands), not an int. Scene social actions call
it too (`_graded_scene_difficulty`, passing the defender's increment, which keeps a PC's
resist-effort development award and fatigue at the scene call sites; relationship-gated
Allure stays at scenes' check-modifier time, `perceiver_sheet` is not passed there, and
combat and standoffs do not apply it yet). Combat's
`_social_combat_difficulty` (`world/combat/services/`, backing Demoralize/Taunt/Parley)
and the standoff verbs call it with `level_override`, because a `CombatOpponent`'s authored
`level` isn't reachable through its `objectdb`'s class-level rows (an ephemeral NPC has
none). Without the override, a boss's morale defense always floored at level 1 even though
the same opponent's offense already opposed PC checks at its real level via
`level_opposition`.

**`award_development` (#3066).** `compute_resist_increment` never rolls (ADR-0019
keeps the one dice roll inside `perform_check`/`resolve_challenge`), so it can't
thread `effort_level` into a `perform_check` call the way combat/scene offense
checks do. `award_development: bool = False` opts a call site into awarding the
defender Composure development points directly via the same
`_award_check_development` chokepoint `perform_check` uses internally — #3039's
intent covers both sides of an opposed check. Only the two scene call sites that
charge the defender real resist fatigue for a player-*declared* effort
(`_compute_difficulty_override_for_primary` / `_compute_target_difficulty_override`
in `world/scenes/action_services.py`) pass `True`. Combat, standoffs and the scenes' NPC
passive resist (`_npc_passive_resist_increment`) do not. Their `"medium"` effort is a hardcoded passive-resistance band standing in
for an undeclared resistance, not a real choice, so awarding dp there would be phantom
accrual for an opponent (sometimes a persona-backed PC mirror) or an NPC who spent
nothing.

`resolve_target_difficulty` (`actions/effects/base.py`) also uses
`compute_check_rating` directly to get a target's resistance rating for
`target_difficulty` — replacing an earlier version that rolled a throwaway
`perform_check` and discarded the outcome, which had the side effect of
silently burning the target's rollmod.

Combat wires `level_opposition` at two call sites — offense (`focused_opponent_target
.level`) and NPC-attack defense (`opponent_action.opponent.level`, the
inverse direction: the attacking NPC's level sets the defending PC's difficulty). See
`docs/systems/COMBAT_DEFENSES.md`.

**Clash is the deliberate exception.** `world/combat/clash.py`'s clash-contribution roll
still passes `target_difficulty=0` — a clash is a symmetric contest (both sides roll their
own check and the results are compared, the same shape as `_resolve_joust_pass`'s
`success_level` gap), so each side's level already rides its own roll and an opposition
term would double-count it. See ADR-0166.

---

## Tier jumps (#5093)

Power jumps sharply on crossing into a new tier of levels: going from level 5 to 6 gives far more
points than 4 to 5, and 10 to 11 more than 9 to 10 (owner ruling 2026-11-15; spec decision 16). The
ranks rise by the same points (#6080, ADR-6080), so level N's strength is always where rank N
starts and a level-N enemy stands at rank N.

- **`LevelTier(start_level, bonus_points)`** (`world/checks/modifier_models.py`, admin "Level
  tiers" with the bonus shown against one level's width): one row per tier, `start_level` unique. The seed
  (`seed_level_tiers`, only into an empty table) writes level 3 at 0 points (no jump, one edit away) and levels 6, 11, 16, 21 and 26 at 24 points each
  (three times the seeded 8-point width). Staff set every row separately. Migration
  `0440_level_tier_rows` writes the same rows on a database that already has CHECK baselines and
  no tier rows, so production gets them.
- **`tier_bonus(level, table=None)`** (`modifier_values.py`): the sum of `bonus_points` over every
  tier whose start level is at or below `level`; 0 with no rows. `load_tier_table()` loads the
  rows in one query and the resulting `TierTable.bonus(level)` reads them in memory.
- **Counted in full, once, wherever a level's strength is read:** `level_points` (a character's
  level term: share x baseline, plus the bonus), `level_opposition` (an NPC), `difficulty_points`
  (every staff-set difficulty level), and the tuning panels' example totals (the standoff profile's
  same-level roller, the modifier pile's baseline) and the unmet-surroundings penalty's "typical
  roll". A player character who is the obstacle gets it through her level term only, so it is
  never added twice. `difficulty_level_for_points` inverts the strengths, so a level just across a
  tier start sits the whole bonus above the one before it.
- **Not changed:** `level_width`, `difficulty_step_points`, modifier sizes and the vow step, so
  buff sizes stay the same inside a tier.
- **Result with the seeded rows:** a level-6 character with ordinary skills (skills supply the
  half of her baseline the level term leaves) is 1 rank above a level-5 NPC, as a level-5 character
  is above a level-4 NPC. A level-6 character with weak skills still has the whole 24 points. The
  result charts still clamp outside -8 to +6; that is intended.

## Authored difficulty as a level (#5093)

Staff author a difficulty as a level, never as points. Three helpers in `world/checks/services.py`
turn the stored number into the points a roll meets:

- `level_strength(level)`: a level's CHECK baseline plus its tier bonus, the one place the two are
  added (the admin, the analytics panels, the surroundings penalty and the Scaling panel read it).
  `difficulty_points` is the same number read as an authored difficulty.
- `difficulty_points(level)`: a standalone difficulty. The level's CHECK baseline plus its tier
  bonus (see "Tier jumps"), so a level-N lock is rolled at the rank a level-N NPC stands at. Level 0 is no difficulty (0 points); a level above the top baseline
  reads the top baseline; a database with no baseline rows reads 0.
- `difficulty_step_points(tenths, at_level)`: a difficulty added on top of another one, or a
  per-step increment, in tenths of one level's width at `at_level` (the base difficulty's level,
  the opposing caster's level, or the character's own). Rounded half up; negative tenths keep
  their sign; a level below 1 uses level 1's width.
- `difficulty_level_for_points(points)`: the inverse, the level whose baseline is nearest
  `points` (ties to the lower), for a difficulty a rule computes at runtime in points (a smear's counter-clue)
  and has to store where staff author a level.

`difficulty_points`, `difficulty_step_points` and `level_points` each take an optional `tables`
(`load_difficulty_tables()`: the CHECK baselines and the level tiers, two queries), so a loop over
many levels loads the rows once; `level_points` also takes a `level_share` read once by the
caller.

Columns named `*_level` are standalone (a lock's detect and disarm, a condition's cure and
resist, a recipe, a task or offer, a mission support move, a ritual, the survivability checks).
Columns named `*_tenths` are increments (a condition's break-free and subtlety on top of the
caster, a compulsion's difficulty per severity, a flee tier's modifier, the vitals per-percent
scaling, the escalation per-level step). The conversion that carried the old point values across
(migrations 0416 to 0424, three expand, convert and contract triples) mapped a point difficulty to
the old nine-rank ladder's rank (thresholds 0, 10, 25, 50, 80, 115, 155, 200, 250), then to the
level whose new baseline is nearest that rank's old threshold (levels 0, 1, 2, 5, 9, 13, 18, 24,
30), and an increment to tenths at two tenths a point (the old ladder spent five points a level).
Not converted: `MovementConfig.reaction_difficulty_step` (its integer also scales fatigue and
anima cost per reaction), the agriculture pool-size ramp (it adds to a `DifficultyChoice` band
value), the recorded results `difficulty_points`, `resolved_difficulty` and
`snapshot_target_difficulty`.

---

## Resolution Pipeline

```
1. Weighted trait points
   For each CheckTypeTrait, then each extra_traits term (#4450):
     raw_value = handler.get_trait_value(trait.name)
     weighted_value = int(raw_value * weight)
     points += PointConversionRange.calculate_points(trait_type, weighted_value)
   With a stat_override and exactly one stat among the rows and the terms (#5394), that
   stat is skipped and the override's value is scored at its weight instead.

2. Aspect bonus from path
   latest_path = CharacterPathHistory (most recent)
   For each CheckTypeAspect with matching PathAspect, a non-zero match:
     match = check_aspect_weight * path_aspect_weight * one level's width at character_level
   bonus = round_half_up(best match + average of the other matches)   # #4775
   Staff may list every aspect that plausibly applies; a character matching several gets
   the best one in full and the average of the rest, never the sum of all of them.

2.4. Level points (#2707, #5093): CheckScaleConfig.level_share x the CHECK baseline at
   character_level (``level_points(level)``, rounded half up) plus the level's tier bonus
   (``tier_bonus(level)``, added in full, never multiplied by the share), on EVERY check.
   Level was previously only reachable through the aspect bonus above, which is zero
   unless the CheckType has an authored CheckTypeAspect matching the character's Path
   -- so on most checks level did nothing. This is a guaranteed term, additive with
   (not a replacement for) the aspect bonus. With share 0.5 and a level-11 baseline of 98
   the term is 49; skills and stats supply the other half of the climb. 0 at level 0 and
   where no CHECK baseline rows exist; above the top row it reuses the top baseline. At level 6
   with the seeded tier the term is 29 + 24 = 53.
   ``CheckScaleConfig`` is a pk-1 singleton (``get_check_scale_config``); the seed writes 0.5.

2.5. Capability points from authored CheckTypeCapabilityModifier rows (#2505)
   No authored rows on check_type -> 0, capability oracle never called (curated gate).
   character.sheet_data missing -> 0, never raises.
   capability_points = int(sum(
       row.weight * capability_points_from_innate(sheet, row.capability)
       for row in check_type.capability_modifiers.all()
   ))  # truncated toward zero ONCE, after summing every row -- never per-row
   # Scored as DEVIATION from the innate level (#2704, ADR-0164 D3), not the raw
   # value -- an unimpaired character (effective level == innate level) contributes
   # exactly 0 to every check that reads the capability, so authoring a
   # capability across many checks never inflates them. The deviation is levels,
   # read as points at the holder's level (levels_to_points, #5350, ADR-5350-B).
   # `_capability_point_allocation` is the ONE place this arithmetic is computed;
   # collect_check_modifiers's CAPABILITY provenance calls the same helper and
   # allocates the same truncated total back across rows by largest remainder
   # (now handling mixed-sign rows), so recorded contributions always sum to
   # exactly capability_points (#2505 fix).
   # Counted ONCE (#4453): the roll path owns the points. The aggregator's CAPABILITY
   # contributions are provenance; callers that feed a ModifierBreakdown into
   # extra_modifiers (perform_check_with_modifiers and every direct caller) use
   # ModifierBreakdown.extra_modifiers_total, which excludes CAPABILITY. `.total` is the
   # full recorded shift (provenance), never a roll input.

3. Total = trait_points + specialization_points + aspect_bonus + level_points + capability_points
   + extra_modifiers
   (perform_check_with_modifiers' extra_modifiers is the breakdown's tapered
   extra_modifiers_total, #4594: a pile of one kind counts each extra at 7/8 of the
   previous, never below 2/3, when ModifierTaper rows exist)

4. Band positions and the slide (#4601, world/checks/slide.py resolve_standing):
   each total -> its rank (from the CHECK baselines) and band position (rank number + share)
   difference = roller position - target position (fractional)
   chart = floor(difference), slid by the remainder toward the next chart
   (both totals count every point, modifiers included; #4723 removed the hopeless pin)

5. The slid chart: each "at least X" chance of the chart's own outcomes moves toward the
   next chart's (its extra outcomes counted as the nearest outcome this chart has)

6. Roll 1-100 (random.randint), plus a fraction inside the face (random.random)
   rollmod = get_rollmod(character)
   effective_roll = clamp(roll + rollmod, 1, 100)
   position = effective_roll - fraction  (an unslid chart reads only the face)

7. The slid chart's band at that position -> CheckOutcome; outcome guarantees after,
   capped at the chart's best outcome (vow perks with a situation context; niche botch
   immunity on every check, see "Niche botch immunity" below)

7b. The lift (#5381): outcome_lift tiers up the whole tier table, stopping at the top tier;
    0 by default (see "Outcome tiers and the lift")

8. Return CheckResult dataclass
```

---

### Niche botch immunity (#4386, ADR-4386)

A character whose niche is a kind of check cannot botch at it when a source they hold grants
botch immunity there. It is the second source of the botch floor ADR-0152 built for covenant
vows, and it shares that floor.

- **Authoring.** Staff create a `ModifierTarget` in the `botch_immunity` category
  (`BOTCH_IMMUNITY_CATEGORY_NAME`) with exactly one scope: `target_check_category` (every
  check type in a `CheckCategory`) or `target_scope_check_type` (one `CheckType`). Any modifier
  source can then grant it: a `DistinctionEffect` (written as `CharacterModifier` rows by
  `grant_distinction`), a `ConditionModifierEffect`, an achievement, an alternate form, or a
  `CraftingRecipeModifier` on a worn crafted item. Facets and mantles do not reach it (the
  equipment walk's categories are fixed). A Path grants no modifiers, so a Path niche goes
  through a distinction granted in character creation.
- **Who is immune.** `is_botch_immune(sheet, check_type)`: the sum of `get_modifier_total`
  and `get_condition_modifier_total` over `ModifierTarget.botch_immunity_targets_for(check_type)`
  is positive. The amount does not matter, and a condition's stage multiplier never scales the
  condition's part (`unscaled=True`): an immunity is yes or no (#5424).
- **The floor.** `_apply_outcome_guarantees(character, outcome, chart, situation_ctx,
  check_type)` checks this only on a raw botch, before the vow perks' situation-context
  requirement, so it applies on every rolled check (the dice path and the forced-outcome path).
  An immune character's botch adds `BOTCH_SUCCESS_LEVEL_MAX + 1` to the same floor list as the
  vow perks, and the one `_lowest_outcome_at_or_above` call picks the chart's least-bad outcome
  at or above it. This route never raises a result above Failure; a vow `TIER_FLOOR` still can.
  A raised botch is a Failure in every respect: a consequence pool reads its Failure row.
- **Display.** Nothing is announced to the room; onlookers see an ordinary Failure.
  `collect_check_modifiers` adds one value-0 `ModifierSourceKind.BOTCH_IMMUNITY` line,
  "Cannot botch: <source>", per source (`botch_immunity_sources`) on every in-scope check of an
  immune roller, whether or not that roll was a botch. The lines change no total.
  `ConsequenceOutcomeSerializer` shows them to the roll's own player and staff and hides them
  from everyone else, and the roll breakdown prints them with no number.
- **Previews.** `botch_floor_level(levels)` gives the level a botch rises to on a chart.
  `compute_matchup(botch_immune=True)` (the tuning dashboard's checks panel) and
  `EvalContext.botch_immune` (`matchup_bands`, the magic outcome preview) count a botch as that
  level. `chart_has_success_outcomes` only asks whether success is possible and is unchanged.

---

### Resisted rolls: an NPC acts on a PC (#4418, ADR-4418)

When a story NPC uses a contested social template on a player character, the NPC does not
roll. The PC rolls `ActionTemplate.resist_check_type` (a second nullable `CheckType` FK
beside `check_type`) through the same `perform_check` pipeline above:

- **Difficulty.** `scenes.action_services._resisted_difficulty` is
  `compute_check_rating(npc_character, template.check_type)` plus
  `DIFFICULTY_BAND_STEP * template.difficulty_tier_modifier`: the NPC's own rating in the
  action, passed as the PC's difficulty override.
- **Outcome.** `checks.services.mirrored_outcome(outcome)` reads the PC's `CheckOutcome` from
  the NPC's side: the row whose `success_level` is the negation, else the nearest row on the
  same side of zero (milder on a tie); a zero outcome mirrors to itself. The mirrored outcome
  only selects the template's consequence pool; the resolution wheel shows the PC's own
  roll.
- **Content.** A single-target social template with no `resist_check_type` (or no consent
  category) is refused as an NPC action on a PC and listed on the Required content
  dashboard as `npc-resist-checks` (`web/admin/tuning/required_content.py`). The
  default-rows button fills a blank one with Composure (#5662), the check every defender
  resists with (ADR-4720).

The flow around it (consent, resist-only, effort) is in `docs/systems/scenes.md`.

## Result charts (#2707, #4593)

`ResultChart` rows are keyed by rank difference (`roller_rank - target_rank`, ADR-0165).
Fifteen are seeded, -8 to +6 (`world/seeds/checks.py`); the roll (1 to 100) lands on a
`ResultChartOutcome` band. A difference with no row snaps to the closest chart, so
anything below -8 resolves to chart -8 (there is no clamp).

- **Monotonic.** Every "at least X" chance (Partial Success or better, Success or
  better, and so on) is non-decreasing as the rank difference rises. Data migration
  `0284` made the smallest repair to production, moving only the Failure / Partial
  Success boundary on charts -4 and -2, so Partial Success or better is 55% on every
  chart from -5 to -1.
- **Chip charts.** -6 keeps 1% Success and -5 keeps 5% (#2707).
- **Impossible zone.** Charts -7 and -8 (both named "Impossible"; -7 holds Critical Failure,
  Failure and a small Partial Success, -8 failures only) have no Success (1). The odds are
  example rows for the owner to tune. `chart_has_success_outcomes` is False there, and the
  approach is listed to the player with the difficulty word Impossible on its check card, not
  dropped from the available-actions lists (`world/mechanics/services.py`).
- **Difficulty words (#5373).** Each seeded chart carries the difficulty word players read:
  Trivial (+6, +5), Easy (+4, +3), Normal (+2, +1), Hard (0, -1), Daunting (-2 to -4),
  Harrowing (-5, -6) and Impossible (-7, -8), from `_CHART_NAMES` in `world/seeds/checks.py`.
  Previously the seed named a chart "Difficulty +2" and chart -7 "Failure -7". Data migration
  `0498` renames a chart only while it still carries that exact placeholder name, so a chart
  staff renamed is left alone. A screen shows a chart's name and the whole rank gap, never a
  number of points.
- **Guard.** `src/integration_tests/fuzz/test_band_and_slide_properties.py` (`TheSeededCharts`) fails
  if any "at least X" chance falls between neighbouring charts, if an impossible chart sits
  above a winnable one, or if a difference below -8 stops resolving to chart -8.

## The slide (#4601, ADR-4601-A; the pin removed by #4723, ADR-4723-A)

`world/checks/slide.py` is the one implementation; `perform_check`,
`preview_check_difficulty`, the outcome wheel and the tuning dashboard all read it.

- **Band position** (`band_position(points)`): the rank a total reaches and how far it is
  through that rank's band. `load_ranks()` builds the ladder (`RankStep(rank, name, min_points)`)
  from the `CheckRank` names joined to the CHECK lane's level strengths: rank N
  starts at level N's baseline plus its tier bonus (`strength_table()`, #6080), rank 0 at 0 and
  rank -N at minus that strength. With the seeded baselines (18 + 8 x (level - 1)), 40 points is "Competent (rank 3), 75% toward Rank 4". The top
  rank has no next rank (share 0); 5 points is rank 0 with rank 1 next. A total
  below the lowest rank reads as the lowest rank, and one past the top as the top. A rank with no
  `CheckRank` row has no name and reads by its number ("Rank 31"). `points_to_rank(points)`
  (`world/checks/levels.py`) reads the same level strengths as a fractional rank, and raises
  `ModifierConfigError` with no baseline rows or past the top row; combat damage uses it for the attacker's and the defender's rank.
- **Fractional difference.** Roller position minus target position. The whole part picks
  the chart; the remainder is how far it slides toward the next.
- **The slide** (`slide_chart`): each "at least X" chance of the chart's own outcomes moves
  in a straight line toward the next chart's. An outcome the next chart has and this one
  lacks counts as this chart's nearest outcome by success level (the lower on a tie), so
  no outcome appears early: on chart -1 at 50%, Success or better is 31% (22% sliding
  toward 40%) and Critical Success stays 0% until difference 0. A difference below the
  lowest chart sits at 0% of it; one at or above the highest chart is unslid.
- **One roll.** The d100 face (with rollmod, clamped 1 to 100 as before) plus a fraction
  inside the face. Unslid, every face lands where it always did; slid, every point of a
  modifier moves the odds.
- **No pin (#4723, ADR-4723-A).** The chart comes from both sides' full totals,
  modifiers included, so a big enough buff or pile of buffs lifts a check off charts -7
  and -8 like any other. Buffs that stay short of the next rank leave the roll on its
  chart, and the slide never shows an outcome that chart lacks, so a check on an
  impossible chart has no Success outcome until its total reaches a chart that has one.
  `preview_check_difficulty` grades the same full total, so an approach is listed
  Impossible only while its current total lands on a chart with no Success (1).
- **Guarantees capped.** `_lowest_outcome_at_or_above` returns the chart's best outcome when
  the chart has nothing at the floor (a Success floor on chart -7 gives Partial Success);
  the global outcome table is only the fallback when there is no chart.
- **Result text.** `CheckResult.rank_text` / `standing_text` hold the two ranks as text; no
  screen or command prints them today. A roll in a scene prints its
  check line, `[Check name · Hard (-1)] <who>: <result>.`, from `world/checks/text.py`
  (see "The text form of a check" below), with no points and no ranks.
- **Guard.** `integration_tests/fuzz/test_band_and_slide_properties.py` checks that, across every chart in quarter
  steps, no "at least X" chance falls, and that a slide at 0% reproduces the authored chart.
  The journey is `integration_tests/test_every_point_counts_journeys.py`.

Slices (c) and (d) of #4551 (unified modifiers with a taper, the vow size shift) build on
this.

## One check display (#5373, ADR-5373-A)

Every check a player makes or watches is described by one service before the roll and one
stored line after it, and is drawn by one set of components. Previously each feature wrote
its own difficulty text, modifier list and wheel; one screen showed "difficulty 8". Now a
feature calls `describe_check` (before the roll), records the roll so its line travels with the
Interaction (after), and draws both with the components in `frontend/src/checks/`. A difficulty
is the result chart's name plus the whole rank gap, never a number of points.

### The describe service and the check card (`world/checks/display.py`)

`describe_check(character, check_type, target_difficulty, consequences=(), *, ...)` returns a
`CheckCard`. It takes the inputs a roll takes (extra modifiers, effort, fatigue, specialization,
level and stat overrides, scene, extra contributions, extra traits) and reads the same modifier
seam as the roll: `collect_check_modifiers` when the caller passes no `breakdown`, or the
caller's own `ModifierBreakdown` when it gathers its own (challenges and standoffs do; a caller
whose roll is a bare `perform_check` passes an empty one). It rolls nothing, spends nothing and
announces nothing. A caller building several cards passes `value_table` and `hidden_ids` once.
`describe_checks(character, check_type, difficulties, ...)` returns the card at each of several
difficulties, reading the roller's side once (a compulsion's priced actions use it through
`compulsion_check_cards`). `earlier_rows` are the consequences of rolls made before this one in
the same action (a gated template's gate pools, `actions.services.gate_consequences`): the card
lists none of their outcomes, but a level at which one of them can kill is marked `can_kill`,
with no chance when only a gate reaches it.

| Part of the card | What it holds |
|---|---|
| `check_name` | The check type's name. |
| `difficulty_word`, `rank_gap` | The name of the chart the roll is read on, and `chart_difference` from `resolve_standing`. Both are `None` for a contest (`target_difficulty=None`) or when no chart is found. |
| `results` | One `CardResult` per success level, best first: the level's name, `chance_percent`, `can_kill` and its `outcomes`. The levels are the union of the slid chart's bands and the success levels of the consequence rows; a level only the rows have shows a chance of 0. |
| `outcomes` | One `CardOutcome` per consequence row at that level: its label (`None` while hidden), `hidden`, `can_kill` and `weight_percent`, its share inside the level. |
| `can_kill` | True when any row, or a gate row in `earlier_rows`, could kill the roller (`killing_consequence_ids`, #5664; see "Results that can kill"). A card shown to somebody other than the roller reads the `character_loss` tick only, so it says nothing about the roller's health. |
| `modifiers` | The modifier lines left after `visible_modifier_rows`, each a label, a size word and a direction. The card carries no total. |

Chances come from the slid chart's bands, rounded to whole percents by largest remainder so they
sum to 100 (`chance_percents`); a band with any chance shows at least 1, and the point is taken
from the largest band. `CheckCardSerializer` is the wire shape (`CheckCardData` on the frontend).
`describe_challenge_check` (`world/mechanics/services.py`) builds the card of a challenge
approach from the same inputs `resolve_challenge` takes; `AvailableAction.check_card` and
`PlayerAction.check_card` carry it to the screen. The listing builds cards only on request:
`get_available_actions(..., with_cards=True)` calls `attach_check_cards`, which reads the
difficulty tables, value table, consequence rows (one query per row table however many approaches
share a template), consequence pools, skill terms and gathered modifiers once per listing
(`ChallengeCardLoads`, `load_challenge_cards`) and reads nothing for an action whose prerequisite
failed. The default is `False`: a caller that only matches an action (dispatch re-validation,
deferred round resolution, reactions, plummet) builds none. `get_player_actions` and
`stunt_options` take the same keyword (`get_player_actions` defaults to `True`, since it is the
list a screen shows), and the target menu builds cards only for the entries on its target.

**Modifier lines.** `modifier_size(value, own_size, roller_level, table)` turns a modifier's
counted value into a `ModifierSize` word (Minor, Moderate, Large, Exceptional, Paramount): a
modifier with its own size reads as that size; otherwise each size's worth at the roller's level
(at least 1) is read from the value table, and the nearest worth to the value wins, the smaller
size on a tie. A value above the largest worth reads as the largest size, and a value of 0 leaves
the line off, except the "Cannot botch" row, which is kept as a note with no size. When the value
table gives no size a worth, the line keeps its label and direction with an empty size word (the
payload field `size` is `""`, never "Minor"), and the roller's list and the card read the same
rule because both go through `modifier_lines`. The direction is `bonus`, `penalty` or `note`. `modifier_lines` applies this to every row, reading each
contribution at the value it counted for after the taper (`ModifierBreakdown.counted_values`), so
the card and the after-roll list read a modifier alike. `visible_modifier_rows` is the one
visibility rule for modifier rows, used by the card and by the stored outcome's serializer;
`STAFF_ONLY_SOURCE_KINDS` and `ROLLER_ONLY_SOURCE_KINDS` list the kinds it limits.

### Results that can kill (#5664, ADR-5664)

Staff tick **Can kill** (`Consequence.character_loss`) on a result that can kill the character who
rolled. What the tick does depends on whether the result deals damage of its own:

| The drawn result | What happens |
|---|---|
| Ticked, no `DEAL_DAMAGE` effect | A **lethal hit** on the roller: their health goes to 0, then one blow of the level past it. |
| Ticked, with a `DEAL_DAMAGE` effect | Only its own damage. |
| Not ticked, with a `DEAL_DAMAGE` effect | Its own damage, which can still take the roller below 0. |

In all three, anima may block what passes 0 (`docs/systems/magic.md`) and the death check
follows what gets through.

- **`deal_lethal_hit(target, level, *, source_character=None)`** (`world/mechanics/effect_handlers.py`)
  deals the hit. The blow is the middle of the level's damage range after the target's protection,
  and at least 1. A target with no vitals, or one already dead, takes nothing.
- **`apply_resolution(pending, context, *, deals_lethal_hit=True)`** deals it for a ticked result
  through `deal_outcome_lethal_hit`. The level is `context.hit_level`, else the level of the
  roller's scene. A mission step applies its results itself and calls `deal_outcome_lethal_hit`.
- **An item used with no roll** deals the hit for each of its ticked results. It lands on the
  character the item is used on, and names the user as the cause when that is somebody else.
- **Callers that settle a death themselves** pass `deals_lethal_hit=False`: Soulfray, the vitals
  pools behind the death check, bleeding out and abandonment. Their `die` row is the death.
- **The warning.** `killing_consequence_ids(character, rows, *, has_target=False)` picks the rows
  that could kill this roller now: a ticked row with no damage of its own, or a row whose damage
  after protection is more than the roller's health. Damage aimed at a target lands on the
  roller when the check has no target (`lands_on_roller`), so the card counts it then. The
  roller's own card and the telnet and web confirmation use it. The wheel reads the tick only,
  because the whole room watches it.

**A botch is never milder than a failure (#5664).** Some pools harm the character's body:
knockout, wounds, the death check, bleeding out, abandonment, being surrounded, a dream's peril and
Soulfray. When a roll lands on a failure tier that such a pool has no row for, it draws among the
rows of the pool's nearest milder failure tier, never a Partial Success. The roll keeps the
tier it landed on. A caller asks for this with `harms_body=True` on `select_consequence`,
`select_consequence_from_result` or `roll_and_announce`. Every other pool keeps the rule under "Outcome tiers and the lift": a tier with no row does nothing.

### What a card and a roll read from memory (ADR-5373-D)

The card and the roll share these reads, so a repeat read of an unchanged row costs no query.

| Rows | Where they are kept | What clears them |
|---|---|---|
| `CheckRank`, `ModifierLevelBaseline`, `LevelTier`, `ModifierTaper`, `ModifierSizeFraction`, `ModifierValue` | `core.table_cache.cached_table_rows`, as value tuples per lane (`load_ranks`, `load_baselines`, `load_tier_table`, `load_taper_rules`, `load_value_table`) | a model `save()`/`delete()` (`TableCachedModel`); `QuerySet.delete`, `update_with_reason`, `bulk_update_with_reason`, `bulk_create` (`ArxSharedMemoryQuerySet`); the admin data import |
| A check type's trait, specialization, capability and aspect rows | `CheckType.cached_trait_rows`, `cached_specialization_rows`, `cached_capability_rows`, `cached_aspect_rows` | the row's `related_cache_fields` on save and delete; a queryset or cascade delete is pruned on read; the admin data import |
| A result chart's bands | `ResultChart.cached_outcome_rows` | the same, and a band's save or delete also drops the chart cache |
| A condition's and a stage's check modifiers and outgoing-damage rows | `cached_check_modifiers`, `cached_damage_dealt_modifiers` | the row's `related_cache_fields`; `OwnerCachedQuerySet` for queryset writes (these rows are not identity-mapped); the admin data import |
| A condition's stages | `ConditionTemplate.cached_stages` | `ConditionStage.related_cache_fields`; pruned after a delete; the admin data import |
| A character's class levels (`get_character_path_level`) | `CharacterSheet.cached_character_class_levels` | `CharacterClassLevel.related_cache_fields`; pruned after a delete; `invalidate_class_level_cache` |

An empty table read is never kept, so a database with no tiers or no taper rows reads that table
again each time. A write inside a transaction clears its caches again on commit, so rows another
connection read before the commit are not kept (`forget_table_reads`,
`RelatedCacheClearingMixin.clear_related_caches`). The combat simulator and a failed admin data
import roll rows back on purpose, so they drop the table reads and the chart cache afterwards, and
the import also drops every owner's row list. None of these caches sees a write made by another
process, raw SQL, Django's `loaddata` into a populated table, or any other transaction that rolls
back after a read inside it.

`collect_check_modifiers`, `describe_check` and `describe_checks` take `active_conditions`: a
caller that already holds the character's active instances (the encounter read) passes them, and
they are read again only when one has lapsed and must be removed.

### The after-roll line and the stored roll

A roll is recorded with `record_consequence_outcome(..., check_result=result)`, normally through
an `on_created` callback handed to `record_interaction`: `roll_recorder`
(`actions/definitions/scene_checks.py`) links the row through `action_interaction`, and
`combat_roll_recorder` (`world/combat/interaction_services.py`) links it through
`combat_interaction`. An extreme botch or an unlikely critical success recorded this way also kindles
those the line reaches (#5618, `magic.md` "Clear moments"). A cast's own roll passes `is_cast=True`.
Its caller then kindles those who noticed the cast. `ConsequenceOutcome` took two fields (migration `0497`): `rank_gap`, the
whole rank gap the roll was read on (null for a contest or a roll with no chart), and `outcome`,
the success level the roll resolved to. `ConsequenceOutcomeModifier.size` holds a modifier's own
size when it has one. Saving or deleting an outcome drops the linked Interaction's cached list of
recorded rolls, so the next read reloads it.

- **`CheckLineSerializer`** is the public part of a stored roll: `outcome_id`,
  `roller_persona_id`, `roller_name`, `check_name`, `difficulty_word` (the chart's name at `rank_gap`), `rank_gap`, `success_level`,
  `success_level_name`, `outcome_label` (the selected consequence's label as `outcome_words` in
  `world/checks/text.py` reads it: the code's own seeded keys become sentences, `no_effect` becomes
  empty, staff's words are unchanged; `Consequence.label` itself is a lookup key and stays), `can_kill` (the
  selected consequence is ticked) and `is_critical` (the level is at or above
  `CRITICAL_SUCCESS_TIER_MIN_LEVEL` or at or below `BOTCH_SUCCESS_LEVEL_MAX`). It carries no
  modifier field and no character sheet id, so it is the same for everyone who receives it. A
  sheet id would tie a mask to the same character's other faces. The face is stored on the roll
  when it is recorded (`ConsequenceOutcome.roller_persona`, migration `0499`, set from
  `roll_face`: the Interaction's writer persona when its sheet is the roller, else a persona that
  Interaction targets that is the roller's, else the face the roller presents at that moment,
  since a narrator's combat row names neither). `roller_personas` reads the stored face; a row
  with none is named from its Interaction's faces and otherwise has no name. The face worn today
  never names an old roll.
  The web client treats a roll as the viewer's own when `roller_persona_id` is one of the played
  character's persona ids (`useViewerPersonaIds`).
- **`check_lines`** is that serializer applied to the rolls recorded against an Interaction
  (`InteractionListSerializer.get_check_lines`), on the REST feed and on every live
  Interaction payload, sent to everyone the row reaches.
- **`ConsequenceOutcomeSerializer`** extends the line with the roller's detail. `modifiers` is
  the roll's modifier lines, empty for everyone except the account playing the roll's character
  and staff; `roll_breakdown` follows the same rule, and `character` (the roller's sheet id) is
  null for everyone else. `modifier_total` and `outcome_display` are
  gone from the serializer.
- **Who may read a stored roll** (`ConsequenceOutcomeViewSet`, `GET /api/checks/consequence-outcomes/`):
  staff read every row. Anyone else reads the rolls of characters they play, the combat rolls and
  challenge rolls of scenes they take part in, and the rolls recorded against an Interaction in a
  scene they take part in that the feed shows them
  (`Interaction.objects.readable_by(..., in_scenes=<their scenes>)`, which narrows every read of
  the partitioned table to those scenes). The readable set is one union of narrow arms
  (`ConsequenceOutcomeViewSet._readable_outcome_ids`), each selecting outcome ids and matching
  Interactions to outcomes through the outcomes' own indexed columns. A join from each outcome
  into the partitioned table raised the planner's cost estimate to about 14 million, which
  started JIT compilation: one roll took about 31 seconds on PostgreSQL 17 (0.07 s with JIT off).
  The same read now takes about 10 ms with JIT on. `integration_tests/test_readable_rolls_journeys.py`
  keeps the previous query as a reference and checks both find the same rolls for every player.
- **No filter, ordering or field links a face to its character.** A stored roll names its roller
  by the face it was made under. The `character` filter of the stored-roll list answers only for
  staff and for an account playing that character; for anyone else it returns no rows. The list
  has no ordering or search parameters, `character` in the serializer is null for everyone but the
  roller and staff, and the roll's Interaction names only the face.
- **Endpoints for the card** (`world/checks/views.py`): `GET /api/checks/difficulty-words/` (any
  signed-in player) lists the GM's six words; `GET /api/checks/call-preview/` (a GM or staff, who
  must also run the named scene unless staff; at most 30 targets) returns a called check as each named roller will see
  it; `GET /api/checks/card/` (any signed-in player)
  returns the card of a catalog check at a GM word for one of the requester's own characters.
  None of them writes or rolls.

### The one selection function

`select_consequence_from_result(character, check_result, consequences)`
(`world/checks/consequence_resolution.py`) is the one place that groups consequence rows by
outcome tier and draws among them by weight. A plain `Consequence` is wrapped as a
`WeightedConsequence`. It returns a `PendingResolution` holding the check result carrying the
resolved success level (the selected row's tier), the selected row, `rows` (every row as passed
in) and `hidden_ids` (the rows whose condition nobody has discovered yet). A level with no rows
keeps a synthetic unsaved `Consequence`. A tier above Critical Success with no rows of its own
draws among the rows of the nearest lower success tier that has some (#5381), and the check
result keeps the tier the roll landed on. When no row of the landed level is eligible, selection
falls back to the nearest level with an eligible row, the better level on a tie.
`select_consequence` rolls first, then calls it and delivers the wheel to the roller alone (or
to whoever an Interaction handed in reaches); Soulfray stage draws, mishap draws and the scene
action path all call it with their own pool.

**Announcing a pool roll (`world/checks/announce.py`).** A roll a character makes in front of
others that draws from a pool goes through `roll_and_announce(character, check_type, difficulty,
consequences, pool=...)`, which rolls, selects and then calls `announce_pool_roll`. In a fight the
roll's line is one Narrator outcome row in the fight's scene; in a room with an active scene it is
one outcome row written for the character's persona; either row carries the roll recorded against
it, so its check line and its wheel reach whoever the row reaches. In a fight the wheel goes to
the encounter's room, the room its row goes to, wherever the roller stands. In an ephemeral scene
the line is sent to the room's telnet sessions and its web frame as the roll is made
(`AnnouncedRoll.delivered`), so the roller reads it there and `unread_roll_line` gives nothing.
With neither a row nor an ephemeral scene, the wheel reaches
the roller alone and nothing is stored, and `unread_roll_line` gives the line for the caller to
return in its own response (a trap's disarm message, `UseItemResult.check_line`, the web item-use
answer's `check_line`). The acute-peril roll, a trap's disarm and its detection on entry, and an
item's on-use roll go through it, and so does the roll a battle makes when an isolated fighter
may become Surrounded (the room the fighter stands in reads the line and sees the wheel). A roll
made alone (a dream's peril roll) stays on `select_consequence` or `perform_check`: the wheel is
the roller's and the line returns in the roller's own message. A roll with no stored row returns
its line as `rolled_check_line(result, sheet)` (`world/checks/serializers.py`), the
`CheckLineSerializer` over a plain `RolledLineRow` (never a model instance: an unsaved model row
with an id comes back from the identity map as the first row cached under that id); a mission
option's own roll and its favor roll use it. A fighter's own surge roll (a taunt, a dig deep, a
hurt bonded ally) is recorded against the surge's Narrator row through `combat_roll_recorder`
(`apply_rolled_surge(check_result=...)`), so the room reads its check line.

### The wheel (`world/checks/theater.py`)

The module builds the `roulette_result` payload for a resolved check from the check's chart and
the outcomes authored for it, decides whether the wheel spins, and delivers it to everyone who
can see the roll's Interaction. A failure to deliver never breaks resolution.

- **`build_wheel_payload`** returns a two-level payload (`RoulettePayload` on the frontend):
  `title`, `roller_name`, `roller_persona_id`, `check_name`, `difficulty_word`, `rank_gap`, `levels`,
  `landed_level`, `landed_outcome_index`, `revealed_label` and `discovery`. The upper wheel is one
  entry of `levels` per success level of the roll's chart, best first, weighted in thousandths of
  the wheel from the chart's bands (the slid chart's bands when the roll slid). Each level's lower
  wheel is its `outcomes`: the rows at that level as passed in, each with a label (`None` while
  hidden), `hidden`, `can_kill`, `weight` (the lower slice's size) and `percent`. Each level also
  carries `percent`, the whole-number chance the roll's card shows for it, from the same function
  (`whole_percents`, `chance_percents` in `display.py`: largest remainder, summing to 100); the
  lower wheel's outcome percents share 100 the same way. When the landed level has no outcome of
  its own and the drawn one sits at another level (a botch in a pool that harms the body, a tier
  above Critical Success), its lower wheel lists that other level's outcomes, and the level shown
  stays the one rolled (#5664). A level that holds a row that can kill
  stays on the wheel at weight 0 and percent 0 when no band reaches it. `check_name` is the check
  type's `public_name`. The wheel lands on the resolved success level and on
  the selected outcome's index. When no band holds the resolved level, it is appended as a level
  of weight 1. With no check result (a mission's random candidates) there is one level per success
  level that has rows, weighted by the sum of those rows' weights. The client spins the lower wheel only when the landed level has more than one outcome.
- **`should_spin`** is the one rule for when the wheel spins. It spins when any row can kill, when
  a row at the landed outcome or the drawn row is ticked `theater`, or when a social action is rolled by someone who
  is not in a fight. A standoff (`is_in_standoff`: round zero with a live group) does not count as
  a fight.
- **`deliver_wheel`** takes the title, the check result, the rows, the selected row, the landed
  outcome, `hidden_ids`, the roller, the Interaction and the location. On commit, as a robust
  callback, it applies `should_spin` and sends the payload to `outcome_recipients(interaction,
  location=...)` (the audience the Interaction itself reaches). With no Interaction it sends to the
  roller alone, or to everyone in `location` when `to_room` is set. A viewer whose feed hides the
  roller's face is left out (`_accounts_hiding`: `account_ids_hiding_persona` for a block either
  way, `ic_muter_account_ids` for an IC mute of that face); the roller always gets their own. In
  an ephemeral scene no row
  carries a roll's line, so a declared challenge pushes the line to the room ahead of its
  narration, and a scene round's fallback outcome line (`broadcast_scene_outcome`) is pushed and
  stored nowhere. Every caller goes through it: `select_consequence`, challenge resolution, the
  scene action path (one wheel per rolled step, then a held Soulfray wheel), standoff verbs, vitals
  control loss, missions, worship interventions and Soulfray stage draws.
- **A hidden outcome.** A row whose consequence applies a condition nobody has discovered is sent
  with `label: None` and `hidden: True`; no other field carries its name. When the wheel lands on
  it, `revealed_label` carries the label and `discovery` carries the condition's name and who found
  it, once the condition has a discovery.

### The GM's words (`world/checks/gm_words.py`)

A difficulty word is one of six stored keys (`DifficultyChoice`: trivial, easy, normal, hard,
daunting, harrowing). Each word stands for one rank gap (`GM_WORD_RANK_GAPS` in
`world/scenes/action_constants.py`: 5, 3, 1, -1, -3, -5). `gm_word_difficulty(word, level)` is the
only way to turn a word and a level into points (#5405, ADR-5405): the difficulty is where the rank
that many ranks below the rank of `level`'s own strength starts. A level below 1 reads as 1, and
an easy word at a low level gives points below 0. A roller as strong as `level` therefore reads the
word that was picked, at every level. `held_between_gm_words(points, level)` holds a number that a
rule moved at runtime between Trivial and Harrowing at that level. `gm_words()` lists the six words
with the chart name read at each gap, and `preview_check_call` returns a called check as each named
roller will see it (each roller's row carries their own level; the word is measured from the
scene's level). The self-check, an answered call and `InvokeCatalogCheckAction` roll with it.
Edge and Setback still move one word through `resolve_band_shift`; the word printed in
the edge and setback note, the telnet situation guide and the web finder is `gm_word(key)`, the
chart name at that word's gap, never the stored label.

### What level a check is pitched at (#5405, ADR-5405)

A difficulty is never scaled to the level of the character who rolls. A check with no magic in
it takes the level of the thing rolled against, else of the scene, else 1. The exceptions are
listed under "Unchanged" below.

- **The scene's level** (`world/scenes/level_services.py`): `scene_level(scene)` is
  `Scene.level`, else the running beat's `target_level`, else 1. `scene_for_character(character)` finds the
  scene of the character's active fight, else battle, else room, and
  `level_for_character_scene(character)` is that scene's level.
- **A character rolled against** counts at their own level. A player character who is read or
  spotted counts as their full check total (`compute_obstacle_rating`).
- **A mission** uses `mission_level(template)`, the bottom of its level range and at least 1, with
  `MissionOption.difficulty_word` (default Normal) on an authored check. A contest is rolled
  against its opposing character alone.
- **A thing with its own level** (a trap, a clue, a challenge) keeps it.
- **A social action on a character** is the word at the target's level, plus only what the target's
  resist rating carries above that level's bare strength.
- **Settings that count levels above the scene's level** (0 means the scene's level): the
  knockout, death, wound and waking settings on `VitalsConsequenceConfig`, dream peril (which
  counts from whoever caused the peril when there is one), encounter
  aftermath rules, combat escalation pace, ceremony leak, and proclamations. The
  court-grant petition is not one of them: it keeps a fixed level that staff set on the offer.
- **Evidence** gathering, disposing and examining are Normal at the level of the roller's scene,
  plus `CrimeEvidence.quality` as extra points; a forgery also adds `tamper_quality`, the
  forger's work (`evidence_difficulty`, `world/justice/evidence.py`).
- **The flee setting** counts levels above the strongest active enemy, else the scene's level.
- **GM limit:** `GMLevelCap.max_check_level` bounds the level a non-staff GM may set on a scene, a
  beat, an opponent or a mission's `level_band_min`, and the level of a listener post
  (`check_level_refusal`, `world/gm/services.py`; an account with no GM row is held to 1).
- **Unchanged:** every roll that casts, breaks, resists, dispels or sees through a magic effect
  (issue #5424), which includes a covenant's emergency draw during a cast. Technique-carried
  social actions and magical disguises still read fixed points kept in their own private tables.
  Holding breath is unchanged.

### The text form of a check (`world/checks/text.py`)

Telnet prints a check as one bracketed head and a short sentence. `check_head` gives
`[Athletics · Hard (-1)]`, or `[Athletics]` when there is no word; `format_gap` writes the gap as
`+1`, `0` or `-1` (a plain hyphen in text, never `+0`; the web card draws a true minus sign) and the head names the check by `CheckType.public_name`
(`result_head_parts` and `result_head` build a rolled check's head; `head_label` is the head with
no brackets; `check_line_text` prints a line payload). `card_text` adds a title and one
"A <level name> can kill." sentence per level that can kill, worst level first. `result_text` prints
a rolled check, `[Athletics · Hard (-1)] <who>: Partial Success. <label>`. `call_text` prints a
called check: each target's prompt carries their own word, and the room's line,
`[Perception] <caller> calls for a check from <names>.`, names who was called and carries none.
Telnet is sent a roll's line wherever the web shows it as a check line: ahead of a round
challenge's narration (`tell_roll_lines_to_non_web`, `world/mechanics/reactions.py`) and ahead of
a scene action's result row, whose rolls are recorded on the row first and read back through
`tell_recorded_rolls_to_non_web`, so the line carries the outcome label and names the roller by
the face the row records. A group mission option's rolls write no row, so
`resolve_group_node` (`world/missions/services/multiplayer.py`) sends each rolled option's line
to every participant on commit as a story message, naming the roller as the group's card does
(`play._party_name`). A fight's rolls (a Strike's hit and damage rolls, an opponent's
blow's defence roll, a flee, a technique cast, a standoff verb, a fighter's aftermath roll) and a
favor invocation are recorded on the row that prints them (a secret faith's invocation is
recorded under the Devotion config's default invocation check, never the being's own, whose
staff-written name could name the being; with no default it is not recorded), and `tell_recorded_rolls_to_non_web`
reads each recorded roll back as its line (`recorded_roll_text`, named by the face it was rolled
under) and sends it through the same sender: now, ahead of the narration, for a fight's synchronous
round text (`immediate=True`), on commit for a row delivered on commit. A fighter's aftermath roll
is recorded against that fighter's own digest row (`deliver_aftermath_digests`, handed the rolls
`complete_encounter` drew), never the room's closing line, so its line is pushed live with the
digest and read again on a refetch; in an ephemeral scene it is pushed and stored nowhere. An ephemeral scene keeps no row, so a challenge, peril or
GM-invoked roll there sends its text to the room's telnet sessions (`tell_room_non_web`) and its
wheel to the room (`deliver_wheel(..., to_room=True)`). A telnet challenge whose card can kill prints `card_text` and asks the player to
send the command again; the second send rolls (`_telnet_challenge_confirmation` in
`actions/player_interface.py`, with `PendingChallenge` in `commands/pending_actions.py`).

### Discoverable conditions (#5373, ADR-5373-C)

`ConditionTemplate` takes the `DiscoverableContent` mixin, so it can name a
`discovery_achievement`. An outcome with an effect of any type that carries a condition whose
discovery achievement has no `Discovery` row and no holder is shown as hidden on the card and on
the wheel (`hidden_consequence_ids`; an achievement someone holds counts as discovered, because
`grant_achievement` makes the first holder the discoverer). When a
character first gains the condition, `_fire_condition_discovery` (`world/conditions/services.py`)
fires the discovery ceremony for that character, or for the fallback character (the roller) when
the target cannot earn achievements. The condition then reads as discovered everywhere.

## Resolution theater

The wheel is described under "One check display" above (`world/checks/theater.py`: `build_wheel_payload`,
`should_spin`, `deliver_wheel`). The frontend draws it as a flat proportional disc whose slice angles
follow each level's and outcome's `weight`, and prints each `percent` the payload carries, never a
percentage worked out from the weights. The roller's own wheel offers no skip when a level can kill;
every other viewer can skip it. With "Other people's rolls" switched off, the scene page's feed and
the wheel window both leave out a roll made under a face the viewer does not play. A roll's toast
waits for the wheel to land (`toastAfterWheel`, `frontend/src/checks/`). A wheel's frame comes on
the websocket and a REST response on HTTP, and either can arrive first, so each wheel carries a
`roll_id` and `interaction_id`, and `WheelHeaderMiddleware` (`web/wheel_header.py`) lists the wheels a
request sent to its own account in an `X-Wheels` response header. `apiFetch` records them as
expected wheels (`frontend/src/checks/wheelExpectation.ts`, the roulette slice), and `wheelHold.ts`
holds every surface that names a result until each expected wheel has arrived and landed; a wheel
whose frame never comes is dropped after `EXPECTED_WHEEL_GIVE_UP_MS`. A check line is held only by
the wheel of its own feed row. The mission lines the server tags `roll_result` wait the same way.
The action panel shows a
check card before any action that rolls, and rolls on the click after it; a social action's card
(no difficulty) sits above the target list; a standoff press shows its card with a Roll button and
the terms confirm step shows its card.

**Action-template persistence (#3823):** selected template consequences are recorded in
`ConsequenceOutcome` with `action_interaction` provenance and its partition timestamp. The
existing API exposes the action source id and includes it in scene-scoped visibility. A tier
with one effective consequence is applied directly without a second wheel.

**A deleted pose keeps its outcome (#4464):** a writer may delete their own pose within
`DELETION_WINDOW_DAYS` (`scenes.interaction_services.delete_interaction`). Both Interaction
FKs are `SET_NULL`, so the outcome survives with a null link, and
`consequence_outcome_exactly_one_source` keys the source kind on the
`combat_interaction_timestamp` / `action_interaction_timestamp` companions, which stay. A
second check, `consequence_outcome_interaction_has_timestamp`, requires a timestamp
whenever an Interaction FK is set. Readers that need the source kind read the timestamp, not
the FK.

## Internal Service Functions

```python
# These are private (_prefixed) and called by perform_check internally:

# Calculate weighted trait points from CheckTypeTrait entries
_calculate_trait_points(handler, check_type, *, stat_override=None, extra_traits=()) -> int

# Aspect bonus from character's most recent path: each matching check weight x path weight is a
# share of one level's width at `level` (#5093). The best match counts in full plus the average
# of the other matches, rounded half up once (#4775). The acting side reads it at
# the roller's level and `level_opposition` reads it at the NPC's: one sizing for both.
_calculate_aspect_bonus(character, check_type, level) -> int

# Calculate weighted capability points from authored CheckTypeCapabilityModifier rows (#2505)
# 0 with no authored rows (curated gate, never calls the capability oracle) or no sheet_data
_calculate_capability_points(character, check_type, *, extra_traits=()) -> int

# Shared arithmetic (#2505): raw per-row `weight * capability_points_from_innate` products
# (#2704, ADR-0164 D3, #5350 -- deviation from the innate level, not the raw value), truncated-toward-zero
# total, and largest-remainder allocation of that total back across rows (mixed-sign safe).
# The ONE place either _calculate_capability_points (roll path) or _capability_contributions
# (provenance path, in collect_check_modifiers) computes this, so the two paths cannot drift.
_capability_point_allocation(character_sheet, capability_modifiers) -> tuple[int, list[int]]

# Get character's primary class level (or highest, or default 1) — shared with
# progression (#2707); world.checks.services no longer declares its own copy
world.progression.services.skill_development.get_character_path_level(character) -> int

# Look up ResultChartOutcome for a roll value on a chart
_get_outcome_for_roll(chart, roll) -> CheckOutcome | None
```

---

## Admin

All models registered with appropriate admin interfaces:

- `CheckCategoryAdmin` - List with editable `display_order` and `is_social` (and a filter on it), inline `CheckType` editing, search by name
- `CheckTypeAdmin` - List/filter by `category` and `is_active`, editable `is_active` and `display_order`, inline `CheckTypeTrait` and `CheckTypeAspect` editing with autocomplete fields
- **Trial effects and save rules (#4501, spec #4343).** `GRANT_CODEX` with `grants_known` calls `grant_codex_entry` (KNOWN, not a lead); `TECHNIQUE_TRAINING` (`technique`, `training_points`, `training_meter_size`, `grants_technique_outright`) trains or grants a technique; `MAGICAL_SCARS` with `scar_is_cosmetic` queues a cosmetic Mage Scar. `Consequence.deliberately_free` + `free_reason` lift the cost rule on purpose. The rules live in `world/checks/trial_rules.py`: `effect_trial_errors` (run by `ConsequenceEffect.clean`: known only at Success+, no technique-gating entry or training on a Failure, outright only at Critical Success, no ultimate, `scar_is_cosmetic` only on `MAGICAL_SCARS`) and `consequence_trial_errors` / `Consequence.trial_rule_errors` (the whole set: a consequence that opens a technique carries a real cost - a non-cosmetic scar or a condition on the actor - unless deliberately free; training runs after the known-grant). The Consequence page's effect inline (`ConsequenceEffectFormSet`) runs the set rule; the Trial builder (slice 2) reuses it.
- **Trial builder (#4513).** `web/admin/trial_builder/` edits a mission option's whole trial on one page and asks `effect_trial_errors` / `Consequence.trial_rule_errors` over unsaved copies, so the page and the stock admin refuse the same things. One rule is the builder's alone: a trial gives a cosmetic Mage Scar only at Success or Critical Success (`web/admin/trial_builder/proposal.py`), since #5603 lets other pools give one on any result. `MAGICAL_SCARS` no longer requires `condition_template` (not read by its handler).
- `ConsequenceEffectAdmin` (#4473) - one effect on its own page (the Consequence page lists effects inline and links here). A `LEGEND_AWARD` effect names the organizations the act harmed or helped through the `NamedOrganization` inline (organization, role, base amount, "only if exposed", a staff-only estimate). The `_legend_award` handler sizes each row's base by `_tier_multiplier` of the outcome tier and passes the reactions to `create_legend_event(named_reactions=...)`; see `docs/systems/societies.md`.

---

## Design Principles

- **No check persistence** -- results are transient, consumed by flows/scenes
- **Callers own complexity** -- the resolver stays simple; goals, magic, combat, and conditions compute their own `extra_modifiers` before calling `perform_check`
- **SharedMemoryModel** for all lookup tables (CheckCategory, CheckType, CheckTypeTrait, CheckTypeAspect, CheckTypeCapabilityModifier)
- **No API endpoints** -- check types are staff-defined via admin; resolution is called programmatically by other systems
- **Outcome tiers carry verdicts** (#4378) -- code reads `CheckOutcome.success_level` (`> 0` succeeded, `< 0` failed), never the name. The five canonical tiers and their levels live in `CANONICAL_OUTCOME_LEVELS` (`world.traits.constants`); seed code gets a tier from `ensure_canonical_check_outcome` / `ensure_check_outcome` (`world.traits.services`), which creates a missing row at the right level and corrects a drifted one. Never `CheckOutcomeFactory` outside tests: its `success_level` is random, and `tools/lint_seed_factory.py` (`seed-factory` hook) rejects it.

---

## Integration Points

- **Traits app**: Uses `PointConversionRange`, `CheckRank`, `ResultChart`, `CheckOutcome` for the resolution pipeline
- **Classes app**: Uses `Aspect` and `PathAspect` for aspect bonus calculation
- **Progression app**: Uses `CharacterPathHistory` for current path lookup; `get_character_path_level`
  (`world.progression.services.skill_development`) is the sole source of a character's class level (#2707)
  -- both the level-points term and the aspect bonus's level scaling read it
- **Combat app** (#2707): `CombatOpponent.level` is the authority for how sturdy an opponent is on BOTH
  sides — read directly by `level_opposition` at the offense/NPC-attack-defense sites, and
  passed as `compute_resist_increment(..., level_override=opponent.level)` for the social verbs, so an
  ephemeral NPC (which has no `CharacterClassLevel` rows behind its `objectdb`) no longer resists at
  level 1 while opposing a stab at its authored level
- **Conditions app** (#2505): `get_effective_capability_value(sheet, capability)` (the agency oracle —
  innate baseline + CharacterModifier total + condition contributions + passive-grant floor + best
  (MAX) technique-grant value, floored at 0) is the sole source `_capability_point_allocation` reads
  on behalf of both `_calculate_capability_points` (roll path) and `collect_check_modifiers`'s
  CAPABILITY contributions (provenance path) — so a technique-granted capability reaches the check
  bridge the same as an innate/condition-derived one; lazily imported to avoid a module cycle
  (`world.conditions.services` already imports `world.checks.services` at module scope)
- **Attempts app**: Calls `perform_check()` for resolution; provides roulette display content via `ConsequenceDisplay`
- **Callers** (goals, magic, combat, conditions, GM adjudication): Compute `extra_modifiers` before calling `perform_check()`
- **Mechanics app**: `resolve_challenge()` gathers the character's modifiers with
  `collect_check_modifiers` (the active scene at the challenge's location) once, BEFORE the roll
  (#4629), and rolls `perform_check()` with the caller's bonus plus
  `breakdown.extra_modifiers_total`. Each term counts once. A TECHNIQUE source is cast first and the
  cast's capability value is weighed through the check type's `CheckTypeCapabilityModifier` links
  (`cast_link_points`, #5350); no capability value is added on its own. Authored
  `CheckTypeCapabilityModifier` points are added by `perform_check` itself, and they and the cast's
  points appear in the breakdown only as CAPABILITY rows, which `extra_modifiers_total` leaves out. Once-only
  conditions that helped are spent. `_record_challenge_outcome` stores THAT breakdown on the
  `ConsequenceOutcome` (a cast's points as a CAPABILITY row); it no longer
  rebuilds one after the roll, which had stored worn items, buffs and conditions the roll never counted.
  The action-template path (`_resolve_via_template`) feeds the same inputs to the template's main check
  through `start_action_resolution` (gates roll without them), where it had dropped the capability value
  and the caller's bonus; a gate-only resolution stores no modifier rows. A technique source also adds
  that technique's skill as `extra_traits` (#4450), on the direct roll and the action-template path alike.
  The caller's own bonus (the bond bonus on Interpose and Succor) moves the roll but has no stored row.

---

## GM Ad-Hoc Catalog Invocation (#2118)

The one GM-invocable caller of `perform_check` for moments no pre-authored system covers.
**Governing invariant (ADR-0110): catalog-only invocation — GMs can never invent checks or
select/compose/fire a consequence pool.** `InvokeCatalogCheckAction`
(`actions/definitions/gm_adjudication.py`, registry key `gm_invoke_check`) is the sole entry
point:

- **Check reference**: an authored `CheckType`, resolved pk-or-name against the shared catalog
  only (`resolve_model_by_pk_or_name`, scoped to `is_active=True`); unresolvable refuses with a
  hint back to the discovery surface (`gm check find <term>`) rather than accepting free text.
- **Difficulty**: a `DifficultyChoice` band member only — no integer parameter exists on any
  code path.
- **Situational modifier**: at most one band of `edge` (easier) or `setback` (harder) shift, each
  requiring a free-text reason that is echoed into the result. Never an integer offset.
- **The target's own modifiers** (#4629): the roll goes through `perform_check_with_modifiers` with the
  target's active scene, so the target's worn items, buffs, conditions and distinctions count as on any
  other check. They are the character's, not a GM-chosen number, so Decision 3 of #2118 (no integer
  passthrough) is untouched; the band step stays the GM's only lever.
- **Result**: number-free — only `CheckResult.outcome_name` reaches the message (never
  `total_points`/`trait_points`/`success_level`/the roll), and it goes to the invoking GM only
  (ADR-0031). No audit model records the invocation; the GM narrates the outcome via pose.
- **Discovery**: `find`/list mode (no target) searches the catalog by name, stat+skill trait, or
  description snippet — the paved road to finding the right check instead of inventing one.

Gated by `MinimumGMLevelPrerequisite(GMLevel.SENIOR)` (#2857 — staff bypass, else
SENIOR-tier GM trust). JUNIOR/STARTING player GMs are funneled to
`SetSituationAction` (`stage situation`) and `PlaceChallengeAction` (below), where
checks emerge from authored content with pre-set outcomes. The ad-hoc check is a
staff/senior stopgap for impromptu moments no authored challenge covers — it
returns a bare graded result with no consequences. Telnet: `gm check find
<term>` / `gm check <character> for <check>=<band> [edge=<reason>] [setback=<reason>]`
(`commands/gm_ops.py`). Sibling actions `GMAwardAction` (`gm_award_progression`) and
`GMApplyConditionAction` (`gm_apply_condition`) round out the GM adjudication toolkit — see
[gm.md](gm.md) and `docs/roadmap/gm-system.md`.

**Catalog resolve/find/band-validation core (#3295):** the check-ref resolution,
catalog search/listing, and band validation this action uses were extracted into
`world.checks.catalog_invocation` — `resolve_check_type_ref`/`search_catalog`/
`render_catalog_listing`/`resolve_band`/`catalog_queryset` — so every catalog-check
invocation surface (this SENIOR ad-hoc action, and the player/GM scene surfaces
below) resolves against the exact same code, never a parallel reimplementation.
`InvokeCatalogCheckAction` itself was unchanged behaviorally by that extraction: same
messages, same gate, same result shape.

---

## Scene Check Invocation (#3295)

**Ruling (Tehom, 2026-08-21):** players roll checks at their own discretion, and
GMs call for checks — but every check anyone rolls is an authored `CheckType` at a
`DifficultyChoice` band, never a freeform stat/skill/difficulty invention (the
same #2118 firewall, restated). When the catalog lacks a fitting check, the answer
is a proposal, never an on-the-spot invention.

Three loops, all thin `action.run()` dispatchers over the shared
`world.checks.catalog_invocation` core (`actions/definitions/scene_checks.py`):

- **`SceneSelfCheckAction`** (registry key `scene_self_check`) — any player,
  SELF-target only. Resolves `check_type_ref` against the catalog scoped to the
  actor's own `CharacterSheet` (`catalog_queryset(owner_sheet=actor_sheet)` — sees
  staff-authored rows plus the actor's own synthesized magic `CheckType`, never
  another character's), rolls it through `perform_check_with_modifiers` with the
  room's active scene (#4629: worn items, buffs, conditions, distinctions and scene
  modifiers count; a Call on favor's bonus rides as `extra_modifiers`), and broadcasts a
  Narrator-style OUTCOME line to the room via `world.scenes.interaction_services
  .record_interaction` + `render_challenge_outcome_narration` — the roller's own
  currently-presenting persona names the roll (never the raw character key; the
  #981 alt-leak rule, since OUTCOME-mode interactions render with no
  payload-persona name of their own).
  It and `answer_check_call` take the check context's three kwargs (#5381):
  `tag_goal_id`, `tag_quirk_id` and `spend_reverie`. An entry that is not the roller's
  own or is not active is refused before anything rolls. With a context the roll opens
  it after the favor, rolls, records its line and settles, in one transaction; with
  none it runs as before.
- **`CallForCheckAction`** (`call_for_check`) — JUNIOR+ GM
  (`MinimumGMLevelPrerequisite`), staff-authored catalog only (no `owner_sheet`
  scoping — a GM cannot call for a target's private synthesized check). Requires
  an active scene at the GM's location; creates one `CheckCall` row plus one
  `CheckCallTarget` row per named target, and broadcasts the call itself to the
  room. Never rolls anything.
- **`AnswerCheckCallAction`/`DeclineCheckCallAction`** (`answer_check_call`/
  `decline_check_call`) — a named target's own one-tap response. Answering
  dispatches the SAME self-check core, bound to the call's own `check_type`/
  `band` (the target never picks their own) and marks the `CheckCallTarget` row
  `ANSWERED`. Declining marks it `DECLINED` quietly (no broadcast) — "declining =
  not rolling, no mechanical force." Both refuse if the row isn't `PENDING`
  (already answered/declined, or not this actor's call to answer).

**The band's difficulty and the roll's line (#5373).** The band a player or GM picks is a GM word,
so its difficulty is a rank gap from the scene's measuring level (see "The GM's words" above), not
a fixed point total. Both the self-check and an answered call print `result_text` and record
the roll with `roll_recorder`, so the line reaches the feed as a check line. A pending call's
`CheckCallTargetSerializer.check_card` is the called check as the target's own character will roll it.

**Models** (`world/checks/models.py`): `CheckCall` (scene FK, `caller_persona`,
`check_type`, `band`) and `CheckCallTarget` (`call` FK, `target_sheet`, `status`
— `CheckCallTargetStatus.PENDING`/`ANSWERED`/`DECLINED`, `unique_together =
["call", "target_sheet"]`). Row existence is the pending prompt; expiry/timeout
polish is an explicitly deferred follow-up.

**Proposal pipeline** (Decision 4 — never auto-creates a catalog row):
`ProposeCheckAction` (`propose_check_type`) routes a structured `CheckProposal`
(`world.player_submissions.models` — `proposed_name`/`intent`/
`suggested_traits_text`/`situation_text`, no JSON) to the staff inbox via
`world.player_submissions.services.submit_check_proposal`
(`SubmissionCategory.CHECK_PROPOSAL`). Staff resolve it
(`CheckProposalViewSet`, `PATCH /api/player-submissions/check-proposals/<id>/`)
with `review_notes`; adoption itself — authoring the real `CheckType` row — is a
separate, manual act through the normal content path.

**Telnet** (`commands/scene_checks.py`): `check` / `check find <term>` (catalog
browse, scoped to the caller's own sheet) / `check <name> [at <band>]` (self-check
— an omitted band defaults to `normal` at the telnet layer only, never inside the
Action) / `check propose <name>=<intent>` / `check answer <call-id>` / `check
decline <call-id>`; `check call <name>=<target1>,<target2> [at <band>]` (GM call).

**Web:** `SelfCheckPanel` + `CheckCallPromptCard`
(`frontend/src/scenes/components/`), mounted on the scene detail page for any
active-scene participant; a `Call For Check` tab on `GMAdjudicationPanel` for
GMs. Reads go through `PlayerCheckTypeViewSet`
(`GET /api/checks/player-check-types/`, any authenticated player — unlike the
GM-only `CheckTypeViewSet`) and `CheckCallTargetViewSet`
(`GET /api/checks/check-call-targets/`, the requesting player's own pending
prompts). `CheckCallPicker` (`frontend/src/checks/`) shows a GM, before the call is sent,
the word and gap each named roller will see (`GET /api/checks/call-preview/`). All mutations dispatch through the generic REGISTRY
action-dispatch seam (`useDispatchPlayerAction`), never a bespoke POST endpoint.

---

## Quick-Placing an Authored Challenge (#2865)

The JUNIOR-tier path the SENIOR gate above left missing. `PlaceChallengeAction`
(`actions/definitions/situations.py`, registry key `place_challenge`) places **one**
authored `ChallengeTemplate` against a thing the GM names, without a
pre-authored `SituationTemplate` to wrap it. Still catalog-only per ADR-0110: the
GM picks an authored challenge and names what embodies it; the approaches offered,
the consequences, and the discovery type are the template's own.

- **Mints** a standalone `ChallengeInstance` with `situation_instance=None`, via the
  pre-existing `instantiate_challenge` — the same shape the reactive combat
  challenges (Interpose, Succor, Catch the Faller) have always used. The target
  prop comes from `create_challenge_target_object`, shared with
  `instantiate_situation` so the two paths cannot drift.
- **Adaptation** is one band, with a required reason: `edge_reason` / `setback_reason`
  (mutually exclusive) persist as `ChallengeInstance.severity_adjustment_tenths`
  (±`DIFFICULTY_BAND_STEP`) and `adjustment_reason`. Two DB `CheckConstraint`s
  enforce the pair — an arbitrary offset or an unreasoned shift cannot be stored.
  Out of bounds refuses rather than clamping. `adjustment_reason` is GM-facing only
  and never reaches `ChallengeInstanceSerializer`.
- **Difficulty** is read through `ChallengeInstance.effective_severity`
  (`difficulty_points(template.severity_level) + the shift in tenths`) by every resolution path in
  `challenge_resolution.py`.
- **Discovery** rides one service, `find_situations` (`world/gm/services.py`),
  behind two faces: telnet `stage situation find <term>` (`FindSituationAction`,
  which now only formats the result) and `GET /api/gm/discovery/?q=&risk=`
  (#3564) for the web GM panel and beat-authoring form. Kinds come from
  `SituationKind.objects.cached_all()` filtered server-side to the caller's GM
  tier (staff bypass); `ChallengeTemplate` and `SituationTemplate` are only
  searched once the query is non-empty, each capped at
  `FIND_RESULT_LIMIT = 15`. An empty query is a kind-first cold open: every
  kind within the caller's breadth, no templates or challenges (telnet's own
  empty-query listing changed to match, so it is not a regression). The web
  finder (`SituationFinder.tsx`, `frontend/src/gm-adjudication/`) surfaces the
  same kind cards, fits and difficulty guides, with pool guidance always
  marked advisory, in three hosts: beat-prep's staged-templates editor
  (`BeatFormDialog.tsx`), the scene panel's Situation tab (one-click Stage or
  Place), and its Call Check tab (a fitting check pre-fills the difficulty
  band from the running beat's risk), each behind a "Browse the catalog"
  toggle. A "Suggest an entry" dialog dispatches `gm_submit_catalog_suggestion`
  from the finder when a character is active.
- Gated `MinimumGMLevelPrerequisite(GMLevel.JUNIOR)`, matching `SetSituationAction`
  — it mints the same class of live row (ADR-0091). Telnet:
  `stage situation challenge <template>=<target name> [edge=<why>] [setback=<why>]`
  (a form: the template found by name or number, the target the rest of the line up to an
  `edge=` or `setback=` word).

### `ChallengeTemplate.severity_level` is a level (#2865, #5093)

`resolve_challenge` rolls against `ChallengeInstance.effective_severity`: the baseline of the
template's `severity_level` (`difficulty_points`) plus the GM's shift. The shift is
`severity_adjustment_tenths`, exactly one band either way (+-30 tenths of one level's width at the
template's level, `DIFFICULTY_BAND_SHIFT_TENTHS`), and a shift that would leave the ladder is
refused. The old `severity` points and the old +-15 point shift were converted by migrations 0425 to
0427; the default level is 2. Authored rows in the lore repo are re-expressed on levels as content
work.

---

## Seeded Compositions

Check compositions are authored as seed data (the design tenet: **stat + skill (+ specialization)**, rarely stat+stat). The seed clusters live in `world/seeds/`.

**`CheckCategory`/`CheckType`/`CheckTypeTrait` (+ `skills.Skill`/`traits.Trait`/`classes.Aspect`/`classes.PathAspect`) are content-repo-owned (#2698, ADR-0168)** — every cluster below looks its rows up via `world.seeds.sample_content.authored_or_sample()` rather than inventing them; a row is only invented when `SEED_SAMPLE_CONTENT` is on (a third-party clone with no content repo). Maintainers author these in the content repo, and the composition table below describes what the content repo is expected to carry, not what a bare Big Button press creates. `skills.Specialization`/`checks.CheckTypeSpecialization`/`checks.CheckTypeAspect` are NOT content-repo-owned and keep seeding unconditionally. A reseed no longer wipes and rewrites a CheckType's composition (the pre-#2698 "authoritative rewrite" idiom silently reverted any content-repo/staff-tuned weight on every Big Button press) — `get_or_create`/`authored_or_sample` converge instead, so an edited weight survives.

**Code-required `CheckType`/`CheckCategory` rows are declared, not assumed (#2724, ADR-0171).** A handful of check types are named by string literal deep in service code — fatigue's `"fatigue_willpower"`/endurance rows (`world.fatigue.services`), the fury control-retention check, the vitals survival category/endurance/death checks, and the shared "Magic Check" every character with a Path rolls for a magic check (`world.magic.seeds_cast.MAGIC_CHECK_TYPE_NAME`, prerequisite `magic_check`, #5394). These still live in `CONTENT_MODELS` and are still content-repo-exportable, but the dependency is now declared in `world.seeds.config_prerequisites.CONFIG_PREREQUISITES` and runs **before** the content load (`world.seeds.database.load_content_first`) — so an authored fixture always upserts over the code default, and a staff member editing `checktype.json` can see, in one place, which rows are load-bearing rather than discovering it by deleting one and breaking fatigue checks. See ADR-0171.

**Per-character `CheckType` rows are excluded from export by `owner_sheet`, not a name pattern (#2724, ADR-0171).** `ensure_character_magic_check_type` (`world.magic.seeds_checks`) synthesizes one `CheckType` per `CharacterSheet` that has an anima ritual — the check that ritual rolls, named `f"Magic Check — sheet {pk}"`. It is a different row from the shared "Magic Check" (no `owner_sheet`, exported like any authored check type), which is what a magic check rolls since #5394. Because `checks.checktype` stays in `CONTENT_MODELS` (staff-authored check types must keep exporting), these synthesized rows would otherwise ship in the content corpus as if authored. `core_management.content_export.EXPORT_FILTERS` filters `checks.checktype` on `owner_sheet__isnull=True` and `checks.checktypetrait` on `check_type__owner_sheet__isnull=True` at export time — the row-level boundary sits on top of the model-level `CONTENT_MODELS` allowlist. See ADR-0171 for why this is a real FK column and not a name-prefix check.

| Cluster | Checks | Composition |
|---------|--------|-------------|
| `combat_checks` (#1706, #2757, #2858, #2879) | `Melee Combat` | Melee Combat (skill) + situational stat (default: strength; combat system passes `stat_override` from weapon — `ItemTemplate.weapon_class` blend (str/agi weighted by `strength_tenths`) first, `gear_archetype` name as fallback) |
| `combat` | `flee` | agility + wits + Melee Combat |
| `combat` | `Escalation Pace` | wits (single-stat resist) |
| `vitals` | `Endurance` | stamina (single-stat resist — KO/wound) |
| `vitals` | `Mortal Resolve` | willpower (single-stat resist — death) |
| `positioning` | `Reflexes` | wits (single-stat resist — plummet-catch/interpose) |
| `social` (#1689) | Intimidation/Persuasion/etc. | stat + skill (+ spec) |
| `magic` | cast/ritual checks | a stat only (willpower, presence or stability); the Magic skills are added at roll time from the magic skill settings (#4547) |
| `investigation` (#1705) | `Search` | perception + Investigation |
| `governance` (#930) | Tax/Investment checks | stat + Scholarship/Economics |
| `stealth` (#1464) | `Stealth` | agility + Stealth |
| `security` (#2180, #2757) | `Athletics` | Athletics (skill) + situational stat (default: strength; `resolve_security_check` passes `stat_override` from `SecurityCheckKind`) |
| `security` | `Lockpick` / `Guard Detection` | wits+Skulduggery / perception+Investigation |

**Resist checks** (Reflexes, Escalation Pace, Endurance, Mortal Resolve) are the tenet-permitted single-stat exception — they seed exactly one `CheckTypeTrait`. The `Melee Combat` skill catalog (with weapon-class specializations local to the `combat_checks` seed) is seeded by the `combat_checks` cluster; the penetration/flee retrofits depend on it.

**Technique routing (#1706):** `resolve_cast_action_template` reads `Technique.action_category` — a `PHYSICAL` technique with no chosen consequence-pool flavor resolves to the combat `Melee Attack` `ActionTemplate` (so physical attacks roll a combat check, not the magic fallback); non-physical techniques resolve to the magic standalone cast template.

---

## Security Checks (#2180, #2757)

Security-domain check types seeded via the `"security"` cluster
(`world/seeds/security_checks.py`):

| CheckType | Category | Composition | Used by |
|---|---|---|---|
| Stealth | Physical | agility + Stealth | Sneaking past guards (reuses #1464 seed) |
| Lockpick | Physical | wits + Skulduggery (+ Lockpicking) | Picking locks (#2176, renamed from Larceny #1825) |
| Athletics | Physical | Athletics (skill) + situational stat (default: strength) | Forcing barriers / fleeing via window (#2757 merge) |
| Guard Detection | Exploration | perception + Investigation | Guard NPC spotting intruders (#2178) |

**`SecurityCheckKind`** (`world/checks/constants.py`) maps each kind to its
CheckType name via `SECURITY_CHECK_TYPE_NAMES`, and to its stat override via
`SECURITY_CHECK_STAT_OVERRIDE` (#2757). Both `BREAK_AND_ENTER` and
`ESCAPE_THROUGH_WINDOW` resolve to the "Athletics" CheckType — the former
passes `stat_override="strength"`, the latter `stat_override="agility"`.

**`resolve_security_check(kind, actor, *, target_difficulty, extra_modifiers)`**
(`world/checks/security_services.py`) is the helper entry point. It looks up the
CheckType by name, resolves the stat_override from the kind, and delegates to
`perform_check`. The caller computes `target_difficulty` from domain context
(lock level, guard level, window height).

Two skills: **Larceny** (fine manipulation — locks, pockets) and **Athletics**
(running, climbing, force). Specializations: **Lockpicking** (under Larceny) and
**Climbing** (under Athletics). All weights PLACEHOLDER (1.0).
