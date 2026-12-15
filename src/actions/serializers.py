"""Serializers for the actions API.

Wire shape for PlayerAction:
{
    "backend": "challenge" | "combat" | "registry" | "world_interaction",
    "display_name": "Slash with Burning Sword",
    "description": "...",
    "check_card": {...} | null,
    "prerequisite_met": true,
    "prerequisite_reasons": [],
    "check_type": {"id": 1, "name": "Melee"},
    "action_template": {"id": 3, "name": "Basic Strike"} | null,
    "ref": {
        "backend": "challenge",
        "challenge_instance_id": 7,
        "approach_id": 4,
        "technique_id": null,
        "registry_key": null
    }
}

A WORLD_INTERACTION ref (bare-object affordance, #2503) carries
``application_id``/``target_object_id`` instead of ``challenge_instance_id``/
``approach_id``: ``{"backend": "world_interaction", "application_id": 12,
"target_object_id": 88}``.
"""

from __future__ import annotations

from typing import Any

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from actions.constants import ActionBackend, ActionCategory, PersonaMenuGroupKey
from actions.errors import ActionDispatchError
from actions.result_extraction import extract_dispatch_message_data
from actions.target_resolution import LABELS_KWARG, clean_labels
from actions.types import ActionRef, ActionResult, DispatchResult, PersonaMenu, PlayerAction
from world.checks.serializers import CheckCardSerializer
from world.magic.constants import LossRisk, PlaceStage
from world.magic.serializers_substance import SurroundingsLineSerializer


class CheckTypeMinimalSerializer(serializers.Serializer):
    """Minimal read-only representation of a CheckType model instance."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)


class ActionTemplateMinimalSerializer(serializers.Serializer):
    """Minimal read-only representation of an ActionTemplate model instance."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    default_delivery = serializers.CharField(read_only=True)


class ActionRefSerializer(serializers.Serializer):
    """Serializer for ActionRef frozen dataclass — the round-trippable dispatch reference.

    Uses a plain Serializer (not DataclassSerializer) to avoid drf_spectacular's
    get_type_hints() introspection, which cannot resolve TYPE_CHECKING-only imports
    (CheckType, ActionTemplate, ChallengeResolutionResult) in actions/types.py and
    crashes with NameError during schema generation.
    """

    backend = serializers.CharField(read_only=True)
    challenge_instance_id = serializers.IntegerField(allow_null=True, required=False)
    approach_id = serializers.IntegerField(allow_null=True, required=False)
    technique_id = serializers.IntegerField(allow_null=True, required=False)
    registry_key = serializers.CharField(allow_null=True, required=False)
    clash_id = serializers.IntegerField(allow_null=True, required=False)
    clash_action_slot = serializers.CharField(allow_null=True, required=False)
    action_slot = serializers.CharField(allow_null=True, required=False)
    position_id = serializers.IntegerField(allow_null=True, required=False)
    blueprint_id = serializers.IntegerField(allow_null=True, required=False)
    feature_id = serializers.IntegerField(allow_null=True, required=False)
    application_id = serializers.IntegerField(allow_null=True, required=False)
    target_object_id = serializers.IntegerField(allow_null=True, required=False)
    target_persona_id = serializers.IntegerField(allow_null=True, required=False)


class SoulfrayWarningSerializer(serializers.Serializer):
    """Minimal read-only representation of a SoulfrayWarning dataclass."""

    stage_name = serializers.CharField(read_only=True)
    stage_description = serializers.CharField(read_only=True)
    has_death_risk = serializers.BooleanField(read_only=True)
    anima_shortfall = serializers.IntegerField(read_only=True)
    shortfall_line = serializers.CharField(read_only=True)
    loss_risk = serializers.ChoiceField(choices=LossRisk.choices, read_only=True, allow_null=True)
    loss_risk_line = serializers.CharField(read_only=True)


class FuryTierOptionSerializer(serializers.Serializer):
    """Read-only representation of one selectable FuryTier (#1543)."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    depth = serializers.IntegerField(read_only=True)
    control_surrendered = serializers.IntegerField(read_only=True)
    is_berserk = serializers.BooleanField(read_only=True)
    full_intensity = serializers.IntegerField(read_only=True)


class FuryResonanceTierIntensitySerializer(serializers.Serializer):
    """Read-only full-share intensity of one Fury tier at one resonance's strength (#4738)."""

    tier_id = serializers.IntegerField(read_only=True)
    full_intensity = serializers.IntegerField(read_only=True)


class FuryResonanceOptionSerializer(serializers.Serializer):
    """Read-only representation of one resonance a character can give in to (#5124)."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    strength_name = serializers.CharField(read_only=True)
    control_check_name = serializers.CharField(read_only=True)
    provocation_cap = serializers.IntegerField(read_only=True)
    tier_full_intensities = FuryResonanceTierIntensitySerializer(many=True, read_only=True)
    weakest_strength_name = serializers.CharField(read_only=True)
    weakest_depth_name = serializers.CharField(read_only=True)


class CastResonanceOptionSerializer(serializers.Serializer):
    """One resonance a cast may be worked in, with its colour and its kindled strength word."""

    # Lives here, beside the Fury option, because ``world.magic.serializers`` imports this
    # module. The picker sends ``resonance_id`` back as ``preferred_resonance_id``. Only the
    # strength word staff wrote is sent, never the number behind it.

    resonance_id = serializers.IntegerField(source="resonance.pk", read_only=True)
    name = serializers.CharField(source="resonance.name", read_only=True)
    color_hex = serializers.CharField(source="resonance.color_hex", read_only=True)
    is_default = serializers.BooleanField(read_only=True)
    kindled_strength = serializers.CharField(
        source="kindled_strength.name", allow_null=True, default=None, read_only=True
    )
    reasons = serializers.ListField(child=serializers.CharField(), read_only=True)
    stronger = serializers.BooleanField(read_only=True)
    adds_corruption = serializers.BooleanField(read_only=True)
    # The lines about a place that tests this resonance's affinity here (#3771). The card's
    # own surroundings lines carry the default entry's, so a picker swaps them.
    place_hints = serializers.ListField(child=serializers.CharField(), read_only=True)
    place_hint_stage = serializers.ChoiceField(
        choices=PlaceStage.choices, allow_null=True, read_only=True
    )


class AvailableEnhancementSerializer(serializers.Serializer):
    """Read-only serializer for AvailableEnhancement (technique enhancement option)."""

    technique_id = serializers.IntegerField(source="technique.id", read_only=True)
    technique_name = serializers.CharField(source="technique.name", read_only=True)
    effective_cost = serializers.IntegerField(read_only=True)
    soulfray_warning = SoulfrayWarningSerializer(allow_null=True, read_only=True)


class TargetFiltersSerializer(serializers.Serializer):
    """Read-only serializer for TargetFilters — boolean filter flags."""

    in_same_scene = serializers.BooleanField(read_only=True)
    exclude_self = serializers.BooleanField(read_only=True)
    must_be_conscious = serializers.BooleanField(read_only=True)


class TargetSpecSerializer(serializers.Serializer):
    """Read-only serializer for TargetSpec — entity kind + cardinality + filters."""

    kind = serializers.CharField(read_only=True)
    cardinality = serializers.CharField(read_only=True)
    filters = TargetFiltersSerializer(read_only=True)


class VolatileObjectOptionSerializer(serializers.Serializer):
    """One volatile object a cast can be aimed at: its id and name, and the spot it is at (#4154).

    The picker sends ``object_id`` back as ``volatile_object_target_id``, or, when it is
    null, ``persona_id`` as ``volatile_object_target_persona_id`` (#5403).
    """

    object_id = serializers.IntegerField(read_only=True, allow_null=True)
    persona_id = serializers.IntegerField(read_only=True, allow_null=True)
    object_name = serializers.CharField(read_only=True)
    position_id = serializers.IntegerField(read_only=True)
    position_name = serializers.CharField(read_only=True)


class CastPreviewSerializer(serializers.Serializer):
    """Read-only serializer for CastPreview: what a cast would run at right now (#4799)."""

    intensity = serializers.IntegerField(read_only=True)
    control = serializers.IntegerField(read_only=True)
    effective_anima_cost = serializers.IntegerField(read_only=True)
    surroundings = SurroundingsLineSerializer(many=True, read_only=True)
    soulfray_warning = SoulfrayWarningSerializer(read_only=True, allow_null=True)


class PlayerActionSerializer(serializers.Serializer):
    """Read-only serializer for PlayerAction — the homogeneous availability descriptor.

    Does NOT use DataclassSerializer because PlayerAction contains Django model
    instances (check_type, action_template) that DataclassSerializer cannot render.
    Uses explicit field definitions with SerializerMethodField for the model instances.
    """

    backend = serializers.CharField(read_only=True)
    display_name = serializers.CharField(read_only=True)
    description = serializers.CharField(read_only=True)
    check_card = CheckCardSerializer(allow_null=True, read_only=True)
    prerequisite_met = serializers.BooleanField(read_only=True)
    prerequisite_reasons = serializers.ListField(child=serializers.CharField(), read_only=True)
    check_type = serializers.SerializerMethodField()
    action_template = serializers.SerializerMethodField()
    ref = ActionRefSerializer(read_only=True)
    target_spec = TargetSpecSerializer(read_only=True, allow_null=True)
    enhancements = AvailableEnhancementSerializer(many=True, read_only=True)
    action_category = serializers.ChoiceField(
        choices=ActionCategory.choices, read_only=True, allow_null=True
    )
    reach = serializers.CharField(read_only=True, allow_null=True)
    protective_flavor = serializers.CharField(read_only=True, allow_null=True)
    reactive_anima_cost = serializers.IntegerField(read_only=True, allow_null=True)
    position_target_shape = serializers.CharField(read_only=True)
    is_movement = serializers.BooleanField(read_only=True)
    soulfray_warning = SoulfrayWarningSerializer(read_only=True, allow_null=True)
    available_fury_tiers = FuryTierOptionSerializer(many=True, read_only=True)
    eligible_fury_resonances = FuryResonanceOptionSerializer(many=True, read_only=True)
    cast_resonance_options = CastResonanceOptionSerializer(many=True, read_only=True)
    cast_preview = CastPreviewSerializer(read_only=True, allow_null=True)
    volatile_object_options = VolatileObjectOptionSerializer(many=True, read_only=True)
    target_object_id = serializers.IntegerField(read_only=True, allow_null=True)
    target_persona_id = serializers.IntegerField(read_only=True, allow_null=True)
    is_ultimate = serializers.BooleanField(read_only=True)
    enchants_strike = serializers.BooleanField(read_only=True)
    enchant_damage_types = serializers.ListField(child=serializers.CharField(), read_only=True)
    mends = serializers.BooleanField(read_only=True)

    @extend_schema_field(CheckTypeMinimalSerializer)
    def get_check_type(self, obj: PlayerAction) -> dict[str, object] | None:
        """Return minimal check_type representation (id + name), or None for clash contributions."""
        if obj.check_type is None:
            return None
        return CheckTypeMinimalSerializer(obj.check_type).data

    @extend_schema_field(ActionTemplateMinimalSerializer)
    def get_action_template(self, obj: PlayerAction) -> dict[str, object] | None:
        """Return minimal action_template representation, or None."""
        if obj.action_template is None:
            return None
        return ActionTemplateMinimalSerializer(obj.action_template).data


class PersonaMenuConditionSerializer(serializers.Serializer):
    """One condition a Rally may name, as an observer sees it (#3771)."""

    # The condition template id the ``rally`` action takes as ``condition_id``.
    id = serializers.IntegerField()
    name = serializers.CharField()
    stage_name = serializers.CharField(allow_null=True)


class PersonaMenuItemSerializer(serializers.Serializer):
    key = serializers.CharField()
    label = serializers.CharField()
    group = serializers.ChoiceField(choices=PersonaMenuGroupKey.choices)
    available = serializers.BooleanField()
    reason = serializers.CharField(allow_blank=True)
    # Filled on the ``rally`` item only (#3771); empty there when it is the combat Rally.
    conditions = PersonaMenuConditionSerializer(many=True)


class PersonaMenuGroupSerializer(serializers.Serializer):
    key = serializers.ChoiceField(choices=PersonaMenuGroupKey.choices)
    empty_state = serializers.CharField(allow_blank=True)


class PersonHereSerializer(serializers.Serializer):
    """One person the character can see here, by the face worn: the scene picker's row."""

    persona_id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)


class PersonaMenuSerializer(serializers.Serializer):
    """The persona menu for one viewer and one target persona (#4030)."""

    persona_id = serializers.IntegerField(source="persona.pk")
    # The face's own prose for its card (#4033): a mask's description, empty for the true face
    # and for a mask whose player wrote none. The card shows the mask to everyone, including a
    # viewer who has seen through it; only ``look`` returns to the real description then.
    description = serializers.SerializerMethodField()
    is_self = serializers.BooleanField()
    scene_id = serializers.SerializerMethodField()
    viewer_persona_id = serializers.SerializerMethodField()
    notice = serializers.CharField(allow_blank=True)
    items = PersonaMenuItemSerializer(many=True)
    groups = PersonaMenuGroupSerializer(many=True)
    scene_actions = PlayerActionSerializer(many=True)
    anima_ritual_available = serializers.BooleanField()

    def get_description(self, obj: PersonaMenu) -> str:
        from world.scenes.persona_display import mask_description  # noqa: PLC0415

        return mask_description(obj.persona)

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_scene_id(self, obj: PersonaMenu) -> int | None:
        return obj.scene.pk if obj.scene is not None else None

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_viewer_persona_id(self, obj: PersonaMenu) -> int | None:
        return obj.viewer_persona.pk if obj.viewer_persona is not None else None


# ---------------------------------------------------------------------------
# Dispatch serializers
# ---------------------------------------------------------------------------


class _DispatchRefSerializer(serializers.Serializer):
    """Input-side ref serializer for DispatchActionSerializer.

    Plain Serializer (not DataclassSerializer) — same drf_spectacular reason as
    ActionRefSerializer above. All fields writable (no read_only) so DRF accepts
    them from request.data.
    """

    backend = serializers.CharField()
    challenge_instance_id = serializers.IntegerField(allow_null=True, required=False, default=None)
    approach_id = serializers.IntegerField(allow_null=True, required=False, default=None)
    technique_id = serializers.IntegerField(allow_null=True, required=False, default=None)
    registry_key = serializers.CharField(allow_null=True, required=False, default=None)
    clash_id = serializers.IntegerField(allow_null=True, required=False, default=None)
    clash_action_slot = serializers.CharField(allow_null=True, required=False, default=None)
    action_slot = serializers.CharField(allow_null=True, required=False, default=None)
    position_id = serializers.IntegerField(allow_null=True, required=False, default=None)
    blueprint_id = serializers.IntegerField(allow_null=True, required=False, default=None)
    feature_id = serializers.IntegerField(allow_null=True, required=False, default=None)
    application_id = serializers.IntegerField(allow_null=True, required=False, default=None)
    target_object_id = serializers.IntegerField(allow_null=True, required=False, default=None)
    target_persona_id = serializers.IntegerField(allow_null=True, required=False, default=None)


class DispatchActionSerializer(serializers.Serializer):
    """Input serializer for POST dispatch endpoint.

    Accepts ``{"ref": {...}, "kwargs": {...}}`` and constructs a validated
    ``ActionRef`` instance.  ``ActionRef.__post_init__`` enforces backend↔required-id
    constraints (raises ``ValueError``); we catch that and re-raise as a
    ``ValidationError`` carrying the safe ``ActionDispatchError`` user_message.

    Validation lives ENTIRELY here — the view calls ``is_valid(raise_exception=True)``
    and reads ``validated_data["ref"]`` and ``validated_data["kwargs"]``.
    """

    ref = _DispatchRefSerializer()
    kwargs = serializers.DictField(required=False, default=dict)

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        """Construct ActionRef from validated primitive fields; catch ValueError → 400."""
        ref_data: dict[str, Any] = data["ref"]
        try:
            backend_value = ref_data["backend"]
            backend = ActionBackend(backend_value)
        except (ValueError, KeyError):
            raise serializers.ValidationError(
                {
                    "ref": {
                        "backend": ActionDispatchError(
                            ActionDispatchError.UNKNOWN_ACTION_REF
                        ).user_message
                    }
                }
            ) from None

        try:
            action_ref = ActionRef(
                backend=backend,
                challenge_instance_id=ref_data.get("challenge_instance_id"),
                approach_id=ref_data.get("approach_id"),
                technique_id=ref_data.get("technique_id"),
                registry_key=ref_data.get("registry_key"),
                clash_id=ref_data.get("clash_id"),
                clash_action_slot=ref_data.get("clash_action_slot"),
                action_slot=ref_data.get("action_slot"),
                position_id=ref_data.get("position_id"),
                blueprint_id=ref_data.get("blueprint_id"),
                feature_id=ref_data.get("feature_id"),
                application_id=ref_data.get("application_id"),
                target_object_id=ref_data.get("target_object_id"),
                target_persona_id=ref_data.get("target_persona_id"),
            )
        except ValueError:
            raise serializers.ValidationError(
                {"ref": ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF).user_message}
            ) from None

        kwargs = dict(data.get("kwargs") or {})
        if LABELS_KWARG in kwargs:
            kwargs[LABELS_KWARG] = clean_labels(kwargs[LABELS_KWARG])
        return {"ref": action_ref, "kwargs": kwargs}


class DispatchResultSerializer(serializers.Serializer):
    """Output serializer for POST dispatch endpoint.

    Produces a clean minimal shape: ``{backend, deferred, message, data, success}``.
    ``detail`` (``ChallengeResolutionResult | ActionResult | None``) is NOT
    deep-serialized to avoid leaking internal model structure.  Instead:
    - ``message`` carries a short human string extracted from ``detail``
      (``detail.challenge_name`` for challenge, ``detail.message`` for action result).
    - ``data`` is a nullable minimal jsonable dict with just a few identifying fields
      (challenge_instance_id, resolution_type for challenge; action-specific keys for others).
    - ``success`` is ``instance.detail.success`` when ``detail`` is an ``ActionResult``
      (the REGISTRY backend's result type); ``None`` for a deferred dispatch, a
      ``ChallengeResolutionResult`` (no boolean success notion — see ``resolution_type``),
      or no detail at all. The view always returns HTTP 200 for a business-rule
      rejection (``ActionDispatchError`` is the only 400 path) — ``success`` is the wire
      signal callers must check to distinguish an honest failure from a real success.
    - When deferred, message is a static "Action declared for round resolution." string.

    All new serializers here are plain ``Serializer`` (not DataclassSerializer) —
    no drf_spectacular ``get_type_hints()`` landmine.
    """

    backend = serializers.CharField(read_only=True)
    deferred = serializers.BooleanField(read_only=True)
    message = serializers.CharField(read_only=True, allow_null=True)
    data = serializers.DictField(read_only=True, allow_null=True)
    success = serializers.BooleanField(read_only=True, allow_null=True)

    def to_representation(self, instance: DispatchResult) -> dict[str, Any]:
        """Extract minimal wire representation from a DispatchResult dataclass."""
        backend_value = instance.backend.value

        if instance.deferred:
            return {
                "backend": backend_value,
                "deferred": True,
                "message": "Action declared for round resolution.",
                "data": None,
                "success": None,
            }

        message, data = extract_dispatch_message_data(instance.detail)
        success = instance.detail.success if isinstance(instance.detail, ActionResult) else None

        return {
            "backend": backend_value,
            "deferred": False,
            "message": message,
            "data": data,
            "success": success,
        }
