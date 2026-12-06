from django.db import models

from actions.constants import ActionCategory

# Name of the authored DamageType applied when fatigue collapse strain reaches health.
# Resolved/created on demand via _ensure_exhaustion_damage_type (no fixture/migration).
EXHAUSTION_DAMAGE_TYPE_NAME = "exhaustion"


class FatigueZone(models.TextChoices):
    FRESH = "fresh", "Fresh"
    STRAINED = "strained", "Strained"
    TIRED = "tired", "Tired"
    OVEREXERTED = "overexerted", "Overexerted"
    EXHAUSTED = "exhausted", "Exhausted"


class EffortLevel(models.TextChoices):
    VERY_LOW = "very_low", "Very Low Effort"
    LOW = "low", "Low Effort"
    MEDIUM = "medium", "Medium Effort"
    HIGH = "high", "High Effort"
    EXTREME = "extreme", "Extreme Effort"


# Zone thresholds (percentage of capacity). Upper bounds are exclusive: percentage < high.
ZONE_THRESHOLDS = [
    (FatigueZone.FRESH, 0, 41),  # 0% to <41%
    (FatigueZone.STRAINED, 41, 61),  # 41% to <61%
    (FatigueZone.TIRED, 61, 81),  # 61% to <81%
    (FatigueZone.OVEREXERTED, 81, 100),  # 81% to <100%
    (FatigueZone.EXHAUSTED, 100, None),  # 100%+
]

# The fatigue checks are Normal at the scene's level and grow harder as the fatigue does
# (#5405), in tenths of a level's width: per percent past where Overexerted starts for the
# endurance check, per point of strain past the first for pushing through.
ENDURANCE_BUILD_UP_FROM_PERCENT: int = next(
    low for zone, low, _high in ZONE_THRESHOLDS if zone == FatigueZone.OVEREXERTED
)
ENDURANCE_TENTHS_PER_PERCENT: int = 4
STRAIN_TENTHS_PER_POINT: int = 4

# Check penalties per zone
ZONE_PENALTIES = {
    FatigueZone.FRESH: 0,
    FatigueZone.STRAINED: -1,
    FatigueZone.TIRED: -2,
    FatigueZone.OVEREXERTED: -3,
    FatigueZone.EXHAUSTED: -4,
}

# Effort check modifiers (added to check result)
EFFORT_CHECK_MODIFIER = {
    EffortLevel.VERY_LOW: -3,
    EffortLevel.LOW: -1,
    EffortLevel.MEDIUM: 0,
    EffortLevel.HIGH: 2,
    EffortLevel.EXTREME: 4,
}

# Effort fatigue cost multipliers (applied to base action cost)
EFFORT_COST_MULTIPLIER = {
    EffortLevel.VERY_LOW: 0.1,  # Virtually free (1 fatigue minimum)
    EffortLevel.LOW: 0.5,
    EffortLevel.MEDIUM: 1.0,
    EffortLevel.HIGH: 2.0,
    EffortLevel.EXTREME: 3.5,  # Very expensive — can cause quick collapse
}

# Minimum fatigue cost (even very low effort costs at least 1)
MIN_FATIGUE_COST = 1

# The capacity formula's stat terms, the share of capacity a regain gives back and what
# Rest costs in action points are the FatigueConfig row (#5093, #5381).

# In-character hours between two regains (#5381 ruling 56). The regain task is registered
# on the in-character clock at this interval (``world.game_clock.tasks``).
REGAIN_INTERVAL_IC_HOURS = 8

# Endurance stat per fatigue category
FATIGUE_ENDURANCE_STAT = {
    ActionCategory.PHYSICAL: "stamina",
    ActionCategory.SOCIAL: "composure",
    ActionCategory.MENTAL: "stability",
}


# The willpower/endurance STAT Trait defaults these check types roll on moved to
# world.traits.constants.STAT_TRAIT_DEFAULTS (#2724) — dreams needs the same shared
# defaults (Dream Peril Resolve rolls on `stability`), and traits is the neutral home
# both apps depend on rather than dreams depending on fatigue.

# Collapse risk zones per effort level. Maps effort → minimum zone where collapse triggers.
# VERY_LOW and LOW never trigger collapse. MEDIUM only at EXHAUSTED. HIGH/EXTREME at OVEREXERTED+.
COLLAPSE_RISK_ZONES: dict[str, FatigueZone | None] = {
    EffortLevel.VERY_LOW: None,  # Never collapses
    EffortLevel.LOW: None,  # Never collapses
    EffortLevel.MEDIUM: FatigueZone.EXHAUSTED,  # Only when past 100%
    EffortLevel.HIGH: FatigueZone.OVEREXERTED,  # 81%+
    EffortLevel.EXTREME: FatigueZone.OVEREXERTED,  # 81%+
}
