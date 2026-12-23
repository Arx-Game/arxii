"""
Serializers for conditions system API.

Provides read-only serialization of condition data for the character sheet
conditions tab and other UI components.
"""

from dataclasses import asdict
from typing import Any

from drf_spectacular.utils import extend_schema_field, extend_schema_serializer
from rest_framework import serializers

from world.checks.serializers import CheckCardSerializer
from world.conditions.constants import (
    TARGET_EFFECT_ALTERATION,
    TARGET_EFFECT_CONDITION,
    TARGET_EFFECT_WOUND,
)
from world.conditions.control_loss import condition_source_name
from world.conditions.models import (
    CapabilityType,
    ConditionCategory,
    ConditionInstance,
    ConditionStage,
    ConditionTemplate,
    DamageType,
    TreatmentTemplate,
)
from world.conditions.services import can_break_free
from world.conditions.types import CompulsionSummary
from world.gm.models import GMProfile
from world.mechanics.meters.serializers import ChallengeMeterSerializer
from world.vitals.serializers import WoundSummarySerializer

# =============================================================================
# Lookup Table Serializers
# =============================================================================


class ConditionCategorySerializer(serializers.ModelSerializer):
    """Serializer for condition categories."""

    class Meta:
        model = ConditionCategory
        fields = ["id", "name", "description", "display_order"]
        read_only_fields = fields


class CapabilityTypeSerializer(serializers.ModelSerializer):
    """Serializer for capability types."""

    class Meta:
        model = CapabilityType
        fields = ["id", "name", "description"]
        read_only_fields = fields


class DamageTypeSerializer(serializers.ModelSerializer):
    """Serializer for damage types."""

    class Meta:
        model = DamageType
        fields = ["id", "name", "description", "color_hex", "icon"]
        read_only_fields = fields


class TreatmentTemplateSerializer(serializers.ModelSerializer):
    """Read-only serializer for treatment template definitions.

    Surfaces the authored recipe for attempting to treat a condition or
    pending alteration (costs, bond requirement, scene requirement) so the
    web Treat panel can render the candidate list returned by
    ``get_treatment_candidates``.
    """

    target_condition = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta:
        model = TreatmentTemplate
        fields = [
            "id",
            "key",
            "name",
            "description",
            "target_kind",
            "requires_bond",
            "resonance_cost",
            "anima_cost",
            "scene_required",
            "target_condition",
        ]
        read_only_fields = fields


# =============================================================================
# Template Serializers
# =============================================================================


class ConditionStageSerializer(serializers.ModelSerializer):
    """Serializer for condition stages."""

    class Meta:
        model = ConditionStage
        fields = [
            "id",
            "stage_order",
            "name",
            "description",
            "rounds_to_next",
            "severity_multiplier",
        ]
        read_only_fields = fields


class ConditionTemplateSerializer(serializers.ModelSerializer):
    """Serializer for condition template definitions."""

    category_name = serializers.CharField(source="category.name", read_only=True)
    # Read-only exposure of the reactive-trigger wiring M2M (#3417 task 12):
    # the flows authoring UI's "wire to template" picker needs the template's
    # CURRENT full set before calling `set_reactive_triggers` (`.set()`
    # semantics there replace the whole set, so building the next set safely
    # requires reading this one first) — no endpoint exposed it before this.
    #
    # This serializer backs ConditionTemplateViewSet, which is deliberately
    # player-facing (IsAuthenticated - TechniqueBuilderPage reads it too), but
    # trigger wiring is GM/staff-only authoring metadata (#3417 leak-analysis
    # commitment: no player-facing serializer exposes flow wiring). Gate the
    # field to staff/GM requesters at the field level instead of moving the
    # whole serializer behind IsGMOrStaff.
    reactive_trigger_ids = serializers.SerializerMethodField()

    def get_reactive_trigger_ids(self, obj: ConditionTemplate) -> list[int]:
        """Return wired TriggerDefinition ids, staff/GM requesters only.

        Mirrors ``IsGMOrStaff.has_permission`` (src/world/gm/permissions.py):
        staff or a GMProfile qualifies; anyone else (including a plain
        authenticated player) gets an empty list, never the real wiring.
        """
        request = self.context.get("request")
        if request is None or not (request.user and request.user.is_authenticated):
            return []
        if not request.user.is_staff:
            try:
                request.user.gm_profile  # noqa: B018 - side effect: triggers reverse lookup
            except GMProfile.DoesNotExist:
                return []
        try:
            triggers = obj.cached_reactive_triggers
        except AttributeError:
            triggers = obj.reactive_triggers.all()
        return [trigger.pk for trigger in triggers]

    class Meta:
        model = ConditionTemplate
        fields = [
            "id",
            "name",
            "category",
            "category_name",
            "is_negative",
            "description",
            "player_description",
            "observer_description",
            "default_duration_type",
            "default_duration_value",
            "max_stacks",
            "icon",
            "color_hex",
            "display_priority",
            "is_visible_to_others",
            "reactive_trigger_ids",
        ]
        read_only_fields = fields


class ConditionTemplateDetailSerializer(ConditionTemplateSerializer):
    """Detailed serializer including stages for progressive conditions."""

    stages = ConditionStageSerializer(source="cached_stages", many=True, read_only=True)

    class Meta(ConditionTemplateSerializer.Meta):
        fields = [*ConditionTemplateSerializer.Meta.fields, "stages"]


# =============================================================================
# Instance Serializers (Active Conditions)
# =============================================================================


#: Serializer context flag: the viewer is the bearer, so a worn item's name may show as the
#: condition's source (#5074).
GEAR_SOURCE_CONTEXT_KEY = "show_gear_source"
# Her own list only (#5614): instance id -> the ``FeelingFelt`` of a feeling she carries, and
# the ids of the conditions she may calm herself of. A serializer built without them (every
# list another viewer reads) says a condition is no feeling and cannot be calmed.
OWN_FEELINGS_CONTEXT_KEY = "own_feelings"
CALMABLE_CONTEXT_KEY = "calmable_ids"


def condition_display_name(instance: ConditionInstance) -> str:
    """The name a player is shown for ``instance``: its template's, except that a corruption
    condition reads "Intrusive Thoughts: <resonance>" or "Compulsion: <resonance>" from the
    configured stages (#5177). ``world.magic`` sits above this app, so it is imported here."""
    condition = instance.condition
    if condition.corruption_resonance_id is None:
        return condition.name
    from world.magic.services.impulses import corruption_display_name  # noqa: PLC0415

    stage = instance.current_stage
    return corruption_display_name(
        instance, stage.stage_order if stage is not None else 0, condition.corruption_resonance
    )


#: Serializer context for ``ConditionInstanceSerializer``: the eye line of each Mage Scar
#: shown to somebody who is not told which scar it is, by condition id.
SCAR_EYE_ROWS_CONTEXT_KEY = "scar_eye_rows"
#: What a condition row says that tells which scar it is, with the blank sent in its place.
_SCAR_NAMING_BLANKS = {
    "name": "",
    "condition_name": "",
    "icon": "",
    "color_hex": "",
    "category_name": "",
    "stage_name": None,
    "source_character_name": None,
    "source_technique_name": None,
    "source_vow_name": None,
    "source_description": "",
}


def _unname_scar_row(row: dict) -> None:
    """Blank whatever ``row`` carries that tells which scar it is."""
    row.update({field: blank for field, blank in _SCAR_NAMING_BLANKS.items() if field in row})


class ConditionInstanceSerializer(serializers.ModelSerializer):
    """
    Serializer for active condition instances.

    Used for displaying conditions on a character's condition tab.
    """

    # Condition template info for display. A corruption condition reads "Intrusive Thoughts:
    # <resonance>" or "Compulsion: <resonance>" at its later stages (#5177).
    name = serializers.SerializerMethodField()
    description = serializers.CharField(source="condition.description", read_only=True)
    icon = serializers.CharField(source="condition.icon", read_only=True)
    color_hex = serializers.CharField(source="condition.color_hex", read_only=True)
    display_priority = serializers.IntegerField(source="condition.display_priority", read_only=True)
    is_visible_to_others = serializers.BooleanField(
        source="condition.is_visible_to_others", read_only=True
    )

    # Category info
    category_name = serializers.CharField(source="condition.category.name", read_only=True)
    is_negative = serializers.BooleanField(source="condition.is_negative", read_only=True)

    # Stage info for progressive conditions
    stage_name = serializers.CharField(source="current_stage.name", read_only=True, allow_null=True)
    stage_order = serializers.IntegerField(
        source="current_stage.stage_order", read_only=True, allow_null=True
    )
    total_stages = serializers.SerializerMethodField()
    meter = serializers.SerializerMethodField()
    severity_scale = serializers.SerializerMethodField()

    @extend_schema_field(ChallengeMeterSerializer(allow_null=True))
    def get_meter(self, obj: ConditionInstance) -> dict | None:
        if obj.condition_id in self.context.get(SCAR_EYE_ROWS_CONTEXT_KEY, {}):
            return None
        from world.conditions.severity_meters import projection  # noqa: PLC0415

        return projection(obj)

    # Stacking info
    max_stacks = serializers.IntegerField(source="condition.max_stacks", read_only=True)

    # Duration info
    duration_type = serializers.CharField(source="condition.default_duration_type", read_only=True)

    # Source info (who/what caused this)
    source_character_name = serializers.SerializerMethodField()
    source_technique_name = serializers.SerializerMethodField()
    source_technique_is_mend = serializers.SerializerMethodField()
    source_vow_name = serializers.SerializerMethodField()
    source_description = serializers.SerializerMethodField()
    nudge_source = serializers.SerializerMethodField()
    nudge_source_name = serializers.SerializerMethodField()

    # Computed fields
    effective_severity = serializers.IntegerField(read_only=True)

    # #3771: whether to offer Break Free, and the name that action takes (``name`` differs
    # from it for a corruption condition).
    can_break_free = serializers.SerializerMethodField()
    condition_name = serializers.CharField(source="condition.name", read_only=True)
    # #5614: a feeling she carries (a condition a mood word names), her reason for it, and
    # whether Calm on herself would roll against the condition.
    is_feeling = serializers.SerializerMethodField()
    feeling_reason = serializers.SerializerMethodField()
    can_calm = serializers.SerializerMethodField()

    class Meta:
        model = ConditionInstance
        fields = [
            "id",
            # Template info
            "name",
            "description",
            "icon",
            "color_hex",
            "display_priority",
            "is_visible_to_others",
            # Category
            "category_name",
            "is_negative",
            # Current state
            "stacks",
            "max_stacks",
            "severity",
            "effective_severity",
            "severity_scale",
            "meter",
            # Timing
            "duration_type",
            "rounds_remaining",
            "stage_rounds_remaining",
            "applied_at",
            "expires_at",
            # Stage info
            "stage_name",
            "stage_order",
            "total_stages",
            # Suppression
            "is_suppressed",
            "suppressed_until",
            "awaiting_consent",
            # Source
            "source_character_name",
            "source_technique_name",
            "source_technique_is_mend",
            "source_vow_name",
            "source_description",
            "nudge_source",
            "nudge_source_name",
            # Break Free
            "can_break_free",
            "condition_name",
            # Feelings and Calm
            "is_feeling",
            "feeling_reason",
            "can_calm",
        ]
        read_only_fields = fields

    def to_representation(self, instance: ConditionInstance) -> dict:
        """A Mage Scar another character reads is its eye line, and is not named (#5403)."""
        row = super().to_representation(instance)
        line = self.context.get(SCAR_EYE_ROWS_CONTEXT_KEY, {}).get(instance.condition_id)
        if line is not None:
            row["description"] = line
            _unname_scar_row(row)
        return row

    def get_name(self, obj: ConditionInstance) -> str:
        return condition_display_name(obj)

    def get_can_break_free(self, obj: ConditionInstance) -> bool:
        return can_break_free(obj)

    def get_is_feeling(self, obj: ConditionInstance) -> bool:
        return obj.pk in self.context.get(OWN_FEELINGS_CONTEXT_KEY, {})

    def get_feeling_reason(self, obj: ConditionInstance) -> str:
        felt = self.context.get(OWN_FEELINGS_CONTEXT_KEY, {}).get(obj.pk)
        return "" if felt is None else felt.reason

    def get_can_calm(self, obj: ConditionInstance) -> bool:
        return obj.pk in self.context.get(CALMABLE_CONTEXT_KEY, ())

    def get_total_stages(self, obj: ConditionInstance) -> int | None:
        """How many stages the condition has, or None when it has none."""
        return len(obj.condition.cached_stages) or None

    def get_severity_scale(self, obj: ConditionInstance) -> int:
        """The full length of the break free meter the card draws severity against (#5353).

        Severity is the break free meter: Break Free, Rally and treatment move it down, and at
        zero she is free. The bar's full length is the condition's highest stage threshold,
        or its present severity when that is higher (a condition with no stages draws a full
        bar until it moves). A stage with no threshold (one advanced by time, not severity)
        does not set the length.
        """
        top = max(
            (
                stage.severity_threshold
                for stage in obj.condition.cached_stages
                if stage.severity_threshold is not None
            ),
            default=0,
        )
        return max(obj.severity, top, 1)

    def get_source_character_name(self, obj: ConditionInstance) -> str | None:
        """For a held nudge, the face the source wore when it was laid (#5347, #5403).

        A disguised healer stays disguised on the nudge card, as in the telnet offer line.
        None for every other row: only the nudge card shows it, and a harm's payload must
        not say who caused it (#5664).
        """
        if not obj.awaiting_consent:
            return None
        return condition_source_name(obj)

    def get_source_technique_name(self, obj: ConditionInstance) -> str | None:
        """Get the name of the source technique."""
        if obj.source_technique:
            return obj.source_technique.name
        return None

    def get_source_technique_is_mend(self, obj: ConditionInstance) -> bool:
        """Whether the source technique carries the Mend function (it heals), #5347."""
        from world.magic.services.edges import is_mend_technique  # noqa: PLC0415

        return obj.source_technique is not None and is_mend_technique(obj.source_technique)

    def get_source_description(self, obj: ConditionInstance) -> str:
        """The source's free-text description. A condition a worn item gave (#5074) reads the
        item's own name and is shown only where the caller says the viewer is the bearer (or
        staff): ``show_gear_source`` in the serializer context. An onlooker never learns
        from it that a ring is enchanted."""
        if obj.source_item_id is None:
            return obj.source_description
        if not self.context.get(GEAR_SOURCE_CONTEXT_KEY):
            return ""
        return obj.source_item.display_name

    def get_nudge_source(self, obj: ConditionInstance) -> str | None:
        """For a held nudge, which part of the cast offers it: technique, thread perk or vow
        perk (``NudgeSource``, #5347). None for a condition that is not waiting for an answer."""
        if not obj.awaiting_consent:
            return None
        from world.conditions.consent import offer_of  # noqa: PLC0415

        return offer_of(obj).source

    def get_nudge_source_name(self, obj: ConditionInstance) -> str | None:
        """For a held nudge, the thread perk's or vow perk's name ("" for the technique itself).
        None for a condition that is not waiting for an answer (#5347)."""
        if not obj.awaiting_consent:
            return None
        from world.conditions.consent import offer_of  # noqa: PLC0415

        return offer_of(obj).name

    def get_source_vow_name(self, obj: ConditionInstance) -> str | None:
        """Get the name of the applier's engaged vow (covenant role) at apply time (#2643).

        Lets a player see an armed team-damage-percent buff's vow provenance on an
        ally BEFORE casting — the "which vow is this coming from" visibility the UI
        requirement calls for.
        """
        if obj.source_vow:
            return obj.source_vow.name
        return None


#: Serializer context: each Mage Scar's eye line by condition id, filled for the face worn.
SCAR_LINES_CONTEXT_KEY = "scar_lines"
#: Serializer context: True when a scar's row must not say which scar it is.
UNNAMED_SCARS_CONTEXT_KEY = "unnamed_scars"


class ConditionInstanceObserverSerializer(serializers.ModelSerializer):
    """
    Serializer for conditions as seen by other characters.

    Only shows visible conditions with observer-appropriate descriptions.
    """

    name = serializers.SerializerMethodField()
    # The current stage's own line where staff wrote one, else the condition's (#5563).
    description = serializers.CharField(source="observer_clause", read_only=True)
    icon = serializers.CharField(source="condition.icon", read_only=True)
    color_hex = serializers.CharField(source="condition.color_hex", read_only=True)
    category_name = serializers.CharField(source="condition.category.name", read_only=True)
    is_negative = serializers.BooleanField(source="condition.is_negative", read_only=True)

    # Stage info (visible to observers)
    stage_name = serializers.CharField(source="current_stage.name", read_only=True, allow_null=True)

    class Meta:
        model = ConditionInstance
        fields = [
            "id",
            "name",
            "description",
            "icon",
            "color_hex",
            "category_name",
            "is_negative",
            "stacks",
            "stage_name",
        ]
        read_only_fields = fields

    def get_name(self, obj: ConditionInstance) -> str:
        return condition_display_name(obj)

    def to_representation(self, instance: ConditionInstance) -> dict:
        """A Mage Scar reads its filled line, and an onlooker is not told its name (#5403)."""
        row = super().to_representation(instance)
        line = self.context.get(SCAR_LINES_CONTEXT_KEY, {}).get(instance.condition_id)
        if line is None:
            return row
        row["description"] = line
        if self.context.get(UNNAMED_SCARS_CONTEXT_KEY):
            _unname_scar_row(row)
        return row


# =============================================================================
# Summary Serializers (Aggregated Views)
# =============================================================================


class ConditionSummarySerializer(serializers.Serializer):
    """
    Summary of all conditions and their net effects on a character.

    Used for the character sheet conditions tab to show everything at once.
    """

    conditions = ConditionInstanceSerializer(many=True, read_only=True)
    total_conditions = serializers.IntegerField(read_only=True)
    negative_count = serializers.IntegerField(read_only=True)
    positive_count = serializers.IntegerField(read_only=True)

    # Net effects from all conditions
    blocked_capabilities = serializers.ListField(child=serializers.CharField(), read_only=True)
    capability_modifiers = serializers.DictField(child=serializers.IntegerField(), read_only=True)
    check_modifiers = serializers.DictField(child=serializers.IntegerField(), read_only=True)
    resistance_modifiers = serializers.DictField(child=serializers.IntegerField(), read_only=True)
    turn_order_modifier = serializers.IntegerField(read_only=True)
    aggro_priority = serializers.IntegerField(read_only=True)


# =============================================================================
# Treatment Candidate Discovery (schema-only envelope)
# =============================================================================


class TreatmentCandidateSerializer(serializers.Serializer):
    """One candidate treatment a helper may offer a target persona (#1486).

    Describes the shape returned by ``TreatmentCandidateViewSet.list`` so
    drf-spectacular emits a real response body instead of ``content?: never``.
    The view still returns the same hand-built dict; this serializer is
    schema metadata only.

    ``target_effect`` is a discriminated union: a ``ConditionInstance``
    serialization when ``target_effect_type == 'condition'``, or a
    ``PendingAlteration`` serialization when ``target_effect_type ==
    'alteration'``. Modeled as a ``DictField`` because the two target
    serializers live in different apps; ``target_effect_type`` is the
    discriminator the client switches on. A mending treatment is offered per wound
    (``target_effect_type == 'wound'``, #5436): ``wound`` is the wound and ``target_effect``
    its matching condition, or null.
    """

    treatment = TreatmentTemplateSerializer(read_only=True)
    target_effect_type = serializers.ChoiceField(
        choices=[
            (TARGET_EFFECT_CONDITION, TARGET_EFFECT_CONDITION),
            (TARGET_EFFECT_ALTERATION, TARGET_EFFECT_ALTERATION),
            (TARGET_EFFECT_WOUND, TARGET_EFFECT_WOUND),
        ]
    )
    target_effect = serializers.DictField(read_only=True, allow_null=True)
    wound = WoundSummarySerializer(read_only=True, allow_null=True)
    bond_thread = serializers.IntegerField(allow_null=True)
    scene_id = serializers.IntegerField()


@extend_schema_serializer(many=False)
class TreatmentCandidateResponseSerializer(serializers.Serializer):
    """Envelope returned by the treatments discovery endpoint (#1486).

    ``many=False`` overrides drf-spectacular's list-view heuristic: the
    endpoint lives on a ``list`` action, so the generator would otherwise
    wrap this single envelope object in an array. The runtime returns one
    ``{"candidates": [...], "scene_id": int}`` object, not an array of them.
    """

    candidates = TreatmentCandidateSerializer(many=True)
    scene_id = serializers.IntegerField()


class CompulsionActionCostSerializer(serializers.Serializer):
    """One action's cost under a compulsion (#4802). Schema-only."""

    action_key = serializers.CharField(help_text="A maneuver value, or technique_no_target.")
    label = serializers.CharField(
        allow_null=True, help_text="The action's display label; null when it has none."
    )
    check_card = CheckCardSerializer(
        help_text="The resist roll for this action, at the difficulty it needs.",
    )
    forbidden = serializers.BooleanField()


class ForcedBurnBandSerializer(serializers.Serializer):
    """One resist outcome and the share of her burn reach it forces into a cast (#5347)."""

    outcome_name = serializers.CharField()
    forced_burn_percent = serializers.IntegerField()


class CompulsionSerializer(serializers.Serializer):
    """The viewer's own compulsion and what going against it costs (#4802). Schema-only."""

    condition_name = serializers.CharField()
    wants_label = serializers.CharField()
    check_name = serializers.CharField()
    attack_target_name = serializers.CharField(
        allow_null=True,
        help_text="Who the compulsion would strike as things stand; null when nobody.",
    )
    against = CompulsionActionCostSerializer(many=True)
    wants = serializers.CharField(help_text="The CompulsionWant value: what it drives her to do.")
    forced_burn_bands = ForcedBurnBandSerializer(
        many=True,
        help_text="The resist outcomes that burn part of her reach into a cast; mildest first.",
    )
    resonance_name = serializers.CharField(
        allow_null=True,
        help_text="The resonance a resonance Compulsion presses; null for any other want.",
    )
    break_free_mode = serializers.CharField(
        help_text="The BreakFreeMode value; none means the condition cannot be shaken off.",
    )
    break_free_check_name = serializers.CharField(
        allow_null=True, help_text="The check Break Free rolls; null when it cannot be shaken off."
    )
    break_free_card = CheckCardSerializer(
        allow_null=True,
        help_text="The Break Free check as the bearer rolls it; null when it cannot be shaken off.",
    )


def serialize_compulsion_summary(summary: CompulsionSummary | None) -> dict[str, Any] | None:
    """The wire shape of a compulsion summary (``CompulsionSerializer``); None stays None."""
    if summary is None:
        return None
    return {
        "condition_name": summary.condition_name,
        "wants_label": summary.wants_label,
        "check_name": summary.check_name,
        "attack_target_name": summary.attack_target_name,
        "against": [
            {
                "action_key": c.action_key,
                "label": c.label,
                "check_card": asdict(c.check_card),
                "forbidden": c.forbidden,
            }
            for c in summary.against
        ],
        "wants": summary.wants,
        "forced_burn_bands": [
            {"outcome_name": b.outcome_name, "forced_burn_percent": b.forced_burn_percent}
            for b in summary.forced_burn_bands
        ],
        "resonance_name": summary.resonance_name,
        "break_free_mode": summary.break_free_mode,
        "break_free_check_name": summary.break_free_check_name,
        "break_free_card": (
            asdict(summary.break_free_card) if summary.break_free_card is not None else None
        ),
    }
