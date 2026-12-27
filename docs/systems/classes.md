# Classes System

Character paths with evolution hierarchy through stages of power, plus legacy character classes with level tracking and aspect-based bonuses.

**Source:** `src/world/classes/`

---

## Enums (models.py)

```python
from world.classes.models import PathStage
# PROSPECT = 1   - Level 1-2, post-Glimpse, has magic, selected in CG
# POTENTIAL = 2   - Level 3, awakening potential
# PUISSANT = 3    - Level 6, magical power
# TRUE = 4        - Level 11, true mastery
# GRAND = 5       - Level 16, grand power
# TRANSCENDENT = 6 - Level 21+, beyond mortal
```

---

## Models

### Path System (SharedMemoryModel - cached, primary system)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `Path` | Narrative path definition with evolution hierarchy | `name`, `description`, `stage` (PathStage), `minimum_level`, `action_category`, `style` (nullable FK to `magic.TechniqueStyle`, `related_name="paths"` — how this path's practitioners work magic; #2700/ADR-0167. Style is a property of the caster, so the same catalog `Technique` is an Incantation cast by a Path of Tomes character and a Manifestation cast by a Path of Steel one. Drives the style's `StyleCapabilityRequirement` rows at cast time via `technique_performable`. Null = the path imposes no style. The style's `skill` is the Path's magic skill, #5002), `stats` (M2M to `Trait`, blank, `limit_choices_to` stats, `related_name="paths_rolling_stat"`, migration 0498, #5394/ADR-5394 — the stats a magic check of a character on this Path rolls, each at full weight, beside the Path's skill. A Path holds as many stats as its stage number: one for a Prospect Path, six for a Transcendent one. Empty means the stat is not decided yet, and the magic check then rolls without one. This is not an entry minimum, which is a `TraitRequirement`), `parent_paths` (M2M self, asymmetric), `is_active`, `icon_url`, `icon_name`, `sort_order` |
| `Aspect` | Broad character archetype for check bonuses | `name`, `description` |
| `PathAspect` | Links a path to an aspect with a weight multiplier | `character_path` (FK Path), `aspect` (FK Aspect), `weight` (default 1) |
| `DistinctionPathAspectGrant` (#4852, slice 6 of #4813) | A card's bonus on the holder's Path's stronger Aspect (Capable Mentor): character creation's finalize resolves the Path's heaviest `PathAspect` (`character_creation.offers.strongest_path_aspect`, ties by aspect name) and writes one `CharacterModifier` on that Aspect's target, sourced to the pick | `distinction` (O2O `Distinction`, `related_name="path_aspect_grant"`), `value` (non-zero) |

### Character Class System (SharedMemoryModel - cached)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `CharacterClass` | Class definition with trait requirements | `name`, `description`, `is_hidden`, `minimum_level` (0-10), `core_traits` (M2M to Trait) |
| `CharacterClassLevel` | Character-to-class assignment with level | `character` (FK CharacterSheet), `character_class` (FK), `level` (1-30), `is_primary` |
| `ClassStageHealthRate` | Authored HP-per-level rate per class per PathStage band | `character_class` (FK), `stage` (PathStage), `health_per_level` (PositiveSmallInt); unique `(character_class, stage)` |

---

## Key Methods

### Path

```python
from world.classes.models import Path, PathStage

# Create a path
path = Path.objects.create(
    name="Path of Steel",
    description="The martial path",
    stage=PathStage.PROSPECT,
    minimum_level=1,
)

# Evolution hierarchy
vanguard.parent_paths.add(steel_path)   # Steel can evolve into Vanguard
steel_path.child_paths.all()            # Paths that evolve from Steel

# Cached path aspects (optimized for prefetch_related with to_attr)
path.cached_path_aspects  # list[PathAspect] - invalidate with: del path.cached_path_aspects

# The stats a magic check on this Path rolls, in name order (#5394). The prefetch target
# for `stats` (ADR-0298); a read with no prefetch runs one query, and the identity-mapped
# Path keeps the answer. The Path admin drops it when staff save the list
# (`PathAdmin.save_related`); any other writer drops it with: del path.cached_stats
path.cached_stats  # list[Trait]

# String representation
str(path)  # "Path of Steel (Prospect)"
```

### What a Path's magic check rolls (#5394, ADR-5394)

A character's magic check rolls her current Path's stats and the Path's magic skill. The
stats are `Path.stats`. The skill is not a field on the Path: it is the active skill of the
Path's casting style (`Path.style.skill`), read through
`world.magic.services.magic_skills.path_magic_skill(path)`. The owner's ruling for the five
starting Paths: "Path of Steel is stamina, Path of Whispers is composure, path of the voice
is charm, path of the tome is intelligence, path of the chosen is stability" (the code calls
the Tomes stat Intellect). Staff set these in admin, and no migration writes them.

The number of stats is the Path's stage number ("Level 1-2 paths have 1 stat ... Level 21
paths gain one, so 6"). A many-to-many is saved after its row, so neither a database
constraint nor `Path.clean()` can count it. Two things hold the rule instead:

- `PathAdminForm.clean()` (`world/classes/admin.py`) refuses more stats than the stage
  number and refuses a trait that is not a stat. It allows fewer.
- The Required content dashboard row `path-stat-counts` lists every active Path whose
  count differs from its stage number, which also covers a fixture load.

The magic check counts none of the Path's aspects for now (#5384). `PathAspect` rows still
feed every other check that lists a matching `CheckTypeAspect`. Full detail of the roll is in
`docs/systems/magic.md`, "Standalone Casting".

### CharacterClassLevel

```python
from world.classes.models import CharacterClassLevel

# Get all classes for a character
CharacterClassLevel.objects.filter(character=character)

# Check elite eligibility (level 6+)
class_level.is_elite_eligible  # True if level >= 6

# Get primary class
CharacterClassLevel.objects.get(character=character, is_primary=True)
```

### Services (`world.classes.services`)

```python
from world.classes.services import (
    ensure_default_character_class,
    set_primary_class_level,
    stage_for_level,
)

# Map a level to its PathStage band (breakpoints L1/3/6/11/16/21)
stage = stage_for_level(5)   # PathStage.POTENTIAL (3 <= 5 < 6)
stage = stage_for_level(11)  # PathStage.TRUE

# Set a character's primary class level and immediately recompute max_health.
# Always use this — never mutate CharacterClassLevel rows directly.
ccl = set_primary_class_level(character, character_class, level=7)

# Get-or-create the single shared placeholder CharacterClass every character is
# stamped with pre-class-selection (#3038) — CG finalize and the #2121
# select_initial_path recovery seam both call this before stamping level 1.
default_class = ensure_default_character_class()
```

### PathAspect

```python
from world.classes.models import PathAspect

# Get aspects for a path
path.path_aspects.select_related("aspect").all()

# String representation
str(path_aspect)  # "Path of Steel: Warfare (weight 2)"
```

---

## API Endpoints

Base URL: `/api/classes/`

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/paths/` | GET | List active paths (light serializer). Filter: `stage`, `is_active` |
| `/paths/{id}/` | GET | Path detail with aspects (name only, no weight) and parent_path_ids |
| `/classes/` | GET | List visible classes (hidden excluded for non-staff). Filter: `minimum_level` |
| `/classes/{id}/` | GET | Class detail with core_trait_ids |
| `/aspects/` | GET | List all aspects |
| `/aspects/{id}/` | GET | Aspect detail |

All endpoints require authentication. No pagination (small lookup datasets).

---

## Cross-App Relationships

The Path model integrates with other apps through their own models:

- **Codex System** (`world.codex`): `PathCodexGrant` links paths to codex entries that are granted when a path is chosen.
- **Skills System** (`world.skills`): `PathSkillSuggestion` links paths to suggested skills for that path.
- **Traits System** (`world.traits`): `CharacterClass.core_traits` references `Trait` for class trait requirements. `Path.stats` references `Trait` for the stats a magic check rolls (#5394).
- **Magic System** (`world.magic`): `resolve_cast_check` reads the caster's current Path and adds `Path.cached_stats` as terms of the magic check (`path_stat_terms`); `Path.style.skill` is the Path's magic skill (`path_magic_skill`).
- **Character creation** (`world.character_creation`): the Path card shows the Path's `stats` and `skill` (`PathSerializer`), and a new character starts with the Path's skill at 10.
- **Vitals System** (`world.vitals`): `derive_base_max_health` reads `ClassStageHealthRate` rows
  and calls `stage_for_level` to compute the class-term contribution to a character's base health.
  `set_primary_class_level` triggers `recompute_max_health_with_threads` on every level change.

Both `PathCodexGrant` and `PathSkillSuggestion` appear as inlines on the Path admin page.

---

## Admin

Path and Aspect models registered with appropriate filters, search, and inline editing:

- **`DistinctionPathAspectGrantAdmin`** (#4852) - The Capable Mentor sidecar, raw id to the distinction.
- **`PathAdmin`** - List display with stage filter, active status, parent count, and aspect summary. Includes `PathAspectInline` (aspect weights with autocomplete), `PathCodexGrantInline` (codex entry grants), and `PathSkillSuggestionInline` (skill suggestions). Fieldsets group core fields, casting, display options, and evolution hierarchy separately. The "Casting" fieldset holds `style`, `stats` (a two-list picker of stats) and `action_category`. The form is `PathAdminForm` (#5394), which holds a Path to the stats its stage allows, and `save_related` drops the Path's `cached_stats` once the new list is saved, so a stat set in admin reaches the next magic check without a restart.
- **`AspectAdmin`** - Simple list with path count display, name/description search.
