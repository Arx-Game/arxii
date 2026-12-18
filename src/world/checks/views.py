"""ViewSet for ConsequenceOutcome read API."""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING

from django.db.models import Prefetch, QuerySet
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ReadOnlyModelViewSet

from web.api.mixins import ActingPersonaMixin
from world.checks.catalog_invocation import catalog_queryset
from world.checks.constants import CheckCallTargetStatus
from world.checks.display import describe_check
from world.checks.filters import (
    CheckTypeFilter,
    ConsequenceOutcomeFilter,
    ephemeral_fight_rolls,
)
from world.checks.gm_words import (
    gm_word_difficulty,
    gm_words,
    preview_check_call,
)
from world.checks.models import CheckCallTarget, CheckType, CheckTypeTrait
from world.checks.outcome_models import ConsequenceOutcome, ConsequenceOutcomeModifier
from world.checks.serializers import (
    CheckCallPreviewQuerySerializer,
    CheckCallPreviewSerializer,
    CheckCallTargetSerializer,
    CheckCardQuerySerializer,
    CheckCardSerializer,
    CheckTypeSerializer,
    ConsequenceOutcomeSerializer,
    GMWordSerializer,
)
from world.gm.permissions import IsGMOrStaff
from world.scenes.constants import ScenePrivacyMode
from world.scenes.interaction_permissions import get_account_personas
from world.scenes.level_services import scene_level
from world.scenes.models import Interaction, SceneParticipation
from world.stories.pagination import StandardResultsSetPagination

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet

_MODIFIERS_PREFETCH = Prefetch(
    "modifiers",
    queryset=ConsequenceOutcomeModifier.objects.all(),
)


class CheckTypeViewSet(ReadOnlyModelViewSet):
    """Read-only GM catalog browse for CheckType (#3070) — the web sibling of
    telnet's ``gm check find``, feeding the web GM adjudication panel's Call
    Check picker.

    Scoped to staff/lore-authored, active rows only: ``owner_sheet__isnull``
    excludes the per-character synthesized magic check
    (``ensure_character_magic_check_type`` mints one row per ``CharacterSheet``;
    a player's own signature check has no place in a general catalog browse,
    mirroring the #2724 export-filter rationale on the model itself).
    Permission mirrors ``InvokeCatalogCheckAction``'s own gate in spirit
    (``IsGMOrStaff`` — the action's ``MinimumGMLevelPrerequisite(GMLevel.SENIOR)``
    is the real enforcement at invocation time; this endpoint only needs to keep
    the catalog out of non-GM hands, not re-derive the exact trust tier).
    """

    queryset = (
        CheckType.objects.filter(is_active=True, owner_sheet__isnull=True)
        .select_related("category")
        .prefetch_related(
            Prefetch(
                "traits",
                queryset=CheckTypeTrait.objects.select_related("trait").order_by("-weight"),
                to_attr="cached_traits",
            )
        )
        .order_by("category__display_order", "display_order", "name")
    )
    serializer_class = CheckTypeSerializer
    permission_classes = [IsGMOrStaff]
    filter_backends = [DjangoFilterBackend]
    filterset_class = CheckTypeFilter
    pagination_class = StandardResultsSetPagination


class PlayerCheckTypeViewSet(ReadOnlyModelViewSet):
    """Read-only catalog browse for the player-facing roll picker (#3295).

    Open to any authenticated player -- unlike ``CheckTypeViewSet`` (GM-only,
    staff-authored rows only), this is the "easy to find is the feature"
    discovery surface every player's own self-check roll picker uses. An
    optional ``character_id`` query param, when it resolves to a character the
    requesting account currently plays (validated the same way
    ``CanCreatePersonaInScene`` validates ownership), additionally surfaces
    that character's own synthesized magic ``CheckType`` row -- never another
    character's (``catalog_queryset``'s existing owner_sheet scope).
    """

    serializer_class = CheckTypeSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = CheckTypeFilter
    pagination_class = StandardResultsSetPagination

    def get_queryset(self) -> QuerySet[CheckType]:
        owner_sheet = self._owned_sheet()
        return (
            catalog_queryset(owner_sheet=owner_sheet)
            .select_related("category")
            .prefetch_related(
                Prefetch(
                    "traits",
                    queryset=CheckTypeTrait.objects.select_related("trait").order_by("-weight"),
                    to_attr="cached_traits",
                )
            )
            .order_by("category__display_order", "display_order", "name")
        )

    def _owned_sheet(self) -> CharacterSheet | None:
        # noqa: USE_FILTERSET -- this is ownership-validated queryset SCOPING (which
        # rows even exist to filter), not an optional client-toggleable filter a
        # FilterSet field can express as a pure narrowing lookup; it must run
        # unconditionally to keep other characters' synthesized rows excluded by
        # default, which a FilterSet's opt-in `method=` filter cannot guarantee.
        character_id = self.request.query_params.get("character_id")  # noqa: USE_FILTERSET
        if not character_id or not str(character_id).isdigit():
            return None
        played_ids = self.request.user.played_character_sheet_ids
        character_id = int(character_id)
        if character_id not in played_ids:
            return None
        from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

        return CharacterSheet.objects.filter(pk=character_id).first()


class CheckCallTargetViewSet(ReadOnlyModelViewSet):
    """Read-only inbox of the requesting player's pending ``CheckCall`` prompts (#3295).

    Mirrors ``GMSummonOfferViewSet``'s shape: answer/decline are NOT DRF actions
    here -- they dispatch through the generic REGISTRY action-dispatch endpoint
    (``answer_check_call``/``decline_check_call``), the seam telnet's ``check
    answer``/``check decline`` also reaches.
    """

    serializer_class = CheckCallTargetSerializer
    queryset = CheckCallTarget.objects.none()
    permission_classes = [IsAuthenticated]
    pagination_class = None

    def get_queryset(self) -> QuerySet[CheckCallTarget]:
        played_ids = self.request.user.played_character_sheet_ids
        if not played_ids:
            return CheckCallTarget.objects.none()
        # The character is never joined: a join writes the row it read onto the shared
        # character, undoing a move made meanwhile (#3771). No to_attr: the prefetch must
        # fill the relation itself, a forward FK with no list.
        return (
            CheckCallTarget.objects.filter(
                target_sheet_id__in=played_ids,
                status=CheckCallTargetStatus.PENDING,
            )
            .select_related(
                "call__check_type",
                "call__caller_persona",
                "call__scene",
                "target_sheet",
            )
            .prefetch_related(
                Prefetch("target_sheet__character")  # noqa: PREFETCH_STRING
            )
            .order_by("-call__created_at")
        )


class GMWordsView(APIView):
    """The six words a GM picks a difficulty from, each with the rank gap it stands for (#5373).

    A fixed list of six, so it carries no filters or pagination (the shape of
    ``CharacterPurseView``: an ``APIView`` for a read that is not a list of rows).
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(responses=GMWordSerializer(many=True))
    def get(self, request: Request) -> Response:
        return Response(GMWordSerializer(gm_words(), many=True).data)


class CheckCallPreviewView(APIView):
    """A called check as each named roller will see it, for the GM's picker (#5373).

    GM or staff only, as ``CallForCheckAction`` and the GM catalog are. The query serializer
    ``CheckCallPreviewQuerySerializer`` then asks that the requester run the named scene, or be
    staff. It writes nothing and rolls nothing.
    """

    permission_classes = [IsGMOrStaff]

    @extend_schema(
        parameters=[CheckCallPreviewQuerySerializer],
        responses=CheckCallPreviewSerializer,
    )
    def get(self, request: Request) -> Response:
        query = CheckCallPreviewQuerySerializer(
            data=request.query_params, context={"request": request}
        )
        query.is_valid(raise_exception=True)
        data = query.validated_data
        preview = preview_check_call(
            data["check_type"], data["difficulty"], data["scene"], data["targets"]
        )
        return Response(CheckCallPreviewSerializer(preview).data)


class CheckCardView(APIView):
    """A catalog check at a GM word, as one of the requester's own characters would roll it
    (#5373).

    The query is validated by ``CheckCardQuerySerializer``, which holds ``character_id`` to the
    characters the requester plays. It writes nothing and rolls nothing.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(parameters=[CheckCardQuerySerializer], responses=CheckCardSerializer)
    def get(self, request: Request) -> Response:
        query = CheckCardQuerySerializer(data=request.query_params, context={"request": request})
        query.is_valid(raise_exception=True)
        data = query.validated_data
        scene = data.get("scene")
        character = data["sheet"].character
        card = describe_check(
            character,
            data["check_type"],
            gm_word_difficulty(data["difficulty"], scene_level(scene)),
            scene=scene,
            viewer_is_staff=request.user.is_staff,
        )
        return Response(CheckCardSerializer(asdict(card)).data)


class ConsequenceOutcomeViewSet(ActingPersonaMixin, ReadOnlyModelViewSet):
    """Read-only endpoint for ConsequenceOutcome records.

    Each row carries the check line (check, difficulty word, rank gap and result) and,
    for the roller and staff, the roll's modifiers as size words.

    Queryset scoping:
    - Staff users see all outcomes.
    - Non-staff users see outcomes for the character they have selected (#5288),
      AND outcomes whose scene they
      participate in (#866) — reached via combat_interaction.scene,
      challenge_record.challenge_instance.situation_instance.scene, or an
      action_interaction in a scene they participate in that they can read in the
      Interaction feed (``Interaction.objects.readable_by``).

    Write operations are intentionally absent — outcomes are append-only and
    written by the resolution pipeline.
    """

    serializer_class = ConsequenceOutcomeSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_class = ConsequenceOutcomeFilter
    pagination_class = StandardResultsSetPagination

    # drf-spectacular sets this to True on the view instance while generating
    # the schema. Declaring the default here keeps get_queryset's guard a plain
    # attribute read rather than a getattr with a literal name.
    swagger_fake_view = False

    def get_permissions(self) -> list:
        return [IsAuthenticated()]

    def get_queryset(self) -> QuerySet[ConsequenceOutcome]:
        # Schema generation must never reach the database, and carries no real
        # user — the scoping below read AnonymousUser.id and raised, so
        # drf-spectacular dropped this viewset and typed its path parameter as
        # "string". See the same guard on ConsequencePoolCatalogViewSet.
        if self.swagger_fake_view:
            return ConsequenceOutcome.objects.none()

        user = self.request.user
        # The roller's character is prefetched, never joined: a join writes the row it read
        # onto the shared character, undoing a move made meanwhile (#3771).
        qs = (
            ConsequenceOutcome.objects.select_related(
                "character",
                "selected_consequence",
                "outcome",
                "check_type",
                "action_interaction",
            )
            .prefetch_related(
                _MODIFIERS_PREFETCH,
                Prefetch("character__character"),  # noqa: PREFETCH_STRING
            )
            .order_by("-created_at")
        )
        if user.is_staff:
            return qs
        return qs.filter(pk__in=self._readable_outcome_ids())

    def _readable_outcome_ids(self) -> QuerySet[ConsequenceOutcome]:
        """The ids of every outcome the requester may read, as one union of narrow arms.

        An outcome is readable when it is:
        1. The character the requester has selected (#5288: read through the selection,
           not db_account, which is empty for a character nobody is logged in as).
        2. Anchored to a combat interaction in a scene the user participated in, or a roll
           of a fight in an ephemeral scene they participated in, whose rolls are not
           linked to a line.
        3. Anchored to a challenge record whose situation instance is linked to a scene the
           user participated in.
        4. Anchored to an action interaction the feed shows the user
           (``Interaction.objects.readable_by``, narrowed to the user's scenes).

        Each arm selects outcome ids and joins nothing but small tables. An arm that reaches
        the partitioned Interaction table asks it for the interactions of the user's scenes
        and matches them to outcomes by the outcomes' own indexed columns, never by a probe
        into every partition for each outcome row: that probe made the planner's cost
        estimate large enough to start JIT compilation, which took seconds (#5373).
        """
        from world.combat.models import CombatParticipant  # noqa: PLC0415

        user = self.request.user
        persona = self.acting_persona
        scene_ids = SceneParticipation.objects.filter(account=user).values("scene_id")
        scene_interaction_ids = Interaction.objects.filter(scene_id__in=scene_ids).values("pk")
        readable_interaction_ids = Interaction.objects.readable_by(
            user,
            persona_ids=get_account_personas(self.request),
            in_scenes=scene_ids,
        ).values("pk")
        arms = (
            ConsequenceOutcome.objects.filter(
                character_id=None if persona is None else persona.character_sheet_id
            ),
            ConsequenceOutcome.objects.filter(combat_interaction_id__in=scene_interaction_ids),
            ConsequenceOutcome.objects.filter(
                ephemeral_fight_rolls(encounter__scene__participations__account=user),
                character_id__in=CombatParticipant.objects.filter(
                    encounter__scene__participations__account=user,
                    encounter__scene__privacy_mode=ScenePrivacyMode.EPHEMERAL,
                ).values("character_sheet_id"),
            ),
            ConsequenceOutcome.objects.filter(
                challenge_record__challenge_instance__situation_instance__scene__participations__account=user
            ),
            ConsequenceOutcome.objects.filter(action_interaction_id__in=readable_interaction_ids),
        )
        first, *rest = (arm.values("pk") for arm in arms)
        return first.union(*rest)
