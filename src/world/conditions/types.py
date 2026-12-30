"""
Condition System Types

Dataclasses and type definitions for the conditions service layer.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING

from django.db import models

from world.conditions.constants import BreakFreeOutcome

if TYPE_CHECKING:
    from django.db.models import Q
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.checks.display import CheckCard
    from world.checks.types import CheckResult
    from world.conditions.models import (
        ConditionDamageInteraction,
        ConditionInstance,
        ConditionStage,
        ConditionTemplate,
        ControlLossBand,
        ControlLossTrigger,
        DamageType,
        TreatmentAttempt,
    )
    from world.magic.models import Technique, Thread
    from world.scenes.models import Persona
    from world.traits.models import CheckOutcome


@dataclass(frozen=True)
class TreatmentContext:
    """What the treatment gates know about one helper treating one patient in one scene (#5363).

    Loaded once, so a list of many (treatment, effect) pairs asks the database nothing per
    pair: the per-pair gates are pure functions of this and the pair.
    """

    helper_sheet: "CharacterSheet"
    target_sheet: "CharacterSheet"
    #: The helper's own thread anchored to the patient, when one was found or handed in.
    bond_thread: "Thread | None"
    #: The bond thread is live, the helper's own, and anchored to the patient.
    bond_valid: bool
    #: The scene is active and both the helper and the patient are in it.
    both_in_active_scene: bool
    #: Either party is in a fight, and the caller does not lift the out-of-combat gate.
    engagement_blocks: bool
    #: Pks of the patient's wounds this helper has already tended under a once-per-wound
    #: treatment (#5436).
    wound_attempt_ids: frozenset[int]
    #: Pks of the conditions this helper has tended under a once-per-wound treatment without
    #: naming a wound: the attempts the condition-keyed one-try guard still covers.
    wound_attempt_condition_ids: frozenset[int]
    #: Pks of the treatments this helper already tried on this patient in this scene.
    scene_attempt_treatment_ids: frozenset[int]


@dataclass(frozen=True)
class PlaceCastScope:
    """The cast whose roll is being made, as the place conditions' modifiers read it (#3771)."""

    caster_id: int
    #: The cast resonance's affinity; None for a roll that passes no affinity.
    affinity_id: int | None
    #: Place condition templates that add nothing to this cast.
    exempt_condition_ids: frozenset[int]


#: The (target pk, condition template pk) pairs one cast has applied so far (#5403). A cast
#: shares one set between its technique, perk and vow rows, so a later row of the same cast
#: is never read as a later cast.
CastApplied = set[tuple[int, int]]


@dataclass(frozen=True)
class SightValues:
    """One character's sight capabilities now, as levels on the check curve (#5423, #5350).

    Each is the capability's level from its innate level, the conditions up on her and
    her thread grants. 0 reads nothing of that kind. False when every level is 0.
    """

    aura_sight: Decimal = Decimal(0)
    scar_sight: Decimal = Decimal(0)
    perk_sight: Decimal = Decimal(0)
    true_sight: Decimal = Decimal(0)
    aura_veil: Decimal = Decimal(0)

    def value(self, name: str) -> Decimal:
        """The level of the sight capability called ``name``; 0 for any other name."""
        return Decimal(getattr(self, name, 0) or 0)

    @property
    def senses(self) -> bool:
        """Whether any sense that reads is up (the veil hides; it reads nothing)."""
        return any((self.aura_sight, self.scar_sight, self.perk_sight, self.true_sight))

    def __bool__(self) -> bool:
        return self.senses or self.aura_veil > 0


class AdvancementOutcome(models.TextChoices):
    """Outcome of a stage-advancement check on a ConditionInstance."""

    NO_CHANGE = "NO_CHANGE", "No stage change"
    HELD = "HELD", "Threshold crossed but resist check passed"
    ADVANCED = "ADVANCED", "Stage advanced"


@dataclass(frozen=True)
class ControlLossOutcome:
    """What one fired control-loss trigger did (#4802).

    ``band`` is None when the roll's outcome has no band authored; ``applied`` is the
    condition instance the band applied or raised, if it applied one.
    """

    trigger: "ControlLossTrigger"
    check_result: "CheckResult"
    band: "ControlLossBand | None"
    applied: "ConditionInstance | None"


@dataclass(frozen=True)
class BreakFreeResult:
    """Result returned by attempt_break_free.

    Attributes:
        attempted: Whether a roll was actually made (False = blocked by
            rate-limit, awareness gate, or NONE mode).
        broke_free: Whether the condition was fully removed.
        outcome: The labeled outcome tier.
        message: Player-facing description of the result.
        severity_delta: Net severity change (negative = weakened, positive =
            strengthened, 0 = unchanged).
        place_result: The ``ResistResult`` of a Break Free against a place condition
            (#3771); "" for every other attempt.
        lines: What that roll says about the stage, without the result name.
    """

    attempted: bool
    broke_free: bool
    outcome: BreakFreeOutcome = BreakFreeOutcome.HELD
    message: str = ""
    severity_delta: int = 0
    place_result: str = ""
    lines: tuple[str, ...] = ()


class AdvancementResistFailureKind(models.TextChoices):
    """Behavior when severity reaches a stage's threshold."""

    ADVANCE_AT_THRESHOLD = "ADVANCE_AT_THRESHOLD", "Advance immediately on threshold crossing"
    HOLD_OVERFLOW = "HOLD_OVERFLOW", "Severity accumulates over threshold; each accrual rolls"


@dataclass(frozen=True)
class BulkConditionApplication:
    """One target/template/per-entry-knobs binding for bulk_apply_conditions.

    ``cast_destination_id``/``cast_position_a_id``/``cast_position_b_id`` (#2206)
    are optional cast-time position FKs, stamped onto the created
    ``ConditionInstance`` BEFORE ``CONDITION_APPLIED`` is emitted — same-event
    reactive handlers (``create_obstacle_on_condition`` and siblings, #2019)
    read them off ``payload.instance`` synchronously, so they must already be
    set at creation time rather than patched on after the event has fired.
    """

    target: "ObjectDB"
    template: "ConditionTemplate"
    severity: int = 1
    duration_rounds: int | None = None
    stack_count: int = 1
    cast_destination_id: int | None = None
    cast_position_a_id: int | None = None
    cast_position_b_id: int | None = None
    # #4594: the level and size a sized technique row stamps on the instance, so its
    # check modifiers read the value table. A level alone is for a condition whose own
    # check modifiers have a size (#6100). None for both keeps the flat authored values.
    modifier_level: int | None = None
    modifier_size: int | None = None
    # #4747: the level the caster's vow size step is valued at and its share in tenths.
    # None for no step.
    modifier_vow_level: int | None = None
    modifier_vow_tenths: int | None = None
    # #5403: the success level of the cast that applies this. None when no cast does.
    cast_success_level: int | None = None


@dataclass(frozen=True)
class AppliedConditionResult:
    """Per-condition apply outcome from a technique cast (combat or standalone)."""

    target: "ObjectDB"
    condition: "ConditionTemplate"
    severity_applied: int
    duration_rounds: int | None
    success: bool
    # The row the apply wrote, None when it did not land. A vow nudge is held for its
    # bearer's consent through this row (#5347).
    instance: "ConditionInstance | None" = None


@dataclass(frozen=True)
class RemovedConditionResult:
    """Per-condition removal outcome from a dispel/cleanse technique cast.

    Mirrors ``AppliedConditionResult`` for the removal path. ``success`` is True
    when the condition was actually removed (or a stack decremented); False when
    the condition was absent, not dispellable (``can_be_dispelled=False``), or
    resisted (the opposed ``cure_check_type`` check failed). ``skipped_reason``
    is empty on success, else a short stable token
    ("not_present" / "not_dispellable" / "resisted").
    """

    target: "ObjectDB"
    condition: "ConditionTemplate"
    success: bool
    skipped_reason: str = ""


@dataclass
class ApplyConditionResult:
    """Result of attempting to apply a condition."""

    success: bool
    instance: "ConditionInstance | None" = None
    message: str = ""
    stacks_added: int = 0
    was_prevented: bool = False
    prevented_by: "ConditionTemplate | None" = None
    removed_conditions: list["ConditionTemplate"] = field(default_factory=list)
    applied_conditions: list["ConditionInstance"] = field(default_factory=list)


@dataclass
class DamageInteractionResult:
    """Result of processing damage against a conditioned target."""

    damage_modifier_percent: int = 0
    removed_conditions: list["ConditionInstance"] = field(default_factory=list)
    applied_conditions: list["ConditionInstance"] = field(default_factory=list)
    fired_interactions: list["ConditionDamageInteraction"] = field(default_factory=list)


@dataclass(frozen=True)
class ConditionCapabilityContribution:
    """What one active condition adds to one capability, and the marks it carries (#5066).

    ``level_tenths`` is tenths of a level on the check curve (#5350).

    ``property_ids`` are the condition template's and its current stage's properties: how
    the condition works, which decides the applications its capability reaches.
    """

    instance_id: int
    condition_name: str
    capability_id: int
    level_tenths: int
    property_ids: frozenset[int]


@dataclass
class CapabilityStatus:
    """Status of a capability for a target, computed from active conditions.

    ``level_tenths`` and each contribution are tenths of a level on the check curve (#5350).
    """

    level_tenths: int = 0
    condition_contributions: list[tuple["ConditionInstance", int]] = field(default_factory=list)


@dataclass
class CheckModifierResult:
    """Total modifier for a check type."""

    total_modifier: int = 0
    # (instance, value, vow_part, size): vow_part is the share of value the caster's vow size
    # step supplies (#4747), 0 when the instance has no step. size is the ModifierSize the
    # value was read at, None for a flat one.
    breakdown: list[tuple["ConditionInstance", int, int, int | None]] = field(default_factory=list)


@dataclass
class ResistanceModifierResult:
    """Total resistance modifier for a damage type."""

    total_modifier: int = 0
    breakdown: list[tuple["ConditionInstance", int]] = field(default_factory=list)


@dataclass
class RoundTickResult:
    """Result of processing a round tick for a target."""

    damage_dealt: list[tuple["DamageType", int]] = field(default_factory=list)
    progressed_conditions: list["ConditionInstance"] = field(default_factory=list)
    expired_conditions: list["ConditionInstance"] = field(default_factory=list)
    removed_conditions: list["ConditionInstance"] = field(default_factory=list)
    # The source of each condition that dealt damage this tick, in order, once each (#5664).
    damage_sources: list["ObjectDB"] = field(default_factory=list)


@dataclass
class EffectLookups:
    """Lookup tables for resolving which ConditionInstance an effect belongs to.

    Built from a list of active ConditionInstances, then passed to batch
    aggregation functions so they can resolve effect rows back to instances.
    """

    effect_filter: "Q"
    instance_by_condition: dict[int, "ConditionInstance"]
    instance_by_stage: dict[int, "ConditionInstance"]


@dataclass
class CapabilitySummary:
    """Aggregated capability effects across all active conditions."""

    values: dict[str, int] = field(default_factory=dict)


@dataclass
class PendingInteractionResult:
    """A merge or transform result still to be applied, with what it takes over (#5854)."""

    template: "ConditionTemplate"
    severity: int
    source_character: "ObjectDB | None" = None
    source_technique: "Technique | None" = None
    source_persona: "Persona | None" = None
    source_description: str = ""


@dataclass
class InteractionResult:
    """Result of processing condition-condition interactions."""

    removed: list["ConditionTemplate"] = field(default_factory=list)
    applied: list["ConditionInstance"] = field(default_factory=list)
    pending: list[PendingInteractionResult] = field(default_factory=list)
    #: Why the arriving condition was taken as it arrived; blank when it was not.
    consumed_because: str = ""
    #: The deleted rows with the number each one had, for ``_after_removal``.
    taken_off: list[tuple[int, "ConditionInstance"]] = field(default_factory=list)


@dataclass
class SeverityAdvanceResult:
    """Result of advancing a condition's severity."""

    previous_stage: "ConditionStage | None"
    new_stage: "ConditionStage | None"
    stage_changed: bool
    total_severity: int
    outcome: AdvancementOutcome = AdvancementOutcome.NO_CHANGE  # NEW field, defaulted


@dataclass
class ConditionStageAdvanceCheckPayload:
    """Payload for the CONDITION_STAGE_ADVANCE_CHECK_ABOUT_TO_FIRE event.

    Mutable so reactive triggers can adjust difficulty or bonuses before
    the resist check resolves (Scope 5.5 MODIFY_PAYLOAD pattern).
    """

    instance: "ConditionInstance"
    target_stage: "ConditionStage"
    base_difficulty: int


@dataclass(frozen=True)
class SeverityDecayResult:
    """Result of decaying a condition's severity."""

    previous_stage: "ConditionStage | None"
    new_stage: "ConditionStage | None"
    new_severity: int
    resolved: bool


@dataclass(frozen=True)
class DecayTickSummary:
    """Summary of a scheduler-driven decay tick over all opt-in conditions."""

    examined: int
    ticked: int
    engagement_blocked: int
    severity_gated: int
    #: Instances the job left alone because the bearer's fade rate for the condition
    #: took the daily amount to 0 (#5579).
    fade_held: int = 0


@dataclass
class ChronicTickSummary:
    """Summary of a scheduler-driven long-term chronic-effect tick.

    Mirrors DecayTickSummary. ``examined`` counts active instances with a
    long-term DoT row; ``ticked`` counts those that actually lost health;
    ``active_round_skipped`` counts targets owned by an active round (the acute
    tier advances them instead).
    """

    examined: int = 0
    ticked: int = 0
    active_round_skipped: int = 0


@dataclass
class SettledTickSummary:
    """Summary of a scheduler-driven settled-effects tick (#4120).

    ``ticked`` counts rows that actually lost health; ``removed`` counts expired
    converted rows taken off; ``active_round_skipped`` counts targets owned by an
    active round (the round tick advances them instead).
    """

    ticked: int = 0
    removed: int = 0
    active_round_skipped: int = 0


@dataclass(frozen=True)
class TreatmentOutcome:
    """Result returned by perform_treatment.

    Captures what happened: which attempt was persisted, the raw CheckOutcome
    row, whether any severity or tier reduction was applied, how much backlash
    the helper received, whether the target effect was fully resolved, and whether the
    roll failed (``failed``).
    """

    attempt: "TreatmentAttempt"
    outcome: "CheckOutcome"
    effect_applied: bool
    severity_reduced: int
    tiers_reduced: int
    helper_backlash_applied: int
    target_resolved: bool
    health_mended: int = 0
    failed: bool = False


@dataclass(frozen=True)
class CompulsionOption:
    """One action a caller wants costed under a compulsion (#4802).

    ``forbidden_key`` is the ``CompulsionForbidden`` value the compulsion may name for the
    action, or None when no compulsion can forbid it.
    """

    action_key: str
    label: str | None
    forbidden_key: str | None


@dataclass(frozen=True)
class CompulsionActionCost:
    """What one action costs under a compulsion: the card for its resist roll.

    ``check_card`` is read at the difficulty the roll uses, the forbidden extra included.
    """

    action_key: str
    label: str | None
    check_card: "CheckCard"
    forbidden: bool


@dataclass(frozen=True)
class ForcedBurnBand:
    """What one resist outcome forces into a cast under a resonance compulsion (#5347)."""

    outcome_name: str
    forced_burn_percent: int


@dataclass(frozen=True)
class CompulsionSummary:
    """A character's compulsion and what each costed action asks of them (#4802).

    ``attack_target_name`` is who the compulsion would strike as things stand, set by a
    caller that knows the fight; None when it would strike nobody. ``wants`` is the
    ``CompulsionWant`` value. ``forced_burn_bands`` lists the outcomes that force part of her
    burn reach into a cast, worst outcome last (#5347); empty when none does.
    ``resonance_name`` is the resonance a resonance compulsion presses (None for any other
    want, or when none has been laid yet). The ``break_free_*`` fields say how the bearer can
    shake the condition off: the mode value, the check's name and its card (both None when
    the condition cannot be shaken off).
    """

    condition_name: str
    wants_label: str
    check_name: str
    attack_target_name: str | None
    against: list[CompulsionActionCost]
    wants: str = ""
    forced_burn_bands: list[ForcedBurnBand] = field(default_factory=list)
    resonance_name: str | None = None
    break_free_mode: str = ""
    break_free_check_name: str | None = None
    break_free_card: "CheckCard | None" = None
