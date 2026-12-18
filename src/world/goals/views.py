"""API views for the goals system."""

from typing import TYPE_CHECKING, Any

from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from actions.registry import get_action
from web.api.mixins import ActingPersonaMixin
from world.goals.constants import GoalStatus
from world.goals.filters import GoalJournalFilterSet, PublicGoalJournalFilterSet
from world.goals.models import CharacterGoal, GoalJournal
from world.goals.serializers import (
    CharacterGoalSerializer,
    CharacterGoalUpdateSerializer,
    GoalJournalCreateSerializer,
    GoalJournalSerializer,
    PublicGoalJournalSerializer,
)
from world.goals.services import get_goal_point_rules
from world.secrets.entry_visibility import rumor_levels

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet


def goals_payload(sheet: "CharacterSheet") -> dict[str, Any]:
    """A character's goals with the numbers the page counts them against (#5381).

    Every goal is listed with its status, the records (completed, inactive) included.
    ``points_used`` counts active goals only, as the check does; ``points_total`` and
    ``point_limit`` are the character's own, after any card.
    """
    goals = list(CharacterGoal.objects.filter(character=sheet))
    rules = get_goal_point_rules(sheet)
    points_used = sum(goal.points for goal in goals if goal.status == GoalStatus.ACTIVE)
    return {
        "goals": CharacterGoalSerializer(
            goals, many=True, context={"rumor_levels": rumor_levels(goals)}
        ).data,
        "points_used": points_used,
        "points_total": rules.total,
        "points_remaining": rules.total - points_used,
        "point_limit": rules.limit,
    }


class JournalPagination(PageNumberPagination):
    """Pagination for journal entries."""

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


class CharacterGoalViewSet(ActingPersonaMixin, viewsets.ViewSet):
    """
    ViewSet for managing a character's goals.

    Provides endpoints for:
    - list: Get character's goals and goal points
    - update_all: Set the active goals at once
    - complete: Mark one goal completed

    Requires X-Character-ID header to identify which character to operate on.
    """

    permission_classes = [IsAuthenticated]

    def list(self, request: Request) -> Response:
        """
        Get the character's goals with the goal point numbers.

        Returns every goal with its status, the points active goals use, the
        character's total and the limit for one goal.
        """
        persona = self.acting_persona
        if persona is None:
            return Response({"detail": "No character found."}, status=status.HTTP_404_NOT_FOUND)
        character = persona.character_sheet.character
        return Response(goals_payload(character.sheet_data))

    @action(detail=False, methods=["post"])
    def update_all(self, request: Request) -> Response:
        """
        Set the character's active goals at once.

        Request body:
            {
                "goals": [
                    {"id": 12, "title": "Become Count", "description": "...", "points": 15},
                    {"title": "Protect my family", "points": 10},
                    ...
                ]
            }

        A row with an ``id`` changes that goal in place; a row without one is a new
        goal; an active goal left out is removed. The server checks the points
        against the character's total and limit for one goal.

        A row may also say who can see the goal (#5381): ``visibility`` (private or
        public), ``is_shareable``, ``public_reach`` (rumor or well_known) and, for a
        rumor, ``secret_level`` (1 to 4). A row that sends none of the four keeps the
        visibility its goal has.
        """
        persona = self.acting_persona
        if persona is None:
            return Response({"detail": "No character found."}, status=status.HTTP_404_NOT_FOUND)
        character = persona.character_sheet.character

        serializer = CharacterGoalUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        result = get_action("set_character_goals").run(
            actor=character, goals=serializer.validated_data["goals"]
        )
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)

        return Response(goals_payload(character.sheet_data))

    @action(detail=True, methods=["post"])
    def complete(self, request: Request, pk: int | None = None) -> Response:
        """
        Mark one of the character's active goals completed.

        The month's first completion pays XP; ``detail`` carries the line the
        player reads and ``xp_awarded`` the amount (0 after the month's first).
        """
        persona = self.acting_persona
        if persona is None:
            return Response({"detail": "No character found."}, status=status.HTTP_404_NOT_FOUND)
        character = persona.character_sheet.character

        result = get_action("complete_goal").run(actor=character, goal_id=pk)
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)

        payload = goals_payload(character.sheet_data)
        payload["detail"] = result.message
        payload["xp_awarded"] = result.data["xp_awarded"]
        return Response(payload)


class GoalJournalViewSet(ActingPersonaMixin, viewsets.ViewSet):
    """
    ViewSet for managing goal journal entries.

    Provides endpoints for:
    - list: Get character's journal entries
    - create: Create a new journal entry (awards XP)
    - public: Get public journal entries (for roster viewing)

    Requires X-Character-ID header to identify which character to operate on.
    """

    permission_classes = [IsAuthenticated]
    pagination_class = JournalPagination

    def list(self, request: Request) -> Response:
        """Get character's journal entries, newest first. ``?goal=`` gives the entries
        written about one goal."""
        persona = self.acting_persona
        if persona is None:
            return Response({"detail": "No character found."}, status=status.HTTP_404_NOT_FOUND)
        character = persona.character_sheet.character

        journals = (
            GoalJournal.objects.filter(character=character.sheet_data)
            .select_related("goal")
            .order_by("-created_at")
        )
        filterset = GoalJournalFilterSet(request.query_params, queryset=journals)
        return Response(GoalJournalSerializer(filterset.qs, many=True).data)

    def create(self, request: Request) -> Response:
        """
        Create a new journal entry.

        Awards XP for writing about goal progress.

        Request body:
            {
                "goal": 1 (optional, the id of one of the character's own goals),
                "title": "My journey to power",
                "content": "Today I made progress...",
                "is_public": false
            }
        """
        persona = self.acting_persona
        if persona is None:
            return Response({"detail": "No character found."}, status=status.HTTP_404_NOT_FOUND)
        character = persona.character_sheet.character

        serializer = GoalJournalCreateSerializer(
            data=request.data,
            context={"goal_queryset": CharacterGoal.objects.filter(character=character.sheet_data)},
        )
        serializer.is_valid(raise_exception=True)

        result = get_action("log_goal_progress").run(
            actor=character,
            goal=serializer.validated_data.get("goal"),
            title=serializer.validated_data["title"],
            content=serializer.validated_data["content"],
            is_public=serializer.validated_data.get("is_public", False),
        )
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)

        journal = GoalJournal.objects.get(pk=result.data["journal_id"])
        return Response(GoalJournalSerializer(journal).data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=["get"])
    def public(self, request: Request) -> Response:
        """
        Get public journal entries.

        Optionally filter by character_id query param for roster viewing.
        Supports pagination via page and page_size query params.
        """
        queryset = (
            GoalJournal.objects.filter(is_public=True)
            .select_related("character")
            .order_by("-created_at")
        )

        filterset = PublicGoalJournalFilterSet(request.query_params, queryset=queryset)
        queryset = filterset.qs

        # Apply pagination
        paginator = JournalPagination()
        page = paginator.paginate_queryset(queryset, request)
        if page is not None:
            serializer = PublicGoalJournalSerializer(page, many=True)
            return paginator.get_paginated_response(serializer.data)

        return Response(PublicGoalJournalSerializer(queryset, many=True).data)
