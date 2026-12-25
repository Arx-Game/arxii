"""DRF viewsets for the unified NPC service framework.

Two surfaces:

1. Staff-only CRUD viewsets over `NPCRole`, `NPCServiceOffer`,
   `NPCStanding`, `OfferCooldown`, per-kind details models.
2. Player-facing `InteractionViewSet` — start/resolve/end actions that
   dispatch through ``actions.definitions.npc_services`` and keep the
   ephemeral interaction state in `request.session`.
"""

from typing import TYPE_CHECKING

from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from actions.definitions.npc_services import (
    end_npc_interaction,
    resolve_npc_offer,
    start_npc_interaction,
)
from web.api.mixins import ActingPersonaMixin
from world.npc_services.filters import (
    ClueRevealOfferDetailsFilterSet,
    MissionOfferDetailsFilterSet,
    NPCReactionLineFilterSet,
    NPCRoleFilterSet,
    NPCServiceOfferFilterSet,
    NPCStandingFilterSet,
    OfferCooldownFilterSet,
    PermitOfferDetailsFilterSet,
    PersonalityTraitFilterSet,
    RecordedProfileFilterSet,
    StaffingProfileFilterSet,
    StaffingProfileLineFilterSet,
)
from world.npc_services.models import (
    ClueRevealOfferDetails,
    MissionOfferDetails,
    NPCReactionLine,
    NPCRole,
    NPCServiceOffer,
    NPCStanding,
    OfferCooldown,
    OfferSummons,
    PermitOfferDetails,
    PersonalityTrait,
    RecordedProfile,
    StaffingProfile,
    StaffingProfileLine,
)
from world.npc_services.permissions import IsSummonsCreatorOrStaff
from world.npc_services.serializers import (
    ClueRevealOfferDetailsSerializer,
    InteractionEndRequestSerializer,
    InteractionResolveRequestSerializer,
    InteractionStartRequestSerializer,
    InteractionStateSerializer,
    MissionOfferDetailsSerializer,
    NPCReactionLineSerializer,
    NPCRoleSerializer,
    NPCServiceOfferSerializer,
    NPCStandingSerializer,
    OfferCooldownSerializer,
    OfferSummonsCreateSerializer,
    OfferSummonsSerializer,
    PermitOfferDetailsSerializer,
    PersonalityTraitSerializer,
    RecordedProfileCompleteSerializer,
    RecordedProfileSerializer,
    StaffingProfileLineSerializer,
    StaffingProfileSerializer,
    SummonsRespondSerializer,
)
from world.npc_services.services import (
    InteractionSession,
    RecordedProfileError,
    adjust_npc_affection,
    complete_recorded_profile,
    serialize_npc_session_state,
)
from world.roster.permissions import IsGMOrGuide
from world.scenes.models import Persona

if TYPE_CHECKING:
    from typeclasses.characters import Character

# Prefix of the request.session keys that hold the interactions in flight, one for each
# character (#5593): every browser tab shares one session and names its own character.
_SESSION_PREFIX = "npc_interaction"


def _session_key(character_id: int) -> str:
    return f"{_SESSION_PREFIX}:{character_id}"


class NPCServicesPagination(PageNumberPagination):
    """Shared pagination for the NPC services authoring API."""

    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100


class NPCStandingViewSet(viewsets.ModelViewSet):
    """Staff CRUD for per-(PC persona, NPC persona) standing rows."""

    queryset = NPCStanding.objects.all().order_by("pk")
    serializer_class = NPCStandingSerializer
    permission_classes = [IsAuthenticated, IsAdminUser]
    pagination_class = NPCServicesPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = NPCStandingFilterSet


class NPCRoleViewSet(viewsets.ModelViewSet):
    """Staff CRUD for NPC roles (the kind-of-NPC bundle for offers)."""

    queryset = NPCRole.objects.all().order_by("pk")
    serializer_class = NPCRoleSerializer
    permission_classes = [IsAuthenticated, IsAdminUser]
    pagination_class = NPCServicesPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = NPCRoleFilterSet


class NPCServiceOfferViewSet(viewsets.ModelViewSet):
    """Staff CRUD for offers (gated services on an NPC role)."""

    queryset = NPCServiceOffer.objects.all().order_by("pk")
    serializer_class = NPCServiceOfferSerializer
    permission_classes = [IsAuthenticated, IsAdminUser]
    pagination_class = NPCServicesPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = NPCServiceOfferFilterSet


class OfferCooldownViewSet(viewsets.ModelViewSet):
    """Staff CRUD for per-(offer, persona) cooldown rows."""

    queryset = OfferCooldown.objects.all().order_by("pk")
    serializer_class = OfferCooldownSerializer
    permission_classes = [IsAuthenticated, IsAdminUser]
    pagination_class = NPCServicesPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = OfferCooldownFilterSet


class PermitOfferDetailsViewSet(viewsets.ModelViewSet):
    """Staff CRUD for permit offer details (1:1 to an NPCServiceOffer)."""

    queryset = PermitOfferDetails.objects.all().order_by("pk")
    serializer_class = PermitOfferDetailsSerializer
    permission_classes = [IsAuthenticated, IsAdminUser]
    pagination_class = NPCServicesPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = PermitOfferDetailsFilterSet


class ClueRevealOfferDetailsViewSet(viewsets.ModelViewSet):
    """Staff CRUD for clue-reveal offer details (1:1 to an NPCServiceOffer, #3428)."""

    queryset = ClueRevealOfferDetails.objects.all().order_by("pk")
    serializer_class = ClueRevealOfferDetailsSerializer
    permission_classes = [IsAuthenticated, IsAdminUser]
    pagination_class = NPCServicesPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = ClueRevealOfferDetailsFilterSet


class MissionOfferDetailsViewSet(viewsets.ModelViewSet):
    """Staff CRUD for mission-kind offer details (1:1 to an NPCServiceOffer).

    Parallels ``PermitOfferDetailsViewSet`` (Plan 3 #668) and unblocks the
    npc-services Mission Studio editor (#728). ``role`` on the model is
    denormalized from ``offer.role`` via the model's ``save()`` override
    (per #686 Phase 6), so the serializer marks it read-only — the FE
    sets `offer` and the catalog uniqueness `(role, mission_template)`
    is enforced at the DB level via the auto-mirrored FK.
    """

    queryset = MissionOfferDetails.objects.all().order_by("pk")
    serializer_class = MissionOfferDetailsSerializer
    permission_classes = [IsAuthenticated, IsAdminUser]
    pagination_class = NPCServicesPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = MissionOfferDetailsFilterSet


# ---------------------------------------------------------------------------
# Player-facing interaction state machine.
#
# Three actions — start, resolve, end. State lives in request.session
# (one active interaction per character). The viewset rehydrates an
# InteractionSession from the stored dict on each call, mutates it, and
# writes the updated state back. End closes the session and clears the
# session key.
# ---------------------------------------------------------------------------


def _stash(request: Request, session: InteractionSession, *, opening_rapport: int) -> None:
    """Persist the small state slice we need to rehydrate this session."""
    request.session[_session_key(session.character.pk)] = {
        "opening_rapport": opening_rapport,
        "role_id": session.role.pk,
        "persona_id": session.persona.pk,
        "npc_persona_id": session.npc_persona.pk if session.npc_persona else None,
        "character_id": session.character.pk,
        "current_rapport": session.current_rapport,
    }


def _rehydrate(request: Request, character_id: int) -> InteractionSession:
    """Rebuild the character's InteractionSession from request.session state.

    Raises 404 if she has no interaction in flight.
    """
    key = _session_key(character_id)
    state = request.session.get(key)
    if state is None:
        msg = "No interaction in progress for this session."
        raise NotFound(msg)
    role = NPCRole.objects.filter(pk=state["role_id"]).first()
    persona = Persona.objects.filter(pk=state["persona_id"]).first()
    npc_persona = (
        Persona.objects.filter(pk=state["npc_persona_id"]).first()
        if state.get("npc_persona_id")
        else None
    )
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    character = ObjectDB.objects.filter(pk=state["character_id"]).first()
    if role is None or persona is None or character is None:
        # Stored IDs no longer resolve — treat as if the interaction ended.
        del request.session[key]
        msg = "Interaction session is stale (referenced row removed)."
        raise NotFound(msg)
    return InteractionSession(
        role=role,
        persona=persona,
        npc_persona=npc_persona,
        character=character,
        current_rapport=state["current_rapport"],
    )


def _close_left_behind(request: Request, character: "Character") -> None:
    """End the conversation a new one of the same character replaces.

    A reload of the page closes the dialog without ending it. The regard it moved was paid
    for, so that much is added to what the NPC feels now. Ending the conversation would write
    its own total instead, and undo whatever moved the regard since it was opened.
    """
    key = _session_key(character.pk)
    state = request.session.get(key)
    if state is None:
        return
    moved = state["current_rapport"] - state["opening_rapport"]
    if moved:
        try:
            left = _rehydrate(request, character.pk)
        except NotFound:
            return
        if left.npc_persona is not None:
            adjust_npc_affection(left.persona, left.npc_persona, delta=moved)
    request.session.pop(key, None)


class InteractionViewSet(ActingPersonaMixin, viewsets.ViewSet):
    """Player-facing endpoints driving the NPC-service interaction state machine.

    One active interaction per character — ``start`` replaces the one the acting
    character left in flight. ``resolve`` and ``end`` operate on the acting
    character's interaction; both return 404 if she has none.

    The viewset is a thin wrapper over the registry Actions in
    ``actions.definitions.npc_services``; each endpoint delegates to
    ``action.run(actor=character)`` and manages the small session slice
    stored in ``request.session``.
    """

    permission_classes = [IsAuthenticated]

    def _acting_character(self):
        """Return the character the caller is acting as, or 400.

        The acting persona names the tab's character (``X-Character-ID``, else the
        account's durable selection, #3412). See ``missions.views._acting_character``
        for why ``request.user.puppet`` is not usable here (Sentry ARX2-7).
        """
        persona = self.acting_persona
        if persona is None:
            msg = "Select a character before starting an NPC interaction."
            raise ValidationError(msg)
        return persona.character_sheet.character

    @extend_schema(
        request=InteractionStartRequestSerializer,
        responses={
            201: InteractionStateSerializer,
            400: OpenApiResponse(description="No selected character or no role was provided."),
            404: OpenApiResponse(description="NPC role or persona was not found."),
            500: OpenApiResponse(
                description="Character sheet invariant breach (missing primary persona)."
            ),
        },
    )
    @action(detail=False, methods=["post"])
    def start(self, request: Request) -> Response:
        body = InteractionStartRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        character = self._acting_character()
        _close_left_behind(request, character)

        result = start_npc_interaction.run(
            actor=character,
            role_id=body.validated_data["role_id"],
            npc_persona_id=body.validated_data.get("npc_persona_id"),
        )
        if not result.success:
            if result.data.get("invariant_breach"):
                return Response(
                    {"detail": result.message or "Character sheet invariant breach."},
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                )
            raise NotFound(result.message)
        session = result.data["session"]
        _stash(request, session, opening_rapport=session.current_rapport)
        return Response(serialize_npc_session_state(session), status=status.HTTP_201_CREATED)

    @extend_schema(
        request=InteractionResolveRequestSerializer,
        responses={
            200: InteractionStateSerializer,
            400: OpenApiResponse(
                description=(
                    "No puppeted character, no offer, offer not eligible, "
                    "or the interaction has already ended."
                )
            ),
            404: OpenApiResponse(description="No interaction in progress or offer not found."),
        },
    )
    @action(detail=False, methods=["post"])
    def resolve(self, request: Request) -> Response:
        body = InteractionResolveRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        character = self._acting_character()
        session = _rehydrate(request, character.pk)
        key = _session_key(character.pk)
        opening_rapport = request.session[key]["opening_rapport"]

        result = resolve_npc_offer.run(
            actor=character,
            session=session,
            offer_id=body.validated_data["offer_id"],
            acknowledge_risk=body.validated_data["acknowledge_risk"],
        )
        if not result.success:
            if result.data.get("not_found"):
                raise NotFound(result.message)
            raise ValidationError(result.message)

        if result.data["session"].closed:
            request.session.pop(key, None)
        else:
            _stash(request, result.data["session"], opening_rapport=opening_rapport)
        return Response(
            serialize_npc_session_state(
                result.data["session"],
                last_result_message=result.data.get("last_result_message", ""),
            ),
        )

    @extend_schema(
        request=InteractionEndRequestSerializer,
        responses={
            200: InteractionStateSerializer,
            400: OpenApiResponse(description="No puppeted character."),
            404: OpenApiResponse(description="No interaction in progress."),
        },
    )
    @action(detail=False, methods=["post"])
    def end(self, request: Request) -> Response:
        body = InteractionEndRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        character = self._acting_character()
        session = _rehydrate(request, character.pk)

        result = end_npc_interaction.run(actor=character, session=session)
        if not result.success:
            raise NotFound(result.message)

        request.session.pop(_session_key(character.pk), None)
        return Response(serialize_npc_session_state(result.data["session"]))


class OfferSummonsViewSet(ActingPersonaMixin, viewsets.ModelViewSet):
    """Directed-offer summonses (#2050).

    - GM/staff: create + list all summonses.
    - Players: list summonses directed at their active persona; respond via
      the ``respond`` action.
    """

    serializer_class = OfferSummonsSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = NPCServicesPagination
    queryset = OfferSummons.objects.select_related("offer__role", "target_persona").all()

    def get_queryset(self) -> object:
        """Staff sees all; players see only summonses directed at their persona."""
        qs = self.queryset
        user = self.request.user
        if user.is_staff:
            return qs
        # GMs see all (they create and manage summonses).
        if user.gm_profile_or_none is not None:
            return qs
        # Non-staff: scope to the sheet this tab acts as.
        persona = self.acting_persona
        if persona is None:
            return qs.none()
        sheet_data = persona.character_sheet
        # Private self-view: summonses addressed to any of the caller's
        # personas, so one sent to the primary still lists while the player
        # presents as an alt. No persona resolution, no cross-persona leak —
        # every face here belongs to the same sheet.
        return qs.filter(target_persona__character_sheet=sheet_data)

    def get_permissions(self) -> list:
        """Create is GM/staff only and a change is its creator's or staff's (#5034);
        list/retrieve/respond are open to authenticated users."""
        if self.action in ("create", "destroy", "update", "partial_update"):
            return [IsAuthenticated(), IsSummonsCreatorOrStaff()]
        return super().get_permissions()

    @extend_schema(
        request=OfferSummonsCreateSerializer,
        responses={
            201: OfferSummonsSerializer,
            400: OpenApiResponse(description="Validation error."),
            403: OpenApiResponse(description="Not a GM or staff."),
        },
    )
    def create(self, request: Request, *args: object, **kwargs: object) -> Response:
        from world.npc_services.summons import create_summons  # noqa: PLC0415

        body = OfferSummonsCreateSerializer(data=request.data)
        body.is_valid(raise_exception=True)

        gm_profile = request.user.gm_profile_or_none
        summons = create_summons(
            body.validated_data["offer"],
            body.validated_data["target_persona"],
            message=body.validated_data.get("message", ""),
            expires_at=body.validated_data.get("expires_at"),
            created_by=gm_profile,
        )

        serializer = OfferSummonsSerializer(summons)
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @extend_schema(
        request=SummonsRespondSerializer,
        responses={
            200: OpenApiResponse(description="Summons responded to."),
            400: OpenApiResponse(
                description="Summons is not pending or risk acknowledgement required."
            ),
            404: OpenApiResponse(description="Summons not found."),
        },
    )
    @action(detail=True, methods=["post"])
    def respond(self, request: Request, pk: int | str | None = None) -> Response:
        from world.npc_services.summons import (  # noqa: PLC0415
            SUMMONS_NOT_FOUND_MSG,
            respond_to_summons,
        )

        persona = self.acting_persona
        if persona is None:
            msg = "No puppeted character — log in and assume a character."
            raise ValidationError(msg)
        # Only a summons sent to one of this character's faces, as ``hire accept`` finds it
        # (``SummonsToYou``, #5034). A GM reads every summons but answers only their own.
        summons = OfferSummons.objects.filter(
            pk=pk, target_persona__character_sheet=persona.character_sheet
        ).first()
        if summons is None:
            raise NotFound(SUMMONS_NOT_FOUND_MSG)

        body = SummonsRespondSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        puppet = persona.character_sheet.character

        result = respond_to_summons(
            summons,
            puppet,
            accept=body.validated_data["accept"],
            acknowledge_risk=body.validated_data["acknowledge_risk"],
        )
        if result.not_found:
            raise NotFound(result.message)

        data: dict = {
            "success": result.success,
            "message": result.message,
        }
        if result.risk_tier is not None:
            data["risk_tier"] = result.risk_tier
            data["stake_summaries"] = list(result.stake_summaries)
            data["requires_risk_acknowledgement"] = True
        if result.instance_pk is not None:
            data["instance_pk"] = result.instance_pk
        return Response(data)


class RecordedProfileViewSet(ActingPersonaMixin, viewsets.ReadOnlyModelViewSet):
    """A player's Archive profile sittings (#2632).

    Lists the caller's own personas' recorded profiles (COMMISSIONED sittings
    + the permanent RECORDED archive). ``complete`` finalizes a COMMISSIONED
    sitting with the write-up text — it becomes the character's current
    description and archives forever. Public in-world Archive browsing is a
    future surface; this endpoint is owner-scoped.
    """

    queryset = RecordedProfile.objects.select_related("persona", "era").order_by("-created_at")
    serializer_class = RecordedProfileSerializer
    filterset_class = RecordedProfileFilterSet
    filter_backends = [DjangoFilterBackend]
    pagination_class = NPCServicesPagination
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if user.is_staff:
            return qs
        # The acting character's profiles (#5288: db_account is empty for a character
        # nobody is logged in as)
        persona = self.acting_persona
        if persona is None:
            return qs.none()
        return qs.filter(persona__character_sheet_id=persona.character_sheet_id)

    @extend_schema(
        request=RecordedProfileCompleteSerializer,
        responses={200: RecordedProfileSerializer},
    )
    @action(detail=True, methods=["post"])
    def complete(self, request: Request, pk: str | None = None) -> Response:
        """Finalize a commissioned sitting with the player-written profile text."""
        profile = self.get_object()
        input_serializer = RecordedProfileCompleteSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)
        try:
            profile = complete_recorded_profile(profile, input_serializer.validated_data["text"])
        except RecordedProfileError as exc:
            raise ValidationError(exc.user_message) from exc
        return Response(RecordedProfileSerializer(profile).data)


class NPCReactionLineViewSet(viewsets.ModelViewSet):
    """Staff CRUD over banded NPC reaction lines (#2632).

    The builder-facing authoring surface: place a functionary, add rows —
    per-role defaults (functionary null) or a placement's personal set.
    """

    queryset = NPCReactionLine.objects.select_related("role", "functionary").order_by(
        "role", "metric", "-band_floor"
    )
    serializer_class = NPCReactionLineSerializer
    filterset_class = NPCReactionLineFilterSet
    filter_backends = [DjangoFilterBackend]
    pagination_class = NPCServicesPagination
    permission_classes = [IsAuthenticated, IsAdminUser]


class StaffingProfileViewSet(viewsets.ModelViewSet):
    """Staff authoring CRUD for building-kind staffing profiles (#2827)."""

    queryset = StaffingProfile.objects.all()
    serializer_class = StaffingProfileSerializer
    permission_classes = [IsAuthenticated, IsAdminUser]
    pagination_class = NPCServicesPagination
    filterset_class = StaffingProfileFilterSet


class StaffingProfileLineViewSet(viewsets.ModelViewSet):
    """Staff authoring CRUD for staffing profile lines (#2827)."""

    queryset = StaffingProfileLine.objects.all()
    serializer_class = StaffingProfileLineSerializer
    permission_classes = [IsAuthenticated, IsAdminUser]
    pagination_class = NPCServicesPagination
    filterset_class = StaffingProfileLineFilterSet


class NpcLifecycleViewSet(viewsets.ViewSet):
    """Staff surfaces for the NPC tier ladder (#2827 phase 5)."""

    permission_classes = [IsAuthenticated, IsAdminUser]

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["get"])
    def candidates(self, request) -> Response:
        """NPC personas prominent enough to consider for standing tier."""
        from world.npc_services.lifecycle import standing_candidates  # noqa: PLC0415

        rows = [
            {"persona": p.pk, "name": p.name, "attachments": p.attachment_count}
            for p in standing_candidates()[:100]
        ]
        return Response({"candidates": rows})

    @extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["post"], url_path="promote-standing")
    def promote_standing(self, request) -> Response:
        """Give an NPC persona a body in a room (tier 3)."""
        from evennia_extensions.models import RoomProfile  # noqa: PLC0415
        from world.npc_services.lifecycle import (  # noqa: PLC0415
            LifecycleError,
            promote_to_standing,
        )
        from world.scenes.models import Persona  # noqa: PLC0415

        persona = Persona.objects.filter(pk=request.data.get("persona")).first()
        room = RoomProfile.objects.filter(pk=request.data.get("room")).first()
        if persona is None or room is None:
            return Response({"detail": "Unknown persona or room."}, status=400)
        try:
            promote_to_standing(persona, room)
        except LifecycleError as exc:
            return Response({"detail": exc.user_message}, status=400)
        return Response({"detail": f"{persona.name} now stands in the room."})

    @extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["post"])
    def demote(self, request) -> Response:
        """Retire an NPC's body back to a background placement (tier 1)."""
        from evennia_extensions.models import RoomProfile  # noqa: PLC0415
        from world.npc_services.lifecycle import demote_to_instantiated  # noqa: PLC0415
        from world.npc_services.models import NPCRole  # noqa: PLC0415
        from world.scenes.models import Persona  # noqa: PLC0415

        persona = Persona.objects.filter(pk=request.data.get("persona")).first()
        role = NPCRole.objects.filter(pk=request.data.get("role")).first()
        room = RoomProfile.objects.filter(pk=request.data.get("room")).first()
        if persona is None or role is None or room is None:
            return Response({"detail": "Unknown persona, role, or room."}, status=400)
        demote_to_instantiated(persona, role=role, room=room)
        return Response({"detail": f"{persona.name} melts back into the crowd."})

    @extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["post"])
    def graduate(self, request) -> Response:
        """Move an NPC sheet onto the claimable roster (tier 5)."""
        from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
        from world.npc_services.lifecycle import graduate_to_roster  # noqa: PLC0415

        sheet = CharacterSheet.objects.filter(pk=request.data.get("sheet")).first()
        if sheet is None:
            return Response({"detail": "Unknown sheet."}, status=400)
        entry = graduate_to_roster(sheet)
        return Response({"detail": f"{sheet.character} joins the roster.", "entry": entry.pk})


class PersonalityTraitViewSet(viewsets.ReadOnlyModelViewSet):
    """Active personality traits, for a GM or Guide picking what works on an NPC (#4418).

    Read-only; staff author the traits in the admin.
    """

    serializer_class = PersonalityTraitSerializer
    permission_classes = [IsGMOrGuide]
    pagination_class = NPCServicesPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = PersonalityTraitFilterSet

    def get_queryset(self):
        return (
            PersonalityTrait.objects.filter(is_active=True)
            .select_related("eased_check")
            .order_by("name", "pk")
        )
