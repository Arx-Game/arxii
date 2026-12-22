"""OOC friends-list (#1727) API — the web face of world.scenes.friend_services.

A player's friendships (those made by any of their characters): list, add (one character or all),
remove. Tenure-scoped + alt-private, mirroring the Block/Mute control API.

Rivalry declaration (#2170) lived here until #3957 folded ``scenes.Rivalry`` into the
relationships app's labels — the RIVALS consent mode now reads a mutual hostile relationship
label (``world.relationships.services.mutual_hostile``) instead of a dedicated declaration.
"""

from __future__ import annotations

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import QuerySet
from rest_framework import mixins, serializers, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet

from evennia_extensions.models import PlayerData
from web.api.mixins import ActingPersonaMixin, acting_sheet
from world.scenes.friend_serializers import FriendshipCreateSerializer, FriendshipSerializer
from world.scenes.friend_services import add_friend, add_friend_all_characters
from world.scenes.models import Friendship
from world.scenes.real_person import player_tenure_behind

_NO_ACTIVE_TENURE = "That character has no active tenure to friend."


class FriendsPagination(PageNumberPagination):
    page_size = 100


class FriendshipViewSet(
    ActingPersonaMixin,
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.DestroyModelMixin,
    GenericViewSet,
):
    """The requesting player's OOC friends: list, add (this character or all), remove."""

    permission_classes = [IsAuthenticated]
    pagination_class = FriendsPagination
    filter_backends: list = []

    def get_queryset(self) -> QuerySet[Friendship]:
        return Friendship.objects.filter(
            friender_tenure__player_data__account=self.request.user
        ).select_related(
            "friend_persona", "friend_tenure__roster_entry__character_sheet__character"
        )

    def get_serializer_class(self) -> type[serializers.BaseSerializer]:
        return FriendshipCreateSerializer if self.action == "create" else FriendshipSerializer

    def create(self, request: Request, *args: object, **kwargs: object) -> Response:
        serializer = FriendshipCreateSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        # Resolve each character (RosterEntry) to its current tenure — friendships are tenure-based.
        face = data.get("friend_persona")
        friend_tenure = (
            player_tenure_behind(face) if face is not None else data["friend"].current_tenure
        )
        # The friending character is the one this tab plays.
        viewer_entry = acting_sheet(self).roster_entry_or_none
        viewer_tenure = None if viewer_entry is None else viewer_entry.current_tenure
        if friend_tenure is None or viewer_tenure is None:
            raise serializers.ValidationError(_NO_ACTIVE_TENURE)
        try:
            if data["all_characters"]:
                player_data, _ = PlayerData.objects.get_or_create(account=request.user)
                add_friend_all_characters(
                    player_data=player_data, friend_tenure=friend_tenure, face=face
                )
                return Response(status=status.HTTP_201_CREATED)
            friendship = add_friend(
                friender_tenure=viewer_tenure, friend_tenure=friend_tenure, face=face
            )
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc
        return Response(FriendshipSerializer(friendship).data, status=status.HTTP_201_CREATED)
