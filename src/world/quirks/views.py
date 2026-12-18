"""API views for a character's own likes and struggles (#5381)."""

from typing import TYPE_CHECKING, Any

from django.db.models import Q, QuerySet
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from actions.registry import get_action
from web.api.mixins import ActingPersonaMixin
from world.goals.models import GoalJournal
from world.quirks.filters import QuirkFilterSet, QuirkJournalFilterSet, TaggedCheckFilterSet
from world.quirks.models import Quirk, TaggedCheck
from world.quirks.readers import records_staff_may_read
from world.quirks.serializers import (
    QuirkCreateSerializer,
    QuirkJournalCreateSerializer,
    QuirkJournalSerializer,
    QuirkListSerializer,
    QuirkSerializer,
    QuirkUpdateSerializer,
    ReveriesSerializer,
    TaggedCheckNoteSerializer,
    TaggedCheckSerializer,
)
from world.quirks.services import reverie_limit, reveries_held
from world.quirks.types import QuirkError
from world.secrets.entry_visibility import rumor_levels

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet

_NO_CHARACTER = {"detail": "No character found."}


def quirk_row(quirk: Quirk) -> dict[str, Any]:
    """One quirk as its own player reads it."""
    return QuirkSerializer(quirk, context={"rumor_levels": rumor_levels([quirk])}).data


def quirks_payload(sheet: "CharacterSheet", quirks: list[Quirk] | None = None) -> dict[str, Any]:
    """A character's likes and struggles for its own player: every status, hidden ones
    included, each with who can see it."""
    rows = list(Quirk.objects.filter(character=sheet)) if quirks is None else quirks
    return {
        "quirks": QuirkSerializer(
            rows, many=True, context={"rumor_levels": rumor_levels(rows)}
        ).data
    }


@extend_schema(tags=["quirks"])
class QuirkViewSet(ActingPersonaMixin, viewsets.ViewSet):
    """
    The active character's own likes and struggles.

    - list: every quirk the character holds, with its status and who can see it
    - create: write a new like or struggle
    - partial_update: change one quirk's words, its status or who can see it
    - destroy: delete one quirk that has no record on it

    Requires the X-Character-ID header to say which of the account's characters acts,
    as the goals endpoints do. Every write runs the same action telnet runs.
    """

    permission_classes = [IsAuthenticated]
    serializer_class = QuirkSerializer

    @extend_schema(responses=QuirkListSerializer)
    def list(self, request: Request) -> Response:
        """The character's quirks. ``?kind=`` and ``?status=`` narrow the list."""
        persona = self.acting_persona
        if persona is None:
            return Response(_NO_CHARACTER, status=status.HTTP_404_NOT_FOUND)
        character = persona.character_sheet.character
        sheet = character.sheet_data
        filterset = QuirkFilterSet(
            request.query_params, queryset=Quirk.objects.filter(character=sheet)
        )
        return Response(quirks_payload(sheet, list(filterset.qs)))

    @extend_schema(request=QuirkCreateSerializer, responses={201: QuirkSerializer})
    def create(self, request: Request) -> Response:
        """Write a new like or struggle, private unless the request says otherwise."""
        persona = self.acting_persona
        if persona is None:
            return Response(_NO_CHARACTER, status=status.HTTP_404_NOT_FOUND)
        character = persona.character_sheet.character
        serializer = QuirkCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        result = get_action("create_quirk").run(actor=character, **serializer.validated_data)
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        quirk = Quirk.objects.get(pk=result.data["quirk_id"])
        return Response(quirk_row(quirk), status=status.HTTP_201_CREATED)

    @extend_schema(request=QuirkUpdateSerializer, responses=QuirkSerializer)
    def partial_update(self, request: Request, pk: int | None = None) -> Response:
        """Change one quirk. A field left out keeps what the quirk has; hiding a quirk
        or making it inactive is ``status``."""
        persona = self.acting_persona
        if persona is None:
            return Response(_NO_CHARACTER, status=status.HTTP_404_NOT_FOUND)
        character = persona.character_sheet.character
        serializer = QuirkUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        result = get_action("update_quirk").run(
            actor=character, quirk_id=pk, **serializer.validated_data
        )
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        quirk = Quirk.objects.get(pk=result.data["quirk_id"])
        return Response(quirk_row(quirk))

    @extend_schema(responses={204: None})
    def destroy(self, request: Request, pk: int | None = None) -> Response:
        """Delete one quirk. A quirk with a record on it is refused: make it inactive
        or hide it instead."""
        persona = self.acting_persona
        if persona is None:
            return Response(_NO_CHARACTER, status=status.HTTP_404_NOT_FOUND)
        character = persona.character_sheet.character
        result = get_action("delete_quirk").run(actor=character, quirk_id=pk)
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(tags=["quirks"])
class ReverieViewSet(ActingPersonaMixin, viewsets.ViewSet):
    """
    The active character's reveries.

    - list: how many the character holds and the most they may hold

    Requires the X-Character-ID header, as the quirks endpoints do. Read by a roll's
    set-up, which shows the two numbers beside its reverie checkbox. Reading creates
    nothing: a character who has never earned a reverie holds 0.
    """

    permission_classes = [IsAuthenticated]
    serializer_class = ReveriesSerializer

    @extend_schema(responses=ReveriesSerializer)
    def list(self, request: Request) -> Response:
        """``{"held": 2, "limit": 7}`` for the active character."""
        persona = self.acting_persona
        if persona is None:
            return Response(_NO_CHARACTER, status=status.HTTP_404_NOT_FOUND)
        character = persona.character_sheet.character
        sheet = character.sheet_data
        return Response({"held": reveries_held(sheet), "limit": reverie_limit(sheet)})


class TaggedCheckPagination(PageNumberPagination):
    """Pagination for an entry's record."""

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


@extend_schema(tags=["quirks"])
class TaggedCheckViewSet(
    ActingPersonaMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """
    The record of a character's entries: each time a goal, a like or a struggle was named
    on a roll or on an interaction (#5381 ruling 16).

    - list: the active character's record, newest first. ``?goal=`` or ``?quirk=`` gives
      the record of one entry.
    - retrieve: one use
    - partial_update: write the player's note on one of their own uses

    A player reads their active character's record (the X-Character-ID header says which
    character). Staff read any character's (``?character=`` narrows to one sheet), except
    what was recorded on a very private interaction, or on one its writer has since
    deleted: those are the player's alone. Nobody else reads a record at all, and only
    the player writes the note.
    """

    permission_classes = [IsAuthenticated]
    serializer_class = TaggedCheckSerializer
    pagination_class = TaggedCheckPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = TaggedCheckFilterSet

    def _own_sheet_id(self) -> int | None:
        persona = self.acting_persona
        return persona.character_sheet.pk if persona is not None else None

    def get_queryset(self) -> QuerySet[TaggedCheck]:
        rows = TaggedCheck.objects.select_related(
            "goal",
            "quirk",
            "outcome",
            "check_type",
            "consequence_outcome__check_type",
            "interaction__scene",
        )
        own = Q(character_id=self._own_sheet_id())
        if not self.request.user.is_staff:
            return rows.filter(own)
        # Staff: everything but the records that are their player's alone.
        return rows.filter(own | records_staff_may_read())

    @extend_schema(request=TaggedCheckNoteSerializer, responses=TaggedCheckSerializer)
    def partial_update(self, request: Request, pk: int | None = None) -> Response:
        """Write the note on one use. Only the player whose record it is may."""
        tagged_check = self.get_object()
        persona = self.acting_persona
        if persona is None or tagged_check.character_id != persona.character_sheet.pk:
            return Response(
                {"detail": QuirkError.unknown_record().user_message},
                status=status.HTTP_404_NOT_FOUND,
            )
        character = persona.character_sheet.character
        serializer = TaggedCheckNoteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # The action telnet's ``quirk note`` and ``goal note`` run, so both doors pass
        # the same gates and write through ``set_tagged_check_note``.
        result = get_action("annotate_tagged_check").run(
            actor=character,
            tagged_check_id=tagged_check.pk,
            note=serializer.validated_data["note"],
        )
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(tagged_check).data)


class QuirkJournalPagination(PageNumberPagination):
    """Pagination for the journal entries about a character's quirks."""

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


@extend_schema(tags=["quirks"])
class QuirkJournalViewSet(ActingPersonaMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    """
    The journal entries a player has written about their character's likes and struggles
    (#5381): a player writes about a like or a struggle as they write about a goal.

    - list: the active character's entries about its quirks, newest first. ``?quirk=``
      gives the entries about one quirk and ``?kind=`` the entries about one kind.
    - create: write an entry about one of the character's own quirks

    An entry is a goal journal entry (there is one journal), so it counts against the
    same weekly XP cap and ``is_public`` decides who else reads it, through the public
    journal list (``/api/goals/journals/public/``), which names no quirk. This list is the
    writer's own: the X-Character-ID header says which of the account's characters it is,
    and nobody reads another character's here. The write runs the action telnet's
    ``goal log`` runs.
    """

    permission_classes = [IsAuthenticated]
    serializer_class = QuirkJournalSerializer
    pagination_class = QuirkJournalPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = QuirkJournalFilterSet

    def get_queryset(self) -> QuerySet[GoalJournal]:
        persona = self.acting_persona
        if persona is None:
            return GoalJournal.objects.none()
        return (
            GoalJournal.objects.filter(
                character_id=persona.character_sheet.pk, quirk_link__isnull=False
            )
            .select_related("quirk_link__quirk")
            .order_by("-created_at", "-id")
        )

    @extend_schema(request=QuirkJournalCreateSerializer, responses={201: QuirkJournalSerializer})
    def create(self, request: Request) -> Response:
        """Write an entry about one of the character's own likes or struggles.

        ``{"quirk": 4, "title": "...", "content": "...", "is_public": false}``. The first
        few entries a game week pay XP, counted together with the goal entries.
        """
        persona = self.acting_persona
        if persona is None:
            return Response(_NO_CHARACTER, status=status.HTTP_404_NOT_FOUND)
        character = persona.character_sheet.character
        serializer = QuirkJournalCreateSerializer(
            data=request.data,
            context={"quirk_queryset": Quirk.objects.filter(character=character.sheet_data)},
        )
        serializer.is_valid(raise_exception=True)

        result = get_action("log_goal_progress").run(
            actor=character,
            quirk=serializer.validated_data["quirk"],
            title=serializer.validated_data["title"],
            content=serializer.validated_data["content"],
            is_public=serializer.validated_data.get("is_public", False),
        )
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        journal = self.get_queryset().get(pk=result.data["journal_id"])
        return Response(self.get_serializer(journal).data, status=status.HTTP_201_CREATED)
