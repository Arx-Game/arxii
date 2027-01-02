# Game Tuning & Game Ops dashboards (#1220 / #1221)

Two admin-hosted, superuser-only HTMX dashboards for iterating on mechanics and watching
the live game, built on the existing `ArxAdminSite` rather than a separate app. See
`docs/adr/0093-admin-hosted-tuning-dashboard-htmx-without-unfold.md` for why these are
admin-hosted with vanilla `django-htmx` instead of `django-unfold` or a React staff hub.

## Game Tuning — `/admin/_tuning/` (`admin_tuning`)

Read+preview only — sliders/forms re-render fragments via `hx-get`; nothing here writes
game config except the Monte Carlo run (which itself writes nothing persistent, see
below). Edits to the underlying config models still go through the normal admin change
forms. Seven panels, each its own HTMX fragment endpoint loaded with `hx-trigger="load"`
from `src/web/templates/admin/tuning/dashboard.html`:

| Panel | Fragment view | URL name | Analytics module |
|---|---|---|---|
| Checks | `tuning_checks_fragment` | `admin_tuning_checks` | `checks_analytics.py` |
| Consequences | `tuning_consequences_fragment` | `admin_tuning_consequences` | `consequence_analytics.py` |
| Conditions | `tuning_conditions_fragment` | `admin_tuning_conditions` | `condition_analytics.py` |
| Simulation | `tuning_simulation_fragment` | `admin_tuning_simulation` | `world.combat.simulation` |
| Techniques | `tuning_techniques_fragment` | `admin_tuning_techniques` | `technique_analytics.py` + `world.magic.services.technique_power_eval` |
| Capabilities | `tuning_capabilities_fragment` | `admin_tuning_capabilities` | `capability_power_analytics.py` |
| Scaling settings | `tuning_scaling_fragment` | `admin_tuning_scaling` | `scaling_settings.py` |

All views live in `src/web/admin/tuning/views.py` and are wrapped in `superuser_required`
(defined there), which mirrors `game_setup_views.py`'s gate: `@staff_member_required` plus
an explicit `request.user.is_superuser` check that raises `PermissionDenied` otherwise.

### Checks panel — `src/web/admin/tuning/checks_analytics.py`

Mirrors the check engine's roll math exactly rather than approximating it — for every
possible roll 1..100 it applies the same clamp `perform_check` applies
(`world.checks.services.py:92-96`, `effective = max(1, min(100, roll + roll_modifier))`)
and looks up the same `ResultChartOutcome` row the engine would land in.

- `compute_chart_distributions(*, roll_modifier: int = 0) -> list[ChartDistribution]` —
  probability breakdown for every seeded `ResultChart`, ordered by `rank_difference`.
- `compute_matchup(*, roller_points, target_difficulty, roll_modifier=0, modifier_points=0, target_modifier_points=0) -> ChartDistribution | None` —
  one matchup exactly as `perform_check` rolls it (#4601): `roller_points` and
  `target_difficulty` are each side without modifiers, the two modifier arguments are
  added on top, and `world.checks.slide.resolve_standing` decides band positions and the
  slide from the full totals (no hopeless pin since #4723). The odds are tallied over
  the slid chart under the roll modifier, face by face, the
  way the engine reads a face plus a fraction. `rank_difference` is the whole difference of
  the chart used; `standing` carries both sides' rank text. Returns `None` only when no `ResultChart` exists at all.
- `compute_slide_table(*, roll_modifier=0) -> list[SlideRow]` (#4601) — every authored
  chart's odds at 0%, 25%, 50%, 75% and 100% of the way through its band, built with the
  engine's `slide_chart`, each row flagged `impossible` when the chart has no Success (1).
- `rank_ladder()` — every `CheckRank` with its number and threshold, for the panel key.
- `ChartDistribution` (frozen dataclass): `rank_difference`, `chart_name`,
  `bands: list[OutcomeBand]`, `success_probability`, `expected_success_level`, `standing`.
- `OutcomeBand` (frozen dataclass): `name`, `success_level`, `probability` (0.0-1.0),
  `percent` (one decimal).

- `compute_modifier_pile(*, character_level, modifier_level, size, count) -> ModifierPileReport | None`
  (#4594) — the check lane's piece of the simulator: `count` equal buffs valued by the
  derived modifier value (size fraction x level width, or a `ModifierValue` override), tapered as CONDITION contributions by the `ModifierTaper` rows, laid on a
  character whose own total is the `ModifierLevelBaseline` for `character_level`, against a target
  at that same baseline. Reports the one-buff value (and its share of the rank band at that
  total), the plain and tapered pile, the rank before and after, and the whole-rank Success odds
  unbuffed and buffed (the slide, #4551 slice b, replaces whole ranks later). `None` when no value
  or baseline row covers the inputs.
- The stat lane (#4726, ADR-4726-A) has its own `ModifierSizeFraction`, `ModifierLevelBaseline`,
  `ModifierValue` and `ModifierTaper` rows (`lane=stat`), edited on the same admin pages as the
  check lane's. Its values are in stored
  stat units (the number the sheet shows) and apply wherever a stat is read
  (`TraitHandler._get_stat_modifier`). The rule staff tune it by is #4551 section 5.5's
  universality: a stat buff of a size and level should move a check, through the stat's
  `PointConversionRange`, by about the to-hit lane's value for that size and level (#5093: the
  check lane's own Large is half a level, no longer the stat ladder). The seed
  meets it exactly (1 check point per stored stat unit, and the stat and to-hit lanes share a
  ladder), and
  `world/seeds/tests/test_stat_lane_universality.py` holds the relation until the simulator's
  universality guard is built. The modifier pile above reads the check lane only.
- A vowed caster's size step (#4747, ADR-4747-A) reads the same rows: a stepped buff adds
  (fraction(size + 1) minus fraction(size)) x one level's width at L x tenths / 10, L the rung of
  her vow thread (`thread_rung`, whole steps of 10 thread levels),
  rounded half up, untapered (`ValueTable.vow_step`, #5093; an override row does not change it).
  Two knobs tune it, both data: the gap between adjacent sizes' fractions
  (the Paramount fraction exists only for the step above Exceptional), and each vow's `CovenantRoleTechniqueSpecialty.multiplier_tenths` on the
  covenant role admin (10 = one whole step; the same dial scales that specialty's cast power).
  A secondary vow's tenths are also scaled by `SecondaryVowConfig.potency_tenths`. Only the
  one-size-up shape is fixed in code. The modifier pile does not simulate the step.

The panel template (`_checks_panel.html`) hosts the `roll_modifier` / `roller_points` /
`target_difficulty` / `modifier_points` / `target_modifier_points` slider form itself,
since each slider re-renders this same fragment. The matchup shows the standing with
modifiers ("Master (rank 10), 62% toward Rank 11 against Legendary (rank 24)")
and the chart and how far it slides; a big enough pile lifts it off an impossible chart
(#4723). Below it, "The slide" table. A second form, for the modifier pile
(`pile_character_level`, `pile_modifier_level`, `pile_size`, `pile_count`), sits under that and
includes the first form's values.

### Consequences panel — `src/web/admin/tuning/consequence_analytics.py`

An inspector over `ConsequencePool` — annotates each pool's already-resolved entries
(inherited from parent / overridden by the child / excluded by the child) without
reimplementing the merge semantics owned by `ConsequencePool.cached_consequences`
(`actions/models/consequence_pools.py:52`); it only cross-references the pool's own
entries and its parent's entries against that already-resolved list.

- `list_pools() -> list[tuple[int, str]]` — `(pk, name)` pairs for every
  `ConsequencePool`, ordered by name, for the panel's pool selector.
- `inspect_pool(pool: ConsequencePool) -> PoolInspection` — builds the annotated view.
- `PoolInspection` (frozen dataclass): `pool_name`, `parent_name: str | None`,
  `rows: list[PoolEntryRow]` (sorted by success_level desc then label),
  `excluded_labels: list[str]` (parent entries the child excludes).
- `PoolEntryRow` (frozen dataclass): `consequence_label`, `outcome_tier_name`,
  `tier_success_level`, `effective_weight`, `selection_probability_within_tier`,
  `inherited`, `overridden`, `character_loss`, `theater`.

The `pool` query param selects which pool to inspect (defaults to the first pool by
name); the selector `<select>` lives inside `_consequences_panel.html` so its own
`hx-get` re-render preserves the current selection.

### Conditions panel — `src/web/admin/tuning/condition_analytics.py`

Ranks every `ConditionTemplate` by a composite "danger score" at a chosen severity, with
a bounded, fixed query count regardless of table size (one query for templates, one for
stages via `Prefetch`, one for all `ConditionDamageOverTime` rows grouped in Python).

- `compute_condition_danger(*, at_severity: int = 5) -> list[ConditionDangerRow]` —
  sorted by `danger_score` desc, then `template_name`.
- `DOT_WEIGHT = 2.0` — module constant weighting DoT throughput inside `danger_score`
  higher than the one-time `effective_severity` figure, since DoT fires every round.
- `ConditionDangerRow` (frozen dataclass): `template_name`, `at_severity`,
  `max_stage_multiplier`, `effective_severity` (`at_severity * max_stage_multiplier`),
  `dot_per_round` (scaled by `at_severity` directly — the stage multiplier does NOT
  apply here, keeping the two figures independently legible), `days_to_decay: float | None`,
  `danger_score` (`effective_severity + dot_per_round * DOT_WEIGHT`).

The `severity` query param drives the slider re-render; the form lives inside
`_conditions_panel.html`.

**DE column (#3390, Decision 1).** Alongside the unchanged `danger_score` column, the
panel now shows each condition's standalone DE (damage-equivalent) figure — the same
currency the Techniques panel uses, computed by
`world.magic.services.condition_power_eval.evaluate_condition` at the panel's
`severity`/`duration_rounds` knobs. `danger_score` is a cheap, reference-frame-free
heuristic kept for a quick eyeball; DE is the panel's **default sort**. The
`web.admin.tuning.condition_power_analytics` module mirrors `technique_analytics.py`'s
two-tier caching contract (`ConditionPowerAnalyticsParams` /
`build_condition_power_panel` / `_CORPUS_CACHE_TIMEOUT`), and
`tuning_conditions_fragment` merges the two data sources into one
`ConditionPanelRow(power, danger)` list, joined by condition name (both scan every
`ConditionTemplate`, so every row finds its match). A condition whose payload can't be
priced standalone — the team-damage-percent lane or a stage-scoped DoT row, both of
which need technique-wrapper context a bare `ConditionTemplate` doesn't carry — shows a
named `UNPRICEABLE` valuation and a `team_lane_excluded`/`stage_dot_excluded` flag
rather than a silent zero (Decision 6).

### Simulation panel: the same fight run many times

`tuning_simulation_fragment` (in `views.py`) renders `SimulationRunForm`, runs a batch on
POST, and caches the resulting `SimulationReport` for 24h (`_SIMULATION_CACHE_TIMEOUT`)
under both an exact-param cache key (`_simulation_cache_key`) and a fixed pointer key
(`_SIMULATION_LAST_KEY = "tuning-sim:last"`) so a plain GET/reload re-renders the most
recently cached result instead of losing it.

`SimulationRunForm` (a plain `django.forms.Form` in `views.py`):

- `party_size`, `avg_level`, `iterations` — `IntegerField`s, each clamped in
  a `clean_*` method (`party_size` to 1..8, `avg_level` to 1..30, `iterations` to
  1..500) rather than rejected, so a fat-fingered value gets a capped run instead of a
  form error. `opponents` (optional, 1..8, default 1) is clamped the same way.
- `character` ("Fight as") and `rival` ("Duel rival"): optional characters who have a class
  level, typed by name (#6060). A rival needs a character and a risk level below Lethal. A fighter
  whose Strike has no check set up is a form error.
- `tier` (`OpponentTier.choices`), `risk_level` (`RiskLevel.choices`) — `ChoiceField`s;
  an unrecognized value IS a real form error (there's no sane way to clamp a string into
  an enum member).
- `technique` ("Technique (blank = basic attack)") and `covenant_role` ("Vow (blank = no
  vow)"): optional `ModelChoiceField`s (#4930); an unknown id is a form error. They
  become `SimulationParams.technique_id` / `covenant_role_id`, and
  `_simulation_cache_key` carries both. A GET's `?technique=` / `?covenant_role=` (digits
  only) prefill them, and `tuning_dashboard` forwards those two params from its own URL
  into the panel's first `hx-get`, so the vow page's "Run the fight simulator" link opens
  the form filled. Staff run it once with the vow and once with it blank.

The view calls `simulation.run_party_vs_boss_simulation` via the module object (not a
bare `from ... import`) so tests can patch the function at its origin module and still
intercept the call from `ops_views`/`views`.

#### `world.combat.simulation` — the simulator itself

`run_party_vs_boss_simulation(params: SimulationParams) -> SimulationReport` drives
`world.combat.services.resolve_round` — the exact same production combat pipeline a
live encounter uses — through `params.iterations` independent synthetic encounters, each
running until the fight ends or
`params.round_cap` rounds elapse (a stalemate). This module never reimplements combat
math and never calls `world.checks.test_helpers.force_check_outcome` — every round
resolves through real dice via the normal pipeline. Choosing to drive the real engine
rather than hand-roll a parallel probability model is a direct instance of the "no
reinventing the wheel" / no-parallel-implementations rule (see
`docs/adr/0093-admin-hosted-tuning-dashboard-htmx-without-unfold.md`).

`SimulationParams` (frozen dataclass): `party_size: int = 4`, `avg_level: int = 5`,
`tier: str = OpponentTier.BOSS`, `risk_level: str = RiskLevel.MODERATE`,
`iterations: int = 50`, `round_cap: int = 20`, `combo_rate: float = 0.0`,
`technique_id: int | None = None`, `covenant_role_id: int | None = None` (#4930; ids keep
the dataclass hashable), `opponents: int = 1`, `character_id: int | None = None`,
`rival_id: int | None = None` (#6060). `avg_level` is every enemy's level, the party's
when no character is picked, and the scene's. Every roll that starts from the scene's
level reads it, in a duel too: knockouts, wounds, deaths and the aftermath. With
`technique_id` the party casts that catalog technique
(fetched once per batch) instead of the synthetic basic attack; combat reads no
`CharacterTechnique` for a declared technique, so none is made. With `covenant_role_id`
every party member holds that vow engaged, as a primary membership of one shared
synthetic covenant, with its COVENANT_ROLE thread at the member's level x 10, the level cap
(`engage_vow_with_thread`; the thread cap is character level x 10), so the cast path
fires the vow's added effects and power terms as for a real holder. Both roll back with
the batch.

**Who fights (#6060).** With no `character_id` the party is stand-ins with no stats, skills or
gear, so their results say little about players. With one, every party member is a copy of
that character: stats, skills, specializations, class levels, current Path, full health, combat style, worn items,
techniques, threads (with their resonances and perks) and active conditions. A condition someone else
cast names a stand-in as its caster, who pays its upkeep in place of the live character. Not copied:
techniques and threads from a real covenant (pick the vow instead), distinctions, resonance totals,
aura, motif and what is attached to an item. Nobody pulls a thread, so a thread counts only for
what it gives unpulled. A copy Strikes with the first
weapon it wields, or bare hands, unless `technique_id` is set. With `rival_id` too, the fight is
one copy of each in a `DUEL`, seated in random order because equal speeds act in seat order, and the technique and vow go to the character alone. Enemies come
from `add_opponent`, so level, health, actions a round and boss phases are a live fight's. They
all use one plain attack.

**Intensity.** Fighters are seated with `add_participant`, so the fight climbs by the curve
`suggested_curve` gives it and every fighter shares that intensity. A simulated fight has no room,
so nothing that starts from a room trigger happens: an ally struck down or hurt adds no
intensity, and a ward that reacts to a blow does nothing.

A character goes down only where the knockout pool and the Endurance check are authored.
`knockouts_possible()` says whether they are, and the panel warns when they are not.

`SimulationReport` (frozen dataclass): `params`, `iterations_run`, `victories`,
`defeats`, `stalemates`, `win_rate`, `round_counts: list[int]`, `mean_rounds`,
`opponent_max_health` — the scaled `max_health` used for the opponent in the batch's
last-run iteration (deterministic across the batch since every iteration shares the
same params); it reflects whatever tier scaling was live in the DB at run time. It also has
`median_damage_dealt` and `median_damage_taken` (over the rounds in which that side lost
health), and `down_rate` and `death_rate` (the share of party members). A batch starts no new
fight after about a minute, so `iterations_run` can be lower than asked.

**Isolation contract** (the entire point of the module — nothing it does is ever
persisted):

1. The whole batch runs inside one `transaction.atomic()`; each iteration runs inside
   its own nested savepoint (a second `transaction.atomic()`), unwound by raising an
   internal `_IterationRollback` sentinel caught immediately outside that savepoint —
   so the iteration's rows roll back while the tally already captured in Python
   survives. At the end the whole batch is unwound too via `_BatchRollback`, so even
   outer setup (seeding calls) rolls back with it.
2. Every synthetic object (encounter, opponent, PCs) is built locationless
   (`room=None`): `emit_event` with `location=None` gathers zero triggers
   (`flows/emit.py:60-72`), and encounter completion skips its `ENCOUNTER_COMPLETED`
   emit when `room is None` (`services.py:4735`) — so no reactive flow/trigger side
   effects fire while the simulated combat resolves.
3. `flush_cache()` runs in a `finally` — the `SharedMemoryModel` identity map would
   otherwise keep stale rolled-back rows cached for the rest of the process.
4. Only real dice through the normal pipeline; never `force_check_outcome`, never
   reinvented check/damage math.
5. Existing scaling tuning is ALWAYS respected: `seed_scaling_defaults()` is only
   called when `EncounterScalingConfig` has zero rows (a fresh/unseeded dev DB). Once
   scaling config exists — including a GM's live tuning edits — this module never
   overwrites it, so the preview tool can't silently reset the very tuning it's
   supposed to be previewing.

### Techniques panel — technique combat-power league table (#3279)

Answers "what does this technique contribute to combat power" in one currency: **expected
damage-equivalent (DE) per cast** against a reference matchup, so attacks, buffs,
mitigation, control, and healing are comparable on one axis (see ADR-0223 for the
currency decision). The evaluator lives in `world.magic` (not the web layer) so it reuses
live combat formulas and stays importable by future budget/simulation phases:

- `world/magic/services/technique_power_eval.py` —
  `evaluate_all_with_reference(EvalContext) -> (list[TechniquePowerReport], ReferenceFrame)`
  (and the `evaluate_all` wrapper). Types in `world/magic/types/technique_power.py`.
- **The vow term (#4930):** `evaluate_technique(..., vow_effects=(), vow_thread_level=0)`
  also prices `VowAddedEffect` rows riding the technique, into both figures. Each effect's
  bonuses at `vow_thread_level` come from `world.covenants.added_effects.vow_effect_bonuses`,
  the rule the cast uses: its damage profiles go through the damage valuator with the
  `damage_bonus` added to each band's budget (`kind="vow damage"`); its applied conditions
  route like the technique's own rows with the severity and duration bonuses (a team-lane
  row takes neither; `kind="vow <kind>"`). An effect below its unlock is priced with no
  bonus; one another passed effect `upgrades` is dropped. Not priced: the effect's
  treatments, removed conditions and morale, the hard-control line, situations, secondary
  potency, and the weapon augment. Power, anima, windup and flags are the technique's
  own; with no effects the report is unchanged. `_amplified_delta`
  (`amplified_power_delta(context)`) lets a caller pricing many techniques read the blend
  config once. Readers: the vow page's Power preview and the kit view's Preview column
  (`web/admin/authoring/power_preview.py`), at the Techniques panel's default context and
  reference (`technique_analytics.default_context_and_reference`, cached by catalog
  revision).
- **Shared DE formula core (#3390):** `world/magic/services/de_valuation.py` holds every
  row/technique-independent formula this evaluator uses — `matchup_bands`,
  `reference_attack_de`, `cached_damage_multiplier`, `dot_per_round`,
  `modifier_effect_shift`, `mitigation_value`, `is_team_lane_condition`,
  `has_stage_scoped_dot`, and `compute_reference_frame` (the median-baseline-attack
  bootstrap, extracted from this module's own pass 1). The standalone condition
  (`condition_power_eval.py`) and capability (`capability_power_eval.py`) evaluators
  below import this module directly rather than re-deriving any of its math — ONE
  currency across all three instruments (ADR-0239). `technique_power_eval.py` itself
  now delegates to it (thin aliases/wrapper calls); the refactor is byte-identical,
  proven by the pre-existing `test_technique_power_eval_valuators.py` regression suite.
- **SL distribution:** rolls 1..100 enumerated against the context's
  roller-points/target-difficulty matchup (same math as the Checks panel; local
  re-implementation over `world.traits` models because `world` services must not import
  `web` code). Every valuation is an expectation over those bands.
- **Two power contexts per technique:** baseline (the technique's own `intensity`,
  equal to `_derive_power(character=None)`) and a fully-matched-anchor amplification at
  the context's thread level, computed by the SAME pure helpers the live covenant power
  terms call (`blend_power_contribution` / `specialty_power_contribution` in
  `services/power_terms.py`) — retuning `CovenantRoleBlendConfig` moves the panel.
- **Valuators by payload family:** damage profiles through the level shape (the caster's level plus the row's
  `damage_size` and each band's impact-grade share, read in `damage_range`, #5424); team-damage-lane buffs through the priced
  percent path times reference DPR times expected duration; other modifier conditions as
  the DE shift of a synthetic reference attack; DoT and stat debuffs sign-flipped; hard
  control (HOLD/FEAR/DISTRACTION function tags) as enemy rounds denied times incoming
  DPR; mitigation via `protective_magnitude` (flow-step parse of MODIFY_PAYLOAD triggers,
  e.g. Defend's multiply-0.5); treatments as capped healing. Dispel is deliberately
  unpriced; capability grants are valued 0 (no cast seam exists).
- **Provenance on every valuation:** FORMULA / PARSED / ESTIMATE / UNPRICED_DISPEL /
  UNPRICEABLE / INERT_PAYLOAD — the panel shows per-corpus provenance counts, and
  UNPRICEABLE rows double as an authoring-gap worklist.
- **Reference DPR is self-anchoring:** the median baseline attack DE of the corpus at the
  chosen context (labeled "median-attack estimate"); no hand-maintained constant.

Panel mechanics mirror the Simulation panel: a param form (level, thread level, matchup
knobs, sort) POSTs a recompute cached 24h under an exact-param key with a
`tuning-tech-power:last:<revision>` pointer; `technique_analytics.py` adds an inner cache
keyed on the analytics knobs only (excluding `sort`) so header-sort clicks never re-run
the evaluator. The panel shows an `Evaluated <date time>` readout next to the
Refresh note, naming when the displayed corpus was actually computed
(`TechniquePanelData.evaluated_at`, cached alongside the corpus in `_evaluate_corpus`
rather than read at render time); Refresh resets it (#3716 fix round 1).

**Both cache layers carry the technique catalog's revision (#3682).** They used to be
keyed on the numeric knobs alone, so re-submitting the same parameters after editing a
technique returned the 24h-old corpus — staff tuned against numbers they had just changed
and saw no movement. `technique_catalog_revision()` /
`bump_technique_catalog_revision()` (`world/magic/services/technique_effects.py`) hold a
counter in the cache; the bump rides `invalidate_technique_payload_caches`, which is the
one seam every authoring write (the admin's `save_related`, the technique builder) already
passes through. The last-key pointer is revision-scoped too, so a GET after an edit finds
nothing rather than re-rendering the pre-edit panel. A cache eviction resets the counter,
which costs a recomputation and never serves stale data — the key changes either way.

#### Starting kits (#3716)

Answers a different question than the league table above: not "how strong is this
technique in the abstract," but "what does one specific new character actually walk
away from character creation holding." A kit is priced at level 1 and gift thread level
0, the state a real new character has, never the catalog panel's own level/thread knobs.

- `build_starting_kit_report(StartingKitParams, *, anchor_params=None) -> StartingKitReport`
  (`technique_analytics.py`) prices one beginning/tradition/path/gift/species/extra_picks/stats
  combination. Its option set comes from `cg_catalog.get_technique_options` (the path and
  tradition pools) plus `cg_catalog.get_species_technique_options` (the species pool), the
  same catalog character creation itself reads, so the report can never diverge from what a
  player is actually offered. Each option is tagged once by its first source via
  `OptionSource` (PATH, TRADITION, SPECIES).
- `starting_stats_roller_points` turns the character's own twelve stats into the report's
  roller-points knob: the mean of the twelve stats converted through `PointConversionRange`,
  plus `level_points(1)` (the level-one level term, `CheckScaleConfig.level_share` x the level-1 baseline). An empty `PointConversionRange` table converts every stat to
  0 points (matching the live check path, no raw-value fallback), so an unseeded server prices
  every kit at the level-one term alone. The required-content sentinel (below) carries a
  `point-conversion-ranges-stat` REQUIRED entry for exactly this table.
- The kit itself is the top `1 + extra_picks` options ranked by baseline DE. `extra_picks`
  lets staff model a distinction that grants a few extra starting picks, capped at
  `MAX_EXTRA_PICKS` - enforced by `StartingKitForm` (an `IntegerField` `max_value`), not by
  `build_starting_kit_report` itself.
- An option with no castable action template is still priced and shown, flagged rather than
  dropped, via `is_castable` (checks `FLAG_NOT_CASTABLE_STANDALONE`).
- `meets_combat_floor` judges the whole option set, not just the kit, against a floor of one
  damage option plus one mitigation-or-heal option, returning a `FloorResult` (`has_damage`,
  `has_protection`, `met`).
- `is_mostly_estimate` flags an option whose estimated DE is more than half its baseline DE,
  so a number built mostly from guesses reads differently than one the formula computed.
- Each `KitOptionRow` also carries `anchor_de`: the option's baseline DE at the catalog
  panel's own last-submitted knobs, read only from that panel's already-cached corpus
  (`anchor_params`) and never triggering a fresh evaluation of its own. `anchor_de` is
  `None` when the catalog panel has not been run yet.
- `StartingKitForm.clean()` rejects two combinations no character creation can ever
  reach, each as a field error rather than a silent no-op: a tradition the chosen
  Beginning does not offer, and a species the chosen Beginning does not offer
  (`Beginnings.get_available_species()`). An unset species stays valid. The gift picker
  lists Major Gifts only, and any of them is valid under any tradition (#4659).

Below the kit report, a separate pool scan surfaces every character-creation starter pool
(a `PathGiftGrant` whose path is an active PROSPECT-stage path - the same paths
`StartingKitForm` and character creation itself offer, #3716 fix round 1), not just the
one combination just priced:

- `build_pool_scan() -> tuple[PoolScanRow, ...]` prices every technique once, at the same
  level 1 / gift thread level 0 starting context, in one cached evaluation shared by every
  pool (never a per-pool query or evaluation), then judges each path-and-gift pool against
  `meets_combat_floor`.
- `filter_pool_scan` / `count_pool_scan` narrow and count that list by `PoolScanFilter`:
  `FAILS_FLOOR` (the default), `NOTHING_CASTABLE`, or `ALL`.

The view (`tuning_techniques_fragment`) shares one endpoint across three POST intents,
named by constant rather than compared as bare literals: `INTENT_EVALUATE` evaluates the
catalog form as before; `INTENT_REFRESH` does the same but first drops the cached corpus;
`INTENT_KIT` prices one `StartingKitForm` combination without touching the catalog panel. A
GET carrying `?scan=<filter>` renders the pool scan fragment instead of the panel; a GET
carrying `?kit_path=&kit_gift=` (the pool scan's own "price this kit" link) prefills the kit
form. Refresh clears three things: `clear_corpus_cache` drops the per-knob catalog corpus for
the submitted knobs and the pool scan's own starting-context corpus, and the view separately
deletes the rendered panel entry itself (`_technique_cache_key`) - so a non-authoring config
change (retuning `CovenantRoleBlendConfig`, say) does not leave any of the three serving stale
results for the rest of its 24h timeout.

Every DE total on the kit report keeps the same formula/parsed-versus-estimate split as the
league table: `provenance_split` sums FORMULA and PARSED valuations together and ESTIMATE
valuations separately, so `kit_formula_de` and `kit_estimate_de` never blend into one number
that reads as more certain than it actually is.

**Two write paths joined that seam in #3712.** `TechniqueRemovedConditionAdmin` is a
standalone changelist and had no save hook at all, so a dispel row edited *there* never
invalidated its technique while the identical edit through the Technique page's inline
did — the same change had two outcomes depending on which page staff used. It now
invalidates on save, on delete, and on the changelist's bulk-delete action (which bypasses
`delete_model`). And `ConditionTemplateAdmin.save_related` bumps the catalog revision,
because a condition's delivery-channel rows (`ConditionModifierEffect`,
`ConditionDamageOverTime`, and the rest) are an input to what every technique applying that
condition is worth. That is a whole-catalog bump only: a technique's `cached_*` payload
lists hold the technique's *own* rows, so editing the condition they point at leaves
nothing per-instance to drop. Editing a `CapabilityType` row itself still does not
invalidate the corpus; that stays a manual reckon. The league table sorts by baseline DE, anchor DE, DE-per-anima, name, or
level (whitelisted); each row has a `<details>` drill-down showing every valuation line
(kind, label, value, provenance, arithmetic detail). Below the table: the zero/unpriced
bucket and provenance summary. Weapon-scaled damage profiles are flagged
(`weapon_scaled`), not weapon-augmented; execute ramps are flagged, not folded into the
headline; windup techniques divide DE by `1 + windup_rounds`.

### Capabilities panel — DE-per-point league table (#3390)

Answers "what does one point of this capability mechanically buy in combat power,"
extending the DE currency to the third instrument — `CapabilityType`. Lives in
`world.magic` for the same reason the Techniques evaluator does (reuses live combat
formulas, importable by future budget/simulation phases):

- `world/magic/services/capability_power_eval.py` —
  `evaluate_capability(capability, *, context, reference) -> CapabilityPowerReport` (the
  unit-test seam) and
  `evaluate_all_capabilities_with_reference(EvalContext) -> (list[CapabilityPowerReport], ReferenceFrame)`.
  Types in `world/magic/types/capability_power.py`.
- **Pricing model (Decision 3, #3390):** post-#2704/#2708, a capability's mechanical
  value flows into checks entirely through authored `CheckTypeCapabilityModifier` rows.
  Each row's `weight` is the exact pre-truncation marginal rate (the derivative of
  `weight * (value - baseline)` w.r.t. `value` is `weight`) — treated directly as a
  synthetic `roll_modifier` shift and measured via `de_valuation.reference_attack_de`
  base-vs-shifted, the SAME machinery the technique/condition generic-modifier
  valuators use. This is a documented ESTIMATE-provenance linear approximation, not the
  full truncated/largest-remainder allocation (`world.checks.services
  ._capability_point_allocation`) — that needs a real `CharacterSheet`'s simultaneous
  capability set, which doesn't exist for "one abstract point of capability X."
- **No authored bridge = 0 DE, not a crash (Decision 5):** a capability with zero
  `CheckTypeCapabilityModifier` rows prices at exactly 0.0 with a `no_authored_bridge`
  flag on the report. As of #3390 no production seeder authors these rows, so a real
  deploy prices **every** capability at 0 today — correct behavior, not a gap.
- **Guardian-reaction leg needs no bespoke code (Decision 4):** guardian reactions
  resolve through ordinary `CheckType`s via `compute_check_rating` — this evaluator
  already iterates every authored `CheckTypeCapabilityModifier` row across every
  `CheckType`, so a guardian-reaction bridge row prices itself automatically the moment
  staff author one.
- **Not reused here:** `CapabilityPowerConfig`/`apply_capability_curve` (the
  caster-power-scales-magnitude geometric curve, ADR-0169) answers a different
  question — this evaluator prices what one point *buys*, not how caster power scales a
  magnitude. No conflict, no duplication.

Panel mechanics mirror the Techniques panel: a param form (level, thread level, matchup
knobs — no severity/duration axis, capabilities have none) POSTs a recompute cached 24h
under an exact-param key with a `tuning-capability-power:last` pointer
(`capability_power_analytics.py`). The league table sorts by `total_de` desc; each row
has a `<details>` drill-down showing every check-bridge valuation line. Below the
table: the zero/unpriced bucket (today, the whole catalog per Decision 5) and
provenance summary.

### Scaling settings panel — every number that sets how strong a level is (#5093)

A read-only panel (`web/admin/tuning/scaling_settings.py`, template `_scaling_panel.html`, rules
in `_panel_css.html` under `.scaling-*`) that shows the rank-means-level rows together, each with
a link to the admin page that edits it. It writes nothing, and a missing row or config reads
"not set" or "no rows yet" rather than raising or being created (it reads the singletons with
`filter(pk=1).first()`, never `get_singleton()`, which creates the row). In the order it shows
them:

1. **How strong each level is on a roll**, at the path-change levels 1, 3, 6, 11, 16, 21 and 26
   (`PATH_CHANGE_LEVELS`): the check baseline, the tier bonus jump on reaching each level, a
   character's level term (`level_points`), an NPC's opposition (`difficulty_points`, baseline
   plus tier bonus) and one level's width.
2. **The worked example**, computed live: a level 5 character against a level 4 NPC, level 6
   against 5, level 11 against 5. Each side is `difficulty_points` of its level (a character
   with ordinary skills totals her level's strength), read through `load_ranks` and
   `band_position`, the subtraction `resolve_standing` makes; "at the edge of the chart" is a
   difference at or past the highest authored `ResultChart`.
3. **Settings**: level share, the tier rows, buff sizes on rolls, the value override count,
   development cost, fatigue and backfire difficulty, each with its value, what it changes in
   play and an edit link.
4. **Development cost per step** by value band 0 to 59, with the Gift thread row multiplied by
   the gift `ThreadPullCost.imbue_cost_multiplier` (`get_imbue_cost_multiplier`).
5. **Pools and caps**: every pool, cap and rung lane at the path levels, saying when a lane has no
   rows. The Thread perk points lane (#4458, read at a thread's level, `_POOL_SPECS`) carries a
   note that a thread earns the points of the highest row at or below its level and none below
   the lowest row, and that a row at level 0 and one at every tenth level is enough
   (`PoolRow.note`).
6. **Buff sizes in points**: rolls (one "at any level" row while every level reads the same),
   then a small table each for stats, to-hit, damage and protection.

Every table loads once whatever the number of levels, sizes or lanes: the baselines, size
fractions and value overrides of all lanes come in one query each, and `level_points` and
`load_ranks` take the loaded tables (`tables=`, `level_share=`, `baselines=`, `tiers=`). The
query count is pinned in `test_tuning_scaling_panel.py`, which also holds the reader tests
against the seeded rows, the superuser gate and the styling test (every class the panel emits has
a rule reaching the dashboard page).

## Game Ops — `/admin/_ops/` (`admin_ops`)

Parallel structure to Game Tuning: a page skeleton (`src/web/templates/admin/tuning/ops.html`)
of HTMX-loaded panels, all gated by the same `superuser_required` from `tuning/views.py`.
Six panels total - four pure-read analytics panels from `metrics.py`, a Technical
Health panel from `tech_health.py`, and a Required-Content sentinel panel from
`required_content.py`:

| Panel | Fragment view | URL name |
|---|---|---|
| Progression | `ops_progression_fragment` | `admin_ops_progression` |
| Economy | `ops_economy_fragment` | `admin_ops_economy` |
| Story/GM | `ops_story_fragment` | `admin_ops_story` |
| Reports | `ops_reports_fragment` | `admin_ops_reports` |
| Technical Health | `ops_tech_fragment` | `admin_ops_tech` |
| Required content | `ops_required_content_fragment` | `admin_ops_required_content` |

The Missing combat content page (`_combat_content/`, `admin_combat_content`, #4906) is a
full page under Ops, not a panel; see the sentinel section below.

Views live in `src/web/admin/tuning/ops_views.py`.

### `src/web/admin/tuning/metrics.py`

Every weekly series is one `TruncWeek`-aggregated query, Monday-anchored, zero-filled
over the last N ISO weeks (default 8) so a week with no rows still renders a bar:

- `progression_series(*, weeks: int = 8) -> list[WeeklySeries]` — XP earned
  (`CharacterXPTransaction`, `amount__gt=0`), development points
  (`DevelopmentTransaction`), level-ups (`ClassLevelAdvancement`).
- `level_distribution() -> list[tuple[int, int]]` — `(level, character_count)` for
  primary `CharacterClassLevel` rows, one query.
- `economy_series(*, weeks: int = 8) -> list[WeeklySeries]` — minted / sunk /
  transferred coppers from `CurrencyTransfer`, bucketed by a source with no holder
  kind (mint), a destination with none (sink), or both kinds set (transfer; a holder deleted
  later nulls its FK but keeps its kind, #4467) — mutually exclusive and exhaustive
  per `currency/services.py:86-95`.
- `money_supply() -> dict[str, int]` — `{"purses": n, "treasuries": n, "total": n}`,
  summed balances (not row counts).
- `story_series(*, weeks: int = 8) -> list[WeeklySeries]` — beats completed
  (`BeatCompletion`), scenes started (`Scene`).
- `story_snapshot() -> dict[str, int]` — point-in-time counters: `active_stories`,
  `active_gm_tables`, `pending_session_requests`, `gms_active_30d`.
- The Story/GM panel (`ops_story_fragment`, `views.py`, not `metrics.py`) also reads
  `GMRewardConfig.load()` directly and passes it as `reward_config` — a read-only
  surfacing of the GM Story Reward's tunable award values (#2123) alongside the other
  story/GM balance knobs on this panel, with a link to the model's normal admin change
  form for actual edits (this dashboard stays read+preview-only per its own contract).
- `reports_snapshot() -> list[ReportBucket]` — open/total counts for each
  player-submissions queue (Player Feedback, Bug Reports, Player Reports, System
  Errors), one query per model via a single `Count`/`Case`/`When` aggregate; "open"
  means `SubmissionStatus.OPEN` specifically.
- `WeeklySeries` (frozen dataclass): `label`, `points: list[WeeklyPoint]`.
- `WeeklyPoint` (frozen dataclass): `week_start: datetime.date`, `value: float`.
- `ReportBucket` (frozen dataclass): `kind`, `open_count`, `total`, `staff_url` —
  links each bucket to its corresponding React staff page
  (`/staff/feedback`, `/staff/bug-reports`, `/staff/player-reports`, `/staff/system-errors`).

### `src/web/admin/tuning/tech_health.py`

`collect_tech_health() -> TechHealthSnapshot` — pure-read process/cache/error
telemetry: idmapper cache footprint via
`evennia_extensions.observability.idmapper_gauge.snapshot()` (top 15 models by
approximate bytes, via `pympler.asizeof`), this process's RSS/CPU via `psutil`, the
open (`SubmissionStatus.OPEN`) `SystemErrorReport` count, and deploy-identifying env
vars (`GIT_SHA` or `SOURCE_COMMIT`; whether `SENTRY_DSN` is configured).

`TechHealthSnapshot` (frozen dataclass): `idmapper_top: list[tuple[str, int, int]]`
(`model_label`, `instances`, `approx_bytes`), `idmapper_total_bytes`,
`process_rss_bytes`, `process_cpu_percent`, `open_system_errors`, `system_errors_url`,
`git_sha: str | None`, `sentry_dsn_configured: bool`.

Unlike the other Ops panels, Technical Health is admin-triggered on demand (a Refresh
button, `hx-trigger="click from:#panel-tech-refresh, load delay:1s"` in `ops.html`)
rather than loaded plainly on page load, since walking the idmapper cache with
`pympler.asizeof` can be slow with a large cache.

### Required-content sentinel - `src/web/admin/tuning/required_content.py`

Some code paths hard-depend on a specific authored database row - a named
`ConditionTemplate`, a `CheckType`, a tuning config singleton - rather than on the
shape of a table, and nothing enforces that dependency at the database layer. This
module is the registry of those dependencies (#3444): `_declarations()` is the
single place a new content dependency gets registered, each row naming its consumer
(`file:line function()`) and the consequence a player or staff member experiences
when the row is absent.

- `ContentDependency` (frozen dataclass): `key`, `label`, `tier`, `consumer`,
  `consequence`, `probe`, and optional `admin_model`. `DependencyTier` is `REQUIRED`
  (a code path a player or staff member can hit today breaks or goes silently inert)
  or `TUNING` (a config singleton the game runs without, just with worse numbers).
- Every panel row links to the admin page where its rows are authored (#3831):
  `DependencyRow.admin_url` resolves `admin_model`, else the probe's own
  `model_label()`, through `web.admin.authoring.links.admin_changelist_url`, and
  renders no link for a model with no registered `ModelAdmin`. Set `admin_model` on a
  `CustomProbe` declaration, which names no model itself. A probe that knows the exact
  page its gap is fixed on sets `ProbeResult.admin_url` instead, which wins (the Soulfray
  Stage Builder rows, #4089; the character creation readiness rows link the Technique
  changelist filtered by `authoring_gap`, or the Path Gift Grant list when a starter-pool
  gap has nothing authored to wire, #4545).
- **A readiness probe calls the consumer's own filter, never a copy of it (#4545).** The
  character creation rows (`path-gift-starter-pools`, `cg-gift-pools-takeable`, and the
  Tuning row `cg-techniques-cast-effect`) count techniques through
  `world.magic.services.cg_catalog.cg_takeable_techniques()`, the same queryset the gift
  list and technique picker filter on. The starter-pool row once counted every starter
  technique and read complete on a production catalog where no technique had a cast
  template and character creation offered no gift. Reviewer:
  `tools/agents/derived-classifier-reviewer.md` (its sentinel section).
- Four probe shapes, all subclasses of `ContentProbe`: `NamedRowsProbe` (every one
  of a set of names exists on a model, case-sensitive by default - opt into
  `case_insensitive=True` only for a declaration whose consumer itself resolves
  case-insensitively, which today is exactly the `ConditionTemplate` declarations
  via `ConditionTemplate.get_by_name`), `AnyRowProbe` (a singleton/config table has
  at least one row), `FilteredRowProbe` (a row matching an exact compound filter
  exists on a model - a name filed under the wrong parent category, the wrong
  `trait_type`, the wrong key column, where a name-only probe would be a false
  green), and `CustomProbe` (delegates to an arbitrary callable for a composite,
  cross-model invariant `FilteredRowProbe` can't express, such as the Surrounded
  isolation bundle needing a `ConditionTemplate`, a `ConsequencePool`, and a
  `ConditionStage` all to exist together).
- `collect_required_content() -> RequiredContentSnapshot` batches every
  `NamedRowsProbe` sharing a model label onto one `values_list("name", flat=True)`
  query per label (exact case, not lowercased - a `case_insensitive=True` probe
  casefolds on its own inside `resolve()`), rather than one query per declaration,
  then resolves every declared dependency against that pre-fetched set (or its own
  query, for `AnyRowProbe`/`FilteredRowProbe`/`CustomProbe`). `RequiredContentSnapshot`
  sorts the result into `missing_required`, `present_required`, `missing_tuning`,
  `present_tuning`.
- **Per-row links (#4906).** A probe that names rows can link each one to its own fix
  page: `ProbeResult.flagged` is a tuple of `FlaggedRow(text, url)`, filled alongside
  `missing` (the same texts in the same order, so every reader of `missing` is
  unchanged). The panel draws `flagged` as links when present, else `missing` as text.
- **Missing combat content flags (#4906, slice 4 of #4843)** - five `TUNING` rows from
  `web/admin/tuning/combat_role_flags.py` (`combat_role_declarations()`, folded into
  `_declarations()`): `combat_vow_no_picks` (a vow with no focus pick of its own, nor on
  its anchor for a sub-role, that a holder could buy with perk points; links its vow page;
  `combat_holder_over_budget`, which compared a holder's chosen picks with the budget per vow
  level, was removed in #4458 with the budget), `combat_condition_never_read` (a condition
  carrying a property, landed by something, with no reader of any property it carries and
  none naming it), `combat_condition_set_by_nothing` (a condition carrying a property some
  row reads, landed by nothing; both condition flags link the condition's combo map and
  read the combo map's own batched lists in `web/admin/combo_map/live.py`, so the two
  cannot disagree), `combat_pick_blank_payload` (a pick with no stat scaling,
  situational perk, added effect or condition that a holder could buy; links its
  vow page) and `combat_style_unused` (a style no Tradition teaches or that works with no vow). Flags only: nothing is blocked
  and no save refuses for them. The run is a fixed number of queries however many rows
  there are (pinned as `FLAG_QUERIES` in `tests/test_combat_role_flags.py`).
  Two more rows cover thread perks (#4458, `required_content.py`): `thread-perk-points`
  (`REQUIRED`: no row of the thread perk points lane gives a thread any points, so no player
  can buy a perk; links the lane's baseline rows) and `thread-perks-that-do-nothing` (`TUNING`:
  a perk that no vow row, condition mechanic or cast payload reaches, listed with its edit page).
  `collect_combat_role_flags()` resolves just these five for the **Missing combat
  content** page (`_combat_content/`, `admin_combat_content`, superuser-only,
  `combat_content_views.py`: Flag / What / Fix it, one row per open flag, each flagged
  row linked) and the Combat roles panel's row of the same name ("N open flags").

The panel probes the live database because no repo artifact can answer the
question: seeds under `world/seeds/` are clone-bootstrap and E2E scaffolding only,
never a stand-in for the corpus, and the database is the single master copy of
authored content (ADR-0238). See
`docs/adr/0251-content-dependencies-are-a-live-db-registry.md` for the rejected
alternatives (try/except guards at the lookups, a repo-side manifest, a Django
system check, per-package declaration files).

### Default rows staff create with one press - `src/world/seeds/default_rows/` (#5607, #5640)

Some rows the code reads have a name, a key, a tier or settings that leave nothing to
decide. Staff do not type them. The superuser page "Create the missing default rows"
(`admin_default_rows`, `web/admin/default_rows_views.py`) lists what the database lacks and
does the writes of the groups staff tick. The Required content row `default-rows` links to it.

- `default_specs()` is the whole list in the order a press makes the writes.
  `missing_default_rows()` reads what is left and `create_missing_default_rows(groups,
  written_by=...)` does it in one transaction, validated, credited to the operator and logged.
- There are four kinds of write (`specs.py`): create a missing row, fill a column that is null
  or blank, add a many-to-many link the row lacks, and change a value that still holds the old
  value the list names.
- **Each write is done once** (ADR-5640). `DefaultRowRecord` keeps the list's key for a write
  and the id of the row, so a row staff renamed is still found, and a row or value they
  deleted, unlinked, blanked or set back is left alone.
- The press never deletes and never removes a link. It never calls a helper that corrects a
  drifted row, such as `ensure_canonical_check_outcome`, because production rows hold staff
  edits.
- A write whose row is missing is listed as blocked, and one that needs a row of a group that
  is not ticked names that group.
- A created row takes `PLACEHOLDER` text where text is required. The page writes no prose.

## Content-repo load surface — `/admin/_content_load/` (#1220)

`src/web/admin/content_load_views.py` — a superuser-only upsert of the maintainers'
private content repository into the database, mirroring the "Load sane defaults" seed
button's confirm/run shape but as an `update_or_create`-by-natural-key upsert rather
than create-if-missing:

- `resolve_content_root() -> Path | None` — reads `CONTENT_REPO_PATH` from the process
  environment (already loaded by the `arx` CLI's dotenv handling; this module does not
  re-parse `.env`) and returns it only if set and a real directory. Reused by
  `game_setup_views.game_setup` for the `content_repo_configured` flag shown on the
  Game Setup hub.
- `content_load_confirm` (GET, `admin_content_load`) — renders a confirm page, or the reason in
  place of the button when the database has content (#6203). `content_load_run` refuses the same way.
- `content_load_run` (POST, `admin_content_load_run`) — drives
  `core_management.content_fixtures.load_world_content` (the same path
  `tools/build_content_fixtures.py --load` uses), flashes a created/updated/placeholder
  count via `django.contrib.messages`, and redirects to the Game Setup hub. See
  `content-authoring.md`, "How a load works".

The Game Setup hub (`src/web/templates/admin/game_setup.html`) shows a "Load content
repo" link when `CONTENT_REPO_PATH` is configured, else a hint to set it in `src/.env`
— the Import Data upload remains the path for ad-hoc fixture files either way. The hub
also links to both dashboards described above ("Tune mechanics" → Game Tuning, "Monitor
the live game" → Game Ops).

## Permissions

Every view on both dashboards (and the content-load surface) is superuser-only:
`@staff_member_required` (Django admin's own staff gate) plus an explicit
`request.user.is_superuser` check that raises `PermissionDenied` otherwise. On the
tuning/ops surface this is centralized in `web.admin.tuning.views.superuser_required`,
a decorator both `tuning/views.py` and `tuning/ops_views.py` import and apply; it
mirrors the gate `game_setup_views.py` and the seed views already use (ADR-0022).

## HTMX pattern

- Vendored `htmx.min.js` (`src/web/static/admin/js/vendor/htmx.min.js`), loaded via
  `<script src="{% static %}" defer>` at the bottom of each dashboard template — no CDN
  dependency.
- `django-htmx` (`django_htmx` in `INSTALLED_APPS` + `HtmxMiddleware`) provides
  `request.htmx` detection server-side.
- CSRF: one `hx-headers='{"x-csrftoken": "{{ csrf_token }}"}'` attribute on each
  dashboard's root wrapper div (`#tuning-root`, `#ops-root`) — every HTMX request
  under that wrapper inherits the header automatically. No hand-written fetch/CSRF
  JS anywhere on either dashboard.
- Each panel is a `<section class="tuning-panel">` that self-loads via
  `hx-get="{% url '...' %}" hx-trigger="load"` (the Technical Health panel instead
  triggers on `click from:#panel-tech-refresh, load delay:1s`, since it's
  refresh-on-demand). Panels needing their own slider/selector forms (checks,
  consequences, conditions, simulation) embed that form *inside* their fragment
  template so an `hx-get` re-render from the slider itself replaces the whole panel,
  form included.
- Shared panel CSS lives in one include, `admin/tuning/_panel_css.html` (`.tuning-panel`,
  `.bar-row`/`.bar-track`/`.bar`, `.tuning-table`, `.stat-tiles`/`.stat-tile`,
  `.panel-columns`), `{% include %}`d once near the top of each dashboard template.
  All colors reference Django admin's CSS custom properties (`var(--body-fg)`,
  `var(--body-bg)`, `var(--hairline-color)`, `var(--primary)`) so panels inherit
  admin light/dark theming automatically.

## Tests

- `src/web/admin/tests/test_tuning_views.py` — the dashboard skeleton (routing,
  superuser gate, panel scaffolding).
- `src/web/admin/tests/test_tuning_scaling_panel.py` - the Scaling settings panel (#5093).
- `src/web/admin/tests/test_checks_analytics.py`,
  `test_consequence_analytics.py`, `test_condition_analytics.py` —
  the checks/consequences/conditions panels.
- `src/web/admin/tests/test_tuning_simulation_view.py` — the simulation
  form/cache flow.
- `src/web/admin/tests/test_ops_views.py`, `test_ops_metrics.py` — Ops panels and
  `metrics.py`'s query helpers.
- `src/web/admin/tests/test_required_content.py` - the required-content registry
  and collector, both directions (present and missing) per probe shape.
- `src/web/admin/tests/test_cg_gift_readiness_sentinel.py`,
  `test_path_gift_pool_sentinel.py` - the character creation readiness rows, driven
  through the panel and checked against `get_gift_options` combination by combination.
- `src/web/admin/tests/test_content_load_views.py` — content-load confirm/run flow.
- `src/world/combat/tests/test_simulation.py` — the simulator's isolation contract
  (nothing persists across a batch) and outcome tallying.
