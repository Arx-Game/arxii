# Mechanics System

Game engine for modifier collection, stacking, amplification, immunity, and source tracking from distinctions (and future sources like equipment and spells).

**Source:** `src/world/mechanics/`
**API Base:** `/api/mechanics/`

---

## Enums (constants.py)

```python
from world.mechanics.constants import (
    ResonanceAffinity,          # CELESTIAL, ABYSSAL, PRIMAL
    STAT_CATEGORY_NAME,         # "stat"
    GOAL_PERCENT_CATEGORY_NAME, # "goal_percent" (target "all"; see goals.md, "Levers")
    GOAL_POINTS_CATEGORY_NAME,  # "goal_points" (total_points, per_goal_limit, flat_bonus,
                                # applications_per_day; goal domains were removed by #5381)
    REVERIE_CATEGORY_NAME,      # "reverie" (held_limit, likes_per_week, struggles_per_week,
                                # goals_per_week; see quirks.md, "Reveries")
    TAGGED_CHECK_TIER_CATEGORY_NAME,  # "tagged_check_tier" (like, struggle; see quirks.md)
    CRASHOUT_CATEGORY_NAME,     # "crashout" (fatigue_percent; see quirks.md, "The crashout")
    RESONANCE_CATEGORY_NAME,    # "resonance"
    INCOME_CATEGORY_NAME,       # "income" (#4394, the five levers; see "Levers" below)
    REPUTATION_GAIN_CATEGORY_NAME, RELATIONSHIP_GAIN_CATEGORY_NAME,
    COMFORT_CATEGORY_NAME, FATIGUE_COST_CATEGORY_NAME,
)
```

## Types (types.py)

```python
from world.mechanics.types import (
    ModifierSourceDetail,  # Dataclass: source_name, base_value, amplification, final_value, is_amplifier, blocked_by_immunity
    ModifierBreakdown,     # Dataclass: modifier_target_name, sources (list[ModifierSourceDetail]), total, has_immunity, negatives_blocked
    # The shared bonus valuation and the Bonuses band (#5206):
    HeldEffect,            # One held distinction effect: the effect, the held rank and the stored value
    HeldEffectsValuation,  # What value_held_effects returns for one target's held effects
    HeldCardBonus,         # A card's share on a target: its label and its HeldEffect
    FlatBonus,             # A flat addend on a target (a home's comfort, an achievement reward): label, value
    BonusSource,           # One source line in the band: label, value
    BonusRow,              # One target's row: target_name, label, definition, total, immune, sources
    BonusGroup,            # One category's rows: category_name, heading, rows
)
```

---

## Models

### Lookup Tables (SharedMemoryModel - cached, rarely change)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `ModifierCategory` | Broad groupings for modifier targets (stat, magic, affinity, resonance, goal points, etc.) | `name` (unique), `description`, `display_order` |
| `ModifierTarget` | Unified registry of all things that can be modified; it replaced separate Affinity and Resonance models (it also held goal domains until #5381 removed them) | `name`, `category` (FK ModifierCategory), `description`, `display_order`, `is_active`, `target_trait` (FK Trait, nullable), `target_being` (FK WorshippedBeing, nullable, #4333 favor categories), `target_check_category` (FK CheckCategory, nullable) and `target_scope_check_type` (FK CheckType, nullable), the `botch_immunity` category's scope, exactly one set (#4386), `target_condition` (FK ConditionTemplate, nullable, SET_NULL; the condition a build rate, control or penalty percent is for, required in the three condition percent categories and refused elsewhere, one target per category and condition, #5381), `affiliated_affinity` (self FK), `opposite` (self OneToOne), `resonance_affinity` (ResonanceAffinity), `spent_at_creation` (bool, default False, #5206: a bonus used up inside character creation, which the Bonuses band leaves out) |

### Per-Character Data

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `ManeuverEffect` | One named part of a combat maneuver and its base value (#4783); twelve fixed rows, admin edit-only | `key` (unique), `base_value`, `notes` |
| `ModifierSource` | Encapsulates where a modifier originated; links effect template to character instance | `distinction_effect` (FK DistinctionEffect), `character_distinction` (FK CharacterDistinction, CASCADE), `residence_comfort` (bool), `form_combat_profile` (FK forms.FormCombatProfile, SET_NULL) |
| `CharacterModifier` | Materialized modifier value on a character for fast lookup (SharedMemoryModel) | `character` (FK CharacterSheet), `value` (int, can be negative), `source` (FK ModifierSource, CASCADE), `expires_at` (nullable datetime), `created_at` |

### Key Model Properties

```python
# ModifierSource
source.source_type     # "distinction", "residence_comfort", "form", or "unknown"
source.modifier_target   # ModifierTarget from source.distinction_effect.target
source.source_display  # "Distinction: Strong", "Residence comfort", "Form: ...", or "Unknown"

# CharacterModifier
modifier.modifier_target  # Derived from source.modifier_target (not stored directly)
```

### Stacking Rules

- All modifiers for a given `modifier_target` stack (values are summed).
- Modifiers with `value == 0` are hidden from display.
- `modifier_target` is derived from `source.distinction_effect.target` -- never stored directly on `CharacterModifier`.

### Situation System
Reusable authored scenarios (`SituationTemplate`) composed of Challenges and
Traps, instantiated at a location by a staff-triggered Action.

- **Models:** `SituationTemplate`, `SituationChallengeLink` (#1895 — carries
  `target_object_name`, the authored display name for the ChallengeInstance's
  auto-created target object), `SituationTrapLink` (#1625 — authored trap
  blueprint), `SituationInstance`, `ChallengeInstance` (the object a challenge stands at
  keeps them as `cached_challenge_instances`, which a `ChallengeInstance` save or delete
  clears; a step through an exit reads that list to learn whether a challenge blocks it,
  #5557)
- **Key Functions:**
  - `instantiate_situation(template, location) -> SituationInstance` (#1625,
    extended #1895, `world/mechanics/situation_services.py`) — mints a
    `SituationInstance`, materializes `SituationTrapLink` rows into
    `room_features.Trap` rows, and materializes `SituationChallengeLink` rows
    into `ChallengeInstance`s (auto-creating a bare `ObjectDB` per link named
    from `target_object_name`, then delegating to the existing
    `instantiate_challenge()`). All wrapped in one `transaction.atomic()` block.
- **Trigger:** `SetSituationAction` (`actions/definitions/situations.py`) +
  `CmdSetSituation` (`commands/setsituation.py`, telnet key `stage situation`) —
  gated on `MinimumGMLevelPrerequisite(GMLevel.JUNIOR)` (staff bypass
  preserved, #2117), in-scene verb mirroring `SetTheStageAction`/`CmdSetStage`
  (STARTING tier). No duplicate-instantiation guard (intentional — see
  ADR-0091).
- **Admin:** `SituationTemplateAdmin` has `SituationChallengeLinkInline` and
  `SituationTrapLinkInline` for authoring.
- **Integrates with:** room_features (`Trap` model, `check_room_traps_on_entry`),
  actions (`SetSituationAction`), evennia (`ObjectDB` auto-creation for
  challenge targets)

---

## Key Methods

### Service Functions (`services.py`)

```python
from world.mechanics.services import (
    get_modifier_total,
    get_modifier_breakdown,
    create_distinction_modifiers,
    delete_distinction_modifiers,
    update_distinction_rank,
)

# Get total for a specific ModifierTarget (requires CharacterSheet + ModifierTarget instances)
total = get_modifier_total(character, modifier_target)

# Get detailed breakdown with amplification/immunity calculations
breakdown = get_modifier_breakdown(character, modifier_target)
# Returns ModifierBreakdown with sources, total, has_immunity, negatives_blocked
```

### Aspect targets (#4827)

```python
from world.mechanics.services import ensure_aspect_target

# The aspect-category target an Aspect's bonuses land on (target_aspect = the Aspect row),
# created if missing; None when another category already owns the name (resolve by hand).
target = ensure_aspect_target(aspect)   # AspectAdmin.save_model and ensure_aspect_targets() call this
```

`ModifierTarget.target_aspect` is a nullable one-to-one onto `classes.Aspect`, the sibling of
`target_check_type`; the check seam reads it through `aspect.modifier_target`
(`docs/systems/checks.md`, "The aspect lever").

### Skill targets (#4820)

```python
from world.mechanics.services import ensure_skill_target, trait_modifiers_for_sheet

# The stat-category target a skill's bonuses land on (target_trait = the skill's trait),
# created if missing; None when another category already owns the name (retarget by hand).
target = ensure_skill_target(skill)   # SkillAdmin.save_model and the paste call this

# trait.pk -> the modifier a roll on that skill or stat gets, for the sheet (#4730): card and condition
# rows in three queries, worn crafted pieces and the equipment walk from cached handlers.
modifiers = trait_modifiers_for_sheet(sheet, traits)
```

When a skill is renamed, the Skill, Trait and Combat style admins call
`rename_skill_target(skill, old_name)`. It gives the bonus row the new name, unless staff named
the row themselves or another row already holds the new name.

### Equipment bonuses in a total

`get_modifier_total(sheet, target)` is more than the stored `CharacterModifier` rows. It adds,
at read time and with nothing stored:

- for a target whose category is in `EQUIPMENT_RELEVANT_CATEGORIES` (`constants.py`: the stat,
  magic, affinity, resonance, both favor and the maneuver effect categories), the equipment
  walk (`equipment_walk_parts`): worn item facets, mantles and motif style, then the engaged
  vow's role bonus, level bonus and stat scaling. A favor target counts the role's bonus once,
  not once per item;
- what worn crafted pieces give the target, plus the gear percent a card adds to that;
- the fashion bonus, only when the caller passes a `perceiving_society`.

Active conditions are a separate read (`get_condition_modifier_total`, and the check seam's
gathered breakdown).

### Amplification and Immunity

```python
# get_modifier_breakdown applies these rules:
# 1. Amplifying sources: add their amplifies_sources_by bonus to all OTHER sources
# 2. Immunity: if any source grants_immunity_to_negative, all negative final values are blocked
# 3. Orphaned rows (source.distinction_effect is null — SET_NULL after the effect template
#    is deleted, or a future non-distinction source type) are skipped: they contribute
#    nothing and are not listed in sources, since their amplifier/immunity/label semantics
#    are gone.

breakdown = get_modifier_breakdown(character, modifier_target)
breakdown.total            # Final stacked value after amplification/immunity
breakdown.has_immunity     # True if any source grants negative immunity
breakdown.negatives_blocked  # Count of negative modifiers blocked by immunity
for source in breakdown.sources:
    source.base_value       # Raw modifier value
    source.amplification    # Bonus from other amplifying sources
    source.final_value      # base_value + amplification
    source.is_amplifier     # Whether this source amplifies others
    source.blocked_by_immunity  # Whether this source was blocked
```

### Shared bonus valuation (#5206)

`get_modifier_breakdown` no longer values distinction rows inline. The per-effect valuation
was pulled out so a caller with no modifier rows, such as a character-creation draft, values a
card's effect the same way a roll does.

```python
from world.mechanics.services import (
    distinction_effect_value,
    value_held_effects,
    held_effect_for,
    sheet_derived_reader,
    sheet_valuation_level,
)

# One held effect's base value: a derived amount, else a sized table value, else the stored
# value. Also returns the table (value, size) when the effect was sized.
distinction_effect_value(effect, rank=rank, value=value, level=level,
                         value_table=table, derived_reader=reader)

# One target's held effects valued as a roll values them, with amplification and immunity
# applied in one place. Returns a HeldEffectsValuation.
value_held_effects(held, level=level, value_table=table, derived_reader=reader)
```

`get_modifier_breakdown` calls `value_held_effects` with a character's rows (`held_effect_for`
turns a distinction-sourced row into a `HeldEffect`, `sheet_derived_reader` reads derived
amounts off the sheet, `sheet_valuation_level` gives the level a sized effect reads the table
at). Its behavior did not change. `modifier_rank_sizes_prefetch()` is the prefetch a read of
`CharacterModifier` rows uses for its effects' rank sizes.

### The Bonuses band (#5206)

`world/mechanics/bonuses.py` builds the character sheet's Bonuses band: each bonus total by
kind, each with the sources that gave it.

- **`bonus_groups(targets, *, cards, flats, equipment, level_for, derived_reader)`** does the
  grouping, valuing and filtering. `cards` are `HeldCardBonus` lists per target, `flats` are
  `FlatBonus` lists per target, `equipment` gives a target's equipment shares, and
  `level_for` gives the level a sized effect reads a lane's table at. It leaves out targets
  marked `spent_at_creation`, inactive targets, and rows that total 0 and grant no immunity.
  A lane's value table loads once, only when a sized effect needs it. The lane's taper is not
  applied. It returns `BonusGroup`s ordered by the category's `display_order`, each headed by
  the category's name printed the way a card prints a term.
- **`bonus_groups_for_sheet(sheet)`** feeds `bonus_groups` from one read of the sheet's
  modifier rows, joined to what the valuation and the labels need. A feature's bonus drops out
  while clothing covers it. A sized effect is priced in the target's `roll_lane`, so a sized
  Aspect card shows what the check adds. `CharacterSheetSerializer` returns the result as
  `bonuses` when the stats section shows (`docs/systems/character_sheets.md`).
- **Equipment sources.** Each worn crafted piece is a source named as the check seam names it
  ("Crafted: <piece>"), and the equipment walk is one "Equipment & attunement" source, read
  through the functions `get_modifier_total` adds them with. A target reached only through
  equipment is listed too. The walk runs only on `equipment_walk_target_ids(sheet)`
  (`services.py`), a bounded superset read through the cached thread, equipment and covenant
  handlers; crafted pieces are read only on `CharacterEquipmentHandler.crafted_modifier_target_ids()`
  (`world/items/handlers.py`), which reads the cached rows with no query.
- **`card_label(name, *, rank)`** names a card source, with its rank above 1. The sheet and
  the waiting sheet both use it. A striking feature (#5283) is not a card: its source is a
  `ModifierSource` naming a form trait or a marking (`SOURCE_TYPE_FEATURE`), a flat addend.
  The owner and staff read it under the feature's own name ("Burn scar"). Anyone else shown
  the band reads "Striking feature" (`FEATURE_SOURCE_LABEL`), and so does every roll's
  modifier line (`_flat_source_contributions`), because a roll is shown to everyone who sees
  it and the name of a scar would let a stranger match two faces of one character.
- **The waiting sheet.** `world.character_creation.sheet_preview` calls `bonus_groups` with a
  draft's cards and the home's comfort, at the level approval gives a new character, so the
  band reads the same before and after approval.

**`ModifierTarget.spent_at_creation`** (migration 0484 adds it; data migration 0485 sets it)
marks a target whose bonus is used up inside character creation, so it is not a bonus in play.
The data migration sets it on four targets, each matched by category and exact name:
`starting_technique_picks` and `magic_training_points` (`character_creation`),
`attribute_free_points` (`stat`) and `max_height_band_bonus` (`height_band`; read by
`CharacterDraft.height_band_bonus` since #5315, each point one more band above the tallest
selectable one). Staff edit it
in the ModifierTarget admin. It is a column rather than a category because the four targets
sit in three categories. `attribute_free_points` is the one target a card moves the statistics
budget through (`CharacterDraft.free_stat_points`, found by name in the `stat` category,
#5317). A card's effect on a statistic or a skill, a `stat` target with a `target_trait`, is a
modifier on the sheet and adds nothing to that budget.

**`ModifierTarget.roll_lane`** is the one answer to which lane a roll prices a sized modifier
on the target in: the effect kind's `value_lane`, else CHECK for a target bound to a check
type, an Aspect, a check category or a botch-immunity scope, else STAT for a stat or skill
target, else None (summed flat). It is CHECK for every target the check seam reads, which
prices them in the CHECK lane itself; the Bonuses band reads it, so it shows what a roll adds.

**Terms (`terms.py`).** `term_label(target_name)` is a target's name as a card prints it
(`physical_development` reads `physical development`, lowercase on purpose).
`term_definition(target)` is its definition from the row that owns the term:
`Trait.description` for a stat or skill target, `Aspect.description` for an Aspect target,
otherwise the target's own `description`. `character_creation.offers.terms_for` and the
Bonuses band both read them, so a term reads the same on a card and on the sheet.

### Distinction Lifecycle

```python
from world.mechanics.services import create_distinction_modifiers, delete_distinction_modifiers, update_distinction_rank

# When a CharacterDistinction is granted: create ModifierSource + CharacterModifier per
# non-resonance effect, then reconcile any resonance grants (see below).
modifiers = create_distinction_modifiers(character_distinction)

# When a CharacterDistinction is removed: cascade-delete all modifiers
count = delete_distinction_modifiers(character_distinction)

# When rank changes: recalculate modifier values (and re-reconcile resonance grants)
update_distinction_rank(character_distinction)
```

**Resonance-targeting distinction effects are handled separately (#1834).** A
`DistinctionEffect` whose `target.category.name == "resonance"` is skipped entirely by
the loop above — it never gets a `ModifierSource`/`CharacterModifier` row. Instead,
`create_distinction_modifiers` and `update_distinction_rank` both call
`reconcile_distinction_resonance_grants(character_distinction)`
(`world.magic.services.distinction_resonance`), which reads the `DistinctionResonanceGrant`
authoring sidecar on the distinction and grants real, rank-scaled `CharacterResonance`
currency (idempotent — a second call at the same rank grants nothing further). The `resonance`
`ModifierCategory` itself is not deprecated: non-distinction sources (facet/mantle/motif
passive bonuses, walked via `equipment_walk_total`) still read/write resonance-category
`CharacterModifier` rows normally. The aura percentage calculation
(`magic.services.recompute_aura()`) reads `CharacterResonance.lifetime_earned` grouped by
affinity and was never coupled to either path. The legacy `CharacterResonanceTotal`
denormalized aggregate was removed in the Spec A pivot — there is no sync step to keep in
lockstep.

**POWER-category distinction effects (potency, #1834 Task 7) are unaffected by the skip
above** — a `DistinctionEffect` on a POWER-category `ModifierTarget` (optionally gated by
`target_resonance`) still writes a normal `CharacterModifier` row through the loop. Two
consumers read it: a technique cast (`_derive_power`'s FLAT stage, already wired) and a
standalone thread pull, via `power_flat_bonus_for_resonance(sheet, resonance_id)` — mirrors
cast scope semantics exactly: sums matching POWER-category modifiers whose
`target_resonance` is either null (unscoped — applies to every resonance) or equals the
pull's resonance (excluding the unscoped `power_multiplier` target) via `get_modifier_total`.
See `world/magic/CLAUDE.md` "Distinction Potency (POWER axis)" for the pull-side wiring
(`world.magic.services.resonance._fold_distinction_pull_bonus`). The pull path is **not**
full parity with a cast: `_derive_power`'s FLAT stage also sums condition-sourced POWER
contributions (`get_condition_modifier_breakdown`), which the pull fold does not include —
that gap is real and remains.

**Favor categories (#4333).** `favor_invocation` (difficulty points eased on an invocation
check) and `favor_earning` (percentage points added to the earning rate) are scoped to a
worshipped being by `ModifierTarget.target_being` (a plain FK: one target per (category,
being), unique when set; null is the single "any being" target per category, held by
`ModifierTarget.clean()`, which also refuses a being outside the two favor categories). `world.worship.favor_services.ensure_being_modifier_targets` creates
them and `favor_modifier_total(sheet, being, category)` is the one reader (eager rows,
crafted items, the equipment walk, conditions). Both categories are in
`EQUIPMENT_RELEVANT_CATEGORIES`; for them `equipment_walk_total` adds the covenant role
bonus once (`covenant_role_base_total`) instead of once per equipped item. See
`docs/systems/worship.md`.

---

## Modifier Target Naming Conventions

| Category | Naming Pattern | Examples |
|----------|---------------|----------|
| `stat` | Lowercase stat name | `strength`, `dexterity`, `charm` |
| `action_points` | `ap_` prefix + descriptor | `ap_daily_regen`, `ap_weekly_regen`, `ap_maximum` |
| `development` | Category + `_skill_development_rate` | `physical_skill_development_rate`, `all_skill_development_rate` |
| `height_band` | Descriptive name | `max_height_band_bonus` |
| `resonance` | Resonance name | Uses `affiliated_affinity`, `opposite`, `resonance_affinity` fields |
| `goal_points` | The lever's code name (#5381) | `total_points`, `per_goal_limit`, `flat_bonus`, `applications_per_day` |
| `reverie` | The lever's code name (#5381) | `held_limit`, `likes_per_week`, `struggles_per_week`, `goals_per_week` |
| `tagged_check_tier` | The kind of quirk the check is about (#5381) | `like`, `struggle` (difficulty bands; see quirks.md, "The check context") |
| `crashout` | The lever's code name (#5381) | `fatigue_percent` (percent more or less of the fatigue a crashout adds; percentages add; see quirks.md, "The crashout") |
| `gear_percent` | The quality whose gear is scaled (#5381) | `allure`, `majesty` (percent on what worn crafted pieces give that quality), `fine_materials` (percent on what worn materials and gems are worth, #6158) |
| `social_defense` | The lever's code name (#5381) | `tier`, `subtle_tier`, `trusted_tier` (difficulty tiers on a social check against the holder) |
| `thread_cost` | The lever's code name (#5381) | `relationship_imbue_percent`, `relationship_pull_flat` |
| `reputation_loss` / `fame_gain` | The lever's code name (#5381) | `general` in each |
| `check_rank` | The kind of check (#5381) | `social` |
| `tagged_development` | The kind of quirk the roll was about (#5381) | `struggle`, `like` (development a successful tagged roll pays in the weekly run; see quirks.md, "Rewards from a tagged check") |
| `tagged_resonance` | The kind of tag the roll carried (#5381) | `quirk`, `goal` (resonance added when the roll's act is marked) |
| `goal_percent` | The lever's code name | `all` (goal domains and their per-domain percents were removed by #5381) |
| `favor_invocation` / `favor_earning` | `<being> favor invocation` / `<being> favor earning`; one `Any being ...` target each | `target_being` names the being; null = any being (#4333) |
| `income` / `reputation_gain` / `relationship_gain` / `comfort` / `fatigue_cost` | The category's own name; `reputation_gain` also `reputation_gain_society` and `reputation_gain_organization` | The five levers (#4394); see "Levers" |
| `disguise_sight` | `mundane`, `magical` (one per `DisguiseKind` value) | Sight through a mask (#4396, a check bonus since #5337); see "Levers" |
| `self_teaching` | `self_teaching` | Teaching herself magical skills (#5326); see "Levers" |
| `condition_intensity_percent` / `condition_penalty_percent` / `condition_fade_percent` / `condition_control_percent` | Staff-named, one per condition in each category; the name is never matched | `target_condition` names the condition (#5381). Build rate scales every gain of the condition's severity, penalty scales each check penalty it gives, fade rate (#5579) scales what the daily fade job takes off it; control has no reader yet. See `conditions.md` "A card's percent on a condition" |
| `botch_immunity` | Staff-named, one per scope (for example `Exploration botch immunity`) | `target_check_category` or `target_scope_check_type`, exactly one (#4386); a positive total means the character cannot botch at checks in that scope. See `checks.md` "Niche botch immunity" |

## Levers (#4394)

The five IC levers ApostateCD ruled a distinction may pull (2026-09-07; XP and Kudos never),
and two added since: disguise sight (#4396, an ease on the identification check since #5337)
and teaching herself magical skills (#5326, yes or no):
one `ModifierCategory` each, read at exactly one seam through `get_modifier_total`
(ADR-0278), by `world/mechanics/levers.py` (`lever_total`, `lever_totals` and `lever_targets` for several targets of one category in one query, `scale_by_percent`, `self_teaching_granted`). A percent
lever is integer percentage points on the amount being gained or charged (the
`favor_earning` convention): `amount * (100 + total) // 100`, whole units, floored. A loss is
never scaled. An unauthored target reads as 0 and the seam is byte for byte what it was.

| Lever | Category / target | Reader (the one seam) | Semantics |
|---|---|---|---|
| Income | `income` / `income` | `currency.services._income_for`: the house allowance a member collects (`distribute_allowance`) and an asset collection's landed net (`collect_asset_income`) | percent, floor 0; the house's even split (`per_member`) is unchanged, only what reaches the purse. The pool stays the ceiling and it is the bonus that bends to it, never a plain share: every member is paid up to their split first, then what the split left on the table (a Gambler's shortfall, the whole-copper remainder) tops up the members whose lever asked for more, in membership order, until the pool is spent; the treasury is never overdrawn |
| Reputation gain | `reputation_gain` / `reputation_gain`, plus `reputation_gain_society`, `reputation_gain_organization` | `societies.renown._reputation_gain_for` at `bump_society_reputation` and `bump_organization_reputation`, the chokepoints every regard write goes through (renown awards, stakes, crime) | percent on a positive delta only; the general target and the leg's target add; legend untouched (ADR-0249). The award loops read the percent once (`reputation_gain_percent`) and pass `scale_gain=False` so a deed records what each society actually moved by; creation's connection and enemy seeds pass `scale_gain=False` too, since a starting seed is where the character begins, not regard gained in play |
| Relationship gain | `relationship_gain` / `relationship_gain` | `relationships.services._relationship_gain_for` in `apply_affection_shift`, for the sheet whose regard moves | percent on a positive amount; conflict is not a gain. The SHIFT_AFFECTION consequence handler reports the scaled shift and names a gain scaled to nothing `no_gain`, not a repeat |
| Comfort | `comfort` / `comfort` | `locations.comfort_effect.comfort_level_for_character`, the residence read behind the AP-regen comfort modifier | flat shift in comfort levels, clamped to 1-10. Read when the residence modifier is re-materialized: on a residence or room-comfort change, and (`refresh_comfort_lever`) when a distinction carrying a comfort effect is granted, ranked up or removed, and once at the end of finalize, after the picks (before #4394 a new character's residence modifier was never computed at all: finalize assigns the home directly, so the tenancy grant's residence default saw a chosen residence and skipped the recompute) |
| Fatigue cost | `fatigue_cost` / `fatigue_cost`, plus one target for each pool: `physical`, `social`, `mental` (#5381) | `fatigue.services.apply_fatigue` (the price is `fatigue_cost_for(sheet, category, base_cost, effort_level)`, which a resonance gain's fatigue also reads, #5327) | percent on the charged cost, floor `MIN_FATIGUE_COST`. The general target and the pool's own target add (`fatigue_cost_percent`; Shy is +50 on `social`), and the social pool also adds the presence rule of each card held (`distinctions.SocialFatiguePresenceRule`). Covers every action charged through `apply_fatigue` (actions, moves under load, combat) and the fatigue a resonance gain costs its payer (`charge_gain_fatigue`); technique fatigue (`apply_technique_fatigue`, magic's own charge) is not a lever seam |
| Fatigue regain (#5381) | `fatigue_regain` / `physical`, `social`, `mental` | `fatigue.services.fatigue_regain_percent`, at the regain every 8 in-character hours and at a wipe by Sleep or Rest | percent on what the pool gets back, never below 0 and never above the pool's fatigue. The card lever and the conditions carrying a `ConditionModifierEffect` on the same target add (Dismay's three levels cut mental regain by 25, 50 and 100). See `fatigue.md` |
| Fatigue capacity (#5381) | `fatigue_capacity` / `physical`, `social`, `mental` | `fatigue.services.get_fatigue_capacities` | flat points added to one pool's capacity; capacity never goes below 0 |
| Gear percent (#5381) | `gear_percent` / `allure`, `majesty` | `mechanics.services.gear_percent_bonus`, added once at each reader of the crafted-gear term: `get_modifier_total`, the Bonuses band and `checks.services.modifier_target_contributions` | percent on what worn crafted pieces give the target of that name (matched without regard to case), on their summed total and rounded down: 5 at +50 is 7 (Cleans Up Well). A card's own allure, the equipment walk and fashion are never scaled, and a gear total of 0 or less is left alone. The band and a roll list the added part as one line under the lever's words (`lever_words`), so a row adds up to its total |
| Fine materials (#6158) | `gear_percent` / `fine_materials` | `items.polish_services.fine_materials_value`, in the item prestige recompute | percent on what the materials and set gems of worn pieces are worth, before that worth becomes prestige. No card carries it yet |
| Social defense (#5381) | `social_defense` / `tier`, `subtle_tier`, `trusted_tier` | `checks.social_target.social_defense_tiers`, inside `social_target_difficulty`, read from the TARGET's sheet | difficulty tiers (`DIFFICULTY_BAND_STEP` each) added to a social check made against the holder: on every such check (Painfully Naive -1, Cynical +1), only when the action is subtle (Oblivious +1), or only when the holder has a live thread anchored on their own relationship toward the one acting (Trusting -2). See `checks.md` |
| Thread cost (#5381) | `thread_cost` / `relationship_imbue_percent`, `relationship_pull_flat` | `magic.services.threads.relationship_imbue_percent` (growth) and `relationship_pull_extras` (pull) | for a thread anchored on a relationship or a capstone of one only: a percent on the points each level costs to grow (Paranoid +25, Trusting -10) and resonance added to pulling each such thread (Cynical +1). A cost that was at least 1 never drops below 1. See `magic.md` |
| Reputation loss (#5381) | `reputation_loss` / `general` | `societies.renown.reputation_loss_percent`, applied by the two bump functions to a raw loss and by the award loops (`ReputationLevers`) to their own | percent on a NEGATIVE reputation change, applied exactly once (Shameless +100); at -100 or lower nothing is lost. A ripple, a creation seed and a staff edit are never scaled. See `societies.md` |
| Fame gain (#5381) | `fame_gain` / `general` | `societies.renown.fame_gain_for`, called at the four places fame is added | percent on fame gained (Center of Attention +50); decay and a loss are never scaled |
| Check rank (#5381) | `check_rank` / `social` | `checks.services.social_rank_shift`, in `_compute_check_breakdown` | whole ranks added to the ROLLER's rank on a check whose category is social (`CheckCategory.is_social`), before the rank is compared with the difficulty (Insufferably Smug +1). The points of the roll are unchanged. See `checks.md` |
| Tagged development (#5381) | `tagged_development` / `struggle`, `like` | `quirks.rewards.process_weekly_tagged_development`, in the weekly rollover | flat development points one successful roll about that kind of quirk pays the skill it checked: once for the roll and once more for each player who nominated its interaction (Real Winners Quit is 20), up to 100 times the character's level a week across both targets. Paid in the weekly run, never at the roll. See `quirks.md` |
| Tagged resonance (#5381) | `tagged_resonance` / `quirk`, `goal` | `quirks.rewards.tagged_resonance_bonus`, called once in `magic.services.marking.record_pending_mark` | flat resonance added to what marking an act pays when the roll that recorded the act was about a like or a struggle (`quirk`, Voracious +1 a rank) or about a goal (`goal`, Rapacious +1 a rank); both for a roll about both; after the weekly table and only for a mark that pays. See `quirks.md` |
| Disguise sight (#4396, #5337) | `disguise_sight` / `mundane`, `magical` | `forms.services.identification.disguise_sight_ease`, inside `identification_difficulty` (the `identify` check) | the viewer's total on the target named for the presented disguise's kind (the worn overlay's `overlay_kind`, or MUNDANE for a bare false name) is eased off the identification difficulty, added to the familiarity eases and reported as `IdentificationOdds.sight_ease`. A bonus on the check, never a reveal: owner ruling 2026-11-29, "what the distinction buys you is a bonus to that check" (ADR-5337). A strong enough disguise still beats her, and only the check or a discovery shows a face's real name |
| Teaching herself magic (#5326) | `self_teaching` / `self_teaching` (`SELF_TEACHING_CATEGORY_NAME`, `SELF_TEACHING_TARGET_NAME`) | `world.mechanics.levers.self_teaching_granted`, read by `world.magic.services.tradition_teaching.build_teaching_context` for a character with a no-mentor weekly allocation on a Magic skill (`create_training_allocation`, `update_training_allocation`, the weekly run) | a positive total lets the character allocate weekly training on a Magic skill with no mentor. Yes or no: staff give the effect the value 1, and a larger value, a higher rank or a second source adds nothing. Staff put it on a prodigy distinction and on the `unbound` distinction. See `magic.md` "Which Traditions teach which skills" |

**What a target reads as to a player (#5337, #5654; ADR-5337, ADR-5654).** The code finds
lever targets by their code names, so a name such as `self_teaching` or
`reputation_gain_society` is never shown. Staff's own words for a target are on the row
(`ModifierTarget.player_words`, #5654), written from a card's editor on the web or on the
admin page; a blank box reads as the words `world/mechanics/levers.py` holds for a lever, and
as the target's name for any other target. `target_words(target, plain)` is the one answer:
staff's words, else the lever's words from code, else `plain`, the caller's own spelling of
the name. `default_words(target, plain)` is what a blank box reads as, which the card editor
shows in the box. `lever_words(category, name)` answers the same for a line written with no
row in hand (a gear percent's share), at the cost of one query. `lever_reading(target)`
returns a `LeverReading` (`types.py`: the
words, and a `ReadsAs` value, `constants.py`: `number`, `percent` or `yes_or_no`) for every
lever target and every `botch_immunity` target ("Cannot botch <check type or category> checks"),
with staff's words in place of the code's when the row has any, or None for any other target. `lever_line(reading, values)` builds the line ("+10% income",
"Can train magic skills without a mentor"). `reads_as_for(target)` is the one answer to how any
target's number reads: the lever's own unit, else `percent` for a category in
`PERCENT_CATEGORY_NAMES` (`constants.py`; also read by the distinction list), else `number`;
the module refuses to load if a `LEVER_TARGETS` pair has no wording. Select
`LEVER_READING_RELATIONS` on a target read in a loop. The readers are the
distinction list's effect text (`distinctions.serializers._generate_effect_text`), the
character creation card and its compact line (`character_creation.offers.effect_terms`,
`_effect_word`, `terms_for`; `OfferEffectTerm.reads_as`), the Distinction Builder preview
(`web.admin.distinction_builder.live.effect_reads`), the sheet's Bonuses band
(`bonuses._bonus_row`; `BonusRow.reads_as`, which the band reads to show a percent sign or no
number). A perk's effect line (`magic.services.perk_effects._modifier_lines`) reads staff's
words when the row has any, and the target's name as before when it has none.

**Rewording a target from the web (#5654).** `world/mechanics/target_words.py` holds
`save_target_words(target, *, player_words, description, account, contributor)` and
`restore_target_text(version, ...)`. They write those two texts and nothing else, keep each
text a save replaces as a `ModifierTargetTextVersion` (field `player_words` or `description`,
`TargetTextField` in `constants.py`) with the account that saved, and credit the row to the
staff member's contributor. `ModifierTarget.save` keeps a replaced text too
(`core.kept_text.keep_replaced_texts`), so an edit on the admin page is kept with no account
beside it. `TargetWordsViewSet` (`target_words_views.py`, `/api/mechanics/target-words/<id>/`)
is staff only for every method: `GET` reads one target's words (`TargetWordsSerializer`:
`player_words`, `default_words`, `description`, and `hover_owner`, `hover_owner_name` and
`hover_text`, which say whose description a player sees on hover), `PUT` saves,
a `PUT` that leaves `description` out leaves it as it is (the editor does so for an effect
whose hover text another row owns), `GET .../versions/` lists the kept texts and `POST .../restore/` puts one back. It has no
create, list or destroy. The shared parts are `web.api.kept_text_views.KeptTextViewSet`. Botch immunity and self-teaching stay yes or no (botch immunity by Apostate's explicit
ruling, recorded 2026-12-01).

The rows are content (#2698): staff author the categories and targets (`world/seeds/levers.py`
`ensure_lever_targets` creates them on a dev or E2E database under `SEED_SAMPLE_CONTENT`), and a
distinction effect on one of the targets is how a Gambler, a Renowned or a Guarded row gets
its teeth. Priced rows carry pluses, awarded rows minuses (the purse rule).

### Lever rows created for staff (#5581) [BUILT & WIRED]

A lever whose row is missing reads as 0 and says nothing, and a row spelled with a capital
is one the readers do not find (they match the category's name and the target's name
exactly). Staff no longer type these rows. `world/mechanics/lever_rows.py` holds the two
writers; both create what is missing and never change or delete a row, and both credit the
rows to the superuser who pressed (`paste_contributor`) and write the admin log.

- **`missing_lever_rows() -> list[MissingLeverRow]`**: each `LEVER_TARGETS` pair with no
  target of that name in that category, in two queries.
- **`create_missing_lever_rows(*, written_by=None) -> LeverRowsCreated`**: creates those
  categories and targets with the descriptions in `world.seeds.levers.category_descriptions`.
  The Modifier target list's **"Create the missing lever rows"** button (superusers) opens
  `admin:arxii_modifiertarget_create_lever_rows` (`ModifierTargetAdmin.create_lever_rows_view`,
  template `admin/mechanics/modifiertarget/create_lever_rows.html`), which lists the missing
  rows and creates them on POST. `ensure_lever_targets` calls the same writer under
  `SEED_SAMPLE_CONTENT`. The Required content row `lever-rows` (tuning tier) lists each
  missing pair and links to the page.
- **`create_condition_card_levers(conditions, *, written_by=None) -> LeverRowsCreated`**:
  for each condition, the build rate, penalty and fade rate targets it lacks
  (`CONDITION_CARD_LEVERS`; the control percent has no reader and is left out), each with
  `target_condition` set and named `<condition>_build_rate`, `_penalty` or `_fade`
  (`condition_lever_name`; the code never reads the name). A lever the condition already
  has is left whatever its name, and a name another target in the category holds is
  returned in `name_taken` and not created. The Condition template list's **"Create card
  levers"** action (superusers) calls it for the selected conditions.

---

## Maneuver effects (#4783, ADR-4783-A)

Each combat maneuver's numbers are a fixed catalog of effects that any modifier source can
target. Maneuvers stay verbs that code fires at set moments; only their numbers moved out of
code. `world/mechanics/maneuver_effects.py` holds the catalog's code side,
`world/mechanics/effect_targets.py` the reader.

**The catalog.** `ManeuverEffect` (`key` unique, a `ManeuverEffectKey`; `base_value`; staff-only
`notes`) has exactly twelve rows. The kind of each is derived from the key
(`MANEUVER_EFFECT_KIND`), never stored. Code finds a row by `key`, never by name. The admin
(`ManeuverEffectAdmin`) edits `base_value` and `notes`, with no add, no delete and a read-only key.
Rows are written by migrations `0334` and `0351` (the four #4858 rows) in every migrated database, by `ensure_maneuver_effect_rows()`
on the Big Button combat cluster (`world/seeds/clusters.py`), and by `get_maneuver_effect` on a
missing key; an edited base value is kept.

| Key | Kind | Base | Read by |
|---|---|---|---|
| `charge_to_hit` | to hit | 10 | `CombatTechniqueResolver` check modifiers for a CHARGE |
| `charge_damage` | damage | 5 | the same resolver's damage budget for a CHARGE |
| `charge_reach` | reach | 5 | `declare_charge` (hops a charge may cover) |
| `cover_escape_bonus` | escape bonus | 10 | `_resolve_flee`, once per coverer |
| `succor_partial_protection` | partial protection | 50 | `apply_succor_outcome`, combat and scene rounds |
| `interpose_partial_protection` | partial protection | 50 | `interpose_dispatch`, a partial block |
| `rally_morale` | morale | 15 | `_resolve_rally`, per success level of a great success |
| `rally_surge_intensity` | surge intensity | 100 | `_surge_rallied_ally`, as a percentage |
| `strike_base_damage` | damage | 3 | `_resolve_strike` (#4858): a landed Strike's floor; its modifiers (kind-wide too) add to every landed Strike |
| `strike_bare_hands_damage` | damage | 2 | `_resolve_strike`: bare hands' damage and floor; only modifiers scoped to it alone |
| `miss_intensity` | intensity | 1 | `record_miss_intensity`: what a missed attack at an opponent (Strike, technique, lost joust pass) adds to the combat engagement |
| `intensity_to_hit` | to hit | 1 | `intensity_to_hit_contribution`: to hit per point of the combat engagement's intensity, on an attack at an opponent only; only modifiers scoped to it alone |

**Targets.** `ModifierTarget` gains `scope_maneuver_effect` (FK to one `ManeuverEffect`,
`CASCADE`) and `scope_effect_kind` (an `EffectKind`). A database constraint
(`modifier_target_one_scope`) stops both being set. In the "maneuver_effect" category
(`MANEUVER_EFFECT_CATEGORY_NAME`, created by migration `0334`, and by `ensure_maneuver_effects` for a schema built
without migrations; the seeder never writes it, since a category is content,
and listed in `EQUIPMENT_RELEVANT_CATEGORIES` so the equipment walk reaches it: the vow stat
scaling row, a worn facet's `FacetEffectBonus` rows (#4815) and the crossing-choice conditions
of worn facets and mantles; distinctions, crafted
recipe modifiers and active conditions reach it without that entry), `clean()` requires exactly
one of the two (a target with a technique scope names a kind instead, see "Technique effect scopes"); no other category may set either. A target with neither set matches nothing.
Staff author targets after the catalog rows exist, then point a source at the target (an unsized
distinction effect, a crafted recipe modifier, a condition modifier, a facet or mantle
crossing-choice condition, a facet effect bonus, or a vow stat scaling row). A facet's tier-0
resonance flat bonus (`ThreadPullEffect`) does not reach an effect target: it needs a resonance on
the target, and an effect target has none; the facet effect bonus is how a facet reaches one.

**The reader.**
- `effect_value(sheet, key)`: base value plus `effect_modifier_total`, floored at 0, and capped
  at 100 for partial protection. `sheet=None` gives the base value.
- `effect_modifier_total(sheet, key)`: the unclamped sum of `get_modifier_total` and
  `get_condition_modifier_total` over every active target scoped to this effect or its kind.
  For a caller that scales the base itself.

**Wiring (the sheet is the acting character's).**
- **Charge.** To hit and damage are `max(0, base x (2 with a Lance, else 1) + modifier total)`:
  a Lance doubles the base only, so a +3 modifier stays +3 (5 x 2 + 3 = 13). Reach is
  `effect_value(Charge: reach)` hops, checked at declaration. The roll label stays "Charge".
- **Cover.** `_resolve_flee` adds one contribution per coverer, labelled "Covered by <persona
  name>", worth that coverer's own Cover escape bonus. `FleeConfig.cover_bonus` and the
  "Covering allies xN" label are gone.
- **Succor.** `apply_succor_outcome(result, partial_protection)`: clean success 0.0, partial
  `1 - partial_protection / 100`, failure 1.0. Combat and scene rounds both pass the
  succorer's value.
- **Interpose.** A partial block leaves `amount x (100 - value) // 100`; with no interposer
  sheet the base value is used.
- **Rally.** Morale restored is success level x the rallier's Rally morale. The surge intensity
  scale is `value / 100`, and the ally's roll line says "surge +N" when it adds intensity.
- **Vows.** A `VowStatScaling` row on an effect target adds the holder's thread rung
  (`thread_rung`: whole steps of 10 thread levels, never shown) x `bonus_per_level`; every
  other category multiplies the thread level itself. Rows on an
  engaged role and on its anchor role both count, so a holder graduated to a sub-role keeps
  their scaling (`docs/systems/covenants.md`).
- **Facets (#4815, slice 4 of #4783).** `FacetEffectBonus` (`world/magic/models/motifs.py`:
  `facet`, `target` limited to the "maneuver_effect" category, non-zero `amount_tenths`; unique per
  facet and target) is the facet naming the effect it boosts, whatever its thread's resonance
  (owner ruling 2026-11-01). `passive_facet_bonuses` adds, for each FACET thread whose facet is
  on a worn item, `amount_tenths / 10 x the FACET_EFFECT_BONUS lane's baseline at max(1, thread_rung(level)) x item
  quality multiplier x attachment quality multiplier` (the seeded baseline is 10 a rung, so
  `amount_tenths` 2 is +2 per 10 thread levels, #5093) per worn item facet, in one query for all the
  threads' facets and one for the lane's rows. Staff
  author rows in the Facet admin's "Facet effect bonuses" inline; `merge_facets` moves them,
  keeping the winner's row where both facets boost one target.

**Rules and limits.** Each effect kind fixes the unit of every modifier that targets it.
Damage, to-hit and partial protection take a size (#4876, the owner's "likely grants only"
ruling on #4824): `EFFECT_KIND_LANE` (`constants.py`) maps each to a `ModifierLane` (damage
points, check points, percentage points), and `ModifierTarget.value_lane` reads it from the
target's kind (`ModifierTarget.effect_kind`). The effect readers' shared sum (`_modifier_total`
in `effect_targets.py`) reads a laned target as the stat read does:
`modifier_target_contributions` and `condition_target_contributions` in that lane, one
`ModifierBreakdown` per lane tapered by its `ModifierTaper` rows, so a sized distinction effect
counts the lane's value at its holder's level and held-rank size, and a sized technique buff at
its own level and size. With no table row it keeps its flat amount. Every other kind takes flat
amounts only: a size there is refused by `DistinctionEffect.clean()` ("Only damage, to-hit and
partial protection effects take a size; clear the size."), as is a `DistinctionEffectRankSize`
row on one. **Derived amounts (#4878):** a distinction effect or condition modifier effect can
pick an input (`AmountInput`: character level, the holder's highest thread on a named trait or
facet counted per 10 thread levels (`thread_rung`), or the holder's rank on a named check from `compute_check_rating`),
a "per N" step (`amount_per`) and a cap (`amount_cap`), the columns of the abstract
`DerivedAmountMixin` (`derived_amount_models.py`). The row's own amount is then the amount per
step; `derived_amount(sheet, row, per_step)` (`derived_amounts.py`) returns it times
`input // amount_per`, held at the cap. It is read at evaluation time by `get_modifier_breakdown`
and `scaled_condition_effect_value`, never stored; readers that sum stored
`CharacterModifier.value` (goals, AP regeneration, comfort) keep the flat amount, as for sizes. An
input replaces the row's own scaling: a size, severity or stage never applies with it (`clean()`),
and a check-rank input is refused on a stat or skill target (the stat category or any target with
`target_trait`), whose check would read it again; a row written past `clean()` reads 0 inside its
own rating instead of recursing (`_RATINGS_IN_PROGRESS`). **The target's soak (#4892)** is the
one input only a caller knows: the technique damage step (`_apply_profiles_to_target`) reads the
soak of the opponent before each profile lands (`combat.services.damage.soak.target_soak_of`: the opponent's
`soak_value`, 0 while it is vulnerable or for a swarm; for a duel mirror, the mirrored player's
worn-armor soak, `equipped_armor_soak`, read without wear) and carries it in
`DerivedInputs.target_soak` through `technique_effect_total`, `effect_modifier_total` (Charge
damage), `modifier_target_contributions` and `condition_target_contributions`. The basic Strike
does the same (`declarations/strike.py`, `_strike_damage`, owner ruling): its base damage and bare
hands damage reads get the struck opponent's soak. Every other read
passes nothing and the row reads 0. `clean()` refuses the input on anything but a damage target
("Only a damage modifier can read the target's soak."). A maneuver reads only the targets that carry no technique or
opponent scope, so a scoped target never reaches a maneuver (see "Technique effect scopes" and
"Opponent scopes"). A kind-wide "damage" target with no technique scope reaches the
damage of every technique hit, Charge included, and a Charge's own damage effect still counts only
targets scoped to "Charge: damage". The battle Rally
(`world/battles`, `RALLY_MORALE_PER_LEVEL`) is a different action and is untouched.

## Technique effect scopes (#4822, ADR-4783-A)

A modifier can name the technique it changes. Slice 2 of #4783 adds five scope columns to
`ModifierTarget` and two effect kinds, so "+4 fire damage on Pyromancy techniques" or "+2 severity
on the conditions of Ember Veil" is a target a distinction, crafted recipe modifier, condition,
facet or mantle crossing-choice condition or vow stat scaling row points at, like any maneuver
effect.

**Scopes.** `scope_technique` (FK `Technique`), `scope_gift` (FK `Gift`), `scope_technique_function`
(a `TechniqueFunction`), `scope_damage_type` (FK `DamageType`) and `scope_resonance` (FK
`Resonance`). The FKs are `CASCADE`, since clearing one would widen the target. They are new
columns, separate from `target_damage_type` and `target_resonance`, which are one-to-one identity
links for their own categories. Targets stay in the "maneuver_effect" category, which already
reaches every source. Rules, held by `ModifierTarget.clean()` and the
`modifier_target_technique_scope_needs_kind` constraint:
- A technique scope needs `scope_effect_kind` and no `scope_maneuver_effect`; a technique scope on
  any other category is refused.
- `scope_damage_type` is for the damage kind only.
- A technique scope works only with damage, condition severity and condition duration; the admin
  refuses any other kind.
- Scopes combine: every scope a target sets must match. Gift + damage type + damage kind is "fire
  damage of any Pyromancy technique". An unset scope means any.
- A gift scope matches the technique's gift and that gift's parent, so a target scoped to an
  umbrella gift reaches the techniques of its child gifts. A target scoped to a child gift does not
  reach the parent's own techniques.
- Slice 3 adds two more narrowing scopes with the same rules, for the opponent (see "Opponent
  scopes").

**What a kind modifier reaches.** A kind-only damage modifier applies to every damage profile a
cast deals, signature and vow-added profiles included, and a negative one lowers the whole hit
(floored at 0). Severity and duration modifiers apply only to the technique's own condition rows,
not signature or vow-added ones.

**Kinds.** `EffectKind` gains `CONDITION_SEVERITY` and `CONDITION_DURATION` (rounds); `DAMAGE`
already existed. Neither new kind has a catalog effect, so they are reached by a kind scope only.

**The reader** (`world/mechanics/effect_targets.py`):
- `technique_effect_context(sheet, technique, damage_type_id=None)` builds a frozen
  `TechniqueEffectContext` (`world/mechanics/types.py`): the technique id, its gift and parent
  gift ids, the function set from `cached_function_tags`, the resonance ids from
  `gift_resonances_for`, and the resolved damage type id.
- `technique_effect_targets(kind)`: one query for the active maneuver-effect targets of that kind
  that name no one maneuver effect. Kind-wide and technique-scoped targets both come back.
- `technique_effect_total(sheet, context, targets)`: the unclamped sum over the targets that fit
  the context. No sheet gives 0.
- `TechniqueConditionBonus.for_cast(sheet, technique).for_target(target)`: the
  `(severity, duration)` pair for a condition landing on one target (see "Opponent scopes");
  `for_cast` loads both kinds once, and with neither authored anywhere it builds no context.
- `effect_modifier_total(sheet, key, kind_wide=False)` leaves out targets that name only the kind,
  which Charge damage uses so a kind-wide damage target is not counted twice.

Matching uses the technique as authored, not the caster's specialized variant.

**Damage** (combat only; a scene cast has no technique damage step). `_profile_damage` in
`world/combat/services/techniques/technique_resolver.py` adds one flat term per damage profile,
matched on the profile's resolved damage type (untyped counts as Physical), with the other flat
terms and inside the existing floor at 0, so a large negative modifier cannot heal. A technique
with two profiles gains the bonus twice, and an area technique gains it on every opponent.
`TechniqueDamageBonus` is built once per cast and works out the total once per distinct damage
type. In a Charge a kind-only damage target is counted by this term; the Charge damage term counts
only targets scoped to "Charge: damage". Charge to hit is unchanged.

**Conditions.** `TechniqueConditionBonus.for_target` feeds the `target_bonus` argument of
`apply_technique_conditions` on the technique's own condition rows in a combat cast
(`CombatTechniqueResolver`), a scene cast (`scenes.cast_services`) and a passive technique
(`combat/services/damage/passive_techniques.py`); the flat `severity_bonus` and `duration_bonus`
arguments stay for the vow-added path. Signature-motif and vow-added rows keep their own
sources. `bonused_severity` and `bonused_duration` (`world/magic/services/condition_application.py`)
floor a negative bonus at 1; a condition with no duration stays without one; a team-lane row
ignores both bonuses.

**Not built.** Derived and sized amounts (#4824), so technique-scoped and opponent-scoped
modifiers are flat. Opponent scopes on a single maneuver effect and on to hit are not built either
(see "Opponent scopes"). The staff power evaluator values a technique alone, so per-character
modifiers do not show there. Power-category targets that gate on `target_resonance` or `target_damage_type`
raise power, which scales a profile; this term is a flat amount after scaling, and neither counts
the other.

## Opponent scopes (#4823, slice 3 of #4783)

A modifier can name who it lands on: "+5 damage against abyssal opponents", "+2 severity on
conditions that land on a Bleeding target". Two more nullable columns on `ModifierTarget`, in the
same "maneuver_effect" category, reached by every source a technique-scoped target is.

**Scopes.** `scope_opponent_property` (FK `Property`) and `scope_opponent_condition` (FK
`ConditionTemplate`), both `CASCADE`, since clearing one would widen the target to every opponent.
They follow the technique scope rules: they need `scope_effect_kind` and no `scope_maneuver_effect`
(the `modifier_target_technique_scope_needs_kind` constraint, extended in migration `0343`), they
combine with each other and with the technique scopes (every scope set must match), and an unset
scope means any. `ModifierTarget.has_opponent_scope` is true when either is set;
`has_technique_scope` is true for any narrowing scope, opponent side included. They narrow damage,
condition severity and condition duration; the admin refuses any other kind.

**What counts as having a property or condition.** `opponent_facts(target)`
(`world/mechanics/effect_targets.py`) returns an `OpponentFacts` (`world/mechanics/types.py`):
- A property is had when the target has a stored `ObjectProperty` row, when the template or the
  current stage of one of its active conditions grants it (the same route
  `PropertyRequirement._granted_by_condition` reads), or, for a player character, when the persona
  it presents as carries it as a tag (`CharacterSheet.has_property`).
- A condition is had when the target holds an active instance of the template. Active is the
  conditions app's own meaning: not suppressed and not past an in-game expiry.
- It is four bounded queries however many conditions the target holds, and nothing for no object.

**The shared property reader and its caches (#5350).** `read_property(holder, prop)` and
`read_properties(holders)` (`world/mechanics/property_reader.py`) answer "does this holder carry
that property, at what value, and does it show" for a stored `ObjectProperty` row, a tag on the
persona the holder presents as, and a property listed by the template or current stage of an
active condition. `Character.has_property(name)` and `CharacterSheet.has_property(prop)` read
through it. A repeat read costs no query: the lists are kept on the rows the identity map holds
(`cached_object_properties` on the object, `cached_properties` on `Persona`, `ConditionTemplate`
and `ConditionStage`), and a holder or template read cold is filled in one query for all the cold
rows. `ObjectProperty` is a `PopsParentRowsMixin`, so every write to it drops the object's list.
The three `properties` many-to-manys are plain auto-through tables with no `save()` on write, so
each writer calls `forget_listed_properties(...)` after it writes: the admin `save_related` of
`ConditionTemplateAdmin` (template and its stages), `ConditionStageAdmin` and `PersonaAdmin`, the
power builder's condition property ticks and the Soulfray stage builder. Since ADR-5789 every edit
of the relation drops the lists by itself, so a new writer need not call it.

**When it reads.** The facts are read only when an opponent-scoped target exists
(`opponent_targets_exist(targets)`); with none in the game no opponent is looked at.
- Damage: `TechniqueDamageBonus.read_opponent(opponent)` reads once per opponent, before that
  opponent's first damage profile lands, so a condition one profile consumes does not change the
  next profile's bonus. `for_type(damage_type_id, opponent)` caches the total per resolved damage
  type and opponent.
- Conditions: `TechniqueConditionBonus` (built once per cast by `for_cast`) answers
  `for_target(target)` once per target and reuses it for every later row. The facts are read
  before the cast's first condition lands, since the builder works out every row before any is
  applied. `apply_technique_conditions` takes it as `target_bonus`, adds it to the flat bonuses
  per target, and a team-lane row still ignores it. A passive technique's rows read whoever each
  lands on: the actor, the opponents not fighting on the actor's side, or the other participants.
- The signature-motif and vow-added rows keep their own sources and are unchanged.

**Maneuvers.** A maneuver reader never matches an opponent-scoped target
(`_matching_targets` leaves out any target with either scope set), as it never matches a
technique-scoped one.

**Stacking.** An opponent-scoped modifier is the attacker's own term. It is added in the same sum
as the technique's other flat terms and `property_damage_bonus` (the defender-side
`PropertyDamageModifier` rows on the properties the target has), inside the one floor at 0. It does
not replace that lane: a target with the property gets both the staff-authored defender-side amount
and the attacker's modifier. `ConditionDamageInteraction.damage_modifier_percent`, the other
defender-side lane, is a percentage worked out afterward on the finished hit from the conditions the
target is under (`process_damage_interactions`), so it scales the opponent-scoped bonus along with
the rest of the damage.

**Not built.** Opponent scopes on a single maneuver effect, on to hit, and on derived or sized
amounts (#4824).

## Volatile objects: setting one off in a fight (#4154) [BUILT & WIRED]

A volatile object is a game object carrying an `ObjectProperty` whose `Property` has a
`PropertyDetonation` row (`volatile_object_property(target)`). `PropertyDetonation` holds
the `consequence_pool` the blast draws from and `amplify_percent` (PositiveSmallInteger,
default 100), the multiplier a technique trigger puts on each enemy's cast damage. The
player-facing word is "set off"; in code it is "detonate". Equipment as a capability
source is not built and stays open as #4445, so a torch or crowbar cannot yet set an
object off; traits and conditions can, and a technique does by being cast at the object
(in a fight a technique's capability never sets a volatile object off as an object action:
`fight_available_actions` drops TECHNIQUE capability sources for an application whose
property has a `PropertyDetonation`; every other challenge, such as a climb over a
conjured barrier, keeps them). Declaring an object action in a READY-pace fight runs
`maybe_resolve_on_ready`, so the last setter to act resolves the round.

- **One service for every trigger** - `world.combat.services.detonation.
  detonate_volatile_object(encounter, obj_property, *, outcome_tier, actor_label,
  with_technique=None, setter_sheet=None, from_redirect=False, pool_damage=True, cast_damage=None,
  audience=None) -> DetonationResult` is the only detonation. The guardian redirect, a
  capability attempt and a technique cast all call it. `setter_sheet` is the character who
  set it off: the source of each enemy's damage and, through their active persona, a legend
  award's participant. A redirect (`from_redirect=True`) credits no one: its damage has no
  source and skips each enemy's pre-apply band, so it earns no spectacle. A
  `DetonationResult` holds the caught opponents, the `OpponentDamageResult` list and the
  first consequence fired.
- **Who is caught** - `caught_by_detonation(encounter, position)` and the batch form
  `caught_by_detonation_at(encounter, positions)` return only ACTIVE opponents with
  `CombatAllegiance.ENEMY` whose game object sits at the object's `Position`. Player
  characters and ALLY opponents at the spot take nothing, for every trigger including the
  redirect (owner ruling, 2026-10-18). An object with no `Position` returns an empty result
  and is not spent.
- **What it does** - The detonation pool's consequences are read once and, when the trigger
  has an outcome tier, kept for the pool's tier that tier lands on (`clamp_tier_to_pool`,
  so a tier the pool has no entry for still fires the nearest one; the redirect has none,
  so every consequence fires). DEAL_DAMAGE effects never go through the normal effect
  handler; each goes to every caught enemy still ACTIVE through `apply_damage_to_opponent`.
  A spot effect (CREATE_POSITION, SEVER_EDGE, CONNECT_EDGE, LEGEND_AWARD, or any effect
  whose target is LOCATION) applies once at the object's spot with the object as actor.
  Every other effect applies to each caught enemy: a SELF effect with the enemy as both
  character and target, a TARGET effect with the object as character and the enemy as
  target. A skipped effect is logged.
  Effects, damage and spending the object share one transaction. The object is spent:
  its `ObjectProperty` is deleted and every active `ChallengeInstance` aimed at it is
  deactivated. The room gets one line, "<persona> sets off <object>: <n> enemy caught." (or
  "<persona> sets off <object> with <technique>: <n> enemies caught." when `with_technique`
  names the technique; the noun is "enemy" for one and "enemies" otherwise), then each fired
  consequence's label. A viewer the cast's concealment hides the caster from (`audience`)
  reads "<object> goes up: <n> enemies caught." instead.
- **The setter is told why nothing went off** - `tell_setter` sends the setter, on commit,
  "<object> has already gone up." when another setter got there first, and "<object> is
  out of reach." when the object's spot left reach before the round resolved.
- **Two damage rules** (ADR-4154-A) - A technique trigger (`pool_damage=False`) takes each
  enemy's damage from the cast's own profile path times `amplify_percent` / 100, and the
  pool's DEAL_DAMAGE effects are skipped. Any other trigger (`pool_damage=True`) applies the
  pool's DEAL_DAMAGE effects for the check's outcome tier.
- **Capability attempt as the round's action** - In a fight with the declaration window
  open, `dispatch_player_action` no longer resolves a bare-object attempt at once:
  `_declare_world_interaction` gets or mints the `ChallengeInstance` (an active one for
  the same template, place and object is reused, so a second setter joins the first's) and
  records it as an ordinary challenge declaration; it returns deferred. When the round
  resolves, `_resolve_declared_challenges` rolls it in initiative order (matching only an
  action whose prerequisites are met, from `fight_available_actions`; a declaration that no
  longer matches is skipped and its setter told why) and
  `_set_off_volatile_object` runs after each declaration: a check with success level 1 or
  more on an approach whose `Application` targets the object's property calls
  `detonate_volatile_object` with the check's outcome tier. A failed check sets nothing
  off, and the template's own failure consequence has already applied. The blast's damage
  then faces the devastating-action test through `_maybe_apply_spectacle_for_blast`.
- **One action a round** - An object action is the participant's declared action for the
  round. `upsert_round_action` deletes it when a round action replaces it, and
  `object_action_participant_ids` / `has_declared_this_round`
  (`world/combat/services/declarations/round_action.py`) let held back, readiness, Ready
  and compulsions count it as declared and ready. A compulsion counts a set-off as the
  attack the compulsion wants; any other object action is resisted at base difficulty.
  The WORLD_INTERACTION and CHALLENGE backends refuse a combat dispatch outside DECLARING
  (`ROUND_DECLARATION_CLOSED`).
- **Reach** - In a fight `drop_unreachable_object_actions` keeps an action on any object
  only when the character's `Position` is the object's or one step away
  (`position_reachable` with `TechniqueReach.ADJACENT`); a volatile object with no spot is
  not offered. `object_in_reach(participant, obj)` is the single-object form.
  `actions.player_interface.reachable_available_actions` applies it to the action list, the
  target menu and every dispatch check, so a forged ref for an object across the room is
  refused like one never offered.
- **Cast at a volatile object** - see `magic.md`, "Cast at a volatile object".
- **Telnet** - `apply <capability> to <object>` (`commands/set_off.py`, `CmdSetOff`) is thin
  over `dispatch_player_action`.
- **Admin** - the Volatile object kind builder edits a `Property`, its `PropertyDetonation`
  and the `Application` rows for it on one page (`web/admin/volatile_kind_builder/`; see
  `src/web/admin/CLAUDE.md`). Saving an application with a default template also links
  that template to the property through `ChallengeTemplateProperty`, because the combat
  path offers a set-off only when the template lists the property, and creates the
  application's `ChallengeApproach` on that template. `ChallengeTemplateProperty` and
  `ChallengeApproach` clear their template's related cache on save, so an edit reaches a
  fight already in progress.

## Things take damage (#5350) [BUILT & WIRED]

A door, a wall or a conjured barrier is tough when it holds an `ObjectProperty` whose `Property`
has a `PropertyDurability` row; the property's value is its toughness level, and the row's
optional `resistance_profile` makes it weak or strong to a damage type
(`ResistanceProfileEntry.extra_levels`) and to area strikes (`ResistanceProfile.area_extra_levels`).
`ObjectDamage` (one row per object, keyed on it) holds `damage_taken` and a `broken_at` stamp.
It is play state, never authored. The pool is the toughness level's value on the HEALTH lane
(`thing_pool`); an undefined level raises `ModifierConfigError`.

`world.combat.services.thing_damage` is the one seam: `thing_toughness_level`, `thing_pool`,
`damage_thing` (adds, stamps `broken_at` when the pool is spent), `reset_thing_damage`,
`recoil_damage` (0 against a thing no tougher than the striker, else the middle of the damage
range at the gap), `things_to_strike(room)` (what a fight may name) and `strike_thing`.
`strike_thing` makes no attack roll (a thing cannot defend itself, so the blow lands as a
critical hit, `landed_as_critical`) and rolls the impact against the thing's toughness; damage
is never below 1. A bare hand pays recoil as health (`apply_resolved_damage(..., lethal=False)`),
a weapon pays it as durability wear (`strike_cost`). A mundane Strike that lands on an opponent
tougher than the striker costs her the same way (`land_strike`, toughness read as the impact roll
reads it); a strike made with a technique, at a thing or a person, never does (owner ruling
2026-12-16). A strike that empties the pool resolves each live
`ChallengeInstance` embodied by the thing (`is_active` cleared), which opens a conjured wall.
`standing_level` lets something else hold the toughness: an exit's `ExitBarsDetails.level`.
`toughness_level(target, ..., is_area=)` takes a `CombatOpponent`, a `CharacterSheet` or a thing.

Where it is used:

- `BreakExitAction` (`door break <exit>`): standing bars take the blows first and dissolve when
  the pool empties (the pool starts over); with no bars the door's durability property is the
  toughness and an emptied pool clears the lock. Nothing is unbreakable: an exit with neither is tough by the default durability row
  (below).
  The tier wear and the break-in deed happen on the strike that breaks something.
- The conjured barrier (`create_obstacle`): its prop holds the "Conjured Barrier" property at the
  template's severity level, so attacks break it. The authored "Smash Through" approach is gone
  from the seeded content (staff retire the authored row).
- A fight round: `strike <thing>` / `combat_strike_thing` (`declare_strike_thing`) sets
  `CombatRoundAction.volatile_object_target` with the Strike maneuver and no opponent; the round
  calls `strike_thing`.
- A pull declared in a scene (`SceneActionPullDeclaration.charged_flat_bonus`) reaches damage and
  toughness outside a fight (`scene_pull_level_terms`), never a roll.

### Repair is a project (#5350)

`repair <thing>` (`StartStructureRepairAction`, key `start_structure_repair`, web `thing_id`)
opens a `STRUCTURE_REPAIR` project (`world.room_features.services.start_structure_repair`) for a
thing in the room that has taken damage. Any thing the actor sees is found (`ThingInRoom`; a
person is not a thing); one that has taken none is refused with "That is not a valid target. The
gate is not damaged.", and the web picker lists it greyed. The owner or a tenant
of the room opens it; anyone else is refused with "You are not able to do that.". What the
project is funded to and how long it has are columns on the thing's `PropertyDurability` row,
`repair_threshold` and `repair_days`, so staff author them with the toughness. `StructureRepairDetails`
(one per project, `damage` FK to the `ObjectDamage` pool, `applied_at` claim) mirrors
`ShipRepairDetails`; `complete_structure_repair` is registered `success_only` and empties
`damage_taken` and `broken_at` exactly once, so a repair that lapses unfunded changes nothing.
Funding is the ordinary `project/donate`. Destroyed bars are rebuilt through the defense
installation project, never this kind. `PropertyDurability.default_level` is the toughness of a
thing that holds no durable property of its own (set on the one default property, "Unreinforced Thing", `DEFAULT_DURABILITY_PROPERTY_NAME`). `default_durability()` in `thing_damage.py` reads it and raises when the row or its level is missing, and the Required content page lists it. Staff author every durability row, this one included, on the admin's Property durabilities page (`PropertyDurabilityAdmin`, #5570). `thing_durability`, `_durable_property` and `thing_toughness_level` fall back to it, so `things_to_strike` offers every object that is not a person and has not broken.

### An exit is an open way, a door or a window (#6091)

`ExitProfile.exit_kind`. Ask `evennia_extensions.services.exits.exit_kind_of(exit)`, which also
answers for an exit with no row (`default_exit_kind`): an open way when both rooms are outdoors
and neither is in a building, else a door. When the way back is set to a door or a window, it is a
door. `is_open_way` refuses knocking, locking and new bars.
`StaffSetExitDetailAction` changes the way back too when an exit becomes an open way or stops
being one, and refuses to open one that is locked or barred.

### An exit can be secret (#6300, ADR-6300)

`ExitProfile.search_level` is blank for an ordinary exit. With a level, that side of the way is
secret: `ExitProfile.found_by` lists the characters who know it, and nobody else has a sign of it.
Each direction is its own exit, so the way back is ordinary unless it has a level too. Staff set
the level in the Atlas's exit editor (`staff_set_exit_detail`, `search_level`) or on the Exit
profiles admin page, and a grid export carries it. All of it is in
`evennia_extensions.services.exits`:

- `is_secret(exit)`: for whatever answers for everyone. The city map and the building map draw no
  way that is secret from either side. `find_route`, `expel` and the flight from the sun never
  take one.
- `is_unfound_secret(exit, viewer)` and `unfound_secret_exits(room, viewer)`: for one character.
  `hidden_door_ids` (the room panel, the room text, going through, typed exits) and
  `passes_concealment_check` (name search, the exit menu, things to strike) both read it, so a new
  surface that asks either of them is right already. `CmdExit.access` reads it, so a typed name is
  no command at all. Staff and a GM running a scene see every exit.
- `learn_exit`: the one writer of `found_by`. A search (`search_room_exits`), coming out through
  the exit (`learn_way_back`, from `Character.at_post_move`) and following someone through it
  (`following._bring`) write there.

Others see a person leave by a secret exit but not where to, and arrive from one but not where
from. A knock, and a lock picked or broken, calls a secret exit "a door". A house owner's page and
a room's object actions leave out one the viewer has not found. Its owner cannot rename or
remove it until then.

### Locks carry a level (#5350)

An exit's lock is two columns on `ExitProfile`: `is_locked` and `lock_level` (default 1). Read and
write them through `evennia_extensions.services.exits.is_locked` / `set_locked`; the Evennia
Attribute `locked` is no longer read (migration 0206 copied it onto the columns). `PickLockAction`
rolls against `difficulty_points(lock_level)`; unlocking leaves the level as it was, and a break
that empties the pool clears `is_locked` only.

A blow skips the attack roll against a target that cannot defend itself (`cannot_defend`:
awareness 0, or movement and limb use both 0) and for a ranged blow from the target's own
position (`needs_no_attack_roll`, `world.combat.services.defenselessness`). Only the first lands
as a critical hit (owner ruling 2026-12-16, "Critical only if defenseless"): a point-blank blow at
a target that can still defend lands as an ordinary hit, the outcome a plain success gives
(`landed_without_roll`, `landed_as_hit`; for an NPC's missile, `undefended_level`).
`capability_level_from_conditions` reads a sheetless opponent's capability level.

## Capability sources [BUILT & WIRED]

`get_capability_sources_for_character` (`services.py`) is the availability oracle: one
`CapabilitySource` per source, never summed, each with its marks (`effect_property_ids`) for
`source_matches_application`. `CapabilitySourceType` (`constants.py`) names five kinds:

- `TECHNIQUE` (`_get_technique_sources`): a known technique's grant, marked with the
  technique's own properties.
- `TRAIT` (`_get_trait_sources`): trained ability, no marks; availability only.
- `CONDITION` (`_get_condition_sources`): one per active condition instance, marked with its
  template's and stage's properties; lowering conditions are taken off these.
- `MODIFIER` (`_get_modifier_sources`): the sheet's `CharacterModifier` rows aimed at the
  capability (species gifts, distinctions, alternate forms), summed, no marks.
- `ITEM` (`_get_item_sources`, #4445): one per kind of carried item (or one item) and
  capability, from `ItemCapabilityGrant`, at the best quality-scaled value, named for the item
  and marked with its template's properties. A capability a condition gives, gear's
  included, stays a `CONDITION` source.
  Read from cached rows: a repeat read makes no query. The agency oracle
  (`world.conditions.services.get_effective_capability_value`) adds the best item value per
  capability (`item_capability_values`). See items.md "Capability grants".

**One gate on an approach (#5350).** `approach_sources(approach, property_ids, cap_id_to_sources)`
(`services.py`) is the only place that says whether a capability source opens an approach: the
approach's application has to aim at a property the challenge carries
(`challenge_property_ids(template)`), and the source has to meet the application's and the
approach's effect-property requirements. A challenge in a room (`_match_approaches`) and a
mission's challenge option (`world.missions.services.challenge_options`) both go through it, so
trained ability (`TRAIT` sources) counts on a mission beat, and an approach whose property the
challenge lacks is offered on neither. A mission also lets a character whose standing capability
value is above 0 in, which counts the innate level and thread grants the oracle does not list,
and offers an `is_default` approach to everyone who passes the property check.

## API Endpoints

### Modifier Categories
- `GET /api/mechanics/categories/` - List all modifier categories (no pagination, small lookup table)

### Modifier Targets
- `GET /api/mechanics/targets/` - List active modifier targets
- `GET /api/mechanics/targets/{id}/` - Retrieve single modifier target

**Query Parameters:**
- `category` - Filter by category name (case-insensitive)
- `is_active` - Filter by active status

### Character Modifiers
- `GET /api/mechanics/character-modifiers/` - List the modifiers of the characters the
  requester plays now; staff list every character's (#5283). A modifier names its source
  (a card, a marking), so the list is not open to other players.
- `GET /api/mechanics/character-modifiers/{id}/` - Retrieve single modifier, same audience
  (404 for another player's character)

**Query Parameters:**
- `character` - Filter by CharacterSheet ID

---

## Integration Points

- **Distinctions**: Primary modifier source. `create_distinction_modifiers()` is called when a `CharacterDistinction` is created; `delete_distinction_modifiers()` on removal; `update_distinction_rank()` on rank change.
- **Magic**: Aura percentages (`magic.services.recompute_aura()`) read `CharacterResonance.lifetime_earned` grouped by affinity — no denormalized aggregate to sync. Resonance-category `DistinctionEffect`s no longer write a `CharacterModifier` row at all — they flow through `reconcile_distinction_resonance_grants` (the `DistinctionResonanceGrant` sidecar) instead (#1834); see "Distinction Lifecycle" above.
- **Action Points**: `ActionPointPool._get_ap_modifier()` uses string-based lookup for AP modifier targets (pending target FK when AP system is built).
- **Progression**: Development rate modifiers use string-based lookup (pending target FK when progression system is built).
- **Equipment**: worn facets, vows and crafted pieces are read at evaluation time (see
  "Equipment bonuses in a total"), not stored as `CharacterModifier` rows.
- **Conditions**: a condition's `ConditionModifierEffect` rows are read from the active
  conditions at evaluation time, not stored as `CharacterModifier` rows.

---

## Power Builder (#5066 item 8) [BUILT & WIRED]

A superuser admin page for "I want people to be able to do X": one page per `Application`.
`web/admin/power_builder/` (`views.py`: `power_builder`, `power_builder_pick`,
`power_builder_review`; `forms.py`; `live.py`, pure reads; `constants.py`: `SourceKind`,
`GrantMode`), templates in `web/templates/admin/power_builder/` (`page.html`, `_rail.html`,
`_css.html`). URLs: `_power_builder/pick/` (`?pk=`, 400 on a missing or unknown pk),
`_power_builder/new/` (`?capability=` preselects the capability), `_power_builder/<pk>/`,
`_power_builder/<pk>/review/` (POST).

- **What people can do** - the Application's own fields (name, capability, needs the property,
  where, way of moving, dodges, description) edited in place, and a plain sentence of what it
  means (`live.plain_words`).
- **Compare at** - a GET form (`?power=&trait=&rank=&severity=`, defaults 6 / 3 / 2 / 1),
  never stored. Strength at reference: a technique is
  `TechniqueCapabilityGrant.calculate_value(effective_power=power)` and one level better
  `scaled_strength(value, 2)`; trained ability `TraitCapabilityDerivation.calculate_value(trait)`;
  a condition its `level_tenths` times severity when it scales with severity, else its
  `level_tenths`, read as check points through `capability_points_for_tenths` (#5350) so every
  row compares in one unit; a distinction `DistinctionEffect.get_value_at_rank(rank)`.
- **Techniques that do it** - every technique granting the capability and carrying the needed
  property: gift and path (the paths whose `PathGiftGrant.starter_techniques` list it, else "no
  path"; a minor gift is labelled), its properties as ticks, the grant's base and per power,
  strength under "Cast for <capability>", "a cast: N anima, its own roll" (the technique's own `anima_cost`), "edit all",
  and a "remove grant" tick (also on the near misses that grant it) that deletes the
  `TechniqueCapabilityGrant` on save.
- **Other ways to do it** - every `TraitCapabilityDerivation`, every `ConditionCapabilityEffect`
  with a `level_tenths` above 0 (its condition template's properties as ticks, once per condition) and
  every `DistinctionEffect` whose target's `target_capability` is the capability, with
  strength, "N physical fatigue" (`MovementConfig.dodge_fatigue_cost`, field default without a
  row), and whether it does the application ("no property", or no strength at this reference).
- **One step away** - techniques granting the capability without the property (tick it), and
  techniques carrying the property without a grant ("grant it" plus base and per power).
- **Add a technique that does this** - gift, path (only paths with a `PathGiftGrant` for that
  gift, or "no path"), name, the application's property pre-ticked, grant base and per power. The gift's substance
  property is carried by every technique of the gift (#5125), so it has no tick; a technique
  that carries the application's property that way lists as doing it
  (`technique_marks.substance_property_ids_by_technique`). Created through
  `create_technique` (shared cast template, level 1, intensity 1, control 1, physical, the effect
  type of the first technique that does it, else the first by name, and that type's
  `base_anima_cost`), then the grant, then added to the path grant's techniques.
- **Rail** - the capability's other applications (way of moving, where, needed property, how
  many sources do it) and "+ New application of <capability>"; the `MovementConfig` reach bands
  with a link to Movement settings; Credit with "Mark reviewed".
- **Save** - one `transaction.atomic()`; writes only what changed, credits the Application and
  each credited row it touched (a technique, a condition template, a distinction effect) with
  `stamp_written`, one admin `LogEntry`. Source rows are plain forms; the Application's
  `ModelForm` and every row the save can write are kept in a `CacheGuard` before validating
  and restored on every path that does not commit (refusal, setup gate, an error).
- **Ways in** - the Authoring Workbench's Builders panel ("Let people", every Application by
  capability labelled by `live.picker_label`, e.g. "Evade (dodges, lands by blinking)", Open,
  "New application"), and "Open in the Power Builder" on the Application change
  form (`links.builder_url`).
- A species' always-on capability is its species grant's benefit condition, listed under
  conditions (#5503).
- Journey: `src/integration_tests/test_power_builder_journeys.py`.

## Casting a capability (#5503, ADR-5503) [BUILT & WIRED]

A technique gives a capability only by being cast; knowing it gives nothing. The agency
oracle (`get_effective_capability_value`, `world.conditions.services`) has no technique term.
The availability oracle (`get_capability_sources_for_character`) still lists a
`TechniqueCapabilityGrant` as a TECHNIQUE source, valued at ambient power, so an action can be
offered and ranked; the action casts it.

- `world.mechanics.technique_casts.cast_for_roll(character, technique_id, capability_id, roll)`
  runs `use_technique` (anima through the deficit and Soulfray path, the cast's own check
  for a mishap, the fight's lethality when she is in one) and calls `roll(value, pull_bonus)`
  with the grant's `calculate_value(effective_power=ledger.total)`. A cast a pre-cast trigger cancels gives nothing:
  the attempt still rolls, with no capability value, so every caller gets its result.
  Challenge casts always confirm the Soulfray risk: lack of anima never hides or refuses
  the action.
- `resolve_challenge` (`challenge_resolution.py`) casts for a TECHNIQUE source and rolls with
  the cast's value; any other source rolls as before (`_resolve_roll`).
- `castable_technique_sources(character, capability_id, *, sources=None)` (`services.py`)
  lists the prerequisite-free TECHNIQUE sources for a capability, strongest first.
- Missions: `technique_to_cast(character, capability, *, sources=None)`
  (`world.missions.services.challenge_options`) returns the source to cast when the standing
  value is 0; `challenge_options_for_character`, `_resolve_challenge_check` and support moves
  (`_qualifier_passes`, `_support_roll`) offer and cast through it.
- The action list names the cast's cost when it is above 0: `CAST_ENTRY_PAID`
  (`"{name} ({cost} anima)"`, `constants.py`), priced once per technique by
  `preview_technique_anima_cost` in `actions.player_interface._name_cast_costs`, which also
  sets the entry's Soulfray warning.
- A lasting power is a cast's applied condition with `ConditionCapabilityEffect` rows; a
  species-wide one is the species grant's benefit condition. Movement and dodges already cast
  per use (`world.combat.services.movement_use`, ADR-5066).
- Journey: `src/integration_tests/test_casting_a_capability_journeys.py`; properties:
  `src/integration_tests/fuzz/test_technique_capability_properties.py`.

---

## Consequence effects [BUILT & WIRED]

`ConsequenceEffect` rows are what actually fire when a consequence is selected. Each
`EffectType` (`world/checks/constants.py`) has one handler in `effect_handlers.py`. A handler
that cannot apply its effect returns a skipped `AppliedEffect` and the rest of the resolution
goes on. See `checks.md` for results that can kill and for the trial effects, and
`distinctions.md` for `GRANT_DISTINCTION`.

The effect layer is authored content. `checks.consequence`, `checks.consequenceeffect`,
`actions.consequencepool` and `actions.consequencepoolentry` are in `CONTENT_MODELS`, and only
credited rows are exported. The natural keys of `Consequence` (`outcome_tier`, `label`) and
`ConsequenceEffect` (`consequence`, `execution_order`) have no database constraint behind them,
because seeders write these tables with `get_or_create` and `create`.

## Admin

All models registered with search, filters, and `list_select_related` for performance:

- `ModifierCategoryAdmin` - Editable `display_order`, truncated description display
- `ModifierTargetAdmin` - Filterable by category and active status, editable `display_order` and `is_active`
- `ModifierSourceAdmin` - Shows source type and display, `raw_id_fields` for FKs
- `CharacterModifierAdmin` - Custom display methods for character name and modifier target (since `modifier_target` is a derived property), `list_select_related` through full source chain

## Retrying a challenge (#5350, ADR-5350) [BUILT & WIRED]

Every `ChallengeTemplate` carries two flags, both off by default (owner ruling 2026-12-15): a
failed attempt can be tried again, and the limit is per character.

- **`once_per_scene`** - a character may attempt the challenge instance once per scene. The wait
  is scene memory, never a table: `challenge_resolution._note_attempt` starts a keyed wait in the
  room's `line_cooldowns` (`world.narrative.line_cooldowns`, key `challenge_attempt_key`, kind
  `CHALLENGE_ATTEMPT`, sized by `CHALLENGE_ATTEMPT_MINUTES`), `_attempt_waiting` reads it, and
  `Scene.finish_scene` forgets it (`_forget_scene_memory`), so the next scene allows one. An
  instance with no location, or a room with no `line_cooldowns`, is not limited.
- **`once_ever`** - a `CharacterChallengeRecord` row for the character and instance ends it for
  good. The old unique constraint on the record is gone (migration `0213_challenge_retry_limits`),
  so a character may hold several records of one instance when neither flag is set.
- Both refuse with the one line "Character has already resolved this challenge." The flags key on
  the instance, so a reaction, stunt or held-ground pass that mints a fresh instance each time is
  not limited. No authored template sets either flag yet (`[ABSENT]`: staff set `once_ever` where
  a challenge should end after one try).
- **A failure can wear the tool.** `EffectType.WEAR_ITEM` ("Wear the item used") takes the
  consequence effect's `damage_amount` as the wear, and `_wear_item` calls
  `decrement_item_durability` on the `ResolutionContext.used_item` (the ITEM source's
  `ItemInstance`). No item, no durability tracking or an amount of 0 applies nothing. A tool at 0
  durability is kept in hand and grants nothing: `mechanics.services._item_source` skips a broken
  item, so it opens no approach.

Journey: `src/integration_tests/test_challenge_retries_journeys.py`.
