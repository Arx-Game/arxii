"""
API views for conditions system.

Provides read-only endpoints for:
- Lookup data (categories, damage types, capabilities, check types)
- Condition templates (browsing available conditions)
- Active conditions on characters (for character sheet)
- Condition summaries with aggregated effects
"""

from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.db.models import Prefetch, Q, QuerySet
from drf_spectacular.utils import OpenApiParameter, extend_schema
from evennia.objects.models import ObjectDB
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from flows.models.triggers import TriggerDefinition
from web.api.mixins import ActingPersonaMixin
from world.checks.exceptions import ModifierConfigError, log_missing_row
from world.conditions.consent import shown_nudges
from world.conditions.constants import TARGET_EFFECT_ALTERATION, TENTHS_PER_LEVEL
from world.conditions.filters import ObservedConditionFilter, OwnConditionFilter
from world.conditions.models import (
    CapabilityType,
    ConditionCapabilityEffect,
    ConditionCategory,
    ConditionCheckModifier,
    ConditionInstance,
    ConditionResistanceModifier,
    ConditionStage,
    ConditionTemplate,
    DamageType,
)
from world.conditions.serializers import (
    CALMABLE_CONTEXT_KEY,
    GEAR_SOURCE_CONTEXT_KEY,
    OWN_FEELINGS_CONTEXT_KEY,
    SCAR_LINES_CONTEXT_KEY,
    UNNAMED_SCARS_CONTEXT_KEY,
    CapabilityTypeSerializer,
    ConditionCategorySerializer,
    ConditionInstanceObserverSerializer,
    ConditionInstanceSerializer,
    ConditionTemplateDetailSerializer,
    ConditionTemplateSerializer,
    DamageTypeSerializer,
    TreatmentCandidateResponseSerializer,
    TreatmentTemplateSerializer,
)
from world.conditions.services import (
    can_perceive,
    capability_value_at_level,
    check_value_table,
    condition_penalty_percent,
    get_active_conditions,
    get_aggro_priority,
    get_treatment_candidates,
    get_turn_order_modifier,
    scaled_capability_effect_tenths,
    scaled_check_modifier,
    scaled_resistance_value,
)
from world.conditions.types import CapabilitySummary, EffectLookups
from world.magic.services.sight_reading import (
    scar_eye_lines,
    scars_the_eye_reads,
)
from world.vitals.serializers import WoundSummarySerializer

_NO_CHARACTER_FOUND_DETAIL = "No character found."

# =============================================================================
# Lookup Table ViewSets
# =============================================================================

if TYPE_CHECKING:
    from world.scenes.models import Persona


class ConditionCategoryViewSet(viewsets.ReadOnlyModelViewSet):
    """
    ViewSet for condition categories.

    Read-only endpoint for retrieving category definitions.
    """

    queryset = ConditionCategory.objects.all()
    serializer_class = ConditionCategorySerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None


class CapabilityTypeViewSet(viewsets.ReadOnlyModelViewSet):
    """
    ViewSet for capability types.

    Read-only endpoint for retrieving capability definitions.
    """

    queryset = CapabilityType.objects.all()
    serializer_class = CapabilityTypeSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None


class DamageTypeViewSet(viewsets.ReadOnlyModelViewSet):
    """
    ViewSet for damage types.

    Read-only endpoint for retrieving damage type definitions.
    """

    queryset = DamageType.objects.all()
    serializer_class = DamageTypeSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None


# =============================================================================
# Condition Template ViewSet
# =============================================================================


class ConditionTemplateViewSet(viewsets.ReadOnlyModelViewSet):
    """
    ViewSet for condition templates.

    Provides browsing of available condition definitions.
    Used for tooltips, condition browsers, and reference.
    """

    queryset = ConditionTemplate.objects.select_related("category").prefetch_related(
        Prefetch(
            "stages",
            queryset=ConditionStage.objects.all(),
            to_attr="cached_stages",
        ),
        # Backs ConditionTemplateSerializer.reactive_trigger_ids (#3417 task
        # 12) - this list endpoint is unpaginated, so every row serializes;
        # without the prefetch that's an N+1 across the whole template table.
        # A plain list: a row that two owners share goes to each of them (ADR-5789).
        "reactive_triggers",  # noqa: PREFETCH_STRING
    )
    permission_classes = [IsAuthenticated]
    pagination_class = None

    def get_serializer_class(self):
        """Use detail serializer for retrieve action."""
        if self.action == "retrieve":
            return ConditionTemplateDetailSerializer
        return ConditionTemplateSerializer

    @action(detail=False, methods=["get"])
    def by_category(self, request: Request) -> Response:
        """
        Get conditions grouped by category.

        Returns a dict mapping category slugs to lists of conditions.
        """
        categories = ConditionCategory.objects.prefetch_related(
            Prefetch(
                "conditions",
                # ConditionTemplateSerializer.reactive_trigger_ids needs this
                # prefetched too (#3417 task 12), same reasoning as the
                # queryset-level Prefetch above.
                queryset=ConditionTemplate.objects.prefetch_related(
                    # A plain list: a row that two owners share goes to each of them (ADR-5789).
                    "reactive_triggers"  # noqa: PREFETCH_STRING
                ),
                to_attr="cached_conditions",
            )
        ).order_by("display_order")

        result = {}
        for category in categories:
            conditions = category.cached_conditions
            result[category.name] = {
                "category": ConditionCategorySerializer(category).data,
                "conditions": ConditionTemplateSerializer(
                    conditions, many=True, context={"request": request}
                ).data,
            }

        return Response(result)

    @action(
        detail=True,
        methods=["patch"],
        permission_classes=[IsAuthenticated, IsAdminUser],
    )
    def set_reactive_triggers(self, request: Request, pk: str | None = None) -> Response:
        """Replace the set of TriggerDefinitions installed when this condition applies.

        Staff-only wiring endpoint for the flows authoring UI (#3417): body
        ``{"trigger_definition_ids": [int, ...]}`` becomes the new complete set
        (``.set()`` semantics, not additive).
        """
        template = self.get_object()
        ids = request.data.get("trigger_definition_ids")
        if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
            return Response(
                {"trigger_definition_ids": "Expected a list of integers."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        found = TriggerDefinition.objects.filter(pk__in=ids)
        if found.count() != len(set(ids)):
            return Response(
                {"trigger_definition_ids": "One or more trigger definitions do not exist."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        template.reactive_triggers.set(found)
        return Response({"trigger_definition_ids": sorted(set(ids))})


# =============================================================================
# Character Conditions ViewSet
# =============================================================================


def _build_effect_lookups(
    conditions: list[ConditionInstance],
) -> EffectLookups:
    """Build lookup tables for batch-querying condition effects."""
    condition_ids: list[int] = []
    stage_ids: list[int] = []
    instance_by_condition: dict[int, ConditionInstance] = {}
    instance_by_stage: dict[int, ConditionInstance] = {}
    for inst in conditions:
        condition_ids.append(inst.condition_id)
        instance_by_condition[inst.condition_id] = inst
        if inst.current_stage_id:
            stage_ids.append(inst.current_stage_id)
            instance_by_stage[inst.current_stage_id] = inst

    effect_filter = Q(condition_id__in=condition_ids)
    if stage_ids:
        effect_filter |= Q(stage_id__in=stage_ids)

    return EffectLookups(
        effect_filter=effect_filter,
        instance_by_condition=instance_by_condition,
        instance_by_stage=instance_by_stage,
    )


def _resolve_instance(
    effect: ConditionCapabilityEffect | ConditionCheckModifier | ConditionResistanceModifier,
    lookups: EffectLookups,
) -> ConditionInstance | None:
    """Resolve which ConditionInstance an effect row belongs to."""
    return lookups.instance_by_condition.get(effect.condition_id) or lookups.instance_by_stage.get(
        effect.stage_id
    )


def _aggregate_capability_effects(lookups: EffectLookups) -> CapabilitySummary:
    """Batch query capability effects and aggregate into additive values per capability."""
    summary = CapabilitySummary()
    points_unread: list[str] = []
    for effect in ConditionCapabilityEffect.objects.filter(lookups.effect_filter).select_related(
        "capability"
    ):
        inst = _resolve_instance(effect, lookups)
        if not inst:
            continue
        cap_name = effect.capability.name
        # The one scaling rule (severity or stage, never both) is shared with the oracle
        # (``get_capability_status``, #2708).
        summary.values[cap_name] = summary.values.get(cap_name, 0) + (
            scaled_capability_effect_tenths(effect, inst)
        )
    # Floor at 0, then read each total as check points
    # A page is not an action: a level the ladder has no row for is logged once and the
    # capability is left out of the answer, never shown as a number it does not have (#5350).
    points: dict[str, int] = {}
    for name, val in summary.values.items():
        try:
            points[name] = capability_value_at_level(Decimal(max(0, val)) / TENTHS_PER_LEVEL)
        except ModifierConfigError:
            if not points_unread:
                log_missing_row("the conditions summary", name)
            points_unread.append(name)
    summary.values = points
    return summary


def _aggregate_check_modifiers(lookups: EffectLookups) -> dict[str, int]:
    """Batch query check modifiers and aggregate by check type name."""
    result: dict[str, int] = {}
    value_table = check_value_table(lookups.instance_by_condition.values())
    for mod in (
        ConditionCheckModifier.objects.filter(lookups.effect_filter)
        .filter(Q(check_type__isnull=False) | Q(check_category__isnull=False))
        .select_related("check_type", "check_category")
    ):
        inst = _resolve_instance(mod, lookups)
        if not inst:
            continue
        # The same rule a roll reads (#5647).
        modifier_value, _vow_part = scaled_check_modifier(
            inst, mod, value_table, condition_penalty_percent(inst.target, inst.condition)
        )
        check_name = (
            f"{mod.check_category.name} (category)"
            if mod.check_category_id
            else mod.check_type.name
        )
        result[check_name] = result.get(check_name, 0) + modifier_value
    return {k: v for k, v in result.items() if v != 0}


def _aggregate_resistance_modifiers(lookups: EffectLookups) -> dict[str, int]:
    """Batch query resistance modifiers and aggregate by damage type name."""
    result: dict[str, int] = {}
    for mod in ConditionResistanceModifier.objects.filter(lookups.effect_filter).select_related(
        "damage_type"
    ):
        inst = _resolve_instance(mod, lookups)
        if not inst:
            continue
        # The same rule the damage seam reads (#4728).
        modifier_value = scaled_resistance_value(mod, inst)
        if mod.damage_type:
            dtype_name = mod.damage_type.name
            result[dtype_name] = result.get(dtype_name, 0) + modifier_value
    return {k: v for k, v in result.items() if v != 0}


def _own_feeling_context(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character the view resolved
) -> dict[str, Any]:
    """What her own list knows about feelings and Calm (#5614): a few reads for the whole list.

    The feelings she carries with her reason for each (``feelings_felt``), and the conditions
    Calm on herself would roll against (``calmable_on``). Only her own list is given these.
    """
    from actions.definitions.conditions import calmable_on  # noqa: PLC0415 - actions sit above
    from world.magic.services.moods import feelings_felt  # noqa: PLC0415 - magic sits above

    sheet = character.character_sheet
    felt = [] if sheet is None else feelings_felt(sheet)
    return {
        # A free feeling has no condition, so it has no row in this list.
        OWN_FEELINGS_CONTEXT_KEY: {
            feeling.instance_id: feeling for feeling in felt if feeling.instance_id is not None
        },
        CALMABLE_CONTEXT_KEY: set(calmable_on(character).values_list("pk", flat=True)),
    }


class CharacterConditionsViewSet(ActingPersonaMixin, viewsets.ViewSet):
    """
    ViewSet for managing a character's active conditions.

    Provides endpoints for:
    - list: Get character's active conditions
    - summary: Get conditions with all aggregated effects
    - observed: Get conditions visible to observers

    Operates on the character this tab plays (``acting_persona``).
    Conditions are applied via game logic, not directly through this API.
    """

    permission_classes = [IsAuthenticated]

    def list(self, request: Request) -> Response:
        """
        Get character's active conditions.

        Returns the conditions on the character that they know of (``is_aware``),
        sorted by display priority.
        """
        persona = self.acting_persona
        if persona is None:
            return Response(
                {"detail": _NO_CHARACTER_FOUND_DETAIL},
                status=status.HTTP_404_NOT_FOUND,
            )
        character = persona.character_sheet.character

        # ``awaiting_consent=true`` lists the nudges held for her answer, which the plain
        # list hides because a held nudge is suppressed (#5347).
        filterset = OwnConditionFilter(
            request.query_params, queryset=ConditionInstance.objects.none()
        )
        if not filterset.form.is_valid():
            return Response(filterset.form.errors, status=status.HTTP_400_BAD_REQUEST)
        filterset.queryset = get_active_conditions(
            character,
            include_suppressed=filterset.form.cleaned_data.get("awaiting_consent") is True,
        ).filter(is_aware=True)
        conditions = filterset.qs.order_by(
            "-condition__display_priority",
            "condition__category__display_order",
            "condition__name",
        )
        if filterset.form.cleaned_data.get("awaiting_consent") is True:
            conditions = shown_nudges(character, conditions)

        return Response(
            ConditionInstanceSerializer(
                conditions,
                many=True,
                context={GEAR_SOURCE_CONTEXT_KEY: True, **_own_feeling_context(character)},
            ).data
        )

    @action(detail=False, methods=["get"])
    def summary(self, request: Request) -> Response:
        """
        Get conditions summary with all aggregated effects.

        Returns conditions plus net modifiers for capabilities, checks,
        resistances, turn order, and aggro. This is the primary endpoint
        for the character sheet conditions tab.
        """
        persona = self.acting_persona
        if persona is None:
            return Response(
                {"detail": _NO_CHARACTER_FOUND_DETAIL},
                status=status.HTTP_404_NOT_FOUND,
            )
        character = persona.character_sheet.character

        conditions = list(
            get_active_conditions(character)
            .filter(is_aware=True)
            .order_by(
                "-condition__display_priority",
                "condition__category__display_order",
                "condition__name",
            )
        )

        negative_count = sum(1 for c in conditions if c.condition.is_negative)
        positive_count = len(conditions) - negative_count

        # Batch-query all effects in 3 queries instead of N per type
        lookups = _build_effect_lookups(conditions)
        cap_summary = _aggregate_capability_effects(lookups)
        check_modifiers = _aggregate_check_modifiers(lookups)
        resistance_modifiers = _aggregate_resistance_modifiers(lookups)

        turn_order_mod = get_turn_order_modifier(character.sheet_data)
        aggro = get_aggro_priority(character.sheet_data)

        return Response(
            {
                "conditions": ConditionInstanceSerializer(
                    conditions, many=True, context={GEAR_SOURCE_CONTEXT_KEY: True}
                ).data,
                "total_conditions": len(conditions),
                "negative_count": negative_count,
                "positive_count": positive_count,
                "capability_values": cap_summary.values,
                "check_modifiers": check_modifiers,
                "resistance_modifiers": resistance_modifiers,
                "turn_order_modifier": turn_order_mod,
                "aggro_priority": aggro,
            }
        )

    def _observed_target(self, target_id: Any, persona_id: Any) -> ObjectDB | None:
        """The character ``observed`` asks about, by their own number or else by a face."""
        from actions.target_resolution import resolve_persona_pk_to_character  # noqa: PLC0415

        if not target_id:
            return resolve_persona_pk_to_character(int(persona_id))
        try:
            # A pk ``get`` is answered by the identity map when the row is loaded.
            return ObjectDB.objects.get(pk=target_id)
        except ObjectDB.DoesNotExist:
            return None

    @action(detail=False, methods=["get"])
    def observed(self, request: Request) -> Response:
        """
        Get conditions visible to observers.

        Used when viewing another character's visible conditions. Only returns conditions
        with is_visible_to_others=True. Answers the character's own player, staff, and the
        viewer's character (``X-Character-ID``) who can perceive the character in the same
        room; anyone else reads "Target not found.". A Mage Scar is listed only where the
        viewer's eye reads it (#5403), as its filled line, and only the character's player
        and staff are told its name. A player observing their own character is not shown
        a condition the character does not know of.

        Query params:
            target_id: ID of the character being observed (via filterset)
            target_persona_id: the face being observed. A character showing a face other than
                their primary one is reached by it, not by their own number (#5403).
        """
        filterset = ObservedConditionFilter(
            request.query_params, queryset=ConditionInstance.objects.all()
        )
        if not filterset.form.is_valid():
            return Response(filterset.form.errors, status=status.HTTP_400_BAD_REQUEST)

        target_id = filterset.form.cleaned_data.get("target_id")
        persona_id = filterset.form.cleaned_data.get("target_persona_id")
        if not target_id and not persona_id:
            return Response(
                {"detail": "target_id query parameter required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        viewer_persona = self.acting_persona
        viewer = None if viewer_persona is None else viewer_persona.character_sheet.character
        target = self._observed_target(target_id, persona_id)
        owned = target is not None and target.pk in {
            character.pk for character in request.user.get_available_characters()
        }
        sees_all = owned or request.user.is_staff
        if target is None or not (
            sees_all or (_names(viewer, target_id, persona_id) and _in_view(viewer, target))
        ):
            return Response(
                {"detail": "Target not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        # Only show visible conditions
        conditions = (
            get_active_conditions(target)
            .filter(condition__is_visible_to_others=True)
            .order_by(
                "-condition__display_priority",
                "condition__category__display_order",
                "condition__name",
            )
        )
        if owned:
            conditions = conditions.filter(is_aware=True)
        shown = list(conditions)
        if not sees_all:
            shown, _lines = scars_the_eye_reads(
                shown, viewer_sheet=viewer.character_sheet, target=target
            )

        sheet = target.character_sheet
        context = {
            SCAR_LINES_CONTEXT_KEY: scar_eye_lines(sheet) if sheet is not None else {},
            UNNAMED_SCARS_CONTEXT_KEY: not sees_all,
        }
        return Response(ConditionInstanceObserverSerializer(shown, many=True, context=context).data)


def _names(viewer: ObjectDB | None, target_id: object, persona_id: object) -> bool:  # noqa: OBJECTDB_PARAM
    """Whether the number ``viewer`` sent reaches anybody for them (#5403)."""
    from actions.target_resolution import character_for_web_ref  # noqa: PLC0415

    if viewer is None:
        return False
    if target_id:
        return character_for_web_ref(viewer, object_id=int(target_id)) is not None
    return character_for_web_ref(viewer, persona_id=int(persona_id)) is not None


def _in_view(viewer: ObjectDB | None, target: ObjectDB) -> bool:  # noqa: OBJECTDB_PARAM
    """Whether ``viewer`` stands in the target's room and can perceive them."""
    if viewer is None or target.location is None:
        return False
    return can_perceive(viewer, target)


# =============================================================================
# Condition Instance Retrieve ViewSet (single instance by pk)
# =============================================================================


class ConditionInstanceViewSet(mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """
    Read-only retrieve of a single ConditionInstance by pk.

    Used by the combat outcome-effect deep link (#551) to open a
    condition-detail modal keyed by a ``ConditionInstance`` pk.

    Scoping mirrors ``CharacterConditionsViewSet``: a requester may only
    see condition instances whose target is one of the characters they
    actively play (``request.user.get_available_characters()``) and that the
    character knows of (``is_aware``). Any other instance is excluded from the
    queryset, so retrieving it yields 404 (queryset-scoped, like the list view).
    """

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    serializer_class = ConditionInstanceSerializer
    permission_classes = [IsAuthenticated]

    def get_serializer_context(self) -> dict[str, object]:
        """The queryset holds only the requester's own characters' conditions, so a worn
        item's name may show as the source (#5074)."""
        return {**super().get_serializer_context(), GEAR_SOURCE_CONTEXT_KEY: True}

    def get_queryset(self) -> QuerySet[ConditionInstance]:
        """Scope to known instances on characters the requester actively plays."""
        owned_character_ids = [
            character.id for character in self.request.user.get_available_characters()
        ]
        return ConditionInstance.objects.filter(
            target_id__in=owned_character_ids, is_aware=True
        ).select_related(
            "condition",
            "condition__category",
            "current_stage",
            "source_item__template",
        )


# =============================================================================
# Treatment Candidate Discovery ViewSet
# =============================================================================


def _bearer_of(
    view: "TreatmentCandidateViewSet",
    character: ObjectDB,  # noqa: OBJECTDB_PARAM
    face: "Persona",
    *,
    here: bool,
) -> dict[str, object]:
    """Who a scar in the offers names: its bearer as ``character`` may know them (#5403).

    The figure here is named by the face it wears. A face not worn now is somebody
    elsewhere, named by that face alone.
    """
    from actions.target_resolution import web_ids_of  # noqa: PLC0415
    from world.scenes.persona_display import sheet_id_for_viewer  # noqa: PLC0415

    if here:
        bearer_id, _ = web_ids_of(character, face.character_sheet.character)
        return {"character_id": bearer_id}
    bearer_id = sheet_id_for_viewer(view, sheet_id=face.character_sheet_id, face=face)
    return {"character_id": bearer_id, "character_name": face.name}


class TreatmentCandidateViewSet(ActingPersonaMixin, viewsets.ViewSet):
    """Read-only discovery endpoint: treatments a character may offer a target.

    Mirrors the telnet ``treat`` command's listing path: resolves the helper
    as the tab's acting character, resolves the active scene at the
    helper's location, and delegates the candidate enumeration to
    ``get_treatment_candidates`` (the same service function the command uses).
    The consent gate handles authorization; anyone present in a scene may
    attempt to treat anyone else.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        parameters=[
            OpenApiParameter(
                "target_persona_id",
                int,
                OpenApiParameter.QUERY,
                required=True,
                description="Persona id of the character the helper wants to treat.",
            ),
        ],
        responses={200: TreatmentCandidateResponseSerializer},
    )
    def list(self, request: Request) -> Response:
        """Return treatments the helper may attempt on the target persona."""
        # Request-scoped ID validation (required param + existence), not
        # model-field filtering — a FilterSet is the wrong tool here.
        target_persona_id = request.query_params.get("target_persona_id")  # noqa: USE_FILTERSET
        if not target_persona_id:
            return Response(
                {"detail": "target_persona_id is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        persona = self.acting_persona
        if persona is None:
            return Response(
                {"detail": _NO_CHARACTER_FOUND_DETAIL},
                status=status.HTTP_404_NOT_FOUND,
            )
        character = persona.character_sheet.character

        from world.scenes.known_faces import contact_face  # noqa: PLC0415

        target_persona = contact_face(target_persona_id)
        if target_persona is None:
            return Response(
                {"detail": "Target persona not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        helper_sheet = character.character_sheet
        if helper_sheet is None:
            return Response(
                {"detail": "No character sheet found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

        scene = get_active_scene(character.location)
        if scene is None:
            return Response(
                {"detail": "You are not in an active scene."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        from world.scenes.name_search import face_reaches  # noqa: PLC0415

        # A face not worn now is answered as somebody who is elsewhere is (#5403).
        here = face_reaches(character, target_persona)
        candidates = get_treatment_candidates(
            helper_sheet, target_persona.character_sheet, scene, patient_here=here
        )

        from world.magic.serializers import (  # noqa: PLC0415
            PendingAlterationSerializer,
        )

        # A scar names its bearer: only a viewer cleared for the face reads their sheet (#5403).
        bearer = _bearer_of(self, character, target_persona, here=here)

        serialized: list[dict[str, object]] = []
        for candidate in candidates:
            target_effect_type = candidate["target_effect_type"]
            wound = candidate["wound"]
            if candidate["target_effect"] is None:
                target_effect = None
            elif isinstance(candidate["target_effect"], ConditionInstance):
                target_effect = ConditionInstanceSerializer(
                    candidate["target_effect"], many=False
                ).data
            elif target_effect_type == TARGET_EFFECT_ALTERATION:
                target_effect = {
                    **PendingAlterationSerializer(candidate["target_effect"], many=False).data,
                    **bearer,
                }
            else:  # pragma: no cover - defensive; service only emits the two
                target_effect = None

            bond_thread = candidate["bond_thread"]
            serialized.append(
                {
                    "treatment": TreatmentTemplateSerializer(candidate["treatment"]).data,
                    "target_effect_type": target_effect_type,
                    "target_effect": target_effect,
                    "wound": WoundSummarySerializer(wound).data if wound is not None else None,
                    "bond_thread": bond_thread.id if bond_thread else None,
                    "scene_id": scene.id,
                }
            )

        return Response({"candidates": serialized, "scene_id": scene.id})
