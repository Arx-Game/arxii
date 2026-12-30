# Checks - Check Resolution System

Database-defined check types with weighted trait and aspect composition, resolved through the rank/chart/outcome pipeline.

## Purpose

The checks app defines types of checks (Stealth, Diplomacy, Perception, etc.) and resolves them. Each check type specifies which traits contribute and at what weight, plus which aspects (from the classes system) are relevant. At resolution time, trait points + path-based aspect bonuses + caller-provided modifiers flow through the existing PointConversionRange/CheckRank/ResultChart pipeline.

**Composition guideline (design tenet).** A `CheckType` defaults to **stat + the relevant skill**, plus a **specialization when the character owns one** (e.g. Charm + Persuasion + Seduction). **stat + stat is the rare exception, not the default** — character identity (trained skill, owned specialization) should almost always matter to the roll. Specializations compose as parent-skill + specialization and **cannot participate in a check until the #1688 foundation lands** (`CheckTypeTrait` only references `Trait` today; `Specialization` has no Trait). Auto-scaffolded stat+stat seeds (the social `CheckType`s) are PLACEHOLDER pending a real composition pass. See `docs/roadmap/design-tenets.md` → "Checks are stat + skill (+ specialization)".

## Key Files

### `models.py`
- **`CheckCategory`**: Groups check types (Social, Combat, Exploration, Magic). SharedMemoryModel. `is_social` (#5381) is the one place that says a check is social: staff tick it, and a crashout on a check in such a category pays from the social fatigue pool (`world.quirks.check_context.crashout_pool`). Read the setting, never the category's name.
- **`CheckType`**: Named check definition with trait weights and aspect weights. SharedMemoryModel.
- **`CheckTypeTrait`**: Links CheckType to Trait with a weight multiplier. SharedMemoryModel.
- **`CheckTypeAspect`**: Links CheckType to Aspect (from classes app) with a weight multiplier. SharedMemoryModel.
- **`CheckTypeSpecialization`** (#1688): Links CheckType to a `skills.Specialization` with a weight — the third leg of stat + skill + specialization. The parent skill rides a `CheckTypeTrait` (a skill is Trait-backed); this folds in the owned specialization (0 when unowned). Social-check compositions are seeded in `world/seeds/social_checks.py` (authoritative). SharedMemoryModel.
- **`CheckTypeCapabilityModifier`** (#2505): Links CheckType to a `conditions.CapabilityType` with a weight — curated gate: only an authored (check_type, capability) pair can ever move points, however large the character's raw capability value. Per-row contribution is `weight * capability_points_from_innate(sheet, capability)` (#2704, D3, #5350 — the levels the capability stands above or below its innate level as check points at the holder's level, so an unimpaired character contributes exactly 0) using the agency oracle in `world.conditions.services`, summed and truncated toward zero once. `related_name="capability_modifiers"` on CheckType. SharedMemoryModel.

### `services.py`
- **`perform_check(character, check_type, target_difficulty, extra_modifiers)`**: Main resolution function. Returns CheckResult.
- **`perform_check_with_modifiers(character, check_type, ..., *, scene=None, extra_contributions=None, skip_fashion=False, extra_traits=())`** (#2750, #2758): Thin wrapper around `perform_check` that resolves `character.character_sheet`, guards `None` for sheet-less actors (GM puppets, companions — sums `extra_contributions` `.value` into `extra_modifiers` on this path so caller modifiers aren't lost), calls `collect_check_modifiers`, and forwards `breakdown.extra_modifiers_total` (the non-CAPABILITY part; the roll counts capability itself, #4453) additively to `perform_check`. Use this for any check that should honor conditions, equipment, fashion, capability, and distinction modifiers. Mirrors `perform_check`'s exact signature plus keyword-only `scene`, `extra_contributions` (caller-supplied labeled contributions forwarded to the aggregator), and `skip_fashion` (suppress the aggregator's location-derived FASHION block when the caller supplies fashion via `extra_contributions`).
- **`get_rollmod(character)`**: Public function that sums character and account rollmod values. Used by both checks and attempts apps.

### `outcome_tiers.py` (#5381)
- **The two tiers above Critical Success and the lift.** `lifted_outcome(outcome, lift)` moves a result up `lift` tiers of the whole `CheckOutcome` table, stopping at Inhumanly Successful (level 4). `perform_check(..., outcome_lift=0)` applies it after the outcome guarantees on the rolled and the forced-outcome path; `perform_check_with_modifiers` and `start_action_resolution` pass it through. 0 lifts nothing and runs no query.
- **One rule for a table keyed on a tier.** A tier above Critical Success with no row of its own reads the nearest lower success tier that has one; a tier at or below Critical Success reads its own row or nothing. `nearest_tier_row(rows, outcome)` reads a table, `tier_read_by` and `level_read_by` apply the rule in memory, and `tiers_needing_a_row()` is what a "this table covers every result" check asks about. Write a new tier-keyed lookup through these, never as a bare `.filter(outcome_tier=outcome)`, when its roll can be lifted. See `docs/systems/checks.md`, "Outcome tiers and the lift".

### `consequence_resolution.py`
- **`select_consequence(character, check_type, target_difficulty, consequences, *, interaction=None)`**: Generic consequence selection. Performs the check, selects a weighted consequence from the pool with the roll's result, and delivers the wheel through `deliver_wheel` (to whoever `interaction` reaches, else to `character` alone). Returns `PendingResolution` (not yet applied). Any system can call this.
- **`select_consequence_from_result(character, check_result, consequences)`**: The one function that groups consequence rows by outcome tier and draws among them by weight; every draw in the game goes through it. A plain `Consequence` is wrapped as a `WeightedConsequence`. It returns a `PendingResolution` holding the check result carrying the resolved success level (the selected row's tier), the selected row, `rows` (every row as passed in) and `hidden_ids` (the rows whose condition nobody has discovered yet). A level with no rows keeps a synthetic unsaved `Consequence`. A tier above Critical Success with no rows of its own draws among the rows of the nearest lower success tier that has some (#5381), and the check result keeps the tier the roll landed on. When no row of the landed level is eligible it falls back to the nearest level with an eligible row, the better level on a tie. A draw that harms the body passes `harms_body=True`, so a botch the pool has no row for reads its Failure rows (#5664).
- **`apply_resolution(pending, context, *, deals_lethal_hit=True)`**: Apply effects from a selected consequence using `ResolutionContext` for target resolution. Returns list of `AppliedEffect`. A result ticked "Can kill" with no damage of its own then deals a lethal hit (#5664). Pass `deals_lethal_hit=False` only from a caller that settles the death itself. See `docs/systems/checks.md`, "Results that can kill".

### `display.py`, `text.py` and `gm_words.py` (#5373)
- **`display.py`**: `describe_check(...)` returns a `CheckCard` (check name, difficulty word, rank gap, `can_kill`, one `CardResult` per success level with its chance and `CardOutcome` rows, and the modifier lines as size words). It reads the same inputs and modifier seam as the roll and rolls nothing. Also here: `visible_modifier_rows` (the one visibility rule for modifier rows), `modifier_size` and `modifier_lines` (a modifier's size word), `pool_rows`, `hidden_consequence_ids` (outcomes with an effect that carries an undiscovered condition), `chance_percents` and `difficulty_word(rank_gap)`.
- **`text.py`**: the telnet form of a check: `check_head`, `head_label`, `result_head`, `card_text`, `result_text`, `check_line_text`, `call_text`. `format_gap` writes a negative gap with a plain hyphen; the web components draw the true minus sign.
- **`announce.py`**: `roll_and_announce` and `announce_pool_roll` store, tell and spin a pool roll for everyone who is there; `unread_roll_line` is the line a caller returns when no row holds it. A roll made in front of others goes through it, never a bare `select_consequence`.
- **`gm_words.py`**: a difficulty word as a rank gap from a level: `gm_word_difficulty` (the only way from a word and a level to points, #5405), `held_between_gm_words`, `gm_words`, `preview_check_call`. The level is the target's or the scene's (`world/scenes/level_services.py`), never the roller's; see `docs/systems/checks.md`, "What level a check is pitched at".

### `theater.py` (#924, #3807, rewritten by #5373)
- **The wheel for a resolved check.** The module builds the `roulette_result` payload for a resolved check from the check's chart and the outcomes authored for it (`build_wheel_payload`: one level per success level of the chart, each with its outcomes, landing on the resolved level and the selected outcome; a landed level with no outcome of its own lists the drawn outcome's level), decides whether the wheel spins (`should_spin`: any row can kill, a row at the landed outcome or the drawn row is ticked `theater`, or a social action is rolled by someone not in a fight), and delivers it (`deliver_wheel`, on commit, to everyone `outcome_recipients` gives for the roll's Interaction, or the roller alone with no Interaction). A failure to deliver never breaks resolution. Every caller goes through `deliver_wheel`: `select_consequence`, challenge resolution, the scene action path (`_schedule_check_outcome_theater`, one wheel per rolled step, then a held Soulfray wheel), standoff verbs, vitals control loss, missions, worship interventions and Soulfray stage draws (`deliver_soulfray_reveal`). See `docs/systems/checks.md`, "One check display", and ADR-5373-A.

### `types.py`
- **`CheckResult`**: Dataclass returned by perform_check. Contains outcome, chart, ranks, and point breakdowns. No roll numbers exposed.
- **`ResolutionContext`**: Carries typed optional refs to whatever triggered a consequence resolution (challenge_instance, action_context, future fields). Handlers use `context.character` and `context.location`.
- **`ExtraTraitTerm`** (#4450, ADR-4450): frozen `(trait, weight)` a caller adds to ONE roll, on top of the check type's own `CheckTypeTrait` rows. Passed as the keyword-only `extra_traits: Sequence[ExtraTraitTerm] = ()`; the empty default leaves every existing roll unchanged.
- **`PendingResolution`**: Intermediate result holding check_result and selected_consequence. Supports future reroll/negation by separating selection from application.

## Showing a check
A feature that needs to show a check calls `describe_check` before the roll and records the roll (`record_consequence_outcome(..., check_result=result)`, through `roll_recorder` or `combat_roll_recorder` as the Interaction's `on_created`) so its line travels with the Interaction after it. It draws both with the components in `frontend/src/checks/` and writes no difficulty text, modifier list or wheel of its own. A difficulty is never shown as a bare number: it is the chart's name and the whole rank gap. The card is built from what its roll is given: the same `situation_ctx` (counted, never announced), `scene`, extra points and skill terms. `describe_check` raises `ValueError` when a `breakdown` comes with `scene`, `extra_contributions` or `skip_fashion`.

## Resolution Pipeline

1. Weighted trait points from CheckTypeTrait entries, plus one term per `extra_traits` entry
   (#4450): the same `value x weight` through the conversion table for the trait's type
   (`_weighted_trait_points`), added after the check type's rows. A trait on the check type AND
   in a term, or in two terms, adds its points once per occurrence. A caller drops a term whose
   skill is inactive before passing it.
   **`stat_override` and a stat term (#5394, ADR-5394).** A term may carry a stat: the magic
   check adds each stat of the roller's Path this way, on a check type with no trait row. A
   `stat_override` replaces the roll's ONE stat, and that stat is a STAT-type row on the check
   type or a STAT-type term. Rows and terms are counted together
   (`_stat_trait_count_and_weight`). With one stat the override takes that stat's own weight and
   the replaced row or term adds nothing; with none it is the only stat at weight 1.0; with two
   or more it is ignored and a warning is logged. Skill rows and skill terms always count. Do
   not write a caller that assumes the override only touches a `CheckTypeTrait` row.
2. Aspect bonus from PathAspect weights * CheckTypeAspect weights * one level's width at the
   character's level. With several matching aspects the best counts in full plus the average
   of the others, rounded half up once (#4775); a zero match is not averaged in.
3. Level points (#2707, ADR-0166, #5093): `level_points(level)` = `CheckScaleConfig.level_share`
   x the CHECK baseline at the character's level, on EVERY check —
   a guaranteed term, additive with (not a replacement for) the aspect bonus above, which is
   zero unless the CheckType has an authored CheckTypeAspect matching the character's Path.
   `_compute_check_breakdown` reads the level from `world.progression.services
   .skill_development.get_character_path_level` — the single source both this term and the
   aspect bonus's level scaling use. A keyword-only `level_override` SUBSTITUTES for that
   resolved level (never adds to it), so a `CombatOpponent`'s authored `level` can reach the
   resist path; `None` (the default) is byte-identical to reading the character's own rows.
4. Capability points from authored CheckTypeCapabilityModifier rows (#2505) — curated gate,
   0 with no authored rows (never calls the capability oracle) or no `sheet_data`. Scored as
   the levels the capability stands above or below its innate level, as points at the holder's
   level (`capability_points_from_innate`, #5350, ADR-5350-B), not the raw value (#2704, D3) —
   an unimpaired character contributes exactly 0; impairment goes negative, superhuman capacity
   goes positive. This is the ONLY way a capability reaches a roll.
5. Extra modifiers from caller (goals, magic, combat, conditions). `resolve_challenge` adds no
   capability value of its own: the source that opens an approach only gates it, and a
   technique cast's value is weighed through the check's authored links (`cast_link_points`,
   ADR-0145 as amended by ADR-5350-B).
6. Total points -> CheckRank -> ResultChart -> roll 1-100 -> outcome
7. Outcome guarantees (#2536 slice 2, ADR-0152): if a `situation_ctx` was passed, `TIER_FLOOR`/
   `BOTCH_IMMUNITY` covenant perks (`_apply_outcome_guarantees`) may raise the outcome to an
   authored floor — absolute, never thread-scaled; announces only when it actually altered the
   outcome. Applies identically to the test-rig forced-outcome path. `situation_ctx.attacker`
   (#2536 slice 3, ADR-0153) is threaded through too — populated only on a defense-side check
   (currently only `world.combat.services.resolve_npc_attack`), `None` on every offense-side
   call — so an `ATTACKER_AFFINITY`-gated guarantee can fire on a defender's roll (#2623,
   ADR-0154 — parameterized to any affinity row, renamed from its original Abyssal-only
   form).
   **Niche botch immunity (#4386, ADR-4386):** on a raw botch, `_apply_outcome_guarantees`
   also reads the character's `botch_immunity` modifier targets scoped to the check type or
   its category (`is_botch_immune`: `get_modifier_total` + `get_condition_modifier_total`,
   positive means immune). This runs on every rolled check, with or without a `situation_ctx`,
   and adds the non-botch floor (`BOTCH_SUCCESS_LEVEL_MAX + 1`) to the same floor list the vow
   perks build, so one `_lowest_outcome_at_or_above` call applies the highest. It is never
   announced; `collect_check_modifiers` adds a value-0 `BOTCH_IMMUNITY` "Cannot botch: <source>"
   line per source (`botch_immunity_sources`) on any in-scope check of an immune roller, and
   `ConsequenceOutcomeSerializer` shows it to the roller and staff only. The odds previews use
   `botch_floor_level` to count a botch as the chart's least-bad non-botch level.
   Both `_situational_perk_check_bonus` (step 5's CHECK_BONUS) and this step also make a
   DORMANT pass right after their live `applicable_perks` call (#2536 slice 3, Task 7, ruling
   2): a covenant role the checking character holds but has left DISENGAGED, that would have
   fired here if engaged, announces `"your vow lies dormant — {perk.name} would have answered
   here"` to the checker alone (never the room) — see `world.covenants.perks.services
   .dormant_perk_firings`/`announce_dormant_perks`.
7b. The lift (#5381): `outcome_lift` tiers up the whole tier table after the guarantees,
   stopping at the top tier (`outcome_tiers.lifted_outcome`). 0 by default; 1 when the
   roller spent a reverie. Development and the Legend contribution see the lifted outcome.
8. Check-based development points (#3039): `perform_check`'s own `_award_check_development`
   forwards to `world.progression.services.skill_development.award_check_development`
   for every trait the check used — the ONE chokepoint for check-driven dp accrual.
   Runs after both the rolled path and the test-rig forced-outcome path (each exactly
   once). Cheap no-op when `effort_level is None`; silently skipped when the character
   has no `CharacterSheet`. A roll's `extra_traits` develop too (#4450), but development is
   once per trait per roll however many times its points counted
   (`skill_development._developing_traits` de-duplicates by trait, because
   `WeeklySkillUsage` has one row per character, trait and week). Previously this lived only in `world.fatigue.action_pipeline
   ._execute_action_with_fatigue`, whose public wrapper had zero production callers — the
   pipeline no longer awards at all.

## Call-time skill terms: `extra_traits` (#4450, ADR-4450)

A roll keeps its check type as the base and a caller may add skills to that one roll with
`extra_traits=(ExtraTraitTerm(trait, weight), ...)`. Magic is the first user: every magical roll
adds the skills staff mapped in admin (`world/magic/services/magic_skills.py`), so no check type
is synthesized per character and skill. Since #5394 the magic check also adds the stats of the
roller's Path as terms, onto the shared "Magic Check" check type, which holds no trait row and
no aspect row (`world.magic.seeds_cast.get_magic_check_type()`).

- **Who takes it** (keyword-only, default `()`): `perform_check`, `perform_check_with_modifiers`,
  `select_consequence`, `compute_check_rating`,
  `preview_check_difficulty`, `collect_check_modifiers`, and underneath them
  `_compute_check_breakdown`, `_calculate_trait_points`, `_calculate_capability_points`,
  `_capability_contributions` and `_capability_point_allocation`. The forced-outcome path and
  `test_helpers` capture (`CheckCapture.extra_traits`) carry it too.
- **Points**: one occurrence, one contribution (see pipeline step 1).
- **Development**: `_award_check_development(..., extra_traits=)` and
  `award_check_development(..., extra_traits=)` award each trait once per roll, whether it came
  from the check type, a term, or both.
- **Context**: `_capability_point_allocation` appends the terms' trait ids (once each) to the
  `involved_traits` of its `PullActionContext`, so a TRAIT thread on a term's skill counts when
  capability rows are scored. `collect_check_modifiers` takes the same terms so the provenance
  breakdown matches the roll. A caller that previews a grade passes the same terms to
  `collect_check_modifiers` and `preview_check_difficulty` as the roll it previews.
- **Pipeline**: `start_action_resolution` and `_run_main_step` (`actions/services.py`) take
  `extra_traits`, and `PendingActionResolution.extra_traits` keeps them so a GATED roll resumes
  with the same terms.

## Opposed checks — two mutually exclusive answers for the opposing side (#2707, ADR-0166)

`compute_check_rating(character, check_type, extra_modifiers=0) -> int` is the one answer
for "what does this character bring to this check, with no dice roll" — it reuses
`_compute_check_breakdown` (the same pipeline `perform_check` uses) and returns
`total_points`, so it already carries level points for whoever calls it.

Two callers build opposed-check difficulty on top of it, and are **deliberately
exclusive** — a call site uses one or the other, never both:

- `compute_resist_increment(defender_character, resist_effort_level) -> int` — the
  ACTIVE half: the defender's FULL `compute_check_rating` on the Composure `CheckType`
  (trait, specialization, aspect, and capability points — NOT perk points; no
  `situation_ctx` is threaded through, so `_situational_perk_check_bonus` short-circuits
  before firing, deliberately, since it has the side effect of announcing perk firings
  and a difficulty computation must never announce anything) plus the effort-level
  modifier, clamped >= 0. Already contains the defender's level points internally.
  Since #4720 (ADR-4720) it also adds every modifier the defender carries on a Composure
  roll: `collect_check_modifiers(sheet, Composure, skip_fashion=True)` with no scene,
  summed as `extra_modifiers_total`. A `poise` modifier raises the resist and a
  condition's Composure penalty lowers it; nothing is spent or announced; a sheet-less
  defender carries nothing; a staff roll modifier is not counted (it shifts dice, and
  there is no roll here).
- `level_opposition(check_type, *, level, character=None) -> int` — the PASSIVE half:
  the level's CHECK baseline (#5093), plus (when `character` is given) the acting check's
  aspects scored against the DEFENDER's Path (each match a share of one level's width) and
  the defender's active condition modifiers at their derived value. `character=None` (an
  ephemeral NPC with no sheet) contributes the baseline alone.
- `compute_obstacle_rating(character, check_type, *, extra_modifiers=0, level_override=None,
  stat_override=None) -> int` — a PLAYER character (a sheet for whom
  `roster.services.activity.is_player_character` holds) who is the obstacle counts as her full
  check total (`compute_check_rating` plus carried modifiers counted once); every other
  obstacle, sheeted NPC or not, counts as its level's baseline through `level_opposition`. `compute_resist_increment` is
  this on Composure plus the effort modifier.

Combining both at one call site would double-count the defender's level — see ADR-0166
for the full rationale, and its recorded clash exception (`world/combat/clash.py:310`
deliberately stays at `target_difficulty=0`; a clash is a symmetric contest graded by
comparing both sides' own rolls, not an opposed-difficulty check).

**`level_override` (whole-branch-review fix, #2707)** — `compute_resist_increment` (and
`compute_check_rating`/`_compute_check_breakdown` underneath it) take an optional
keyword-only `level_override: int | None = None`. `None` (every pre-existing caller) is
byte-identical to before — level comes from `get_character_path_level(character)`. When
set, it **substitutes** for that resolved level in both places level is read inside the
breakdown (the `level_points` term and the `_calculate_aspect_bonus` call) — it never
adds to the character's own resolved level, which would double-count exactly like
combining `compute_resist_increment` with `level_opposition` would. This exists because
the combat social verbs (Demoralize/Taunt/Parley) and standoffs oppose a `CombatOpponent`,
whose authored `level` field isn't reachable through its `objectdb`'s `CharacterClassLevel`
rows (an ephemeral NPC has none, so it floored at 1 regardless of the opponent's real
level). They reach `compute_resist_increment` through `social_target_difficulty`
(`world/checks/social_target.py`, #4145), the one difficulty function for a character acting
socially on a character, which returns a `SocialDifficulty` (difficulty, actor-side
contributions, eased bands) rather than an int. Combat's `_social_combat_difficulty`
(`world/combat/services.py`) is a thin wrapper that passes `target_level=target.level`;
the standoff verbs pass the group's highest active level. Callers that do not award
development: combat, standoffs, and the scenes' NPC passive resist
(`_npc_passive_resist_increment`, `world/scenes/action_services.py`).

## The modifier seam — `collect_check_modifiers(sheet, check_type, *, scene=None, extra_contributions=None, skip_fashion=False, extra_traits=())`

Central aggregator (`services.py`) that gathers condition / rollmod / scene /
equipment / CHARACTER / equipment-walk / **fashion** / **CAPABILITY** contributions
into one `ModifierBreakdown`. `skip_fashion=True` suppresses the FASHION block
(caller supplies fashion via `extra_contributions`); default `False` is byte-identical.
The CAPABILITY block (#2505) emits one contribution
per authored `CheckTypeCapabilityModifier` row. Both the roll path
(`_calculate_capability_points`) and this provenance path (`_capability_contributions`)
share one arithmetic helper, `_capability_point_allocation` — it computes the raw
`weight x capability_points_from_innate` product per row (#2704, D3, #5350 — the levels
above or below the innate level as points, so an unimpaired character contributes exactly 0), truncates
the **summed** total toward zero ONCE (never per-row — per-row truncation before summing is what a
prior version did and it could silently diverge from the roll path, e.g. two rows of
weight 0.5/value 1 each: roll path truncates `1.0` once to `1`, but summing two
per-row-truncated `int(0.5)==0`s gives `0`), then allocates that single truncated
total back across rows by **largest remainder** (each row floored toward zero, the
leftover units handed to the rows with the largest fractional remainder, tie-broken
by capability name) so the recorded per-row contributions always sum EXACTLY to what
moved `total_points`. Zero-value rows are dropped only after this allocation. **CAPABILITY is
recorded here but counted once, by the roll path** (#4453): `perform_check` already adds
`_calculate_capability_points` to `total_points`, so a caller feeding the breakdown into
`extra_modifiers` MUST use `ModifierBreakdown.extra_modifiers_total` (everything but the
CAPABILITY kind), never `.total`. `.total` is the full recorded shift, used for provenance
(`record_consequence_outcome`'s `modifier_total`). Feeding `.total` into `extra_modifiers`
counted authored capability twice. Pass
`scene=` to enable the **perception-relative fashion bonus**: `_character_and_equipment_contributions` resolves the perceiving
societies via `world.areas.services.societies_for_scene(scene)`
(`Area.dominant_society`, else all societies sharing the realm) and takes the
**max** `fashion_outfit_bonus` across them. Society-blind callers pass no
`scene` and are unaffected. Combat funnels every participant check (offense,
penetration, flee, environmental, clash, **and defense** via `resolve_npc_attack`)
through this seam with `scene=encounter.scene`, so fashion/covenant/conditions
apply uniformly to attack and defense (#750/#512).

**No hopeless pin (#4723, ADR-4723-A).** `world.checks.slide.resolve_standing` picks the
chart from both sides' full totals, modifiers included. Big effects can lift a check off an
impossible chart (-7, -8); buffs short of the next rank only slide it, and the slide never shows
an outcome its chart lacks. Do not add an own-standing split back to `perform_check`: the taper
is the brake on piles, and an approach is listed Impossible only at its current total.

**Level, size and the light taper (#4594, ADR-4594-A).** `ModifierContribution` carries `level`,
`size` and `vow_part`; the breakdown the seam returns carries `tapers` (the check lane's
`ModifierTaper` rows, `modifier_values.load_taper_rules`), so `.total` and
`.extra_modifiers_total` count each tapered kind's bonus and penalty piles largest first, the k-th
at `max(ratio**(k-1), floor)`, with `vow_part` and untapered kinds (own standing: rollmod, effort,
fatigue, strain, soulfray, capability) at face value. No rows = a plain sum. A sized source reads
the `ModifierValue` table (`modifier_values.load_value_table`) at its own level and size, never
the bearer's level; technique buffs are the first (see `docs/systems/checks.md`). Worn items
are the second (#4628, ADR-4628-A): a sized `ItemCheckModifier` counts at the best worn
instance's `QualityTier.modifier_level`, valued through `ValueTable.signed_value` (the one
valuation helper; never re-derive the sign/None rule). The equipment walk's vow terms ride as
`vow_part`, and crafted modifiers are one contribution per worn piece.
Distinctions and scene surroundings are the third and fourth (#4638, ADR-4638-A): the CHARACTER
block calls `get_modifier_breakdown(..., value_lane=ModifierLane.CHECK)`, which prices a sized
`DistinctionEffect` at the holder's `CharacterSheet.current_level` and the size its held rank
names (`DistinctionEffectRankSize`, #4660, ADR-4660-A; rank never multiplies it), before
amplification and immunity; the rows stay in the CHARACTER kind (achievement rewards and form
profiles on the same path have no size, so they are tenths of a rank: `bonus_points`, ADR-6099). `_scene_check_contributions` prices a sized
`SceneCheckModifier` at its authored `modifier_level`. The CHARACTER, crafted and walk block is
`modifier_target_contributions(sheet, target, lane=...)`, shared with the stat read (#4726,
ADR-4726-A): `TraitHandler._get_stat_modifier` calls it with the stat lane, adds
`condition_target_contributions`, and tapers by the stat lane's rows, so a stat buff is one
number wherever the stat is read. The stat lane's piles are separate from the check lane's; a
check reads the buffed stat through its trait points. Every other `get_modifier_breakdown`
caller reads flat values. The seam prices every target it reads (a check type's, an Aspect's, a
botch-immunity scope's) in the CHECK lane. `ModifierTarget.roll_lane` (#5206) names that same
lane for those targets (the effect kind's `value_lane`, else CHECK for a check-type, Aspect or
botch-immunity target, else STAT for a stat or skill target, else None, flat); the sheet's
Bonuses band reads it, so it shows the number a roll adds.

**The aspect lever (#4827).** After the CHARACTER block, `_aspect_contributions` adds, for each
`CheckTypeAspect` on the check whose Aspect has an active `ModifierTarget` (`target_aspect`), that
target's `modifier_target_contributions` in the check lane, each value times the row's weight and
truncated, labelled `"<source> (<Aspect>)"`, source kind kept. A card's `+10 diplomacy` thus reaches
every Diplomacy-weighted check through the seam; the path aspect term in the roll path is unchanged.

**Social/scene actions** funnel their plain (non-technique) check through the same
seam in `world.scenes.action_services._resolve_action_against_persona`
(`scene=request.scene`), so conditions / rollmod / scene / equipment / CHARACTER /
fashion reach social checks too (#1702). The technique branch collects its own
modifiers downstream and is left untouched. That call also passes
`extra_contributions=` the result of
`world.relationships.services.relationship_gated_contributions(perceiver=target, perceived=initiator)`
— the **directed allure** path (#1696): when the *target* holds a gating relationship-condition
("Attracted To") toward the *initiator*, the initiator's allure rides the roll, once per gating
condition (so "Very Attracted" doubles it). `RELATIONSHIP`-kind contributions; empty until #1697
seeds the conditions.

## Level baselines: one lane is read from level 0 (#4458)

`ModifierLevelBaseline` (`modifier_models.py`) holds the typical total at each level in a
`ModifierLane`, read through `level_baseline(level, lane)` and `load_baselines(lane)`
(`modifier_values.py`). Previously every lane was read from level 1 or rung 1 up, so the row's
`level` refused 0. Now `LANES_READ_FROM_LEVEL_ZERO` (`constants.py`) names the lanes that accept a
row at level 0, and `ModifierLevelBaseline.clean()` refuses a level 0 row in any other lane (a form
check, not a database constraint). The only member is `ModifierLane.THREAD_PERK_POINTS`: the perk
points a thread has earned at its level, where a thread starts at level 0 and a row there lets a
new character buy perks on a latent thread before any imbuing. A lane that is read from level 1
up must stay out of the set, because a row at 0 would stand in for every missing level above it.
Staff author the lane's rows (no seed), and `world.magic.services.perks._earned` reads a level with
no row at or below it as 0 points instead of raising. See `docs/systems/magic.md` "Thread perks".

## Integration Points

- **Traits app**: Uses PointConversionRange, CheckRank, ResultChart, CheckOutcome
- **Classes app**: Uses Aspect and PathAspect for aspect bonuses
- **Progression app**: Uses CharacterPathHistory for current path lookup;
  `world.progression.services.skill_development.get_character_path_level` is the sole source of
  a character's class level (#2707) -- both the level-points term and the aspect bonus's level
  scaling read it
- **Conditions app** (#2505): `get_effective_capability_value(sheet, capability)` is the sole
  agency-oracle source `_calculate_capability_points`/CAPABILITY contributions read; lazily
  imported (`world.conditions.services` already imports `world.checks.services` at module scope)
- **Mechanics app**: `resolve_challenge()` uses `apply_resolution()` for effect dispatch. Since
  #4629 it gathers the character's modifiers once (`_gather_challenge_modifiers`), adds its
  `capability_source.value` exactly once, rolls with them, spends the once-only conditions the
  roll used, and records that same breakdown on the `ConsequenceOutcome`, never one rebuilt
  after the roll
- **Any system**: Can call `select_consequence()` + `apply_resolution()` for standalone consequence resolution (magic mishaps, reactive checks, etc.)
- **Callers**: Goals, magic, combat, conditions compute extra_modifiers before calling perform_check

## Design Principles

- **SharedMemoryModel** for all lookup tables (CheckCategory, CheckType, CheckTypeTrait, CheckTypeAspect)
- **No check persistence** -- results are transient, used by flows/scenes
- **Callers own complexity** -- the resolver stays simple; goals/magic/combat compute their own modifiers
- **Absolute imports** throughout
