"""Constants and enums for the vitals system.

Character life states, health thresholds, and wound descriptions that are
shared across combat, poison, spells, exhaustion, and other systems.
"""

from decimal import Decimal

from django.db import models

# ---------------------------------------------------------------------------
# Character life-state enum
# ---------------------------------------------------------------------------


class CharacterLifeState(models.TextChoices):
    """Mortality axis only. Consciousness/dying live in the conditions system."""

    ALIVE = "alive", "Alive"
    DEAD = "dead", "Dead"


class WoundKind(models.TextChoices):
    """The two kinds of wound (#5436)."""

    MAJOR = "major", "Major"
    MINOR = "minor", "Minor"


# ---------------------------------------------------------------------------
# Derived wire-status strings
# ---------------------------------------------------------------------------
# Coarse, read-only status surface exposed by the combat API. Derived at read
# time from life_state + active conditions + agency — NOT a persisted field.
# The richer frontend status surface is tracked by #521/#522.

DERIVED_STATUS_DEAD: str = "dead"
DERIVED_STATUS_DYING: str = "dying"
DERIVED_STATUS_INCAPACITATED: str = "incapacitated"
DERIVED_STATUS_ALIVE: str = "alive"
# A page read whose status needs a level row nobody has authored says so, never a guess (#5350).
DERIVED_STATUS_UNKNOWN: str = "unknown"


# ---------------------------------------------------------------------------
# Health thresholds
# ---------------------------------------------------------------------------

PERMANENT_WOUND_THRESHOLD: float = 0.5
KNOCKOUT_HEALTH_THRESHOLD: float = 0.2
DEATH_HEALTH_THRESHOLD: float = 0.0

# ---------------------------------------------------------------------------
# Wound descriptions -- (threshold, description) from healthiest to worst
# ---------------------------------------------------------------------------

WOUND_DESCRIPTIONS: list[tuple[float, str]] = [
    (0.9, "healthy appearance"),
    (0.8, "lightly wounded"),
    (0.7, "wounded"),
    (0.6, "moderately wounded"),
    (0.5, "seriously wounded"),
    (0.4, "badly wounded"),
    (0.3, "critically wounded"),
    (0.2, "near collapse"),
    (0.1, "barely clinging to life"),
    (0.0, "incapacitated"),
]

# ---------------------------------------------------------------------------
# Survivability check difficulty scaling
# ---------------------------------------------------------------------------

# Levels above the scene's level for the knockout check at exactly 20% health
KNOCKOUT_BASE_DIFFICULTY_LEVEL: int = 0
# Additional difficulty (tenths of a level's width) per percentage point below 20% health
KNOCKOUT_SCALING_PER_PERCENT_TENTHS: int = 6

# Levels above the scene's level for the death check at exactly 0% health
DEATH_BASE_DIFFICULTY_LEVEL: int = 1
# Additional difficulty (tenths of a level's width) per percentage point below 0%
DEATH_SCALING_PER_PERCENT_TENTHS: int = 10

# Levels above the scene's level for the permanent wound check at exactly 50% damage
WOUND_BASE_DIFFICULTY_LEVEL: int = 0
# Additional difficulty (tenths of a level's width) per percentage point of max_health over
# threshold
WOUND_SCALING_PER_PERCENT_TENTHS: int = 4

# ---------------------------------------------------------------------------
# Wake arc (unconscious recovery) + death off-ramp tuning (#2287)
# ---------------------------------------------------------------------------

# Levels above the scene's level for the per-round wake (Endurance) check at full health
WAKE_BASE_DIFFICULTY_LEVEL: int = 0
# Additional difficulty (tenths of a level's width) per percentage point of missing health
WAKE_SCALING_PER_PERCENT_TENTHS: int = 2
# Difficulty (tenths of a level's width) eased per round spent unconscious
WAKE_EASE_PER_ROUND_TENTHS: int = 4
# PLACEHOLDER: rounds until guaranteed wake (~10 real minutes at 6s/round)
WAKE_GUARANTEED_ROUNDS: int = 100
# PLACEHOLDER: days after death before a dead character auto-retires
AUTO_RETIRE_DAYS: int = 14

# ---------------------------------------------------------------------------
# Survivability resistance checks (seeded on first use, like fatigue endurance)
# ---------------------------------------------------------------------------

ENDURANCE_CHECK_NAME: str = "Endurance"  # shared: knockout + permanent wound
DEATH_CHECK_NAME: str = "Mortal Resolve"  # distinct, high-stakes (death)
MEDICINE_CHECK_NAME: str = "Medicine"  # wound treatment (#2748)
SURVIVABILITY_CHECK_CATEGORY: str = "Survival"

# ---------------------------------------------------------------------------
# Modifier target natural keys
# ---------------------------------------------------------------------------

# Natural-key name for the ModifierTarget used by covenant-role health armor.
# Production code references this by name; tests create the row via
# world.mechanics.factories.max_health_modifier_target().
MAX_HEALTH_MODIFIER_TARGET: str = "max_health"

# --- Old-age decline (#2756) — all PLACEHOLDER tuning, admin-editable on
# VitalsConsequenceConfig. Frailty severity counts accumulated decline; its
# ConditionModifierEffect (-1 x severity vs MAX_HEALTH) is that target's first
# writer, folded in by recompute_max_health.
FRAILTY_CONDITION_NAME: str = "Frailty"
AGING_CHECK_TYPE_NAME: str = "Aging Resistance"
AGING_DIFFICULTY_PER_YEAR_TENTHS: int = 14
FRAILTY_FAIL_SEVERITY: int = 2
FRAILTY_PARTIAL_SEVERITY: int = 1
AGING_FLOOR_FRACTION: str = "0.20"
AGING_DEATH_WINDOW_IC_DAYS: int = 30

# ---------------------------------------------------------------------------
# Peril consequence pool natural-key names
# ---------------------------------------------------------------------------

POOL_BLEED_OUT_TERMINAL: str = "bleed_out_terminal"
POOL_ABANDONMENT_ENEMY: str = "abandonment_enemy"
POOL_ABANDONMENT_PVP: str = "abandonment_pvp"
POOL_ABANDONMENT_ENVIRONMENTAL: str = "abandonment_environmental"
POOL_SURROUNDED_ENTRY: str = "surrounded_entry"
POOL_SURROUNDED_TERMINAL_ENEMY: str = "surrounded_terminal_enemy"
POOL_SURROUNDED_TERMINAL_PVP: str = "surrounded_terminal_pvp"

# Global tier pools wired onto VitalsConsequenceConfig by the survivability
# seed cluster (#2287). Names are natural keys.
POOL_KNOCKOUT: str = "knockout"
POOL_DEFAULT_DEATH: str = "default_death"
POOL_DEFAULT_WOUND: str = "default_wound"
# PLACEHOLDER name (#5424): staff rename it. The pool a failed Soulfray death check draws from.
POOL_SOULFRAY_DEATH_FAILURE: str = "<placeholder> soulfray death failure"

# ---------------------------------------------------------------------------
# Bleeding Out stage authoring (#2287) — (stage_order, name, resist_difficulty_level,
# rounds_to_next). Terminal stage has rounds_to_next=None; its resolution goes
# through the guarded bleed_out_terminal pool, never an unconditional death.
# ---------------------------------------------------------------------------

BLEED_OUT_STAGE_SPECS: list[tuple[int, str, int, int | None]] = [
    (1, "Failing", 1, 2),
    (2, "Slipping Away", 2, 2),
    (3, "At Death's Door", 2, None),
]

# ---------------------------------------------------------------------------
# Liminal dream room (#2287; replaced by the dream realm proper, #2290)
# ---------------------------------------------------------------------------

DREAM_ROOM_KEY: str = "The Threshold of Dreams"
DREAM_ROOM_TAG: str = "dream_liminal"

# ---------------------------------------------------------------------------
# Sleeping condition (#2290 — voluntary sleep for dream entry)
# ---------------------------------------------------------------------------

SLEEPING_CONDITION_NAME: str = "Sleeping"

# The ``Property`` that marks a condition (or one stage of it) as opening the dream side
# (#5381, owner ruling 58: "A sleeper enters the dream world only with a gift for it or a
# magical condition that lets them in"). A Sleeping character perceives the dream side
# only while an active condition carries it; an Unconscious character needs nothing.
# Staff author the row and put it on the conditions a gift or a magical effect gives,
# the way ``blocks_anima_regen`` and ``death_deferred`` are put on theirs.
OPENS_DREAMSIDE_PROPERTY_NAME: str = "opens_dreamside"

# Dream Peril consequence pool natural key
POOL_DREAM_PERIL: str = "dream_peril"
DREAM_ROOM_TAG_CATEGORY: str = "system"

# ---------------------------------------------------------------------------
# Wound conditions + double-bounded mend (#2644 — the attrition invariant;
# see ADR-0156 and lore repo design/covenant-vows-consolidated.md §3.1)
# ---------------------------------------------------------------------------

# Names of the three mechanical wound ConditionTemplates authored by
# ensure_wound_conditions(). Vocabulary, not content — see world/vitals/seeds.py.
WOUND_LINGERING_ACHE_NAME: str = "Lingering Ache"
WOUND_CRIPPLING_NAME: str = "Crippling Wound"
WOUND_BLEEDING_NAME: str = "Bleeding Wound"

# The ceiling on the fraction of a wound's causing damage (Wound.damage_taken)
# that can EVER be mended back across every healer who ever tends it. The
# remainder is permanent attrition by design (heals are real but bounded; the
# party is always net-weaker for having fought). Each mend brings its own
# fraction (a healing technique authors it on its treatment row,
# ``TechniqueTreatment.mend_cap_fraction``, #4600); this constant is the highest
# any of them may reach, and the default an authored row starts at. Tunable; not
# wired to an admin config field (mirrors PERMANENT_WOUND_THRESHOLD's
# plain-constant precedent above: a game-balance dial, not a per-deploy
# setting). See mend_wound() in world/vitals/services.py and ADR-0156.
NEVER_TO_FULL_FRACTION: Decimal = Decimal("0.75")

# The fraction mundane first aid may mend a wound to (#4600): a mundane treatment
# (``is_magical_treatment`` False: no technique, no resonance or anima cost, no bond)
# offered through the scene ``treat`` path stops here; a magical one keeps the
# ceiling. Lower than the ceiling, so a healing technique authored at or above it
# is never worse than a bandage. A tuning value to be set after play.
FIRST_AID_MEND_FRACTION: Decimal = Decimal("0.50")

# The LevelHealth column that holds a character's health; the others are OpponentTier values.
CHARACTER_HEALTH_COLUMN = "character"
