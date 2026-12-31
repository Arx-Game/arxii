"""Speaker queue web ViewSet — read + action endpoints (#2356).

Mirrors ``PlaceViewSet``: read via list, mutations via @action endpoints
that dispatch through the same Actions telnet uses.
"""

from __future__ import annotations

from http import HTTPMethod
from typing import TYPE_CHECKING, Any

from django.db.models import QuerySet
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from actions.definitions.speaker_queue import (
    AdvanceSpeakerQueueAction,
    CloseSpeakerQueueAction,
    JoinSpeakerQueueAction,
    LeaveSpeakerQueueAction,
    OpenSpeakerQueueAction,
    SkipSpeakerAction,
)
from actions.definitions.state_refusals import cannot_now
from actions.errors import RefusalReason
from web.api.mixins import ActingPersonaMixin
from world.scenes.speaker_queue_models import SpeakerQueue, SpeakerQueueEntry
from world.scenes.speaker_queue_services import get_active_queue, queue_entries

if TYPE_CHECKING:
    from actions.base import Action

_NO_CHARACTER_FOUND = "No character found."
_NOT_IN_THAT_ROOM = "You are not in that room."


def _refused(message: str | None) -> Response:
    return Response({"detail": message}, status=status.HTTP_400_BAD_REQUEST)


class OpenQueueSerializer(serializers.Serializer):
    room_id = serializers.IntegerField()


class AdvanceQueueSerializer(serializers.Serializer):
    """``speaker_entry_id``: the entry the page shows as speaking."""

    speaker_entry_id = serializers.IntegerField()


class SpeakerQueueEntrySerializer(serializers.ModelSerializer):
    persona_name = serializers.CharField(source="persona.name", read_only=True)

    class Meta:
        model = SpeakerQueueEntry
        fields = ["id", "persona", "persona_name", "position", "joined_at"]
        read_only_fields = ["id", "position", "joined_at"]


class SpeakerQueueSerializer(serializers.ModelSerializer):
    entries = serializers.SerializerMethodField()
    opened_by_name = serializers.CharField(source="opened_by.name", read_only=True)

    class Meta:
        model = SpeakerQueue
        fields = [
            "id",
            "room",
            "scene",
            "is_active",
            "opened_by",
            "opened_by_name",
            "opened_at",
            "closed_at",
            "entries",
        ]
        read_only_fields = ["id", "opened_at", "closed_at"]

    def get_entries(self, obj: SpeakerQueue) -> Any:
        # No Prefetch(to_attr=...) fallback here: nothing sets one, and adding it
        # onto a SharedMemoryModel would leak prefetched rows across requests —
        # pass batched entries via serializer context if list query counts ever
        # need trimming.
        return SpeakerQueueEntrySerializer(queue_entries(obj), many=True).data


class SpeakerQueueViewSet(ActingPersonaMixin, viewsets.ReadOnlyModelViewSet):
    """Read-only ViewSet with action endpoints for speaker queue mutations."""

    pagination_class = None  # 2026-07 audit: opt out of default paginator (ADR-0138)

    serializer_class = SpeakerQueueSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["room", "is_active"]
    http_method_names = ["get", "post"]

    def get_queryset(self) -> QuerySet[SpeakerQueue]:
        return SpeakerQueue.objects.filter(is_active=True).order_by("-opened_at")

    @action(detail=False, methods=[HTTPMethod.POST], url_path="open")
    def open_queue(self, request: Request) -> Response:
        """Open a speaker queue in the room the page shows."""
        body = OpenQueueSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        return self._run(
            OpenSpeakerQueueAction(),
            body.validated_data["room_id"],
            answer=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=[HTTPMethod.POST], url_path="close")
    def close_queue(self, request: Request, pk: int | None = None) -> Response:
        return self._run_on_queue(CloseSpeakerQueueAction(), answer=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=[HTTPMethod.POST], url_path="join")
    def join_queue(self, request: Request, pk: int | None = None) -> Response:
        return self._run_on_queue(JoinSpeakerQueueAction())

    @action(detail=True, methods=[HTTPMethod.POST], url_path="leave")
    def leave_queue(self, request: Request, pk: int | None = None) -> Response:
        return self._run_on_queue(LeaveSpeakerQueueAction(), answer=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=[HTTPMethod.POST], url_path="advance")
    def advance_queue(self, request: Request, pk: int | None = None) -> Response:
        body = AdvanceQueueSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        return self._run_on_queue(AdvanceSpeakerQueueAction(), **body.validated_data)

    @action(detail=True, methods=[HTTPMethod.POST], url_path="skip")
    def skip_speaker(self, request: Request, pk: int | None = None) -> Response:
        target_name = request.data.get("target_name", "")
        if not target_name:
            return _refused("Skip whom?")
        return self._run_on_queue(SkipSpeakerAction(), speaker=target_name)

    def _run_on_queue(self, queue_action: Action, **kwargs: Any) -> Response:
        """Run ``queue_action`` on the open queue the URL names."""
        pk = self.kwargs["pk"]
        queue = self.get_queryset().filter(pk=pk).first() if pk.isdecimal() else None
        if queue is None:
            return _refused(cannot_now(RefusalReason.NO_QUEUE).message)
        return self._run(queue_action, queue.room_id, **kwargs)

    def _run(
        self,
        queue_action: Action,
        room_id: int,
        *,
        answer: int = status.HTTP_200_OK,
        **kwargs: Any,
    ) -> Response:
        """Run ``queue_action`` for the acting character, who must stand in the room.

        The action itself works on the room the character is in, so a page that shows
        another room would change the wrong queue.
        """
        persona = self.acting_persona
        if persona is None:
            return _refused(_NO_CHARACTER_FOUND)
        character = persona.character_sheet.character
        if character.location is None or character.location.pk != room_id:
            return _refused(_NOT_IN_THAT_ROOM)
        result = queue_action.run(actor=character, **kwargs)
        if not result.success:
            return _refused(result.message)
        if answer == status.HTTP_204_NO_CONTENT:
            return Response(status=answer)
        queue = get_active_queue(character.location)
        return Response(SpeakerQueueSerializer(queue).data, status=answer)
