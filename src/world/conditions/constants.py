"""
Constants and enums for the conditions system.

TextChoices are defined here rather than in models.py to avoid circular
import issues when serializers need to reference them.
"""

from decimal import Decimal

from django.db import models


class DurationType(models.TextChoices):
    """Duration types for conditions."""

    ROUNDS = "rounds", "Rounds"
    UNTIL_CURED = "until_cured", "Until Cured"
    UNTIL_USED = "until_used", "Until Used (consumed on trigger)"
    UNTIL_END_OF_COMBAT = "end_combat", "Until End of Combat"
    SCENE = "scene", "Until End of Scene"
    INGAME_TIME = "ingame_time", "In-Game Time (expires after IC duration)"
    PERMANENT = "permanent", "Permanent (until removed)"


class StackBehavior(models.TextChoices):
    """What stacking affects for stackable conditions."""

    INTENSITY = "intensity", "Stacks increase intensity/severity"
    DURATION = "duration", "Stacks increase duration"
    BOTH = "both", "Stacks increase both"


class DamageTickTiming(models.TextChoices):
    """When damage-over-time effects tick."""

    START_OF_ROUND = "start", "Start of Round"
    END_OF_ROUND = "end", "End of Round"
    ON_ACTION = "action", "When Target Takes Action"


class ConditionInteractionTrigger(models.TextChoices):
    """Triggers for condition-condition interactions."""

    ON_OTHER_APPLIED = "on_other_applied", "When other condition is applied"
    ON_SELF_APPLIED = "on_self_applied", "When this condition is applied"
    WHILE_BOTH_PRESENT = "while_both", "While both are present"


class ConditionInteractionOutcome(models.TextChoices):
    """Outcomes for condition-condition interactions."""

    REMOVE_SELF = "remove_self", "Remove this condition"
    REMOVE_OTHER = "remove_other", "Remove other condition"
    REMOVE_BOTH = "remove_both", "Remove both conditions"
    PREVENT_OTHER = "prevent_other", "Prevent other from being applied"
    PREVENT_SELF = "prevent_self", "Prevent this from being applied"
    TRANSFORM_SELF = "transform_self", "Transform this into another condition"
    MERGE = "merge", "Merge into a different condition"


class TreatmentTargetKind(models.TextChoices):
    """What a TreatmentTemplate is authored to target."""

    PRIMARY = "primary", "Primary condition severity"
    AFTERMATH = "aftermath", "Aftermath child condition severity"
    PENDING_ALTERATION = "pending_alteration", "Pending alteration tier"


# What a player or a staff member reads for a character fighting off a condition that
# has a hold on them: the roll, its meter and a condition's own rows for it. Until
# 2026-12-06 the word was "struggle", which now names a kind of personality quirk
# (``world.quirks``); the owner and TehomCD agreed on "Break Free", the name the player's
# action already had. The code names keep the old word (``ConditionStruggleBand``,
# ``struggle_outcomes``, ``struggle_situation``). Every string a person reads is built
# from this line, as the words read inside a sentence, so another rename changes only it.
BREAK_FREE_WORDS = "break free"

# Discriminator recorded on each candidate dict's ``target_effect_type`` key by
# get_treatment_candidates, distinguishing a ConditionInstance target from a
# PendingAlteration target. Plain strings (not TextChoices) — an internal
# discriminator, not a model field or enumerated selection set.
TARGET_EFFECT_CONDITION: str = "condition"
TARGET_EFFECT_ALTERATION: str = "alteration"
#: A mending treatment aimed at one wound (#5436); the wound's matching condition, if any,
#: rides in ``target_effect``.
TARGET_EFFECT_WOUND: str = "wound"


# Foundational capability name constants.
# These are plain string constants (not Django choices) because they are
# capability identifiers, not an enumerated selection set.
# Each has innate_level_tenths = 10 on its CapabilityType row (one level on the check
# curve, the unimpaired mortal), meaning every character possesses them by default before
# any condition modifier is applied.
# Condition name constants for the core incapacitation conditions.
# These are plain strings (not TextChoices) — they are identity keys,
# not an enumerated selection set. Factories use them to seed the
# ConditionTemplate rows; services use them to locate active instances, except
# the *_SEED_TEMPLATE_NAME rows below, which code finds by designation.
UNCONSCIOUS_CONDITION_NAME: str = "Unconscious"
# Names the seeds and test factories give Bleeding Out and Surrounded. Game logic
# never reads them: each is whichever template VitalsConsequenceConfig designates
# (#4739), so staff can rename them freely.
BLEED_OUT_SEED_TEMPLATE_NAME: str = "Bleeding Out"
SURROUNDED_SEED_TEMPLATE_NAME: str = "Surrounded"  # #1733 battle acute peril, staged
FORCE_FIELD_CONDITION_NAME: str = "Aegis Field"  # absorb_pool reactive handler (#1584)
REFLECT_CONDITION_NAME: str = "Mirror Ward"  # reflect_damage reactive handler (#1584)
BLINK_CONDITION_NAME: str = "Phase Step"  # blink_dodge reactive handler (#1584)
SUMMONING_CONDITION_NAME: str = "Summoning"  # active CONDITION_APPLIED summon trigger (#1584)

# Task 14c simple effect bundles (#1584). These names locate the ConditionTemplate rows
# seeded by ensure_teleport_content / ensure_obstacle_content / ensure_incorporeal_content /
# ensure_sink_content / ensure_telekinesis_content in world.magic.effect_palette_content.
TELEPORT_CONDITION_NAME: str = "Phase Jump"  # CONDITION_APPLIED → move_position (SELF)
OBSTACLE_CONDITION_NAME: str = "Barricade"  # CONDITION_APPLIED → create_obstacle (SELF)
INCORPOREAL_CONDITION_NAME: str = "Ghostform"  # intangibility (no ground); no handler
SINK_CONDITION_NAME: str = "Earthmeld"  # intangibility, 1-round duration; no handler

# Seed-only values for the incorporeal bundles above (#4742): staff retune them on the
# condition's rows. Physical resistance per severity point, and the bearer's percent
# change to its own Physical damage. PHYSICAL_DAMAGE_TYPE_NAME locates the authored row
# for seeders and the one data migration only; runtime code reads
# VitalsConsequenceConfig.physical_damage_type, never this name.
PHYSICAL_DAMAGE_TYPE_NAME: str = "Physical"
INCORPOREAL_PHYSICAL_RESISTANCE_PER_SEVERITY: int = 10
INCORPOREAL_PHYSICAL_DAMAGE_DEALT_PERCENT: int = -75
TELEKINESIS_CONDITION_NAME: str = "Force Grip"  # CONDITION_APPLIED → move_position (ENEMY)

# Poison content identity keys (#1050). The DamageType, the staged acute
# Poisoned ConditionTemplate, and the long-term Slow Poison variant are seeded
# idempotently by ensure_poison_content(); these names locate those rows.
POISON_DAMAGE_TYPE_NAME: str = "Poison"
POISONED_CONDITION_NAME: str = "Poisoned"
SLOW_POISON_CONDITION_NAME: str = "Slow Poison"
POISON_CATEGORY_NAME: str = "Poison"

# Charm/Calm content identity keys (#1590). Seeded idempotently by
# ensure_charm_content() in world.conditions.charm_content.
CHARM_CONDITION_NAME: str = "Charmed"
CALM_CONDITION_NAME: str = "Calm"


class BreakFreeMode(models.TextChoices):
    """How (or whether) a target can shake off this condition (#2706).

    Determines whether a behavior-altering condition (charm, fear, domination)
    can be broken free from, and how the attempt is triggered.
    """

    NONE = "none", "No break-free — subtle effect runs its course"
    SELF_INITIATED = "self_initiated", "Target must choose to resist (player command)"
    PERIODIC = "periodic", "System auto-rolls break-free on each tick"


class Allegiance(models.TextChoices):
    """Behavioral allegiance states used by charm/control effects.

    Declared in the conditions constants module so combat and social code can
    share one source of truth.
    """

    ENEMY = "enemy", "Enemy"
    ALLY_OF_CASTER = "ally", "Fights for the charmer"
    NEUTRAL = "neutral", "Will not attack"
    TURNED = "turned", "Turns on its own side"


#: A capability level is stored in tenths of a level (10 = one level on the check curve), so
#: a condition can move it by a fraction of a step. A unit, not a tuning number.
TENTHS_PER_LEVEL = Decimal(10)

#: A typed check modifier this far from 0 is there to stop the check (Stunned, Unconscious),
#: not to say how strong a condition is, so it always counts as points (#6100).
STOPS_CHECK_POINTS = 500


class FoundationalCapability:
    """String constants for capabilities every character has innately.

    The level each character starts with for these capabilities lives on
    CapabilityType.innate_level_tenths, in tenths of a level on the check curve: 10 = an
    unimpaired mortal. Conditions that zero out these capabilities (e.g., unconscious
    zeroes AWARENESS, rooted zeroes MOVEMENT) carry a negative ``level_tenths`` large
    enough to bring the total to 0, and a level below 0 floors at 0.
    """

    AWARENESS = "awareness"  # required by ~all techniques; unconscious zeroes it
    MOVEMENT = "movement"  # locomotion; immobilized/rooted zeroes it
    LIMB_USE = "limb_use"  # using arms/hands; bound reduces it
    SPEECH = "speech"  # speaking aloud; a gag or a silenced throat reduces it
    SIGHT = "sight"  # seeing the room and what is in it; blindness reduces it
    HEARING = "hearing"  # following speech by ear; deafness reduces it, by degrees


#: Every foundational capability name. A character holds each at its innate level whether or
#: not a row names it, because nothing can lower a capability no row names.
FOUNDATIONAL_CAPABILITY_NAMES: tuple[str, ...] = (
    FoundationalCapability.AWARENESS,
    FoundationalCapability.MOVEMENT,
    FoundationalCapability.LIMB_USE,
    FoundationalCapability.SPEECH,
    FoundationalCapability.SIGHT,
    FoundationalCapability.HEARING,
)


class SightCapability:
    """The capabilities a magical sense reads, and the one that hides from it (#5423).

    Seeing a special thing is a capability with many sources (a technique's cast, a worn
    item's condition, a species benefit condition), held at a level on the check curve.
    Each whole level adds one success level to a reading and beats more concealment; 0
    reads nothing of its kind. ``AURA_VEIL`` opposes ``AURA_SIGHT``. The rows are content
    (#2698): code finds them by these names, and a name staff have not authored reads 0.
    """

    AURA_SIGHT = "aura_sight"
    SCAR_SIGHT = "scar_sight"
    PERK_SIGHT = "perk_sight"
    TRUE_SIGHT = "true_sight"
    AURA_VEIL = "aura_veil"


#: Every sight capability. A condition with a positive effect on any of them is a sight.
SIGHT_CAPABILITY_NAMES: tuple[str, ...] = (
    SightCapability.AURA_SIGHT,
    SightCapability.SCAR_SIGHT,
    SightCapability.PERK_SIGHT,
    SightCapability.TRUE_SIGHT,
    SightCapability.AURA_VEIL,
)


class CompulsionWant(models.TextChoices):
    """What a compulsion drives its bearer to do (#4802, #5347)."""

    ATTACK_OPPONENT = "attack_opponent", "Attack an opponent"
    WORK_RESONANCE = "work_resonance", "Work a resonance into her magic"


class ResonanceEffectAction(models.TextChoices):
    """What a ``ConditionResonanceEffect`` does to its bearer once, when it takes hold (#5347)."""

    PUSH_AURA = "push_aura", "Push into aura"
    ACCRUE_CORRUPTION = "accrue_corruption", "Accrue corruption"


class CompulsionForbidden(models.TextChoices):
    """An action a compulsion resists, so doing it needs a resist roll (#4802).

    Each is code because each needs a resolution seam that rolls the resist check.
    """

    FLEE = "flee", "Flee the fight"
    PARLEY = "parley", "Parley"
    LEAVE = "leave", "Leave the encounter"
    REVERT_FORM = "revert_form", "Revert form"


class BreakFreeOutcome(models.TextChoices):
    """What a Break Free result does to the condition's severity (#2706, #5353).

    The outcome rows staff author (``BreakFreeOutcomeAward``, and a Compulsion's resist
    bands) pick one per roll outcome; ``severity_amount`` says how far Weakened eases and
    Strengthened worsens.
    """

    SHATTERED = "shattered", "Free: the condition ends"
    WEAKENED = "weakened", "Eases: severity goes down"
    HELD = "held", "Holds: no change"
    STRENGTHENED = "strengthened", "Worsens: severity goes up"


class CompulsionResult(models.TextChoices):
    """How a resist roll against a compulsion turns out (#4802), best to worst."""

    ACTS_FREELY = "acts_freely", "Acts freely"
    ACTS_STRAINED = "acts_strained", "Acts, strained"
    COMPULSION_ACTS = "compulsion_acts", "The compulsion acts"


class ControlLossFiresOn(models.TextChoices):
    """The event a control-loss trigger listens for (#4802)."""

    MOON_PULL = "moon_pull", "Moon pull"
    WOUND_THRESHOLD = "wound_threshold", "Wounded below a health threshold"
    CONDITION_STAGE = "condition_stage", "Vulnerability enters a stage"


class ReactiveMoment(models.TextChoices):
    """The five moments a reactive condition effect fires that staff can narrate (#4587).

    Each value names the ``ConditionTemplate`` field that holds its authored line
    (``<value>_narration``), so the field read for a moment is derived, never a second
    hand-kept table.
    """

    RETALIATION = "retaliation", "Strike back"
    GUARD = "guard", "Guard steps in"
    PROVOKE = "provoke", "Provoked foe turns"
    GRACE = "grace", "Grace holds the bearer up"
    SPENT = "spent", "Once-only condition spent"


class SpendNarration(models.TextChoices):
    """How much ``spend_condition_use`` says when it ends a once-only condition (#4587).

    ``FULL``: the authored spent line, else the plain one. ``AUTHORED_ONLY``: only an
    authored line, for a caller that just narrated the specific moment (a strike back, a
    grace) and would otherwise say the same event twice. ``NONE``: nothing, for the
    one-shot marker adapters, whose spending is a mechanism and not an event a player sees.
    """

    FULL = "full", "Authored line, else plain line"
    AUTHORED_ONLY = "authored_only", "Authored line only"
    NONE = "none", "Nothing"


class NudgeSource(models.TextChoices):
    """What in a cast offered a held behaviour-changing condition (#5347).

    Every behaviour-changing condition a cast lands on another player character is held for
    her answer, whichever part of the cast carried it: the technique's own applied
    conditions, the caster's thread perk, or a vow perk's added effect. The offer line
    names which one, so a charm from a technique does not read as a vow perk's offer.
    """

    TECHNIQUE = "technique", "The technique itself"
    THREAD_PERK = "thread_perk", "A thread perk"
    VOW = "vow", "A vow perk"
