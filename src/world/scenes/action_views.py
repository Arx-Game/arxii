"""ViewSets for scene action requests."""

from __future__ import annotations

from http import HTTPMethod
from typing import TYPE_CHECKING, Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Exists, OuterRef, Q, QuerySet
from django.shortcuts import get_object_or_404
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from actions.base import dead_gate_reason
from actions.constants import CANNOT_SEE_THEM_MESSAGE
from actions.definitions.cast import CastTechniqueAction
from actions.errors import TARGET_MISSING_MESSAGE
from actions.registry import get_action
from actions.target_resolution import persona_answers_for
from actions.types import TargetType
from web.api.mixins import ActingPersonaMixin
from world.conditions.constants import (
    TARGET_EFFECT_ALTERATION,
    TARGET_EFFECT_CONDITION,
    TARGET_EFFECT_WOUND,
)
from world.conditions.exceptions import TreatmentError
from world.magic.exceptions import MagicError
from world.magic.serializers_substance import ConjureOfferSerializer
from world.magic.types.pull import CastPullDeclaration
from world.scenes.action_constants import ActionRequestStatus, BoonSumTier
from world.scenes.action_filters import SceneActionRequestFilter, SceneActionTargetFilter
from world.scenes.action_models import SceneActionRequest, SceneActionTarget
from world.scenes.action_serializers import (
    BoonOptionsSerializer,
    CastableTechniqueSerializer,
    ConsentResponseSerializer,
    EnhancedSceneActionResultSerializer,
    SceneActionRequestCreateSerializer,
    SceneActionRequestSerializer,
    SceneActionTargetSerializer,
    TechniqueCastCreateSerializer,
)
from world.scenes.action_services import (
    create_action_request,
    request_refusal_text,
    respond_to_action_request,
    respond_to_action_target,
)
from world.scenes.cast_services import request_technique_cast
from world.scenes.constants import InteractionVisibility, ScenePrivacyMode
from world.scenes.interaction_permissions import get_account_personas
from world.scenes.models import Interaction, Persona, PoseSubmission, Scene
from world.scenes.place_models import InteractionReceiver
from world.scenes.services import active_persona_for_sheet

if TYPE_CHECKING:
    from world.magic.models import Technique
    from world.quirks.types import CheckContext
    from world.scenes.boon_services import BoonAsk
    from world.scenes.types import CastResult, EnhancedSceneActionResult
    from world.worship.types import InvocationChoice

# Repeated API error detail strings. Centralized to avoid the duplicated-literal
# SonarCloud smell (python:S1192).
_NO_PERSONAS_DETAIL = "No personas found for your account."
_INITIATOR_NOT_FOUND_DETAIL = "Initiator persona not found for your account."

# Action key for the treat-condition consent flow (matches TreatConditionAction.key).
TREAT_CONDITION_KEY = "treat_condition"

# Action key for the technique-driven combat entrance path (matches EntranceAction.key, #2183).
ENTRANCE_ACTION_KEY = "entrance"


def _build_pull_from_validated(validated_data: dict) -> CastPullDeclaration | None:
    """Build a CastPullDeclaration from validated serializer data (#1919).

    Returns None when no pull was declared. The serializer's validate() step
    already resolved the thread instances and attached them to
    the pull dict; this helper just wraps them into the in-memory dataclass.
    """
    pull_data = validated_data.get("pull")
    if not pull_data:
        return None
    return CastPullDeclaration(
        tier=pull_data["tier"],
        threads=tuple(pull_data["threads"]),
        payers=pull_data.get("payer_map", {}),
    )


def _build_invoke_from_validated(validated_data: dict) -> InvocationChoice | None:
    """The Call on favor choice from validated serializer data (#4333), or None."""
    being_id = validated_data.get("invoke_being_id")
    if being_id is None:
        return None
    from world.worship.types import InvocationChoice  # noqa: PLC0415

    return InvocationChoice(being_id=being_id, player_line=validated_data.get("invoke_line", ""))


def _check_context_or_error(
    validated_data: dict, initiator_persona: Persona
) -> CheckContext | Response | None:
    """The check context a request names (#5381), or a 400 naming the entry it refused.

    ``tag_goal_id``, ``tag_quirk_id`` and ``spend_reverie`` are read for the initiator's
    own character. None when the request names none of them.
    """
    from world.quirks.check_context import check_context_from_ids  # noqa: PLC0415
    from world.quirks.types import QuirkError  # noqa: PLC0415

    try:
        return check_context_from_ids(
            initiator_persona.character_sheet,
            goal_id=validated_data.get("tag_goal_id"),
            quirk_id=validated_data.get("tag_quirk_id"),
            spend_reverie=validated_data.get("spend_reverie", False),
        )
    except QuirkError as exc:
        return Response({"detail": [exc.user_message]}, status=status.HTTP_400_BAD_REQUEST)


def _source_interaction_or_error(
    validated_data: dict, initiator_persona: Persona
) -> Interaction | Response | None:
    """The interaction a request says it was sent with (#5381), or a 400.

    ``interaction_request_id`` is the ``client_request_id`` of a pose, say, whisper or
    table talk. Only the initiator's own submission (any face of the same character) is
    found under it, so a request can never ride someone else's writing. None when the
    request names none, and for a submission in an ephemeral scene, which stored no
    interaction. That it belongs to the request's scene is checked by
    ``create_action_request``.
    """
    request_id = validated_data.get("interaction_request_id")
    if request_id is None:
        return None
    from world.scenes.pending_actions import MSG_INTERACTION_NOT_YOURS  # noqa: PLC0415

    submission = PoseSubmission.objects.filter(
        persona__character_sheet_id=initiator_persona.character_sheet_id,
        client_request_id=request_id,
    ).first()
    if submission is None:
        return Response({"detail": [MSG_INTERACTION_NOT_YOURS]}, status=status.HTTP_400_BAD_REQUEST)
    return submission.resolve_interaction()


def _build_boon_from_validated(validated_data: dict) -> BoonAsk | None:
    """Build a BoonAsk from validated serializer data (#2540), or None when absent."""
    boon_payload = validated_data.get("boon")
    if not boon_payload:
        return None
    from world.scenes.boon_services import BoonAsk  # noqa: PLC0415

    return BoonAsk(
        kind=boon_payload["kind"],
        sum_tier=boon_payload.get("sum_tier", ""),
        item_instance_id=boon_payload.get("item_instance_id"),
        deed_text=boon_payload.get("deed_text", ""),
        material_category_id=boon_payload.get("material_category_id"),
    )


def _result_for_responder(result: EnhancedSceneActionResult) -> EnhancedSceneActionResult:
    """The result as the target who answered a request reads it (#5439).

    ``disposition_message`` is written to the initiator ("Galleron's regard for you warms
    slightly."). It is set only for an NPC target, and since #5439 a story NPC a staff
    account holds answers its own requests, so the staff member would read the line about
    their own NPC. The answer's response leaves it out.
    """
    result.disposition_message = None
    return result


class SceneActionRequestPagination(PageNumberPagination):
    page_size = 20


def _running_scenes(initiator_persona: Persona) -> QuerySet[Scene]:
    """The running scenes a client may name for this persona's action or cast.

    Only the scene in the character's room, or one with no room to stand in, as posing
    treats it (#3771).
    """
    room_id = initiator_persona.character_sheet.character.db_location_id
    return Scene.objects.filter(Q(location__isnull=True) | Q(location_id=room_id), is_active=True)


def _scene_not_found() -> Response:
    """The answer for a scene the caller cannot act in, the same as for one that is not running."""
    return Response({"detail": "Active scene not found."}, status=status.HTTP_404_NOT_FOUND)


class SceneActionRequestViewSet(ActingPersonaMixin, viewsets.ModelViewSet):
    """ViewSet for scene action requests with consent flow."""

    serializer_class = SceneActionRequestSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = SceneActionRequestPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = SceneActionRequestFilter
    http_method_names = ["get", "post"]

    def get_queryset(self) -> QuerySet[SceneActionRequest]:
        from django.db.models import Q  # noqa: PLC0415

        persona_ids = get_account_personas(self.request)
        if not persona_ids:
            return SceneActionRequest.objects.none()
        # #2710: a concealed cast must not be readable through its request row. The
        # target is scoped in above (they may need to consent), but under the
        # target-rolls-like-anyone-else rule they may also have failed to notice
        # the cast at all — and technique_name + initiator_persona are serialized.
        # Perception is recorded as InteractionReceiver rows on the result pose.
        #
        # This is deliberately an Exists() subquery, NOT a joined
        # `result_interaction__receivers__persona_id__in=` condition folded into
        # the exclude() Q below. `receivers` is a to-many relation off
        # `result_interaction`; ANDing a negated condition on it together with the
        # other conditions in one Q binds PER JOINED ROW rather than as an
        # aggregate "no receiver matches" check. With two-or-more receivers on the
        # same interaction (e.g. caster + a detecting target), the join produces
        # one row per receiver — and the row pairing the OTHER receiver (who isn't
        # in persona_ids) with the visibility/initiator conditions would satisfy
        # the exclude() query even though the viewer's OWN receiver row exists,
        # wrongly hiding the request from someone who actually perceived it.
        # Exists() collapses "did any receiver row match persona_ids" to a single
        # per-request boolean, sidestepping the multi-valued-relation trap and the
        # duplicate-row risk that would otherwise require a trailing .distinct().
        # An ephemeral scene stores no result pose (#5373), so nothing records who
        # perceived a resolved cast that was not declared open: it is listed to its
        # initiator alone.
        unrecorded_cast = Q(
            scene__privacy_mode=ScenePrivacyMode.EPHEMERAL,
            status=ActionRequestStatus.RESOLVED,
            technique__isnull=False,
            action_template__isnull=True,
            cast_openly=False,
            result_interaction__isnull=True,
        )
        viewer_perceived_result = InteractionReceiver.objects.filter(
            interaction_id=OuterRef("result_interaction_id"),
            persona_id__in=persona_ids,
        )
        return (
            SceneActionRequest.objects.filter(
                Q(initiator_persona_id__in=persona_ids) | Q(target_persona_id__in=persona_ids)
            )
            .annotate(viewer_perceived_result=Exists(viewer_perceived_result))
            .exclude(
                Q(result_interaction__visibility=InteractionVisibility.PERCEIVED_ONLY)
                & Q(viewer_perceived_result=False)
                & ~Q(initiator_persona_id__in=persona_ids)
            )
            .exclude(unrecorded_cast & ~Q(initiator_persona_id__in=persona_ids))
            # perf: technique, technique__effect_type, and
            # target_persona__character_sheet must stay in select_related —
            # SceneActionRequestSerializer.get_combat_risk_level walks them per row.
            .select_related(
                "initiator_persona",
                "target_persona",
                "target_persona__character_sheet",
                "scene",
                "technique",
                "technique__effect_type",
                # #4418: resist_only / resist_check_name read these per row.
                "initiator_persona__character_sheet",
                "initiator_persona__character_sheet__character",
                "initiator_persona__character_sheet__roster_entry__roster",
                "target_persona__character_sheet__character",
                "target_persona__character_sheet__roster_entry__roster",
                "action_template",
                "action_template__consent_category",
                "action_template__resist_check_type",
                # get_check_card builds the initiator's card from the template's check and pool.
                "action_template__check_type",
                "action_template__consequence_pool",
                # get_boon reads the ask riding the request, one row per request.
                "boon",
                "boon__material_category",
            )
            .order_by("-created_at")
        )

    @staticmethod
    def _validate_cardinality(action_key: str, target_ids: list[int]) -> None:
        """Raise DRFValidationError if target_ids conflict with the action's target_type.

        An action for one person that names nobody is refused too: the request would wait
        for an answer that nobody can give (#5777). The Anima ritual and a treatment are left to
        ``_ritual_kwargs`` and ``_resolve_treatment``, which refuse the same thing in
        words of their own.
        """
        from world.magic.services.anima_ritual_action import (  # noqa: PLC0415
            ANIMA_RITUAL_ACTION_KEY,
        )

        registered_action = get_action(action_key)
        cardinality = (
            registered_action.target_type if registered_action is not None else TargetType.SINGLE
        )
        if cardinality == TargetType.SINGLE and len(target_ids) > 1:
            raise DRFValidationError(
                {"target_persona_ids": "This action targets a single persona."}
            )
        if (
            cardinality == TargetType.SINGLE
            and not target_ids
            and action_key not in {ANIMA_RITUAL_ACTION_KEY, TREAT_CONDITION_KEY}
        ):
            raise DRFValidationError({"detail": TARGET_MISSING_MESSAGE})
        if cardinality in (TargetType.AREA, TargetType.FILTERED_GROUP) and not target_ids:
            raise DRFValidationError(
                {"target_persona_ids": "This action requires at least one target."}
            )
        if cardinality == TargetType.SELF and target_ids:
            raise DRFValidationError({"target_persona_ids": "This action targets the caster only."})

    @staticmethod
    def _refuse_face_not_worn(initiator_persona: Persona, target_ids: list[int | None]) -> None:
        """Raise the one 400 when a target names a face not worn now (#5403).

        These endpoints never reach ``Action.run()``, so they ask the seam its availability
        check asks. It runs before anything reads the character behind a target.
        """
        actor = initiator_persona.character_sheet.character
        for target_id in target_ids:
            if target_id is not None and not persona_answers_for(actor, target_id):
                raise DRFValidationError({"detail": CANNOT_SEE_THEM_MESSAGE})

    @staticmethod
    def _refuse_dead_actor(initiator_persona: Persona, action_key: str) -> None:
        """Raise the one 400 for a dead character, in the words telnet uses (#5777).

        These endpoints never reach ``Action.run()``, which asks this for every action.
        """
        reason = dead_gate_reason(initiator_persona.character_sheet.character, action_key)
        if reason:
            raise DRFValidationError({"detail": reason})

    @staticmethod
    def _worn_ritual_partner(action_key: str, target_persona: Persona | None) -> Persona | None:
        """The persona an Anima ritual's partner is wearing now (#5181).

        The submitted persona only selects the partner's character. The request records the
        face they present, as telnet does, so the private lines never print a masked
        character's true name. Every other action key keeps the persona as given.
        """
        from world.magic.services.anima_ritual_action import (  # noqa: PLC0415
            ANIMA_RITUAL_ACTION_KEY,
        )

        if action_key != ANIMA_RITUAL_ACTION_KEY or target_persona is None:
            return target_persona
        return active_persona_for_sheet(target_persona.character_sheet)

    @staticmethod
    def _ritual_kwargs(
        action_key: str,
        *,
        scene: Scene,
        initiator_persona: Persona,
        target_persona: Persona | None,
    ) -> dict[str, Any]:
        """The initiator's own Anima ritual for an ``anima_ritual`` request (#5181); raises the
        400 naming why they cannot ask a partner now.

        The ritual is never named by the client: it is the initiator's own, found server-side,
        and its check is snapshotted onto the request. Every other action key adds nothing.
        """
        from world.magic.services.anima_ritual_action import (  # noqa: PLC0415
            ANIMA_RITUAL_ACTION_KEY,
            check_partner_ritual,
        )

        if action_key != ANIMA_RITUAL_ACTION_KEY:
            return {}
        try:
            ritual = check_partner_ritual(
                initiator_persona=initiator_persona, target_persona=target_persona, scene=scene
            )
        except DjangoValidationError as exc:
            raise DRFValidationError({"detail": exc.messages}) from exc
        return {"ritual_id": ritual.pk}

    @staticmethod
    def _resolve_delivery_receivers(receiver_ids: list[int]) -> tuple[list[Persona], bool]:
        """Return (resolved_personas, all_found). ``all_found`` is False if any id is missing."""
        if not receiver_ids:
            return [], True
        delivery_receivers = list(Persona.objects.filter(pk__in=receiver_ids))
        return delivery_receivers, len(delivery_receivers) == len(set(receiver_ids))

    @staticmethod
    def _reject_treatment_fields_for_non_treat(
        action_key: str, serializer: SceneActionRequestCreateSerializer
    ) -> None:
        """Reject treatment-only fields submitted for a non-treat_condition action (#1486).

        Treatment fields are only meaningful for treat_condition. Rejecting all four up front lets
        the create path assume ``treatment_id`` implies treat_condition; previously only
        ``treatment_id`` was rejected and the other three were silently ignored.
        """
        if action_key == TREAT_CONDITION_KEY:
            return
        if any(
            v is not None
            for v in (
                serializer.validated_data.get("treatment_id"),
                serializer.validated_data.get("target_condition_instance_id"),
                serializer.validated_data.get("target_pending_alteration_id"),
                serializer.validated_data.get("target_wound_id"),
                serializer.validated_data.get("bond_thread_id"),
            )
        ):
            raise DRFValidationError(
                {"treatment_fields": "Treatment fields are only valid for treat_condition."}
            )

    @staticmethod
    def _resolve_treatment_target_effect(
        serializer: SceneActionRequestCreateSerializer,
    ) -> tuple[Any, str]:
        """Resolve the single treat_condition target (condition, alteration or wound) (#1486).

        A wound (#5436) comes back as ``(wound, TARGET_EFFECT_WOUND)``: the matched candidate
        then says which condition, if any, rides with it.
        """
        one_effect_error = DRFValidationError(
            {
                "target_effect": (
                    "Specify exactly one target effect (condition, alteration or wound)."
                )
            }
        )
        condition_instance_id = serializer.validated_data.get("target_condition_instance_id")
        pending_alteration_id = serializer.validated_data.get("target_pending_alteration_id")
        wound_id = serializer.validated_data.get("target_wound_id")
        if (
            sum(
                value is not None
                for value in (condition_instance_id, pending_alteration_id, wound_id)
            )
            > 1
        ):
            raise one_effect_error
        if wound_id is not None:
            from world.vitals.models import Wound  # noqa: PLC0415

            return get_object_or_404(Wound, pk=wound_id), TARGET_EFFECT_WOUND
        if condition_instance_id is not None:
            from world.conditions.models import ConditionInstance  # noqa: PLC0415

            target_effect = get_object_or_404(ConditionInstance, pk=condition_instance_id)
            return target_effect, TARGET_EFFECT_CONDITION
        if pending_alteration_id is not None:
            from world.magic.models import PendingAlteration  # noqa: PLC0415

            target_effect = get_object_or_404(PendingAlteration, pk=pending_alteration_id)
            return target_effect, TARGET_EFFECT_ALTERATION
        raise one_effect_error

    def _resolve_treatment(
        self,
        serializer: SceneActionRequestCreateSerializer,
        *,
        action_key: str,
        initiator_persona: Persona,
        target_persona: Persona | None,
        scene: Scene,
    ) -> tuple[Any, Any, str | None, dict[str, Any] | None]:
        """Validate & resolve the treat_condition treatment, target effect, and matched candidate.

        Returns ``(treatment, target_effect, target_effect_type, matched_candidate)``; all ``None``
        for non-treat actions. Re-runs ``get_treatment_candidates`` and requires the submitted pair
        to match one candidate by pk, so every scene/engagement/bond gate stays in the service and
        a client cannot fabricate an arbitrary treatment_id + target pair (#1486).
        """
        if action_key != TREAT_CONDITION_KEY:
            return None, None, None, None

        treatment_id = serializer.validated_data.get("treatment_id")
        if treatment_id is None:
            raise DRFValidationError({"treatment_id": "treat_condition requires a treatment_id."})
        # treat_condition is a heal-another flow: it always targets a single other persona.
        # Cardinality allows 0 targets for SINGLE actions, so guard explicitly.
        if target_persona is None:
            raise DRFValidationError(
                {"target_persona": "treat_condition requires a target persona."}
            )

        target_effect, target_effect_type = self._resolve_treatment_target_effect(serializer)

        from world.conditions.models import TreatmentTemplate  # noqa: PLC0415
        from world.conditions.services import (  # noqa: PLC0415
            get_treatment_candidates,
            treatment_refusal,
        )

        treatment = get_object_or_404(TreatmentTemplate, pk=treatment_id)
        candidates = get_treatment_candidates(
            initiator_persona.character_sheet, target_persona.character_sheet, scene
        )
        matched_candidate = next(
            (
                c
                for c in candidates
                if c["treatment"].pk == treatment.pk
                and c["target_effect_type"] == target_effect_type
                and c["wound" if target_effect_type == TARGET_EFFECT_WOUND else "target_effect"].pk
                == target_effect.pk
            ),
            None,
        )
        if matched_candidate is None:
            # The real gate that refuses this pair names its own reason (#5363); the general
            # line is only for a pair no gate refuses, such as an effect already settled.
            is_wound = target_effect_type == TARGET_EFFECT_WOUND
            refusal = treatment_refusal(
                treatment,
                None if is_wound else target_effect,
                initiator_persona.character_sheet,
                target_persona.character_sheet,
                scene,
                wound=target_effect if is_wound else None,
            )
            raise DRFValidationError(
                {
                    "detail": refusal.user_message
                    if refusal is not None
                    else "That treatment is not available for this target in this scene."
                }
            )
        return treatment, target_effect, target_effect_type, matched_candidate

    def _build_treat_condition_kwargs(
        self,
        *,
        action_key: str,
        matched_candidate: dict | None,
        target_effect: object | None,
        target_effect_type: str | None,
    ) -> dict[str, Any]:
        """Build kwargs for ``create_action_request`` when action is treat-condition.

        Returns an empty dict for non-treat actions or when no matching
        candidate was found. Otherwise, maps the matched candidate's bond
        thread and resolved target effect into the appropriate kwarg.
        """
        if action_key != TREAT_CONDITION_KEY or matched_candidate is None:
            return {}
        kwargs: dict[str, Any] = {
            "treatment": matched_candidate["treatment"],
            "thread_used": matched_candidate["bond_thread"],
        }
        if target_effect_type == TARGET_EFFECT_WOUND:
            kwargs["target_wound"] = matched_candidate["wound"]
            kwargs["target_condition_instance"] = matched_candidate["target_effect"]
        elif target_effect_type == TARGET_EFFECT_CONDITION:
            kwargs["target_condition_instance"] = target_effect
        else:
            kwargs["target_pending_alteration"] = target_effect
        return kwargs

    @extend_schema(
        request=SceneActionRequestCreateSerializer,
        responses={
            201: SceneActionRequestSerializer,
            200: inline_serializer(
                name="BoonRefusalResponse",
                fields={
                    "boon_refused": serializers.BooleanField(),
                    "detail": serializers.CharField(),
                },
            ),
        },
        description=(
            "Normally returns 201 with the created action request. A well-formed"
            " MATERIAL boon ask naming a category the target's bucket is empty of is"
            " instead honestly refused with 200 `{boon_refused: true, detail: ...}` —"
            " no row is created, no error occurred (#2540 slice 3)."
        ),
    )
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Create a new action request."""
        serializer = SceneActionRequestCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        action_key = serializer.validated_data["action_key"]
        technique_id = serializer.validated_data.get("technique_id")

        # Technique-driven combat entrance (#2183): a technique cast IS the
        # entrance check (EntranceAction._execute_technique_entrance) — a
        # completely different mechanism from the technique-as-ActionEnhancement
        # path the rest of this method implements. Branch BEFORE any of that
        # path's persona/scene resolution runs.
        if action_key == ENTRANCE_ACTION_KEY and technique_id is not None:
            return self._create_technique_entrance(request, serializer)

        persona_ids = get_account_personas(request)
        if not persona_ids:
            return Response(
                {"detail": _NO_PERSONAS_DETAIL},
                status=status.HTTP_400_BAD_REQUEST,
            )

        scene_id = serializer.validated_data["scene"]
        initiator_persona_id = serializer.validated_data.get("initiator_persona")
        if initiator_persona_id is None:
            return Response(
                {"detail": "initiator_persona is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        target_ids: list[int] = serializer.validated_data["target_ids"]
        effort_level: str = serializer.validated_data["effort_level"]

        self._validate_cardinality(action_key, target_ids)
        self._reject_treatment_fields_for_non_treat(action_key, serializer)

        # Caller must explicitly specify which persona initiates the action.
        if initiator_persona_id not in persona_ids:
            return Response(
                {"detail": _INITIATOR_NOT_FOUND_DETAIL},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # The submitted persona only SELECTS the acting character; the recorded
        # initiator is always that character's currently-worn face (#981), derived
        # server-side so a client passing the primary persona can never unmask a
        # worn alt/mask (mirrors the hostile-dispatch path below and telnet).
        selected_initiator = get_object_or_404(Persona, pk=initiator_persona_id)
        initiator_persona = active_persona_for_sheet(selected_initiator.character_sheet)
        try:
            scene = _running_scenes(initiator_persona).get(pk=scene_id)
        except Scene.DoesNotExist:
            return _scene_not_found()

        self._refuse_face_not_worn(initiator_persona, target_ids)

        self._refuse_dead_actor(initiator_persona, action_key)

        primary_id = target_ids[0] if target_ids else None
        target_persona = (
            get_object_or_404(Persona, pk=primary_id) if primary_id is not None else None
        )
        additional = [get_object_or_404(Persona, pk=pk) for pk in target_ids[1:]]
        target_persona = self._worn_ritual_partner(action_key, target_persona)

        technique = None
        if technique_id is not None:
            from world.magic.models import Technique  # noqa: PLC0415

            technique = get_object_or_404(Technique, pk=technique_id)

        delivery = serializer.validated_data.get("delivery", "")
        receiver_ids = serializer.validated_data.get("delivery_receiver_ids", [])
        delivery_receivers, all_found = self._resolve_delivery_receivers(receiver_ids)
        if not all_found:
            return Response(
                {"detail": "One or more delivery receivers not found."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        _treatment, target_effect, target_effect_type, matched_candidate = self._resolve_treatment(
            serializer,
            action_key=action_key,
            initiator_persona=initiator_persona,
            target_persona=target_persona,
            scene=scene,
        )

        treat_condition_kwargs = self._build_treat_condition_kwargs(
            action_key=action_key,
            matched_candidate=matched_candidate,
            target_effect=target_effect,
            target_effect_type=target_effect_type,
        )
        treat_condition_kwargs |= self._ritual_kwargs(
            action_key,
            scene=scene,
            initiator_persona=initiator_persona,
            target_persona=target_persona,
        )

        action_request_or_error = self._create_action_request_or_error(
            scene=scene,
            initiator_persona=initiator_persona,
            target_persona=target_persona,
            action_key=action_key,
            effort_level=effort_level,
            technique=technique,
            delivery=delivery,
            delivery_receivers=delivery_receivers,
            additional=additional,
            pull=_build_pull_from_validated(serializer.validated_data),
            boon=_build_boon_from_validated(serializer.validated_data),
            invoke=_build_invoke_from_validated(serializer.validated_data),
            validated_data=serializer.validated_data,
            treat_condition_kwargs=treat_condition_kwargs,
        )
        if isinstance(action_request_or_error, Response):
            return action_request_or_error
        action_request = action_request_or_error

        response_data = SceneActionRequestSerializer(
            action_request, context={"request": request}
        ).data
        auto_resolve_result = action_request._auto_resolve_result  # noqa: SLF001
        if auto_resolve_result is not None:
            response_data["result"] = EnhancedSceneActionResultSerializer(
                auto_resolve_result,
                context={"request": request, "action_request": action_request},
            ).data
        return Response(response_data, status=status.HTTP_201_CREATED)

    def _create_action_request_or_error(  # noqa: PLR0913
        self,
        *,
        scene: Scene,
        initiator_persona: Persona,
        target_persona: Persona | None,
        action_key: str,
        effort_level: str,
        technique: Technique | None,
        delivery: str,
        delivery_receivers: list[Persona],
        additional: list[Persona],
        pull: CastPullDeclaration | None,
        boon: BoonAsk | None,
        invoke: InvocationChoice | None,
        validated_data: dict[str, Any],
        treat_condition_kwargs: dict[str, Any],
    ) -> SceneActionRequest | Response:
        """Call ``create_action_request``, mapping its two failure exceptions to a
        ``Response`` instead of letting ``create()`` carry the branching (#2540 slice 3
        — keeps ``create()`` under the mccabe complexity gate).

        ``BoonUnavailable`` (honest unavailability, #2540 slice 3) maps to a 200
        "refusal" — see the comment at the call site's former location, preserved here:
        this is NOT a client error, the ask was well-formed and the target just can't
        grant it, no row was created, and this shape keeps it in the mutation's
        success flow rather than its error flow — unlike the payload-less-boon guard's
        400 (which the ask UI has no visible error surface for today). Any other
        ``ValidationError`` maps to the existing 400 shape unchanged.

        ``validated_data`` carries the check context's three fields (#5381); an entry
        that is not the initiator's own, or is not active, is a 400 before any row exists.
        It also carries the aim and ``interaction_request_id``, the send the action came
        with; a send that is not the initiator's own is a 400 too.
        """
        from world.scenes.boon_services import BoonUnavailable  # noqa: PLC0415

        check_context = _check_context_or_error(validated_data, initiator_persona)
        if isinstance(check_context, Response):
            return check_context
        source_interaction = _source_interaction_or_error(validated_data, initiator_persona)
        if isinstance(source_interaction, Response):
            return source_interaction
        try:
            return create_action_request(
                scene=scene,
                initiator_persona=initiator_persona,
                target_persona=target_persona,
                action_key=action_key,
                effort_level=effort_level,
                technique=technique,
                delivery=delivery,
                delivery_receivers=delivery_receivers,
                additional_target_personas=additional,
                pull=pull,
                boon=boon,
                invoke=invoke,
                check_context=check_context,
                aim=validated_data.get("aim", ""),
                source_interaction=source_interaction,
                **treat_condition_kwargs,
            )
        except BoonUnavailable as exc:
            return Response(
                {"boon_refused": True, "detail": exc.refusal_text},
                status=status.HTTP_200_OK,
            )
        except DjangoValidationError as exc:
            messages = exc.messages if hasattr(exc, "messages") else ["Unable to create action."]
            return Response(
                {"detail": messages},
                status=status.HTTP_400_BAD_REQUEST,
            )

    def _create_technique_entrance(
        self, request: Request, serializer: SceneActionRequestCreateSerializer
    ) -> Response:
        """Technique-driven combat entrance (#2183): dispatch straight through ``EntranceAction``.

        ``action_key == "entrance"`` combined with a ``technique_id`` selects a
        completely different mechanism from the rest of ``create()``: the technique
        cast itself IS the entrance check
        (``EntranceAction._execute_technique_entrance`` → ``request_technique_cast``),
        not a technique-as-``ActionEnhancement`` booster riding a generic social
        roll. This mirrors telnet ``CmdEnter``, whose ``action.run()`` call is the
        one place this path was previously reachable — per
        ``commands/CLAUDE.md``, "the web frontend bypasses commands entirely and
        calls `action.run()`/`dispatch_player_action()` directly", so this branch
        is that seam for the web REST caller instead of routing through
        ``create_action_request``'s consent pipeline (which has no
        ``ActionEnhancement`` row for "entrance" and would always 400).

        The actor is the character the request acts as (``acting_persona``),
        not a client-supplied ``initiator_persona`` — mirrors telnet, which acts as
        ``self.caller`` and never asks which persona initiates.
        """
        from actions.definitions.social import EntranceAction  # noqa: PLC0415

        acting_persona = self.acting_persona
        if acting_persona is None:
            return Response(
                {"detail": "No puppeted character to act as."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        actor = acting_persona.character_sheet.character

        vd = serializer.validated_data
        result = EntranceAction().run(
            actor,
            technique_id=vd["technique_id"],
            target_persona_id=vd.get("target_persona"),
            entry_interaction_id=vd.get("entry_interaction_id"),
        )
        response_status = status.HTTP_201_CREATED if result.success else status.HTTP_400_BAD_REQUEST
        return Response(
            {"detail": result.message, "success": result.success},
            status=response_status,
        )

    @extend_schema(request=ConsentResponseSerializer)
    @action(detail=True, methods=[HTTPMethod.POST], url_path="respond")
    def respond(self, request: Request, pk: int | None = None) -> Response:  # noqa: C901
        """Respond to a pending action request (accept/deny).

        When ``target_persona_id`` is present in the payload the caller is
        consenting on behalf of an additional-target row (SceneActionTarget).
        The primary-request status is NOT checked in that branch — the primary
        may already be RESOLVED/DENIED while additional rows are still PENDING.

        When ``target_persona_id`` is absent, the existing primary-target path
        is used unchanged.
        """
        persona_ids = get_account_personas(request)
        if not persona_ids:
            return Response(
                {"detail": _NO_PERSONAS_DETAIL},
                status=status.HTTP_400_BAD_REQUEST,
            )

        consent_serializer = ConsentResponseSerializer(data=request.data)
        consent_serializer.is_valid(raise_exception=True)
        decision = consent_serializer.validated_data["decision"]
        target_persona_id = consent_serializer.validated_data.get("target_persona_id")
        difficulty = consent_serializer.validated_data.get("difficulty")
        resist_effort = consent_serializer.validated_data.get("resist_effort", "")
        blacklist_actor = consent_serializer.validated_data.get("blacklist_actor", False)

        if target_persona_id is not None:
            # Per-target consent path: look up the additional-target row directly.
            # Do not gate on the request's own status (primary may be terminal).
            action_target = get_object_or_404(
                SceneActionTarget,
                action_request_id=pk,
                target_persona_id=target_persona_id,
            )
            if action_target.target_persona_id not in persona_ids:
                return Response(
                    {"detail": "You do not control the targeted persona."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            try:
                result = respond_to_action_target(
                    action_target=action_target,
                    decision=decision,
                    difficulty=difficulty,
                    resist_effort=resist_effort,
                    blacklist_actor=blacklist_actor,
                )
            except ValueError as exc:
                return Response(
                    {"detail": request_refusal_text(exc)},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            action_target.refresh_from_db()
            response_data: dict = {
                "action_target_id": action_target.pk,
                "action_request_id": action_target.action_request_id,
                "target_persona_id": action_target.target_persona_id,
                "status": action_target.status,
            }
            if result is not None:
                response_data["result"] = EnhancedSceneActionResultSerializer(
                    _result_for_responder(result),
                    context={"request": request, "action_request": action_target.action_request},
                ).data
            return Response(response_data)

        # Primary-target path — unchanged.
        try:
            action_request = SceneActionRequest.objects.get(
                pk=pk,
                target_persona_id__in=persona_ids,
                status=ActionRequestStatus.PENDING,
            )
        except SceneActionRequest.DoesNotExist:
            return Response(
                {"detail": "That offer has ended."},
                status=status.HTTP_404_NOT_FOUND,
            )

        try:
            result = respond_to_action_request(
                action_request=action_request,
                decision=decision,
                difficulty=difficulty,
                resist_effort=resist_effort,
                blacklist_actor=blacklist_actor,
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        except ValueError as exc:
            return Response(
                {"detail": request_refusal_text(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except TreatmentError as exc:
            # A treatment the gates refuse at acceptance names its own reason, and the offer
            # stays open (#5363).
            return Response({"detail": exc.user_message}, status=status.HTTP_400_BAD_REQUEST)

        action_request.refresh_from_db()
        response_data = SceneActionRequestSerializer(
            action_request, context={"request": request}
        ).data
        if result is not None:
            response_data["result"] = EnhancedSceneActionResultSerializer(
                _result_for_responder(result),
                context={"request": request, "action_request": action_request},
            ).data

        return Response(response_data)

    @staticmethod
    def _resolve_supplied_personas(
        target_persona_ids: list[int] | None,
    ) -> tuple[list[Persona] | None, bool]:
        """Resolve FILTERED_GROUP picker ids to Persona objects.

        Returns ``(resolved, all_found)``. ``resolved`` is None when no ids supplied.
        """
        if target_persona_ids is None:
            return None, True
        supplied = list(Persona.objects.filter(pk__in=target_persona_ids))
        return supplied, len(supplied) == len(set(target_persona_ids))

    @extend_schema(
        request=TechniqueCastCreateSerializer,
        responses={201: SceneActionRequestSerializer},
    )
    @action(detail=False, methods=[HTTPMethod.POST], url_path="cast")
    def cast(self, request: Request) -> Response:
        """Submit a standalone technique cast.

        Routes per the consent/combat/immediate matrix:
        - self/room/no-target → resolves immediately (201 with result + power_ledger)
        - benign at another PC → PENDING consent request (201, no result yet)
        - hostile at another PC → seeds/feeds a combat encounter (201 with encounter summary)
        """
        from world.magic.models import Resonance, Technique  # noqa: PLC0415

        serializer = TechniqueCastCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        persona_ids = get_account_personas(request)
        if not persona_ids:
            return Response(
                {"detail": _NO_PERSONAS_DETAIL},
                status=status.HTTP_400_BAD_REQUEST,
            )

        vd = serializer.validated_data
        scene_id = vd["scene"]
        initiator_persona_id = vd["initiator_persona"]
        technique_id = vd["technique_id"]
        target_persona_id = vd.get("target_persona")

        cast_pull = None
        pull_data = vd.get("pull")
        if pull_data:
            from world.magic.types.pull import CastPullDeclaration  # noqa: PLC0415

            cast_pull = CastPullDeclaration(
                tier=pull_data["tier"],
                threads=tuple(pull_data["threads"]),
                burn_parts=pull_data.get("burn_parts", ()),
                payers=pull_data.get("payer_map", {}),
            )

        if initiator_persona_id not in persona_ids:
            return Response(
                {"detail": _INITIATOR_NOT_FOUND_DETAIL},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # Same worn-face derivation as the action-request create path (#981).
        selected_initiator = get_object_or_404(Persona, pk=initiator_persona_id)
        initiator_persona = active_persona_for_sheet(selected_initiator.character_sheet)
        try:
            scene = _running_scenes(initiator_persona).get(pk=scene_id)
        except Scene.DoesNotExist:
            return _scene_not_found()

        # Resolve the FILTERED_GROUP picker list, if provided.
        raw_target_ids: list[int] | None = vd.get("target_persona_ids") or None
        self._refuse_face_not_worn(initiator_persona, [target_persona_id, *(raw_target_ids or [])])

        target_persona: Persona | None = None
        if target_persona_id is not None:
            target_persona = get_object_or_404(Persona, pk=target_persona_id)

        supplied_personas, all_found = self._resolve_supplied_personas(raw_target_ids)
        if not all_found:
            return Response(
                {"detail": "One or more target personas not found."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        self._refuse_dead_actor(initiator_persona, CastTechniqueAction.key)
        technique = get_object_or_404(Technique, pk=technique_id)

        use_base_form: bool = vd.get("use_base_form", False)
        cast_openly: bool = vd.get("cast_openly", False)
        # #3573: the caster's explicit consent to hold a ward-bearing cast's
        # protective condition alive past zero anima via Soulfray. Passed as an
        # explicit bool (never omitted) into request_technique_cast's
        # soulfray_consented kwarg - the web cast path's confirm_soulfray_risk
        # defaults True below (must never halt on the caster's own soulfray
        # warning, unlike telnet), so without this the derived soulfray_consented
        # would default True too and silently consent every web-cast ward.
        soulfray_consented: bool = vd.get("soulfray_consented", False)

        # #2901: which form to work. Telnet has had `variant=<resonance>` since
        # #1619; this is its web counterpart, so the `forms` list the cast API
        # now ships is something a browser client can actually act on.
        preferred_resonance = None
        preferred_resonance_id = vd.get("preferred_resonance_id")
        if preferred_resonance_id is not None:
            preferred_resonance = get_object_or_404(Resonance, pk=preferred_resonance_id)

        cast_result = self._request_cast_or_error(
            vd,
            scene=scene,
            initiator_persona=initiator_persona,
            target_persona=target_persona,
            technique=technique,
            cast_pull=cast_pull,
            supplied_personas=supplied_personas,
            use_base_form=use_base_form,
            preferred_resonance=preferred_resonance,
            cast_openly=cast_openly,
            soulfray_consented=soulfray_consented,
        )
        if isinstance(cast_result, Response):
            return cast_result

        response_data = SceneActionRequestSerializer(
            cast_result.request, context={"request": request}
        ).data
        self._populate_cast_response_extras(response_data, cast_result, request)

        return Response(response_data, status=status.HTTP_201_CREATED)

    @staticmethod
    def _request_cast_or_error(
        validated_data: dict[str, Any], *, initiator_persona: Persona, **cast_kwargs: Any
    ) -> CastResult | Response:
        """Call ``request_technique_cast``, mapping a refusal to a 400 ``Response``.

        ``validated_data`` carries the check context's three fields (#5381); an entry that
        is not the caster's own, or is not active, is refused before anything is cast.
        """
        check_context = _check_context_or_error(validated_data, initiator_persona)
        if isinstance(check_context, Response):
            return check_context
        try:
            return request_technique_cast(
                initiator_persona=initiator_persona,
                check_context=check_context,
                **cast_kwargs,
            )
        except DjangoValidationError as exc:
            messages = exc.messages if hasattr(exc, "messages") else ["Unable to process cast."]
            return Response(
                {"detail": messages},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except MagicError as exc:
            return Response(
                {"detail": exc.user_message},
                status=status.HTTP_400_BAD_REQUEST,
            )

    def _populate_cast_response_extras(
        self, response_data: dict, cast_result: object, request: Request
    ) -> None:
        """Populate optional result/encounter/interaction fields on a cast response."""
        if cast_result.result is not None:
            response_data["result"] = EnhancedSceneActionResultSerializer(
                cast_result.result,
                context={"request": request},
            ).data

        if cast_result.encounter is not None:
            response_data["encounter"] = {
                "id": cast_result.encounter.pk,
                "status": cast_result.encounter.status,
            }

        # An ephemeral scene keeps no row: its stand-in id is not a pk anyone can fetch.
        outcome = cast_result.outcome_interaction
        if outcome is not None and outcome.stored is not None:
            response_data["outcome_interaction"] = outcome.stored.pk

        if cast_result.combat_seated:
            response_data["combat_seated"] = True

    @extend_schema(
        parameters=[
            OpenApiParameter(
                "initiator_persona",
                type=int,
                location=OpenApiParameter.QUERY,
                required=True,
                description="Persona id (owned by the requester) to list castable techniques for.",
            ),
        ],
        responses={200: CastableTechniqueSerializer(many=True)},
    )
    @action(
        detail=False,
        methods=[HTTPMethod.GET],
        url_path="castable-techniques",
        pagination_class=None,
    )
    def castable_techniques(self, request: Request) -> Response:
        """List techniques the given persona can cast standalone.

        Requires ?initiator_persona=<id> query param. Returns only techniques
        with an action_template (castable standalone) known by that character.
        """
        from world.magic.services.cast_resonance_options import (  # noqa: PLC0415
            kindling_by_resonance,
        )
        from world.magic.specialization.services import active_alt_self_resonance  # noqa: PLC0415
        from world.scenes.cast_services import (  # noqa: PLC0415
            castable_technique_links_for_sheet,
        )

        initiator_persona_id_str = request.query_params.get("initiator_persona")  # noqa: USE_FILTERSET
        if not initiator_persona_id_str:
            return Response(
                {"detail": "initiator_persona query parameter is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            initiator_persona_id = int(initiator_persona_id_str)
        except (TypeError, ValueError):
            return Response(
                {"detail": "initiator_persona must be an integer."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        persona_ids = get_account_personas(request)
        if initiator_persona_id not in persona_ids:
            return Response(
                {"detail": _INITIATOR_NOT_FOUND_DETAIL},
                status=status.HTTP_400_BAD_REQUEST,
            )

        initiator_persona = get_object_or_404(Persona, pk=initiator_persona_id)
        sheet = initiator_persona.character_sheet
        # One fetch, two uses: the techniques serialized, and the links the form
        # list needs to spot a role-granted technique (#2901). The context keys
        # let the per-row form build reuse the sheet and threads handler rather
        # than re-resolving them per serialized row.
        links = castable_technique_links_for_sheet(sheet.pk)
        context = {
            "character": sheet.character,
            "character_sheet": sheet,
            "character_techniques": {ct.technique_id: ct for ct in links},
            # #5125: the Primum lines of one gift here, read once for all its techniques.
            "substance_lines": {},
            # #5231: her kindling, read once for the resonance options of every technique.
            "cast_kindling": kindling_by_resonance(sheet),
            # #5231: her worn alternate self's resonance, read once for every technique's default.
            "cast_alt_resonance": active_alt_self_resonance(sheet),
        }
        return Response(
            CastableTechniqueSerializer(
                [ct.technique for ct in links], many=True, context=context
            ).data
        )

    @extend_schema(
        parameters=[
            OpenApiParameter(
                "initiator_persona",
                type=int,
                location=OpenApiParameter.QUERY,
                required=True,
                description="Persona id (owned by the requester) to list conjurings for.",
            ),
        ],
        responses={200: ConjureOfferSerializer(many=True)},
    )
    @action(
        detail=False,
        methods=[HTTPMethod.GET],
        url_path="conjure-offers",
        pagination_class=None,
    )
    def conjure_offers(self, request: Request) -> Response:
        """Her gifts whose substance she can conjure here with no technique (#5018).

        Same ``?initiator_persona=<id>`` contract as ``castable-techniques``. Priced by her
        own control; never filtered by anima. Calling one up dispatches the
        ``conjure_substance`` REGISTRY action.
        """
        from world.magic.services.substance import conjure_offers  # noqa: PLC0415

        initiator_persona_id_str = request.query_params.get("initiator_persona")  # noqa: USE_FILTERSET
        try:
            initiator_persona_id = int(initiator_persona_id_str or "")
        except ValueError:
            return Response(
                {"detail": "initiator_persona must be an integer."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if initiator_persona_id not in get_account_personas(request):
            return Response(
                {"detail": _INITIATOR_NOT_FOUND_DETAIL},
                status=status.HTTP_400_BAD_REQUEST,
            )
        persona = get_object_or_404(Persona, pk=initiator_persona_id)
        offers = conjure_offers(persona.character_sheet.character)
        return Response(ConjureOfferSerializer(offers, many=True).data)

    @extend_schema(
        parameters=[
            OpenApiParameter(name="target_persona", type=int, required=True),
            OpenApiParameter(name="initiator_persona", type=int, required=True),
        ],
        responses={200: BoonOptionsSerializer},
    )
    @action(
        detail=False,
        methods=[HTTPMethod.GET],
        url_path="boon-options",
        pagination_class=None,
    )
    def boon_options(self, request: Request) -> Response:
        """Boon ask options against a prospective target (#2540 ruling display seam).

        ``sum_tiers``: each ``BoonSumTier`` with the concrete coppers it means against
        THIS target — the ask UI renders 'Minor (50g)' / 'Fair (200g)' / 'Great (500g)'.
        An empty list means the target presents no money-boon option at all (a
        penniless target — the option never shows, so 'no because I can't' never
        happens). The OOC reveal of these values is accepted per the ruling.

        ``material_categories`` (#2540 slice 3): the STATIC public ``MaterialCategory``
        list, ``[{id, name}]`` — deliberately NEVER filtered by this target's actual
        holdings (that would leak wealth OOC); an ask against an empty bucket is
        instead honestly refused at request-creation time (``BoonUnavailable``). No
        computed value accompanies these — material asks show tier LABELS only.

        ``pointer_items`` (#2540 slice 3, 2026-08-27 exact-pointer ruling): the
        CALLER's (``initiator_persona``'s) pointer-known items relevant to THIS
        target — held by them, or sitting in a vault they can withdraw from —
        ``[{item_instance_id, name, source: "held"|"vault"}]``. Computed from the
        caller's own pointers only; requires ``initiator_persona`` to be one of the
        requesting account's own personas (mirrors ``castable_techniques``'
        ownership gate — this reveals what a character privately knows).
        """
        from world.items.models import MaterialCategory  # noqa: PLC0415
        from world.scenes.boon_services import (  # noqa: PLC0415
            boon_sum_values,
            pointer_known_items_for_target,
        )

        target_id_str = request.query_params.get("target_persona")  # noqa: USE_FILTERSET
        initiator_id_str = request.query_params.get("initiator_persona")  # noqa: USE_FILTERSET
        if not target_id_str or not initiator_id_str:
            return Response(
                {"detail": "target_persona and initiator_persona query parameters are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            target_id = int(target_id_str)
            initiator_id = int(initiator_id_str)
        except (TypeError, ValueError):
            return Response(
                {"detail": "target_persona and initiator_persona must be integers."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        persona_ids = get_account_personas(request)
        if initiator_id not in persona_ids:
            return Response(
                {"detail": _INITIATOR_NOT_FOUND_DETAIL},
                status=status.HTTP_400_BAD_REQUEST,
            )

        target = get_object_or_404(Persona, pk=target_id)
        initiator = get_object_or_404(Persona, pk=initiator_id)
        self._refuse_face_not_worn(initiator, [target_id])
        values = boon_sum_values(target.character_sheet)
        sum_tiers = [
            {"tier": tier, "label": BoonSumTier(tier).label, "coppers": coppers}
            for tier, coppers in values.items()
        ]
        material_categories = [
            {"id": category.id, "name": category.name}
            for category in MaterialCategory.objects.order_by("sort_order", "name")
        ]
        pointer_items = [
            {
                "item_instance_id": option.item_instance_id,
                "name": option.name,
                "source": option.source,
            }
            for option in pointer_known_items_for_target(
                asker_sheet=initiator.character_sheet, target_persona=target
            )
        ]
        return Response(
            {
                "sum_tiers": sum_tiers,
                "material_categories": material_categories,
                "pointer_items": pointer_items,
            }
        )


class SceneActionTargetViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only listing of a persona's pending additional-target consent rows (#1177)."""

    serializer_class = SceneActionTargetSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = SceneActionRequestPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = SceneActionTargetFilter
    http_method_names = ["get"]

    def get_queryset(self) -> QuerySet[SceneActionTarget]:
        persona_ids = get_account_personas(self.request)
        if not persona_ids:
            return SceneActionTarget.objects.none()
        return (
            SceneActionTarget.objects.filter(target_persona_id__in=persona_ids)
            .select_related(
                "action_request",
                "action_request__initiator_persona",
                "action_request__scene",
                "action_request__technique",
                "action_request__technique__effect_type",
                "target_persona",
                "target_persona__character_sheet",
                # #4418: resist_only / resist_check_name read these per row.
                "action_request__action_template",
                "action_request__action_template__consent_category",
                "action_request__action_template__resist_check_type",
                "action_request__initiator_persona__character_sheet",
                "action_request__initiator_persona__character_sheet__character",
                "action_request__initiator_persona__character_sheet__roster_entry__roster",
                "target_persona__character_sheet__character",
                "target_persona__character_sheet__roster_entry__roster",
            )
            .order_by("-action_request__created_at", "id")
        )
