# Mechanics - Game Engine Mechanics

Core game engine for the modifier system, roll resolution, and mechanical calculations. This app provides the infrastructure for how modifiers from various sources are collected, stacked, and applied.

## Purpose

The mechanics app centralizes all game mechanical calculations:
- Modifier collection and stacking from multiple sources
- Roll resolution and check processing
- Mathematical operations for game mechanics

## Key Files

### `models.py`
- **`ModifierCategory`**: Categories for organizing modifier targets (stat, magic, affinity, resonance, goal_points, roll). Uses SharedMemoryModel for caching.
- **`ModifierTarget`**: Unified registry of all things that can be modified. It replaced separate Affinity and Resonance models (it also held goal domains until #5381 removed them). Uses SharedMemoryModel for caching. Has an optional `target_trait` FK for stat-category targets.
- **`ManeuverEffect`** (#4783): the fixed catalog of twelve named maneuver numbers (the Strike and miss rows added by #4858) (`key` unique, `base_value`, staff `notes`). Staff edit a base value and cannot add or delete a row; code finds a row by `key`, never by name (`ensure_maneuver_effects`, `get_maneuver_effect` in `maneuver_effects.py`).
- **`CharacterModifier`**: Active modifiers on a character with source tracking and direct target FK. Uses regular Model (not SharedMemoryModel) since this is per-character data.

### `types.py`
Dataclasses for service layer results and intermediate calculations.

### `services.py`
Service functions for modifier operations:
- **`effect_value(sheet, key)` / `effect_modifier_total(sheet, key)`** (`effect_targets.py`, #4783): a character's number for a maneuver effect. `effect_modifier_total` is the unclamped sum of every modifier on a target in the "maneuver_effect" category scoped to that effect or its kind; `effect_value` adds the catalog base, floors at 0 and caps partial protection at 100.
- **Technique effect readers** (`effect_targets.py`, #4822): `technique_effect_context(sheet, technique, damage_type_id=None)` builds a frozen `TechniqueEffectContext` (`types.py`); `technique_effect_targets(kind)` loads the active kind targets that name no one maneuver effect; `technique_effect_total(sheet, context, targets)` sums those whose technique scopes all match; `TechniqueConditionBonus.for_cast(sheet, technique).for_target(target)` returns the `(severity, duration)` pair for a condition landing on one target. `effect_modifier_total(sheet, key, kind_wide=False)` drops kind-only targets (Charge damage uses it, since the technique's own damage term counts them). A maneuver reader never matches a technique-scoped or opponent-scoped target.
- **Opponent facts** (`effect_targets.py`, #4823): `opponent_facts(target)` returns the frozen `OpponentFacts` (`types.py`): the property ids a target has (stored `ObjectProperty`, a property an active condition's template or current stage grants, a PC's primary persona tag) and the template ids of its active unsuppressed conditions, in four bounded queries. `opponent_targets_exist(targets)` is the gate: facts are read only when an opponent-scoped target exists. Damage reads them once per opponent through `TechniqueDamageBonus.read_opponent` and caches the total per (damage type, opponent); conditions read them once per target through `TechniqueConditionBonus.for_target`.
- **Sized effect modifiers** (#4876): a target whose kind is damage, to-hit or partial protection has a `value_lane` (`EFFECT_KIND_LANE`); `_modifier_total` in `effect_targets.py` reads it through `modifier_target_contributions` and `condition_target_contributions` in that lane and tapers by its rows, so a sized distinction or technique buff counts the lane's value. Other kinds stay flat, and a size on them is refused.
- **Facet effect bonuses** (#4815): `passive_facet_bonuses` also adds a worn, threaded facet's `FacetEffectBonus` rows (`world/magic/models/motifs.py`) on a maneuver-effect target, `amount_tenths` scaled through the `FACET_EFFECT_BONUS` lane at the facet thread's rung (`thread_rung`, #5093); the facet names the effect, whatever its thread's resonance.
- **`get_modifier_total(sheet, modifier_target)`**: Get total for a specific ModifierTarget.
- **`get_modifier_breakdown(sheet, modifier_target)`**: Get detailed breakdown with amplification/immunity. A source naming a pick and no effect template counts only when the pick's card carries a path aspect grant (`ModifierSource.is_path_aspect_grant`, Capable Mentor, #5316); otherwise it is an orphaned card row and counts for nothing (#909).
- **Shared bonus valuation** (#5206): `distinction_effect_value(effect, *, rank, value, level, value_table, derived_reader)` values one held effect (derived amount, sized table value, else the stored value); `value_held_effects(held, *, level, value_table, derived_reader)` values a target's `HeldEffect`s (`types.py`) with amplification and immunity and returns a `HeldEffectsValuation`. `get_modifier_breakdown` calls it with a character's rows (`held_effect_for`, `sheet_derived_reader`, `sheet_valuation_level`); a caller with no rows (a character-creation draft) calls it with the cards it holds.
- **`bonus_groups_for_sheet(sheet, *, privileged)`** (`bonuses.py`, #5206): the sheet's Bonuses band, `BonusGroup`s of `BonusRow`s with their `BonusSource`s (`types.py`): every bonus `get_modifier_total` adds for a target. The sheet's modifier rows are valued as the breakdown values them, with a sized effect priced in the target's `roll_lane`; each worn crafted piece is a "Crafted: <piece>" source and the equipment walk one "Equipment & attunement" source (the check seam's labels). A target reached only through equipment is listed too. The walk runs only on `equipment_walk_target_ids(sheet)` (a bounded superset read through the cached thread, equipment and covenant handlers) and crafted pieces only on the handler's `crafted_modifier_target_ids()`. Leaves out `spent_at_creation` and inactive targets and rows totalling 0 that grant no immunity. The lane's taper is not applied. `CharacterSheetSerializer` returns it as `bonuses` when the stats section shows; a secret card (`CharacterDistinction.is_secret`) keeps its value in the total but its source line reaches only a privileged viewer (owner, staff). The grouping, valuing and filtering is `bonus_groups(targets, *, cards, flats, equipment, level_for, derived_reader)` (cards are `HeldCardBonus`, flat addends `BonusSource`s, `types.py`); `bonus_groups_for_sheet` feeds it a sheet's rows and the character-creation waiting sheet (`world.character_creation.sheet_preview`) a draft's cards and home comfort. `card_label(name, *, rank)` names a card source for both. A striking feature (#5283) is not a card and its name is the owner's and staff's: a roll's line and the band shown to anyone else read `FEATURE_SOURCE_LABEL` ("Striking feature"), and `CharacterModifierViewSet` lists only the requester's own characters' modifiers (staff: all). Its `ModifierSource` names a form trait or a marking (`feature_trait`, `feature_marking`, `SOURCE_TYPE_FEATURE`), and it is a flat source labelled with the feature's own name. A path aspect grant's row (#5316) is a flat source named like a card; `BonusSource.secret` keeps its line from anyone but the owner and staff when the card is secret, while its value stays in the total.
- **`ModifierTarget.roll_lane`** (#5206): the lane a roll prices a sized modifier on the target in: the effect kind's `value_lane`, else CHECK for a check-type, Aspect or botch-immunity target, else STAT for a stat or skill target, else None (flat). CHECK for every target the check seam reads (the seam prices them in the CHECK lane itself); the Bonuses band reads it.
- **`term_label(name)` / `term_definition(target)`** (`terms.py`, #5206): a target's name and definition as a card prints them; `character_creation.offers.terms_for` and the Bonuses band both read them.
- **`lever_reading(target)` / `lever_line(reading, values)`** (`levers.py`, #5337, ADR-5337): what a lever or botch immunity target reads as to a player (its words, and `ReadsAs`: `number`, `percent` or `yes_or_no`). Every reader of a card's effect or a sheet's bonus asks it before `term_label`; select `LEVER_READING_RELATIONS` on targets read in a loop. Never put display text or a unit on `ModifierTarget` (owner ruling 2026-11-28).
- **`create_distinction_modifiers(char_distinction)`**: Create modifiers when distinction is granted.
- **`delete_distinction_modifiers(char_distinction)`**: Clean up when distinction is removed.
- **`update_distinction_rank(char_distinction)`**: Recalculate values when rank changes.
- **`ensure_aspect_target(aspect)`** (#4827): the aspect-category target (`target_aspect`) a card's `+N <aspect>` lands on, created if missing; `None` when another category owns the name. Called by `AspectAdmin.save_model` and the `ensure_aspect_targets` seed.
- **`ensure_skill_target(trait)`** (#4820): the stat-category target a skill's bonuses land on, created if missing; `None` when another category owns the name. Called by `SkillAdmin.save_model` and the Distinction Builder's paste.
- **`trait_modifiers_for_sheet(sheet, traits)`** (#4820, stats #4730): trait pk to the modifier a roll on it gets, for the character sheet (skills and stats); picks traits from card, condition and worn-equipment (crafted piece, equipment walk) sources, the last read from cached handlers.
- **`property_damage_bonus(target, damage_type)`**: Sum `PropertyDamageModifier` values for a target's active `Property` rows (see below).

## Models

### ModifierCategory
Categories for organizing modifier targets into logical groups.

| Field | Type | Description |
|-------|------|-------------|
| name | CharField(50) | Unique category name |
| description | TextField | Description of the category |
| display_order | PositiveIntegerField | Ordering for display |

### ModifierTarget
Slim pointer registry for things that can be modified. Resonance and Affinity domain data has been extracted into proper models in the magic app (`magic.Resonance`, `magic.Affinity`), each with an optional OneToOne FK back to ModifierTarget.

| Field | Type | Description |
|-------|------|-------------|
| name | CharField(100) | Target name (unique within category) |
| category | FK(ModifierCategory) | Parent category |
| description | TextField | Description of the target |
| display_order | PositiveIntegerField | Ordering within category |
| is_active | BooleanField | Whether currently active |
| spent_at_creation | BooleanField | A bonus used up inside character creation (#5206); the Bonuses band leaves it out. Set by migration 0485 on `starting_technique_picks`, `magic_training_points`, `attribute_free_points`, `max_height_band_bonus`; editable in admin |
| target_trait | FK(Trait, null) | FK to the Trait this target modifies (stat-category targets) |
| target_capability | OneToOne(CapabilityType, null) | FK to the CapabilityType this target represents |
| target_check_type | OneToOne(CheckType, null) | FK to the CheckType this target represents |
| target_aspect | OneToOne(Aspect, null) | The Aspect this target represents (#4827); the check seam's ASPECT block reads it |
| target_check_category | FK(CheckCategory, null, CASCADE) | A "botch_immunity" target scoped to every check type in this category (#4386) |
| target_scope_check_type | FK(CheckType, null, CASCADE) | A "botch_immunity" target scoped to one check type (#4386). A plain FK because `target_check_type` is one-to-one and belongs to the check-bonus target. Exactly one of the two is set on a botch_immunity target and neither on any other category (`clean()`); one target per scope. `botch_immunity_targets_for(check_type)` returns the active targets for a check; a positive total from any source means the holder cannot botch there (`world.checks.services.is_botch_immune`) |
| target_damage_type | OneToOne(DamageType, null) | FK to the DamageType this target represents (resistance) |
| target_condition | FK(ConditionTemplate, null, SET_NULL) | The condition a build rate, control, fade or penalty percent is for (#5381, #5579): required on a target in `condition_intensity_percent`, `condition_penalty_percent`, `condition_fade_percent` or `condition_control_percent` and refused on any other (`clean()`); one target per category and condition. `get_for_condition(category_name, condition_id)` returns it from the cached maps; the readers are in `world.conditions.services` |
| scope_maneuver_effect | FK(ManeuverEffect, null, CASCADE) | A "maneuver_effect" target scoped to one effect (#4783) |
| scope_effect_kind | CharField(blank) | A "maneuver_effect" target scoped to one `EffectKind` across every maneuver; exactly one of the two scope columns is set on such a target, and neither on any other category (`clean()`, and the `modifier_target_one_scope` constraint stops both). A target with neither matches nothing. A target with a technique scope sets the kind and no effect |
| scope_technique | FK(Technique, null, CASCADE) | Technique scope (#4822): this technique only |
| scope_gift | FK(Gift, null, CASCADE) | Technique scope: every technique of this gift or of its child gifts |
| scope_technique_function | CharField(blank, `TechniqueFunction`) | Technique scope: every technique carrying this function |
| scope_damage_type | FK(DamageType, null, CASCADE) | Technique scope: damage of this type (damage kind only; untyped damage is Physical) |
| scope_resonance | FK(Resonance, null, CASCADE) | Technique scope: techniques whose gift manifests as this resonance for the caster. Technique scopes combine, need a kind and no `scope_maneuver_effect` (`modifier_target_technique_scope_needs_kind`) |
| scope_opponent_property | FK(Property, null, CASCADE) | Opponent scope (#4823): only when the opponent has this property (stored, condition-granted or a PC's persona tag). Follows the technique scope rules; `has_opponent_scope` |
| scope_opponent_condition | FK(ConditionTemplate, null, CASCADE) | Opponent scope: only while the opponent has an active unsuppressed instance of this condition. Same rules |

### CharacterModifier
Per-character modifier values with source tracking. Sources are responsible for creating/deleting their modifier records.

| Field | Type | Description |
|-------|------|-------------|
| character | FK(CharacterSheet) | Character who has this modifier |
| value | IntegerField | Modifier value (can be negative) |
| source | FK(ModifierSource) | Source that grants this modifier |
| target | FK(ModifierTarget) | What this modifier affects (denormalized from source for direct queries) |
| expires_at | DateTimeField | When this modifier expires (null = permanent) |
| created_at | DateTimeField | When this modifier was created |

**target FK**: Stored directly on CharacterModifier for efficient queries (e.g., `CharacterModifier.objects.filter(target__name="strength")`). Set from `source.modifier_target` at creation time.
**Stacking**: All modifiers stack (sum values for a given target).
**Display**: Hide modifiers with value 0.

### PropertyDamageModifier (#1793)

Defines how a target's `Property` modifies damage of a given `DamageType` (or all
types when `damage_type` is null). Read via `property_damage_bonus(target, damage_type)`
in `services.py`, folded into combat technique damage in
`CombatTechniqueResolver.plan_profile` (`world/combat/services/techniques/technique_resolver.py`). Mirrors
`ConditionResistanceModifier`'s shape but keyed on `Property` instead of `Condition`.

## Integration Points

This app integrates with multiple systems that provide modifiers:

- **Distinctions**: Talents and quirks that grant bonuses/penalties
- **Magic**: Spells and magical effects that modify checks
- **Equipment**: Weapons, armor, and items with mechanical effects
- **Conditions**: Status effects that alter capabilities and checks

## Design Principles

- **SharedMemoryModel** for lookup tables (ModifierCategory, ModifierTarget)
- **Regular Model** for per-character data (CharacterModifier)
- **No slug fields** - use name or pk for lookups
- **Absolute imports** throughout
- **Structured consequences only** — all mechanical outcomes must be structured effect primitives (ConsequenceEffect) that the system applies automatically. GMs select from pre-authored consequence templates; they never freehand mechanical effects. `mechanical_description` is display flavor, never parsed for game logic. This prevents killer GM / soft GM inconsistency and eliminates players gaming GM discretion.
- **Risk transparency** — players must always know the risk level before committing to an action. If character loss is possible in the consequence pool, the UI must communicate this before the player acts. THREAT-type challenges and high-severity situations are clearly flagged.

## Modifier Target Naming Conventions

When creating new ModifierTargets, follow these patterns:

| Category | Naming Pattern | Examples |
|----------|---------------|----------|
| `stat` | Lowercase stat name | `strength`, `dexterity`, `charm` |
| `action_points` | `ap_` prefix + descriptor | `ap_daily_regen`, `ap_weekly_regen`, `ap_maximum` |
| `development` | Category + `_skill_development_rate` | `physical_skill_development_rate`, `all_skill_development_rate` |
| `height_band` | Descriptive name | `max_height_band_bonus` |

**General rules:**
- Use lowercase with underscores (snake_case)
- Be descriptive - the name should explain what's being modified
- For percentages, include "rate" in the name
- For caps/limits, include "max" or "maximum" in the name
