"""ViewSet for combat encounter management."""

from __future__ import annotations

from dataclasses import asdict
from http import HTTPMethod
import logging
from typing import TYPE_CHECKING, Any, cast

from django.db.models import Prefetch, Q, QuerySet
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import OpenApiParameter, extend_schema
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.filters import SearchFilter
from rest_framework.mixins import CreateModelMixin, ListModelMixin, RetrieveModelMixin
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import BaseSerializer, Serializer
from rest_framework.viewsets import GenericViewSet, ReadOnlyModelViewSet

from actions.constants import ActionBackend
from actions.errors import ActionDispatchError
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef, ActionResult, DispatchResult
from web.api.mixins import ActingPersonaMixin
from world.areas.positioning.models import Position
from world.character_sheets.models import CharacterSheet
from world.combat.constants import (
    DuelChallengeStatus,
    EncounterType,
    OpponentStatus,
    OpponentTier,
    ParticipantStatus,
)
from world.combat.filters import (
    CombatEncounterFilter,
    CreatureTemplateFilter,
    DuelChallengeFilter,
    PlacementPersonaFilter,
    PlacementPickFilter,
)
from world.combat.models import (
    CombatEncounter,
    CombatOpponent,
    CombatParticipant,
    CombatRoundAction,
    ComboDefinition,
    ConsiderReading,
    CreaturePhaseTemplate,
    CreatureTemplate,
    DuelChallenge,
    EscalationCurve,
    PendingSelection,
    ThreatPool,
    clash_payload_queryset,
    engagement_lock_payload_queryset,
    opponent_payload_queryset,
    participant_payload_queryset,
)
from world.combat.permissions import (
    IsEncounterGMOrStaff,
    IsEncounterParticipant,
    IsInEncounterRoom,
)
from world.combat.serializers import (
    ACTIVE_CONDITIONS_CONTEXT_KEY,
    HARVEST_OFFERS_CONTEXT_KEY,
    MAGE_SCARS_CONTEXT_KEY,
    AddOpponentSerializer,
    AddParticipantSerializer,
    ConsiderReadingSerializer,
    CoverSerializer,
    CreatureTemplateSerializer,
    DigDeepSerializer,
    DuelChallengeSerializer,
    EncounterCreateSerializer,
    EncounterDetailSerializer,
    EncounterListSerializer,
    EncounterSettingsSerializer,
    EscalationCurveSerializer,
    InterposeSerializer,
    OpponentDefaultsResponseSerializer,
    OpponentStatBlockSerializer,
    OpponentTargetSerializer,
    ProposeLethalDuelSerializer,
    RallyResonanceChoiceSerializer,
    RallyResonancesQuerySerializer,
    RallySerializer,
    RemoveOpponentSerializer,
    RemoveParticipantSerializer,
    RoundActionSerializer,
    RoundComboSerializer,
    TauntTargetSerializer,
    ThreatPoolSerializer,
    UpgradeComboSerializer,
    UseItemSerializer,
)
from world.combat.services import (
    add_opponent,
    add_participant,
    end_encounter,
    remove_opponent,
    remove_participant,
    resolve_opponent_level,
    scan_round_combos,
    update_encounter_settings,
)
from world.combat.services.declarations.rally import rally_resonance_choices
from world.combat.services.encounter.participant import SeatRefusedError
from world.combat.services.encounter.pause import FightPausedError, toggle_pause
from world.combat.services.encounter.readiness import resolve_or_put_back
from world.conditions.models import ConditionInstance
from world.covenants.models import CovenantRole
from world.gm.permissions import IsGMOrStaff
from world.items.models import ItemInstance
from world.magic.services.harvest import harvest_offers
from world.magic.services.sight_reading import mage_scar_ids
from world.mechanics.models import Property
from world.scenes.constants import RoundStatus
from world.scenes.models import Persona, Scene
from world.societies.models import Organization
from world.standoffs.serializers import (
    PlacementContextQuerySerializer,
    PlacementContextSerializer,
    PlacementPickSerializer,
    StandoffMoraleRequestSerializer,
)
from world.standoffs.services.state import begin_round_or_break_standoff
from world.stories.pagination import StandardResultsSetPagination

if TYPE_CHECKING:
    from world.stories.models import Story

logger = logging.getLogger(__name__)

# Fixed error messages for API responses (never expose raw exception strings).
_ERR_NOT_PARTICIPANT = "Not a participant in this encounter."
_ERR_NO_ACTION = "No action declared for this round."
_ERR_ALREADY_JOINED = "Already in this encounter."
_ERR_CHARACTER_NOT_YOURS = "You do not currently play that character."
_ERR_ADD_PARTICIPANT = "Failed to add participant."
_ERR_DECLARE_FAILED = "Failed to declare action."
_ERR_INVALID_STATUS = "Encounter is not in a valid status for this action."
_ERR_ALREADY_COMPLETED = "Encounter is already completed."
_ERR_COMBO_UPGRADE = "Cannot upgrade to the requested combo."
_ERR_REMOVE_OPPONENT = "Opponent is not active in this encounter."


def _blank_opponent_level(
    encounter: CombatEncounter,
    *,
    persona_id: str | None,
    creature_template_id: str | None,
    account: AccountDB,
) -> int:
    """The level an opponent takes if its level is left blank (#5405).

    A named NPC this GM may not place is ignored, so the number never shows the level
    of a character who is not theirs to stand. So is an id that names nothing.
    """
    from actions.definitions.gm_combat import _resolve_opponent_persona  # noqa: PLC0415

    persona = None
    if persona_id and persona_id.isdecimal():
        resolved = _resolve_opponent_persona(encounter, int(persona_id), account)
        if not isinstance(resolved, ActionResult):
            persona = resolved
    template = None
    if creature_template_id and creature_template_id.isdecimal():
        template = CreatureTemplate.objects.filter(pk=int(creature_template_id)).first()
    return resolve_opponent_level(encounter, persona=persona, creature_template=template)


def _resonance_kwargs(serializer: Serializer) -> dict[str, int]:
    """The ``resonance_id`` a Rally or Dig deep request names (#5124), as dispatch kwargs."""
    resonance_id = serializer.validated_data.get("resonance_id")
    return {"resonance_id": resonance_id} if resonance_id is not None else {}


class DuelChallengeViewSet(ActingPersonaMixin, ReadOnlyModelViewSet):
    """Read-only inbox of the requesting player's PENDING duel challenges (#1180).

    Lists every PENDING ``DuelChallenge`` where the caller plays either the
    challenger or the challenged character, so the web UI can render the
    incoming-challenge prompt (and surface a player's outgoing challenges).
    ``?role=incoming|outgoing`` narrows to one side. Scoped to the caller's
    played characters, so it never leaks other players' challenges.
    """

    serializer_class = DuelChallengeSerializer
    queryset = DuelChallenge.objects.none()
    pagination_class = StandardResultsSetPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = DuelChallengeFilter
    permission_classes = [IsAuthenticated]

    def get_permissions(self) -> list:
        if self.action == "propose_lethal_duel":
            return [IsAuthenticated(), IsEncounterGMOrStaff()]
        return [IsAuthenticated()]

    def get_queryset(self) -> QuerySet[DuelChallenge]:
        user = self.request.user
        played_ids = user.played_character_sheet_ids
        if not played_ids:
            return DuelChallenge.objects.none()
        return (
            DuelChallenge.objects.filter(status=DuelChallengeStatus.PENDING)
            .filter(Q(challenger_sheet_id__in=played_ids) | Q(challenged_sheet_id__in=played_ids))
            .select_related(
                "challenger_sheet__character",
                "challenged_sheet__character",
                "challenger_persona",
                "challenged_persona",
            )
            .order_by("-created_at")
        )

    @extend_schema(request=ProposeLethalDuelSerializer, responses=DuelChallengeSerializer)
    @action(detail=False, methods=[HTTPMethod.POST])
    def propose_lethal_duel(self, request: Request, *args: object, **kwargs: object) -> Response:
        """GM proposes a lethal duel against a named PC (#3068).

        Creates a PENDING, ``is_lethal=True`` ``DuelChallenge`` — no
        ``CombatEncounter`` exists yet. The targeted PC must accept via the
        existing duel-challenge inbox (``accept``/``decline``, same as a
        PvP challenge) before ``create_lethal_duel`` ever runs; a GM cannot
        force this open. Gated to the named scene's GM/owner or staff
        (``IsEncounterGMOrStaff``, widened #3068), and held to the GM's danger limit
        like any encounter risk (#5729).
        """
        from world.combat.duels import (  # noqa: PLC0415
            create_lethal_duel_challenge,
            lethal_duel_problem,
        )

        problem = lethal_duel_problem(cast(AccountDB, request.user))
        if problem:
            return Response({"detail": problem}, status=status.HTTP_400_BAD_REQUEST)

        serializer = ProposeLethalDuelSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        scene = get_object_or_404(Scene, pk=data["scene"])
        challenged_sheet = get_object_or_404(CharacterSheet, pk=data["challenged_sheet_id"])
        pool = get_object_or_404(ThreatPool, pk=data["threat_pool_id"])

        room = scene.room or challenged_sheet.character.db_location
        if room is None:
            return Response(
                {"detail": "No room resolvable for this duel."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            challenge = create_lethal_duel_challenge(
                challenged_sheet,
                room,
                opponent_name=data["opponent_name"],
                tier=data["tier"],
                threat_pool=pool,
            )
        except ValueError:
            return Response(
                {"detail": "Could not propose the lethal duel; check the opponent tier."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        response_serializer = self.get_serializer(challenge)
        return Response(response_serializer.data, status=status.HTTP_201_CREATED)


class ThreatPoolViewSet(ReadOnlyModelViewSet):
    """Read-only catalog listing for the GM add-opponent picker (#3067).

    ThreatPool is authored content (a named NPC move-set, e.g. "Goblin
    Raiders") — not encounter- or scene-scoped — so this is a flat,
    unfiltered-by-default listing. Any authenticated user may browse it: the
    catalog itself carries nothing sensitive (no encounter state, no player
    data); the sensitive step is spawning an opponent with it, which stays
    gated by ``IsEncounterGMOrStaff`` on ``add_opponent``.
    """

    serializer_class = ThreatPoolSerializer
    queryset = ThreatPool.objects.all().order_by("name")
    pagination_class = StandardResultsSetPagination
    filter_backends = [SearchFilter]
    search_fields = ["name"]
    permission_classes = [IsAuthenticated]


class CreatureTemplateViewSet(ReadOnlyModelViewSet):
    """Read-only bestiary catalog browse for the GM spawn-from-template picker (#3424).

    Mirrors ``checks.CheckTypeViewSet``'s shape (django-filter ``search`` +
    exact-field filter, ``IsGMOrStaff``, standard pagination). Unlike
    ``ThreatPoolViewSet`` (open to any authenticated user — that catalog carries
    no spoiler-sensitive content), the bestiary names authored encounter design
    (boss identity, phase presence) a player shouldn't browse ahead of Consider
    readings / weakness research — see the #3424 spec's leak table.
    """

    queryset = (
        CreatureTemplate.objects.all()
        .select_related("threat_pool")
        .prefetch_related(
            Prefetch(
                "phase_templates",
                queryset=CreaturePhaseTemplate.objects.all(),
                to_attr="cached_phase_templates",
            )
        )
        .order_by("name")
    )
    serializer_class = CreatureTemplateSerializer
    permission_classes = [IsGMOrStaff]
    filter_backends = [DjangoFilterBackend]
    filterset_class = CreatureTemplateFilter
    pagination_class = StandardResultsSetPagination

    @extend_schema(
        parameters=[
            OpenApiParameter(
                "organization",
                int,
                required=False,
                description="Preview the rules inherited through this affiliation instead.",
            )
        ],
        responses=PlacementContextSerializer,
    )
    @action(detail=True, methods=[HTTPMethod.GET], url_path="placement-context")
    def placement_context(self, request: Request, pk: int | None = None) -> Response:
        """The template's standoff profile and inherited faction rules (#4361).

        Read by the beat dialog's and mission studio's placement fields, which show each
        edit beside the template's own value and offer each inherited rule a switch-off.
        """
        from world.standoffs.services.placement import template_context  # noqa: PLC0415

        template = self.get_object()
        # A preview argument of one detail action, not a list filter.
        query = PlacementContextQuerySerializer(data=request.query_params)  # noqa: USE_FILTERSET
        query.is_valid(raise_exception=True)
        organization = query.validated_data.get("organization")
        return Response(PlacementContextSerializer(template_context(template, organization)).data)


class PlacementOrganizationViewSet(ReadOnlyModelViewSet):
    """Organizations a placement can name as its affiliation (#4361), by name.

    The beat dialog's and mission studio's affiliation picker. Same gate as the bestiary
    (``IsGMOrStaff``). A covert organization's existence is itself a secret, so only
    staff see one here.
    """

    serializer_class = PlacementPickSerializer
    permission_classes = [IsGMOrStaff]
    filter_backends = [DjangoFilterBackend]
    filterset_class = PlacementPickFilter
    pagination_class = StandardResultsSetPagination

    def get_queryset(self) -> QuerySet[Organization]:
        queryset = Organization.objects.select_related("org_type").order_by("name")
        if not self.request.user.is_staff:
            queryset = queryset.exclude(is_covert=True)
        return queryset


class PlacementPropertyViewSet(ReadOnlyModelViewSet):
    """Properties a placement can add or edit as a drive (#4361), by name.

    The catalog GMs pick drives from (ADR-0110: GMs adapt authored rows, never invent).
    """

    serializer_class = PlacementPickSerializer
    permission_classes = [IsGMOrStaff]
    filter_backends = [DjangoFilterBackend]
    filterset_class = PlacementPickFilter
    pagination_class = StandardResultsSetPagination
    queryset = Property.objects.order_by("name")


class PlacementPersonaViewSet(ReadOnlyModelViewSet):
    """Named NPCs a GM may stand as an opponent (#4373), by name.

    The beat dialog's and the GM Add Opponent form's named NPC picker. ``?story=`` or
    ``?episode=`` (a story the caller runs, or one of its episodes) or ``?encounter=`` (an encounter
    on one of the story's beats, for its scene GMs) scopes it to the personas that story
    already uses (``story_npc_personas``). Staff see every persona when they name no story.
    A player character who opted in to being read and pressed is offered to any scene GM, with
    or without a story (#4441).
    """

    serializer_class = PlacementPickSerializer
    permission_classes = [IsGMOrStaff]
    filter_backends = [DjangoFilterBackend]
    filterset_class = PlacementPersonaFilter
    pagination_class = StandardResultsSetPagination

    def get_queryset(self) -> QuerySet[Persona]:
        from world.standoffs.services.character_profile import (  # noqa: PLC0415
            opted_in_personas,
        )
        from world.stories.permissions import user_owns_or_leads_story  # noqa: PLC0415
        from world.stories.services.cast import story_npc_personas  # noqa: PLC0415

        user = self.request.user
        story, encounter = self._story_and_encounter()
        if story is None:
            if user.is_staff:
                return Persona.objects.order_by("name")
            # An encounter outside any story has no cast, but its scene GMs may still stand a
            # player character who opted in (#4441).
            if (
                encounter is not None
                and encounter.scene is not None
                and encounter.scene.is_gm(user)
            ):
                return Persona.objects.filter(pk__in=opted_in_personas().values("pk")).order_by(
                    "name"
                )
            return Persona.objects.none()
        allowed = (
            user.is_staff
            or user_owns_or_leads_story(user, story)
            or (
                encounter is not None
                and encounter.scene is not None
                and encounter.scene.is_gm(user)
            )
        )
        if not allowed:
            return Persona.objects.none()
        # A player character who opted in to being read and pressed may be stood by any
        # GM (#4441).
        return Persona.objects.filter(
            Q(pk__in=story_npc_personas(story).values("pk"))
            | Q(pk__in=opted_in_personas().values("pk"))
        ).order_by("name")

    def _story_and_encounter(self) -> tuple[Story | None, CombatEncounter | None]:
        """The story the pick is for, and the encounter it came through (if any)."""
        from world.stories.models import Episode, Story  # noqa: PLC0415

        params = self.request.query_params
        story_id = params.get("story")
        if story_id and story_id.isdigit():
            return Story.objects.filter(pk=int(story_id)).first(), None
        episode_id = params.get("episode")
        if episode_id and episode_id.isdigit():
            episode = (
                Episode.objects.filter(pk=int(episode_id)).select_related("chapter__story").first()
            )
            return (episode.chapter.story if episode is not None else None), None
        encounter_id = params.get("encounter")
        if encounter_id and encounter_id.isdigit():
            encounter = (
                CombatEncounter.objects.filter(pk=int(encounter_id))
                .select_related("story_beat__episode__chapter__story", "scene")
                .first()
            )
            if encounter is not None and encounter.story_beat is not None:
                return encounter.story_beat.episode.chapter.story, encounter
            if encounter is not None:
                return None, encounter
        return None, None


class EscalationCurveViewSet(ReadOnlyModelViewSet):
    """Read-only escalation curve catalog for the GM settings picker (#3552).

    Mirrors ``CreatureTemplateViewSet``'s gate (``IsGMOrStaff``): a curve's
    name and description are authored encounter design a player should not
    browse. ``?search=`` matches the name.
    """

    serializer_class = EscalationCurveSerializer
    queryset = EscalationCurve.objects.all().order_by("name")
    permission_classes = [IsGMOrStaff]
    filter_backends = [SearchFilter]
    search_fields = ["name"]
    pagination_class = StandardResultsSetPagination


class CombatEncounterViewSet(
    ActingPersonaMixin, CreateModelMixin, RetrieveModelMixin, ListModelMixin, GenericViewSet
):
    """ViewSet for combat encounter lifecycle and player actions."""

    # No raw update or delete (#5034): an encounter changes only through its own actions,
    # which check the GM's risk cap and keep the fight's state whole.

    filter_backends = [DjangoFilterBackend]
    filterset_class = CombatEncounterFilter
    pagination_class = StandardResultsSetPagination

    def perform_create(self, serializer: BaseSerializer[CombatEncounter]) -> None:
        """Create the encounter, then apply the shared post-creation defaults (#3388).

        The room is always the scene's. The room defaulting and escalation-curve
        assignment live in ``world.combat.services.finalize_new_encounter``, shared
        with telnet's ``CreateEncounterAction`` so both callers get byte-identical
        behavior.
        """
        from world.combat.services import finalize_new_encounter  # noqa: PLC0415

        encounter = serializer.save()
        finalize_new_encounter(encounter, started_by=cast(AccountDB, self.request.user))

    @extend_schema(request=EncounterCreateSerializer, responses={201: EncounterDetailSerializer})
    def create(self, request: Request, *args: object, **kwargs: object) -> Response:
        """Create, then re-serialize through the prefetch-primed queryset (#3067).

        ``EncounterDetailSerializer`` reads the encounter's payload lists
        (``participants_cached`` and the rest). Re-fetching through
        ``_base_queryset()`` fills them and the room's position graph in a few
        batched queries; the bare instance ``perform_create`` leaves would load
        each lazily instead.
        """
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)
        encounter = self._base_queryset().get(pk=serializer.instance.pk)
        response = self._serialize_encounter(request, encounter)
        response.status_code = status.HTTP_201_CREATED
        for key, value in self.get_success_headers(serializer.data).items():
            response[key] = value
        return response

    def retrieve(self, request: Request, *args: object, **kwargs: object) -> Response:
        # A comment, not a docstring: a docstring here would replace the viewset's
        # description in the API schema. Serializes the encounter with this
        # request's active conditions in context.
        encounter = self.get_object()
        context = self.get_serializer_context()
        self._add_active_conditions(context, encounter)
        context[HARVEST_OFFERS_CONTEXT_KEY] = self._harvest_offers_by_opponent(request, encounter)
        return Response(self.get_serializer_class()(encounter, context=context).data)

    def get_permissions(self) -> list:
        if self.action in ("list", "retrieve"):
            return [IsAuthenticated()]
        if self.action == "resolve_selection":
            return [IsAuthenticated()]
        if self.action in (
            "ready",
            "my_action",
            "available_combos",
            "upgrade_combo",
            "revert_combo",
            "flee",
            "cover",
            "interpose",
            "use_item",
            "leave",
            "rally",
            "rally_resonances",
            "dig_deep",
            "demoralize",
            "taunt",
            "parley",
            "resolve_selection",
        ):
            return [IsAuthenticated(), IsEncounterParticipant()]
        if self.action == "join":
            return [IsAuthenticated(), IsInEncounterRoom()]
        # GM actions: create, begin_round, resolve_round, etc.
        return [IsAuthenticated(), IsEncounterGMOrStaff()]

    def get_serializer_class(self) -> type[Serializer]:
        if self.action == "list":
            return EncounterListSerializer
        if self.action == "create":
            return EncounterCreateSerializer
        return EncounterDetailSerializer

    def _active_conditions_by_object_id(
        self,
        encounter: CombatEncounter,
    ) -> dict[int, list[ConditionInstance]]:
        """Active ConditionInstances for every fighter in the payload, in one query.

        Keyed by the ObjectDB pk of each participant's character and each
        opponent's objectdb. The filter mirrors ``get_active_conditions``
        (suppression, select_related); visibility filtering and display-priority
        ordering run in the serializer. Loaded per request and passed through
        serializer context (ADR-0260), never left on the idmapper-shared ObjectDB
        (ADR-0263).
        """
        object_ids = {p.character_sheet.character_id for p in encounter.participants_cached}
        object_ids |= {
            o.objectdb_id for o in encounter.opponents_cached if o.objectdb_id is not None
        }
        not_suppressed = Q(is_suppressed=False) | Q(
            suppressed_until__isnull=False,
            suppressed_until__lt=timezone.now(),
        )
        rows = ConditionInstance.objects.filter(
            not_suppressed, target_id__in=object_ids
        ).select_related(
            "condition", "condition__category", "current_stage", "source_item__template"
        )
        by_object_id: dict[int, list[ConditionInstance]] = {}
        for row in rows:
            by_object_id.setdefault(row.target_id, []).append(row)
        return by_object_id

    def _base_queryset(self) -> QuerySet[CombatEncounter]:
        from world.areas.positioning.models import (  # noqa: PLC0415
            Position,
            PositionEdge,
            PositionFeature,
        )
        from world.companions.models import CompanionOrder  # noqa: PLC0415

        return CombatEncounter.objects.select_related(
            "scene", "room", "duel_winner__character"
        ).prefetch_related(
            Prefetch(
                "room__positions",
                queryset=Position.objects.order_by("pk")
                .select_related("rampart__element_profile", "terrain__art")
                .prefetch_related(
                    Prefetch(
                        "features",
                        queryset=PositionFeature.objects.select_related("feature_type__art"),
                        to_attr="features_cached",
                    ),
                    Prefetch(
                        "edges_as_a",
                        queryset=PositionEdge.objects.filter(is_passable=True),
                        to_attr="passable_edges_as_a",
                    ),
                    Prefetch(
                        "edges_as_b",
                        queryset=PositionEdge.objects.filter(is_passable=True),
                        to_attr="passable_edges_as_b",
                    ),
                    Prefetch(
                        "edges_as_a",
                        queryset=PositionEdge.objects.select_related(
                            "gating_challenge__template", "source_rampart"
                        ),
                        to_attr="all_edges_as_a",
                    ),
                ),
                to_attr="positions_cached",
            ),
            Prefetch(
                "companion_orders",
                queryset=CompanionOrder.objects.select_related("companion").order_by(
                    "companion_id", "id"
                ),
                to_attr="companion_orders_all_cached",
            ),
            Prefetch(
                "participants",
                queryset=participant_payload_queryset(),
                to_attr="participants_cached",
            ),
            Prefetch(
                "opponents",
                queryset=opponent_payload_queryset(),
                to_attr="opponents_cached",
            ),
            Prefetch(
                "clashes",
                queryset=clash_payload_queryset(),
                to_attr="clashes_cached",
            ),
            Prefetch(
                "engagement_locks",
                queryset=engagement_lock_payload_queryset(),
                to_attr="engagement_locks_cached",
            ),
        )

    def get_queryset(self) -> QuerySet[CombatEncounter]:
        qs = self._base_queryset().order_by("-created_at")
        if self.action in ("list", "retrieve"):
            return self._filter_readable(qs)
        return qs

    def _filter_readable(self, qs: QuerySet[CombatEncounter]) -> QuerySet[CombatEncounter]:
        """Restrict list/retrieve to encounters whose scene the caller may view.

        Every encounter carries a scene (#1236) and combat participation creates
        a SceneParticipation, so scene-visibility alone covers fighters — no
        participant union is needed. Action routes use the unfiltered base
        queryset and keep their own permission gates.
        """
        user = self.request.user
        if user.is_staff:
            return qs
        return qs.filter(scene__in=Scene.objects.viewable_by(user)).distinct()

    # --- GM Lifecycle Actions ---

    @action(detail=True, methods=[HTTPMethod.POST])
    def begin_round(self, request: Request, pk: int | None = None) -> Response:
        """Begin a new declaration phase."""
        encounter = self.get_object()
        try:
            began = begin_round_or_break_standoff(
                encounter, initiated_by_pc_side=None, opened_by_a_person=True
            )
        except ValueError:
            return Response(
                {"detail": _ERR_INVALID_STATUS},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not began:
            return Response(
                {"detail": "The standoff has already ended."},
                status=status.HTTP_409_CONFLICT,
            )
        # Service updates encounter in place via refresh_from_db
        return self._serialize_encounter(request, encounter)

    @action(detail=True, methods=[HTTPMethod.POST])
    def resolve_round(self, request: Request, pk: int | None = None) -> Response:
        """Resolve the current round.

        Each row resolution saves or deletes pops the encounter's matching list
        (#4784), so the response reloads only the lists that changed.
        """
        encounter = self.get_object()
        try:
            resolve_or_put_back(encounter)
        except (ActionDispatchError, FightPausedError) as exc:
            return Response(
                {"detail": exc.user_message},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except ValueError:
            return Response(
                {"detail": _ERR_INVALID_STATUS},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return self._serialize_encounter(request, encounter)

    @action(detail=True, methods=[HTTPMethod.POST])
    def add_participant(self, request: Request, pk: int | None = None) -> Response:
        """Add a PC to the encounter (GM action)."""
        encounter = self.get_object()
        serializer = AddParticipantSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        sheet = get_object_or_404(
            CharacterSheet,
            pk=serializer.validated_data["character_sheet_id"],
        )
        covenant_role = None
        role_id = serializer.validated_data.get("covenant_role_id")
        if role_id:
            covenant_role = get_object_or_404(CovenantRole, pk=role_id)
        try:
            add_participant(
                encounter,
                sheet,
                covenant_role=covenant_role,
            )
        except SeatRefusedError as exc:
            return Response(
                {"detail": exc.user_message},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception:
            logger.exception(
                "add_participant failed for encounter %s sheet %s", encounter.pk, sheet.pk
            )
            return Response(
                {"detail": _ERR_ADD_PARTICIPANT},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return self._serialize_encounter(request, encounter)

    @action(detail=True, methods=[HTTPMethod.POST])
    def remove_participant(
        self,
        request: Request,
        pk: int | None = None,
    ) -> Response:
        """Remove a PC from the encounter (GM action)."""
        encounter = self.get_object()
        serializer = RemoveParticipantSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        participant_id = serializer.validated_data["participant_id"]
        participant = get_object_or_404(
            CombatParticipant,
            pk=participant_id,
            encounter=encounter,
        )
        remove_participant(participant, by_gm=True)
        return self._serialize_encounter(request, encounter)

    @extend_schema(request=AddOpponentSerializer)
    @action(detail=True, methods=[HTTPMethod.POST])
    def add_opponent(self, request: Request, pk: int | None = None) -> Response:
        """Add an NPC opponent to the encounter (GM action)."""
        from world.combat.scaling import NPCUnderCustodyError  # noqa: PLC0415

        encounter = self.get_object()
        serializer = AddOpponentSerializer(
            data=request.data,
            context={"encounter": encounter, "request": request},
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        pool = get_object_or_404(ThreatPool, pk=data["threat_pool_id"])
        position = None
        position_id = data.get("position_id")
        if position_id is not None:
            position = get_object_or_404(Position, pk=position_id)
        # #2001 Task 5: this is a GM-facing web path (not action-dispatch), so
        # the requesting account is threaded directly rather than resolved
        # from a puppeted actor; a named NPC (#4373) goes through
        # add_opponent's custody APPEAR gate with it.
        try:
            add_opponent(
                encounter,
                name=data["name"],
                tier=data["tier"],
                max_health=data.get("max_health"),
                threat_pool=pool,
                description=data.get("description", ""),
                soak_value=data.get("soak_value"),
                probing_threshold=data.get("probing_threshold"),
                level=data.get("level"),
                acting_account=cast(AccountDB, request.user),
                position=position,
                persona=data.get("persona"),
            )
        except NPCUnderCustodyError as exc:
            return Response(
                {"detail": exc.user_message},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return self._serialize_encounter(request, encounter)

    @action(detail=True, methods=[HTTPMethod.POST])
    def remove_opponent(self, request: Request, pk: int | None = None) -> Response:
        """Remove an NPC opponent from the encounter (GM action, #3382)."""
        encounter = self.get_object()
        serializer = RemoveOpponentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        opponent_id = serializer.validated_data["opponent_id"]
        opponent = get_object_or_404(
            CombatOpponent,
            pk=opponent_id,
            encounter=encounter,
        )
        try:
            remove_opponent(opponent)
        except ValueError:
            return Response(
                {"detail": _ERR_REMOVE_OPPONENT},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return self._serialize_encounter(request, encounter)

    @extend_schema(
        parameters=[
            OpenApiParameter("tier", str, OpenApiParameter.QUERY, required=True),
            OpenApiParameter("persona_id", int, OpenApiParameter.QUERY),
            OpenApiParameter("creature_template_id", int, OpenApiParameter.QUERY),
        ],
        responses=OpponentDefaultsResponseSerializer,
    )
    @action(
        detail=True,
        methods=[HTTPMethod.GET],
        url_path="opponent-defaults",
        permission_classes=[IsAuthenticated, IsEncounterGMOrStaff],
    )
    def opponent_defaults(self, request: Request, pk: int | None = None) -> Response:
        """Preview the scaling formula output for a given tier (GM action).

        Returns the computed OpponentStatBlock fields alongside ``stakes_ok``
        and ``stakes_message`` so the GM can see both the stat budget and
        whether the stakes gate would block a real add_opponent call.

        Query params:
            tier: An ``OpponentTier`` value (required).
            persona_id: A named NPC the opponent would be (#5405). Ignored unless this
                GM may place them.
            creature_template_id: The bestiary creature it would be spawned from.

        ``blank_level`` is the level the opponent takes if the level is left blank.

        Returns:
            200 with block fields + ``stakes_ok`` + ``stakes_message`` (never 400
            for the stakes gate — preview must explain the gate, not block).
            400 when ``tier`` is missing or not a valid ``OpponentTier``.
        """
        from world.combat.scaling import (  # noqa: PLC0415
            StakesRequirementError,
            compute_opponent_stat_block,
            validate_stakes_requirement,
        )

        # Resolve the object first so non-GMs get 403 before tier validation.
        encounter = self.get_object()

        tier = request.query_params.get("tier")  # noqa: USE_FILTERSET
        valid_tiers = {choice[0] for choice in OpponentTier.choices}
        if not tier or tier not in valid_tiers:
            return Response(
                {"tier": f"Must be one of: {', '.join(sorted(valid_tiers))}."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        block = compute_opponent_stat_block(tier, encounter)

        stakes_ok: bool
        stakes_message: str
        try:
            validate_stakes_requirement(encounter, cast(AccountDB, request.user))
            stakes_ok = True
            stakes_message = ""
        except StakesRequirementError as exc:
            stakes_ok = False
            stakes_message = exc.user_message

        data = {
            **OpponentStatBlockSerializer(block).data,
            "stakes_ok": stakes_ok,
            "stakes_message": stakes_message,
            "blank_level": _blank_opponent_level(
                encounter,
                persona_id=request.query_params.get("persona_id"),  # noqa: USE_FILTERSET
                creature_template_id=request.query_params.get(  # noqa: USE_FILTERSET
                    "creature_template_id"
                ),
                account=cast(AccountDB, request.user),
            ),
        }
        return Response(data, status=status.HTTP_200_OK)

    @action(detail=True, methods=[HTTPMethod.POST])
    def pause(self, request: Request, pk: int | None = None) -> Response:
        """Pause or unpause the encounter timer."""
        encounter = self.get_object()
        toggle_pause(encounter)
        # save() updates the identity map — no re-fetch needed
        return self._serialize_encounter(request, encounter)

    @action(detail=True, methods=[HTTPMethod.PATCH], url_path="settings")
    def update_settings(self, request: Request, pk: int | None = None) -> Response:
        """GM: change stakes/risk/pace/timer on a live encounter (#3383).

        Named ``update_settings`` rather than ``settings`` — ``APIView`` sets a
        class attribute ``settings = api_settings`` (DRF's own settings
        accessor, read by ``get_format_suffix``/``get_exception_handler``/etc.
        via ``self.settings``); a same-named action method would shadow it on
        the instance and break every other action on this ViewSet with
        ``AttributeError: 'function' object has no attribute '...'``. The URL
        stays ``/api/combat/{id}/settings/`` via ``url_path``.
        """
        encounter = self.get_object()
        serializer = EncounterSettingsSerializer(
            data=request.data, partial=True, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        update_encounter_settings(encounter, **serializer.validated_data)
        return self._serialize_encounter(request, encounter)

    @extend_schema(request=StandoffMoraleRequestSerializer, responses=EncounterDetailSerializer)
    @action(detail=True, methods=[HTTPMethod.POST], url_path="standoff-morale")
    def standoff_morale(self, request: Request, pk: int | None = None) -> Response:
        """GM: shake or steady one standoff group by one morale state, with a reason (#4354)."""
        from actions.definitions.gm_standoff import GMStandoffMoraleAction  # noqa: PLC0415

        encounter = self.get_object()
        body = StandoffMoraleRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        group = get_object_or_404(
            encounter.standoff_groups.all(), pk=body.validated_data["group_id"]
        )
        result = GMStandoffMoraleAction().run(
            actor=None,
            account=request.user,
            group_id=group.pk,
            direction=body.validated_data["direction"],
            reason=body.validated_data["reason"],
        )
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return self._serialize_encounter(request, encounter)

    @extend_schema(request=None, responses=EncounterDetailSerializer)
    @action(detail=True, methods=[HTTPMethod.POST], url_path="open-standoff")
    def open_standoff(self, request: Request, pk: int | None = None) -> Response:
        """GM: open a standoff on an encounter that has not begun round one (#4354)."""
        from actions.definitions.gm_standoff import GMOpenStandoffAction  # noqa: PLC0415

        encounter = self.get_object()
        result = GMOpenStandoffAction().run(
            actor=None, account=request.user, encounter_id=encounter.pk
        )
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return self._serialize_encounter(request, encounter)

    @action(detail=True, methods=[HTTPMethod.POST])
    def end(self, request: Request, pk: int | None = None) -> Response:
        """GM: force-end the encounter as ABANDONED (#876)."""
        encounter = self.get_object()
        if encounter.status == RoundStatus.COMPLETED:
            return Response(
                {"detail": _ERR_ALREADY_COMPLETED},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            end_encounter(encounter)
        except ValueError:
            # Concurrent double-end: the seam's atomic guard fired after our
            # status read. Re-check so an unrelated ValueError from the seam's
            # tail isn't misreported as already-completed.
            encounter.refresh_from_db()
            if encounter.status != RoundStatus.COMPLETED:
                raise
            return Response(
                {"detail": _ERR_ALREADY_COMPLETED},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return self._serialize_encounter(request, encounter)

    # --- Player Actions ---

    @action(detail=True, methods=[HTTPMethod.POST])
    def ready(self, request: Request, pk: int | None = None) -> Response:
        """Toggle ready status for the current round."""
        encounter = self.get_object()
        participant = self._get_participant(request, encounter)
        if not participant:
            return Response(
                {"detail": _ERR_NOT_PARTICIPANT},
                status=status.HTTP_403_FORBIDDEN,
            )
        from world.combat.services.declarations.round_action import (  # noqa: PLC0415
            has_declared_this_round,
        )

        # A declared object action (a set-off) is a declared action too (#4154).
        if not has_declared_this_round(participant, encounter.round_number):
            return Response(
                {"detail": _ERR_NO_ACTION},
                status=status.HTTP_400_BAD_REQUEST,
            )
        self._dispatch_combat_action(participant.character_sheet.character, "combat_ready")
        return self._serialize_encounter(request, encounter)

    @action(detail=True, methods=[HTTPMethod.GET])
    def my_action(self, request: Request, pk: int | None = None) -> Response:
        """Get the current user's action for this round."""
        encounter = self.get_object()
        participant = self._get_participant(request, encounter)
        if not participant:
            return Response(
                {"detail": _ERR_NOT_PARTICIPANT},
                status=status.HTTP_403_FORBIDDEN,
            )
        action_obj = self._current_round_action(participant, encounter)
        if not action_obj:
            return Response(None)
        context = {"request": request, "view": self}
        return Response(RoundActionSerializer(action_obj, context=context).data)

    @extend_schema(responses={200: RoundComboSerializer(many=True)})
    @action(detail=True, methods=[HTTPMethod.GET], pagination_class=None, filter_backends=[])
    def available_combos(
        self,
        request: Request,
        pk: int | None = None,
    ) -> Response:
        """List the combos taking shape this round, slot by slot (#3553).

        Complete fills are the upgrade candidates; partial fills of a known
        combo show which slots are still open.
        """
        encounter = self.get_object()
        combos = scan_round_combos(encounter, encounter.round_number)
        return Response(RoundComboSerializer(combos, many=True).data)

    @action(detail=True, methods=[HTTPMethod.POST])
    def upgrade_combo(self, request: Request, pk: int | None = None) -> Response:
        """Upgrade own action to a combo."""
        encounter = self.get_object()
        participant = self._get_participant(request, encounter)
        if not participant:
            return Response(
                {"detail": _ERR_NOT_PARTICIPANT},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = UpgradeComboSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        combo_id = serializer.validated_data["combo_id"]
        get_object_or_404(ComboDefinition, pk=combo_id)
        current_action = self._current_round_action(participant, encounter)
        if not current_action:
            return Response(
                {"detail": _ERR_NO_ACTION},
                status=status.HTTP_400_BAD_REQUEST,
            )
        result = self._dispatch_combat_action(
            participant.character_sheet.character,
            "combat_combo",
            {"combo_id": combo_id},
        )
        if not self._action_succeeded(result):
            return Response(
                {"detail": _ERR_COMBO_UPGRADE},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return self._serialize_encounter(request, encounter)

    @action(detail=True, methods=[HTTPMethod.POST])
    def revert_combo(self, request: Request, pk: int | None = None) -> Response:
        """Revert combo upgrade on own action."""
        encounter = self.get_object()
        participant = self._get_participant(request, encounter)
        if not participant:
            return Response(
                {"detail": _ERR_NOT_PARTICIPANT},
                status=status.HTTP_403_FORBIDDEN,
            )
        current_action = self._current_round_action(participant, encounter)
        if not current_action:
            return Response(
                {"detail": _ERR_NO_ACTION},
                status=status.HTTP_400_BAD_REQUEST,
            )
        self._dispatch_combat_action(participant.character_sheet.character, "combat_revert")
        return self._serialize_encounter(request, encounter)

    # --- Participation ---

    @action(detail=True, methods=[HTTPMethod.POST])
    def join(self, request: Request, pk: int | None = None) -> Response:
        """Player self-joins the encounter as the character the request acts as.

        There is no request body: the character is the tab's own
        (``acting_persona``), a character the account may play. A request that
        acts as no character is refused with 403.

        **No staff bypass.** Staff users who want to put a character into an
        encounter use the GM-side ``add_participant`` action, which names any
        character_sheet. ``join`` is the self-service "act as my own
        character" entry point and applies to staff identically to players.
        """
        encounter = self.get_object()
        persona = self.acting_persona
        if persona is None:
            return Response(
                {"detail": _ERR_CHARACTER_NOT_YOURS},
                status=status.HTTP_403_FORBIDDEN,
            )
        sheet = persona.character_sheet
        result = self._dispatch_combat_action(
            sheet.character,
            "combat_join",
            {"encounter_id": encounter.pk, "character_sheet_id": sheet.pk},
        )
        if not self._action_succeeded(result):
            return Response(
                {"detail": _ERR_ALREADY_JOINED},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return self._serialize_encounter(request, encounter)

    @action(detail=True, methods=[HTTPMethod.POST])
    def flee(self, request: Request, pk: int | None = None) -> Response:
        """Declare intent to flee.

        Creates a passives-only action with maneuver=FLEE. Flee resolves as
        a check at round resolution; the participant remains ACTIVE until then.
        """
        encounter = self.get_object()
        participant = self._get_participant(request, encounter)
        if not participant:
            return Response(
                {"detail": _ERR_NOT_PARTICIPANT},
                status=status.HTTP_403_FORBIDDEN,
            )
        result = self._dispatch_combat_action(participant.character_sheet.character, "combat_flee")
        if not self._action_succeeded(result):
            return Response(
                {"detail": _ERR_DECLARE_FAILED},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return self._serialize_encounter(request, encounter)

    @action(detail=True, methods=[HTTPMethod.POST])
    def leave(self, request: Request, pk: int | None = None) -> Response:
        """Player voluntarily leaves an Open Encounter between rounds.

        Only valid in BETWEEN_ROUNDS status. If the departing player is the last
        active participant, the encounter completes as ABANDONED.
        """
        encounter = self.get_object()
        participant = self._get_participant(request, encounter)
        if not participant:
            return Response(
                {"detail": _ERR_NOT_PARTICIPANT},
                status=status.HTTP_403_FORBIDDEN,
            )
        result = self._dispatch_combat_action(participant.character_sheet.character, "combat_leave")
        if not self._action_succeeded(result):
            return Response(
                {"detail": _ERR_INVALID_STATUS},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return self._serialize_encounter(request, encounter)

    @action(detail=True, methods=[HTTPMethod.POST])
    def cover(self, request: Request, pk: int | None = None) -> Response:
        """Declare a covering maneuver for an ally.

        Creates a passives-only action with maneuver=COVER and
        focused_ally_target set to the named ally. The participant remains
        ACTIVE; cover resolves at round resolution as a bonus to the ally's
        flee check.
        """
        encounter = self.get_object()
        participant = self._get_participant(request, encounter)
        if not participant:
            return Response(
                {"detail": _ERR_NOT_PARTICIPANT},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = CoverSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ally_id = serializer.validated_data["ally_participant_id"]
        ally = get_object_or_404(CombatParticipant, pk=ally_id, encounter=encounter)
        result = self._dispatch_combat_action(
            participant.character_sheet.character,
            "combat_cover",
            {"ally_participant_id": ally.pk},
        )
        if not self._action_succeeded(result):
            return Response(
                {"detail": _ERR_DECLARE_FAILED},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return self._serialize_encounter(request, encounter)

    @action(detail=True, methods=[HTTPMethod.POST])
    def use_item(self, request: Request, pk: int | None = None) -> Response:
        """Declare using a held on-use item as this round's action (#2023, #2120).

        A primary maneuver with maneuver=USE_ITEM and item_instance set to the
        named ``ItemInstance`` -- mutually exclusive with a declared focused
        technique, unlike the passives-only cover/interpose declarations. At
        most one of ``target_participant_id`` (an ally) / ``target_opponent_id``
        (an NPC opponent) may be supplied.
        """
        encounter = self.get_object()
        participant = self._get_participant(request, encounter)
        if not participant:
            return Response(
                {"detail": _ERR_NOT_PARTICIPANT},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = UseItemSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        item_instance = get_object_or_404(
            ItemInstance, pk=serializer.validated_data["item_instance_id"]
        )
        ally_id = serializer.validated_data.get("target_participant_id")
        opponent_id = serializer.validated_data.get("target_opponent_id")
        action_kwargs: dict = {"item_instance_id": item_instance.pk}
        if ally_id is not None:
            ally = get_object_or_404(CombatParticipant, pk=ally_id, encounter=encounter)
            action_kwargs["ally_participant_id"] = ally.pk
        elif opponent_id is not None:
            opponent = get_object_or_404(CombatOpponent, pk=opponent_id, encounter=encounter)
            action_kwargs["opponent_id"] = opponent.pk
        result = self._dispatch_combat_action(
            participant.character_sheet.character,
            "combat_use",
            action_kwargs,
        )
        if not self._action_succeeded(result):
            return Response(
                {"detail": _ERR_DECLARE_FAILED},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return self._serialize_encounter(request, encounter)

    @action(detail=True, methods=[HTTPMethod.POST])
    def interpose(self, request: Request, pk: int | None = None) -> Response:
        """Declare an interposing maneuver, optionally guarding a named ally.

        Creates a passives-only action with maneuver=INTERPOSE. When
        ``ally_participant_id`` is omitted or null, the participant guards any
        ally hit this round (``focused_ally_target=None``). When provided, the
        ally must be an active participant in this encounter.
        """
        encounter = self.get_object()
        participant = self._get_participant(request, encounter)
        if not participant:
            return Response(
                {"detail": _ERR_NOT_PARTICIPANT},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = InterposeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ally_id = serializer.validated_data.get("ally_participant_id")
        ally = (
            get_object_or_404(CombatParticipant, pk=ally_id, encounter=encounter)
            if ally_id is not None
            else None
        )
        result = self._dispatch_combat_action(
            participant.character_sheet.character,
            "combat_interpose",
            {"ally_participant_id": ally.pk if ally is not None else None},
        )
        if not self._action_succeeded(result):
            return Response(
                {"detail": _ERR_DECLARE_FAILED},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return self._serialize_encounter(request, encounter)

    @extend_schema(request=RallySerializer, responses=EncounterDetailSerializer)
    @action(detail=True, methods=[HTTPMethod.POST])
    def rally(self, request: Request, pk: int | None = None) -> Response:
        """Declare a rallying maneuver to inspire an ally (#2015).

        Requires ``ally_participant_id`` — the PK of the active ally to inspire.
        """
        encounter = self.get_object()
        participant = self._get_participant(request, encounter)
        if not participant:
            return Response(
                {"detail": _ERR_NOT_PARTICIPANT},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = RallySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ally_id = serializer.validated_data.get("ally_participant_id")
        ally = get_object_or_404(CombatParticipant, pk=ally_id, encounter=encounter)
        result = self._dispatch_combat_action(
            participant.character_sheet.character,
            "rally",
            {"ally_participant_id": ally.pk, **_resonance_kwargs(serializer)},
        )
        if not self._action_succeeded(result):
            return Response(
                {"detail": _ERR_DECLARE_FAILED},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return self._serialize_encounter(request, encounter)

    @extend_schema(
        parameters=[
            OpenApiParameter("ally", int, required=True, description="The ally's participant id.")
        ],
        responses=RallyResonanceChoiceSerializer(many=True),
    )
    @action(
        detail=True,
        methods=[HTTPMethod.GET],
        url_path="rally-resonances",
        # One ally's resonances: a short list bounded by what one character holds.
        pagination_class=None,
        filter_backends=[],
    )
    def rally_resonances(self, request: Request, pk: int | None = None) -> Response:
        """The resonances of one ally a Rally may name, and whether each is kindled (#5124).

        Names and a kindled flag, never how strongly. Read for the ally the rallier has
        picked, so the polled encounter payload carries no kindling evaluation. Only an active
        fighter may ask, only about another active fighter, and never in a PvP duel, where
        the other fighter is the opponent. A finished fight returns nothing, as a duel does.
        """
        encounter = self.get_object()
        participant = self._get_participant(request, encounter)
        if participant is None or participant.status != ParticipantStatus.ACTIVE:
            return Response({"detail": _ERR_NOT_PARTICIPANT}, status=status.HTTP_403_FORBIDDEN)
        # A lookup argument of one detail action, not a list filter.
        query = RallyResonancesQuerySerializer(data=request.query_params)  # noqa: USE_FILTERSET
        query.is_valid(raise_exception=True)
        ally = get_object_or_404(
            CombatParticipant,
            pk=query.validated_data["ally"],
            encounter=encounter,
            status=ParticipantStatus.ACTIVE,
        )
        finished = encounter.status == RoundStatus.COMPLETED
        if ally.pk == participant.pk or finished or encounter.encounter_type == EncounterType.DUEL:
            return Response([])
        return Response(
            RallyResonanceChoiceSerializer(rally_resonance_choices(ally), many=True).data
        )

    @extend_schema(request=DigDeepSerializer, responses=EncounterDetailSerializer)
    @action(detail=True, methods=[HTTPMethod.POST], url_path="dig-deep")
    def dig_deep(self, request: Request, pk: int | None = None) -> Response:
        """Dig deep: roll resolve to raise your own intensity (#4738).

        An immediate act, once a round. A refusal carries the rules' own message.
        """
        encounter = self.get_object()
        participant = self._get_participant(request, encounter)
        if not participant:
            return Response(
                {"detail": _ERR_NOT_PARTICIPANT},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = DigDeepSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = self._dispatch_combat_action(
            participant.character_sheet.character,
            "combat_dig_deep",
            _resonance_kwargs(serializer),
        )
        if not self._action_succeeded(result):
            detail = result.detail.message if isinstance(result.detail, ActionResult) else ""
            return Response(
                {"detail": detail or _ERR_DECLARE_FAILED},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return self._serialize_encounter(request, encounter)

    @action(detail=True, methods=[HTTPMethod.POST])
    def demoralize(self, request: Request, pk: int | None = None) -> Response:
        """Declare a demoralizing maneuver against an opponent (#2015).

        Requires ``opponent_id`` — the PK of the active opponent to demoralize.
        """
        encounter = self.get_object()
        participant = self._get_participant(request, encounter)
        if not participant:
            return Response(
                {"detail": _ERR_NOT_PARTICIPANT},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = OpponentTargetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        opponent_id = serializer.validated_data.get("opponent_id")
        get_object_or_404(CombatOpponent, pk=opponent_id, encounter=encounter)
        result = self._dispatch_combat_action(
            participant.character_sheet.character,
            "combat_demoralize",
            {"opponent_id": opponent_id},
        )
        if not self._action_succeeded(result):
            return Response(
                {"detail": _ERR_DECLARE_FAILED},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return self._serialize_encounter(request, encounter)

    @extend_schema(request=TauntTargetSerializer, responses=EncounterDetailSerializer)
    @action(detail=True, methods=[HTTPMethod.POST])
    def taunt(self, request: Request, pk: int | None = None) -> Response:
        """Declare the round's Taunt at an opponent or another fighter (#2015, #4737, #5328).

        Requires exactly one of ``opponent_id`` (an active opponent, drawing its aggro)
        or ``participant_id`` (another fighter, who rolls Composure against it). The same
        ``taunt`` action a scene uses declares it, so a fighter who has closed Taunting
        refuses it with her consent line.
        """
        encounter = self.get_object()
        participant = self._get_participant(request, encounter)
        if not participant:
            return Response(
                {"detail": _ERR_NOT_PARTICIPANT},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = TauntTargetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        opponent_id = serializer.validated_data.get("opponent_id")
        ally_id = serializer.validated_data.get("participant_id")
        if ally_id is not None:
            ally = get_object_or_404(CombatParticipant, pk=ally_id, encounter=encounter)
            action_kwargs: dict = {"ally_participant_id": ally.pk}
        else:
            get_object_or_404(CombatOpponent, pk=opponent_id, encounter=encounter)
            action_kwargs = {"opponent_id": opponent_id}
        result = self._dispatch_combat_action(
            participant.character_sheet.character,
            "taunt",
            action_kwargs,
        )
        if not self._action_succeeded(result):
            detail = result.detail.message if isinstance(result.detail, ActionResult) else ""
            return Response(
                {"detail": detail or _ERR_DECLARE_FAILED},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return self._serialize_encounter(request, encounter)

    @action(detail=True, methods=[HTTPMethod.POST])
    def parley(self, request: Request, pk: int | None = None) -> Response:
        """Declare a parley attempt against an opponent (#2015).

        Requires ``opponent_id`` — the PK of the active opponent to parley with.
        """
        encounter = self.get_object()
        participant = self._get_participant(request, encounter)
        if not participant:
            return Response(
                {"detail": _ERR_NOT_PARTICIPANT},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = OpponentTargetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        opponent_id = serializer.validated_data.get("opponent_id")
        get_object_or_404(CombatOpponent, pk=opponent_id, encounter=encounter)
        result = self._dispatch_combat_action(
            participant.character_sheet.character,
            "combat_parley",
            {"opponent_id": opponent_id},
        )
        if not self._action_succeeded(result):
            return Response(
                {"detail": _ERR_DECLARE_FAILED},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return self._serialize_encounter(request, encounter)

    @action(detail=True, methods=[HTTPMethod.POST], url_path="resolve-selection")
    def resolve_selection(self, request: Request, pk: int | None = None) -> Response:
        """Resolve a player-owned specialist choice from the browser (#3915)."""
        encounter = self.get_object()
        selection_id = request.data.get("selection_id")
        option_id = request.data.get("option_id")
        if not isinstance(selection_id, int) or not isinstance(option_id, str):
            return Response({"detail": "A selection and option are required."}, status=400)
        selection = get_object_or_404(
            PendingSelection.objects.select_related("participant__character_sheet"),
            pk=selection_id,
            encounter=encounter,
        )
        participant = self._get_participant(request, encounter)
        if participant is None or (
            not request.user.is_staff
            and not encounter.scene.is_gm(request.user)
            and selection.participant_id != participant.pk
        ):
            return Response({"detail": _ERR_NOT_PARTICIPANT}, status=status.HTTP_403_FORBIDDEN)
        from world.combat.constants import SelectionType  # noqa: PLC0415

        if selection.selection_type != SelectionType.WEAKNESS:
            return Response({"detail": "This selection cannot be resolved here."}, status=400)
        from world.covenants.weakness import resolve_weakness_selection  # noqa: PLC0415

        if not resolve_weakness_selection(selection, option_id):
            return Response(
                {"detail": "That specialist choice is no longer available."}, status=400
            )
        return self._serialize_encounter(request, encounter)

    @action(
        detail=True,
        methods=[HTTPMethod.GET],
        url_path=r"consider/(?P<opponent_pk>\d+)",
    )
    def consider(
        self,
        request: Request,
        pk: int | None = None,
        opponent_pk: str | None = None,
    ) -> Response:
        """Assess an opponent's threat level (#2716).

        GET /api/combat/encounters/<pk>/consider/<opponent_pk>/
        Returns narrative prose — never the check mechanics.
        """
        from world.combat.consider import consider_opponent  # noqa: PLC0415

        encounter = self.get_object()
        opponent = get_object_or_404(CombatOpponent, pk=opponent_pk, encounter=encounter)
        participant = self._get_participant(request, encounter)
        if not participant:
            return Response(
                {"detail": _ERR_NOT_PARTICIPANT},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Check for cached reading before running the check.
        is_cached = ConsiderReading.objects.filter(
            participant=participant, opponent=opponent
        ).exists()

        reading = consider_opponent(participant, opponent)
        serializer = ConsiderReadingSerializer(reading, context={"is_cached": is_cached})
        return Response(serializer.data)

    # --- Helpers ---

    def _viewer_character_ids(self, request: Request) -> frozenset[int]:
        """Return character_sheet ids the request user currently plays.

        Reads the cached property on ``request.user`` (the ``Account``
        typeclass exposes ``played_character_sheet_ids``); falls back to
        an empty set for anonymous / non-Account users.
        """
        try:
            return request.user.played_character_sheet_ids
        except AttributeError:
            return frozenset()

    def _serialize_encounter(
        self,
        request: Request,
        encounter: CombatEncounter,
    ) -> Response:
        """Serialize the encounter as-is — no re-fetch.

        The payload lists (``participants_cached`` and the rest) are cached
        properties that each row's save() or delete() pops (#4784), so an
        action that added, removed or changed a row is reflected here without
        touching the list.
        """
        context = self._build_serializer_context(request, encounter)
        return Response(
            EncounterDetailSerializer(encounter, context=context).data,
        )

    def _build_serializer_context(
        self,
        request: Request,
        encounter: CombatEncounter,
    ) -> dict:
        """Build serializer context with pre-computed, cached values.

        Computes viewer_character_ids and is_gm once. All serializers
        and nested serializers read from this context — zero redundant
        queries.
        """
        context: dict = {"request": request, "view": self}
        context["viewer_character_ids"] = self._viewer_character_ids(request)

        is_gm = False
        if request.user.is_authenticated and not request.user.is_staff and encounter.scene:
            is_gm = encounter.scene.is_gm(request.user)
        context["is_gm"] = bool(request.user.is_authenticated and request.user.is_staff) or is_gm
        self._add_active_conditions(context, encounter)
        context[HARVEST_OFFERS_CONTEXT_KEY] = self._harvest_offers_by_opponent(request, encounter)

        return context

    def _add_active_conditions(self, context: dict, encounter: CombatEncounter) -> None:
        """Put every fighter's active conditions, and which of them are Mage Scars, in context."""
        by_object_id = self._active_conditions_by_object_id(encounter)
        context[ACTIVE_CONDITIONS_CONTEXT_KEY] = by_object_id
        context[MAGE_SCARS_CONTEXT_KEY] = mage_scar_ids(
            row.condition_id for rows in by_object_id.values() for row in rows
        )

    def _harvest_offers_by_opponent(
        self, request: Request, encounter: CombatEncounter
    ) -> dict[int, list[dict[str, Any]]]:
        """Slain opponent pk to the Primum offers the viewer's characters have on it (#5125).

        The offers of every character the account plays that stands in this encounter's room,
        the way this viewset identifies the viewer everywhere else (``_viewer_character_ids``),
        each carrying the character who can take it. A character who perceives no Primum adds
        none. A fight with nothing slain costs no query.
        """
        if not any(
            opponent.status == OpponentStatus.DEFEATED for opponent in encounter.opponents_cached
        ):
            return {}
        # A CharacterSheet shares its pk with its character's ObjectDB.
        characters = ObjectDB.objects.filter(
            pk__in=self._viewer_character_ids(request), db_location_id=encounter.room_id
        ).order_by("pk")
        by_opponent: dict[int, list[dict[str, Any]]] = {}
        for character in characters:
            for offer in harvest_offers(character):
                if offer.opponent_id is not None:
                    by_opponent.setdefault(offer.opponent_id, []).append(
                        {**asdict(offer), "character_id": character.pk}
                    )
        return by_opponent

    def _current_round_action(
        self,
        participant: CombatParticipant,
        encounter: CombatEncounter,
    ) -> CombatRoundAction | None:
        """Return the participant's CombatRoundAction for the current round.

        Uses ``.first()`` because the unique constraint
        ``unique_action_per_participant_per_round`` (see
        ``CombatRoundAction.Meta``) guarantees at most one row per
        ``(participant, round_number)`` — no ordering needed.
        """
        return CombatRoundAction.objects.filter(
            participant=participant,
            round_number=encounter.round_number,
        ).first()

    def _get_participant(
        self,
        request: Request,
        encounter: CombatEncounter,
    ) -> CombatParticipant | None:
        """Get the requesting user's active participant from cached data.

        Walks ``participants_cached`` (prefetched on the encounter) and
        reads ``viewer_character_ids`` from the per-request cache — no
        new DB queries when the encounter is warm.
        """
        character_ids = self._viewer_character_ids(request)
        return next(
            (
                p
                for p in encounter.participants_cached
                if p.character_sheet.character_id in character_ids
            ),
            None,
        )

    def _dispatch_combat_action(
        self,
        actor: ObjectDB,
        registry_key: str,
        action_kwargs: dict | None = None,
    ) -> DispatchResult:
        """Run a registry combat action through the shared ``dispatch_player_action`` seam.

        The web and telnet now converge on the same Action; the viewset keeps its
        request-scoped ownership/participant checks and serialized-encounter contract.
        """
        ref = ActionRef(backend=ActionBackend.REGISTRY, registry_key=registry_key)
        return dispatch_player_action(actor, ref, action_kwargs or {})

    @staticmethod
    def _action_succeeded(result: DispatchResult) -> bool:
        """True when a REGISTRY dispatch ran its action and it reported success."""
        return isinstance(result.detail, ActionResult) and result.detail.success
