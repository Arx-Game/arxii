"""Constants for the checks system."""

from django.db import models

BOTCH_SUCCESS_LEVEL_MAX = -2
"""Canonical -10..+10 outcome scale: a CheckOutcome whose success_level is at or
below this is a botch / critical failure. Single source for the boundary that
world.magic.services.sanctum_install previously declared locally."""

# The longest recorded modifier label (``ConsequenceOutcomeModifier.source_label``).
MODIFIER_SOURCE_LABEL_MAX_LENGTH = 120


#: ``CheckOutcome.success_level`` at and above which a tier counts as Success (#4501).
SUCCESS_TIER_MIN_LEVEL = 1
#: ``CheckOutcome.success_level`` at and above which a tier counts as Critical Success (#4501).
CRITICAL_SUCCESS_TIER_MIN_LEVEL = 2
#: ``CheckOutcome.success_level`` at and below which a tier counts as Failure (#4501).
FAILURE_TIER_MAX_LEVEL = -1


class PrimumRevealScope(models.TextChoices):
    """How much of a place's Primum and charge a consequence lets the character perceive.

    The same choice names the strongest substance or every substance (#5125), and the room's
    strongest resonance or every resonance it holds (#3771).
    """

    STRONGEST = "strongest", "The strongest substance"
    ALL = "all", "Every substance"


class InfectionTarget(models.TextChoices):
    """Where an INFECT_FROM_SURPLUS effect spreads the surplus (#5347)."""

    THREADS = "threads", "Threads she pulled"
    AURA = "aura", "Her aura"
    CORRUPTION = "corruption", "Corruption"


class CombatRollKind(models.TextChoices):
    """Which combat roll a ``ConsequenceOutcome`` records, for its breakdown (#4884).

    Set by the writers that lay their rolls out as rows: a Strike's hit and damage rolls
    and a PC's defense roll against an NPC blow. Null on every other outcome.
    """

    HIT = "hit", "Hit roll"
    DAMAGE = "damage", "Damage roll"
    DEFENSE = "defense", "Defense roll"
    # The roll of a technique cast into a Strike, before its hit roll (#5026).
    TECHNIQUE = "technique", "Technique roll"


class EffectType(models.TextChoices):
    """Type of mechanical effect applied by a consequence."""

    APPLY_CONDITION = "apply_condition", "Apply Condition"
    REMOVE_CONDITION = "remove_condition", "Remove Condition"
    SET_RELATIONSHIP_CONDITION = "set_relationship_condition", "Set Relationship Condition"
    SHIFT_AFFECTION = "shift_affection", "Shift Affection"
    SHIFT_NPC_REGARD = "shift_npc_regard", "Shift NPC Regard"
    ADD_PROPERTY = "add_property", "Add Property"
    REMOVE_PROPERTY = "remove_property", "Remove Property"
    GRANT_DISTINCTION = "grant_distinction", "Grant Distinction"
    DEAL_DAMAGE = "deal_damage", "Deal Damage"
    LAUNCH_ATTACK = "launch_attack", "Launch Attack"
    LAUNCH_FLOW = "launch_flow", "Launch Flow"
    GRANT_CODEX = "grant_codex", "Grant Codex Entry"
    GRANT_SECRET = "grant_secret", "Grant Secret Knowledge"
    MAGICAL_SCARS = "magical_scars", "Mage Scars"
    LEGEND_AWARD = "legend_award", "Award Legend"
    CAPTURE = "capture", "Capture"
    ESCAPE_CAPTIVITY = "escape_captivity", "Escape Captivity"
    RESCUE_CAPTIVE = "rescue_captive", "Rescue Captive"
    CREATE_POSITION = "create_position", "Create Position"
    MOVE_TO_POSITION = "move_to_position", "Move to Position"
    SEVER_EDGE = "sever_edge", "Sever Edge"
    CONNECT_EDGE = "connect_edge", "Connect Edge"
    GRANT_FLIGHT = "grant_flight", "Grant Flight"
    REMOVE_FLIGHT = "remove_flight", "Remove Flight"
    ASSET_STATUS = "asset_status", "Asset Status"
    RESTORE_FATIGUE = "restore_fatigue", "Restore Fatigue"
    RESTORE_ANIMA = "restore_anima", "Restore Anima"
    INTOXICATE = "intoxicate", "Intoxicate"
    TECHNIQUE_TRAINING = "technique_training", "Technique Training"
    REVEAL_PRIMUM = "reveal_primum", "Reveal Primum and place charge"
    INFECT_FROM_SURPLUS = "infect_from_surplus", "Infection from surplus"
    WEAR_ITEM = "wear_item", "Wear the item used"


class PositionDestination(models.TextChoices):
    """How a MOVE_TO_POSITION effect resolves its destination within the room."""

    ACTOR_POSITION = "actor_position", "Actor's current position"
    GATING_FAR_SIDE = "gating_far_side", "Far side of the gating edge"
    NAMED = "named", "Named position in the room"
    AWAY_FROM_ACTOR = "away_from_actor", "Away from actor (knockback)"


class EffectTarget(models.TextChoices):
    """What the effect targets."""

    SELF = "self", "Self (acting character)"
    TARGET = "target", "Target (recipient of social or targeted action)"
    LOCATION = "location", "Location (challenge's room)"


class ModifierSourceKind(models.TextChoices):
    """Provenance categories for check modifiers."""

    CONDITION = "condition", "Condition"
    ROLLMOD = "rollmod", "Roll Modifier"
    SCENE = "scene", "Surroundings"
    EQUIPMENT = "equipment", "Equipment"
    FASHION = "fashion", "Fashion"
    CHARACTER = "character", "Character"
    EFFORT = "effort", "Effort"
    FATIGUE = "fatigue", "Fatigue"
    STRAIN = "strain", "Strain"
    AFFINITY = "affinity", "Affinity"
    PULL = "pull", "Combat Pull"
    RELATIONSHIP = "relationship", "Relationship"
    CAPABILITY = "capability", "Capability"
    SOULFRAY = "soulfray", "Soulfray"
    # #4333: the bonus an invocation of a being's favor adds to the check it was
    # declared on, labelled with the being.
    FAVOR = "favor", "Favor"
    # #5026: what a technique cast into a Strike adds to that Strike's hit roll, set by
    # the technique roll and labelled with the technique.
    TECHNIQUE = "technique", "Technique roll"
    # #4386: a zero-value provenance row naming what makes the roller unable to botch at
    # this check (a botch-immunity target with a positive total). Shown to the roller only.
    BOTCH_IMMUNITY = "botch_immunity", "Cannot botch"


# Kinds ``perform_check`` already counts on its own, so a caller never feeds them back in
# through ``extra_modifiers`` (``ModifierBreakdown.extra_modifiers_total``).
ROLL_COUNTED_SOURCE_KINDS: frozenset[str] = frozenset(
    {ModifierSourceKind.CAPABILITY, ModifierSourceKind.ROLLMOD}
)


class ModifierLane(models.TextChoices):
    """A kind of quantity a modifier can change (#4551 section 5.5, #4594).

    Every lane values its modifiers from the same rows (``ModifierValue``,
    ``ModifierLevelBaseline``, ``ModifierTaper``) keyed by this column, so a later
    lane adds rows and a choice here, never a new model. The check lane and the stat
    lane (#4726) are wired; the other lanes in #4551's inventory join one at a time.
    The stat lane values a modifier on a stat target in stat points as a sheet shows
    them (a strength of 20 reads 20), and applies wherever a stat is read
    (``TraitHandler._get_stat_modifier``).
    The three maneuver effect lanes (#4876) value a modifier on a damage, to-hit or partial
    protection target, in damage points, check points and percentage points; the effect
    readers pick one by the target's kind (``EFFECT_KIND_LANE``).
    The pool, cap and rung lanes (#5093) hold only ``ModifierLevelBaseline`` rows, in their own
    units: each is a rule that used to multiply a coefficient by a level, now one row per
    level read through ``level_baseline``. They have no size fractions and no taper.
    ``ANIMA_POOL`` is the anima maximum at a character level; ``FATIGUE_LEVEL_BONUS`` is the
    fatigue capacity a level adds on top of the stat terms; ``SOUL_TETHER_SCENE_CAP`` and
    ``HOLLOW_MAX`` are keyed by the Sinner's thread rung; ``OUTFIT_TRICKLE`` is the factor
    a facet thread's rung gives the daily outfit trickle; ``TECHNIQUES_PER_GIFT`` is the
    techniques a gift allows at a gift thread's depth. The rung lanes are read at a thread's
    rung: ``RESCUE_BUDGET_THREAD`` is the hundredths a Sineater's thread adds to the rescue
    budget's multiplier, ``MOON_TUNING`` the tuning a moon-bound character's gift thread adds,
    ``FACET_EFFECT_BONUS`` the amount a facet effect bonus authored as 10 tenths gives at a
    facet thread's rung, and ``VOW_EFFECT_SEVERITY``, ``VOW_EFFECT_DURATION`` and
    ``VOW_EFFECT_DAMAGE`` the same for a vow added effect's severity, duration and damage at
    the holder's vow thread's rung (the difference from the effect's unlock rung).
    ``THREAD_PERK_POINTS`` (#4458) is the perk points a thread earns at its level, one row per
    thread level; spent points are worked out from the holdings, never stored.
    The damage, toughness, healing, barrier and health lanes (#5424) hold only
    ``ModifierLevelBaseline`` rows, one per level, read at a fractional level through
    ``world.checks.levels.value_at_level``: the damage and healing ranges, the toughness a
    target resists with, the barrier pool and a health maximum.
    """

    CHECK = "check", "Check points"
    STAT = "stat", "Stats"
    DAMAGE = "damage", "Damage"
    TO_HIT = "to_hit", "To hit"
    PARTIAL_PROTECTION = "partial_protection", "Partial protection"
    ANIMA_POOL = "anima_pool", "Anima pool"
    FATIGUE_LEVEL_BONUS = "fatigue_level_bonus", "Fatigue level bonus"
    SOUL_TETHER_SCENE_CAP = "soul_tether_cap", "Soul tether scene cap"
    HOLLOW_MAX = "hollow_max", "Hollow maximum"
    OUTFIT_TRICKLE = "outfit_trickle", "Outfit trickle"
    TECHNIQUES_PER_GIFT = "techniques_per_gift", "Techniques per gift"
    RESCUE_BUDGET_THREAD = "rescue_budget_thread", "Rescue budget thread"
    MOON_TUNING = "moon_tuning", "Moon tuning"
    FACET_EFFECT_BONUS = "facet_effect_bonus", "Facet effect bonus"
    VOW_EFFECT_SEVERITY = "vow_effect_severity", "Vow effect severity"
    VOW_EFFECT_DURATION = "vow_effect_duration", "Vow effect duration"
    VOW_EFFECT_DAMAGE = "vow_effect_damage", "Vow effect damage"
    THREAD_PERK_POINTS = "thread_perk_points", "Thread perk points"
    DAMAGE_MIN = "damage_min", "Damage minimum"
    DAMAGE_MAX = "damage_max", "Damage maximum"
    TOUGHNESS = "toughness", "Toughness"
    HEALING_MIN = "healing_min", "Healing minimum"
    HEALING_MAX = "healing_max", "Healing maximum"
    BARRIER_POOL = "barrier_pool", "Barrier pool"
    HEALTH = "health", "Health"


#: The lanes that value a sized modifier, so the only lanes that carry size fractions, value
#: overrides and tapers (#5093). The pool, cap and rung lanes hold only level baselines.
SIZED_MODIFIER_LANES: frozenset[str] = frozenset(
    {
        ModifierLane.CHECK,
        ModifierLane.STAT,
        ModifierLane.TO_HIT,
        ModifierLane.DAMAGE,
        ModifierLane.PARTIAL_PROTECTION,
    }
)

#: The lanes whose level baselines may start at level 0 (#4458). A thread starts at level 0
#: and earns perk points from there, so that lane reads a row at 0. Every other lane is read
#: from level 1 or rung 1 up, where a row at 0 would stand in for every missing level above it.
LANES_READ_FROM_LEVEL_ZERO: frozenset[str] = frozenset({ModifierLane.THREAD_PERK_POINTS})


class ModifierSize(models.IntegerChoices):
    """How big a modifier is for its level (#4551 section 5.3, #4594, #5424).

    The value is the nominal percent of one level's width, so the members are ordered
    and a vow's size step reads the next anchor up (``step_up``). A technique that only
    buffs is Large; one that also does something else is Minor or Moderate; narrow use is
    one step higher, up to Major. Full and every size above it are reached only through a
    vow step and are never authored (``AUTHORABLE_SIZE_CEILING``). The labels are
    placeholder names for the owner to rename.
    """

    TRACE = 1, "Trace"
    TINY = 3, "Tiny"
    SLIGHT = 6, "Slight"
    MINOR = 12, "Minor"
    SMALL = 18, "Small"
    MODERATE = 25, "Moderate"
    SIZABLE = 37, "Sizable"
    LARGE = 50, "Large"
    MAJOR = 75, "Major"
    FULL = 100, "Full"
    GREAT = 150, "Great"
    HUGE = 200, "Huge"
    MASSIVE = 300, "Massive"


#: The severity each size starts at for a strength that names no size of its own (#6100).
SEVERITY_SIZES: tuple[tuple[int, ModifierSize], ...] = (
    (6, ModifierSize.MAJOR),
    (4, ModifierSize.LARGE),
    (3, ModifierSize.SIZABLE),
    (2, ModifierSize.MODERATE),
)


def size_for_severity(severity: int) -> ModifierSize:
    """The size a condition at ``severity`` counts at when its source picked none (#6100)."""
    return next((size for start, size in SEVERITY_SIZES if severity >= start), ModifierSize.MINOR)


#: The largest size a staff author may set on a source; larger sizes are reached only through
#: a vow's size step (#4551 section 5.3).
AUTHORABLE_SIZE_CEILING: int = ModifierSize.MAJOR

#: The sizes a vow's size step walks, smallest first. A step from a size between two anchors
#: lands on the next anchor above it.
VOW_STEP_ANCHORS: tuple[int, ...] = (
    ModifierSize.MINOR,
    ModifierSize.MODERATE,
    ModifierSize.LARGE,
    ModifierSize.MAJOR,
    ModifierSize.FULL,
    ModifierSize.GREAT,
    ModifierSize.HUGE,
    ModifierSize.MASSIVE,
)


def is_vow_only_size(size: int | None) -> bool:
    """Whether ``size`` is above what staff may author, so only a vow's size step reaches it."""
    return size is not None and size > AUTHORABLE_SIZE_CEILING


#: The refusal staff read when they author a size above ``AUTHORABLE_SIZE_CEILING``.
VOW_ONLY_SIZE_REFUSAL: str = (
    f"A size above {ModifierSize(AUTHORABLE_SIZE_CEILING).label} is reached only through "
    "a vow's size step."
)


def step_up(size: int) -> int | None:
    """The next vow-step anchor above ``size``, or None when ``size`` is the top anchor."""
    for anchor in VOW_STEP_ANCHORS:
        if anchor > size:
            return anchor
    return None


class LevelTarget(models.TextChoices):
    """What a level term raises or lowers in the combat ladder (#5424)."""

    ATTACK = "attack", "Attack"
    DEFENSE = "defense", "Defense"
    TOUGHNESS = "toughness", "Toughness"
    DAMAGE = "damage", "Damage"
    HEALING = "healing", "Healing"
    BARRIER = "barrier", "Barrier"


class ModifierDirection(models.TextChoices):
    """Which way a modifier line moves a roll, or a note that moves nothing."""

    BONUS = "bonus", "bonus"
    PENALTY = "penalty", "penalty"
    NOTE = "note", "note"


class CheckCallTargetStatus(models.TextChoices):
    """A ``CheckCallTarget`` row's state (#3295).

    Row existence IS the pending prompt -- there is no separate "open" bit.
    ``DECLINED`` exists for an explicit dismiss; simply never answering has the
    identical effect ("declining = not rolling, no mechanical force" per the
    ruling) since nothing ever polls for or forces a stale ``PENDING`` row.
    Expiry/timeout polish is an explicitly deferred follow-up, not this enum's
    job.
    """

    PENDING = "pending", "Pending"
    ANSWERED = "answered", "Answered"
    DECLINED = "declined", "Declined"


class SecurityCheckKind(models.TextChoices):
    """Security-domain check kinds map to CheckType rows (#2180).

    Each kind maps to a CheckType name via SECURITY_CHECK_TYPE_NAMES.
    resolve_security_check() looks up the CheckType by name.
    """

    SNEAK = "sneak", "Sneak"
    LOCKPICK = "lockpick", "Lockpick"
    BREAK_AND_ENTER = "break_and_enter", "Break and Enter"
    ESCAPE_THROUGH_WINDOW = "escape_through_window", "Escape Through Window"
    GUARD_DETECTION = "guard_detection", "Guard Detection"


SECURITY_CHECK_TYPE_NAMES: dict[SecurityCheckKind, str] = {
    SecurityCheckKind.SNEAK: "Stealth",
    SecurityCheckKind.LOCKPICK: "Lockpick",
    SecurityCheckKind.BREAK_AND_ENTER: "Athletics",
    SecurityCheckKind.ESCAPE_THROUGH_WINDOW: "Athletics",
    SecurityCheckKind.GUARD_DETECTION: "Guard Detection",
}

# #2757: stat_override per security kind. None = use the check's default stat.
# BREAK_AND_ENTER and ESCAPE_THROUGH_WINDOW both resolve to the "Athletics"
# CheckType but override the stat from the situation (strength for breaking,
# agility for escaping).
SECURITY_CHECK_STAT_OVERRIDE: dict[SecurityCheckKind, str | None] = {
    SecurityCheckKind.SNEAK: None,
    SecurityCheckKind.LOCKPICK: None,
    SecurityCheckKind.BREAK_AND_ENTER: "strength",
    SecurityCheckKind.ESCAPE_THROUGH_WINDOW: "agility",
    SecurityCheckKind.GUARD_DETECTION: None,
}
