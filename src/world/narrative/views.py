from typing import TYPE_CHECKING, Any, cast

from django.shortcuts import get_object_or_404
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from web.api.mixins import ActingPersonaMixin
from web.api.permissions import (
    CHARACTER_SHEET_PARAM,
    PlaysCatalogSheet,
    query_character_sheet_id,
)
from world.narrative.constants import GemitReach
from world.narrative.filters import (
    GemitFilter,
    NarrativeMessageDeliveryFilter,
    UserCategoryMuteFilter,
    UserStoryMuteFilter,
)
from world.narrative.models import (
    Gemit,
    NarrativeMessageDelivery,
    UserCategoryMute,
    UserStoryMute,
)
from world.narrative.permissions import (
    IsDeliveryRecipientOrStaff,
    IsOwnCategoryMuteOrStaff,
    IsOwnStoryMuteOrStaff,
)
from world.narrative.serializers import (
    GemitCreateSerializer,
    GemitSerializer,
    NarrativeMessageDeliverySerializer,
    UserCategoryMuteCreateSerializer,
    UserCategoryMuteSerializer,
    UserStoryMuteCreateSerializer,
    UserStoryMuteSerializer,
)
from world.narrative.services import broadcast_gemit
from world.roster.models import RosterEntry
from world.stories.pagination import StandardResultsSetPagination
from world.stories.permissions import stories_readable_by

if TYPE_CHECKING:
    from collections.abc import Sequence

    from django.db.models import QuerySet
    from evennia.accounts.models import AccountDB
    from rest_framework.request import Request
    from rest_framework.serializers import BaseSerializer

    from world.scenes.models import Persona


def openable_story_ids(
    user: "AccountDB",
    persona: "Persona | None",
    deliveries: "Sequence[NarrativeMessageDelivery]",
) -> set[int]:
    """The stories among ``deliveries`` whose page opens for the reader, in one query (#5833).

    The rule is ``stories_readable_by``, asked as the character the request acts as, which
    is the character the story page is then opened as. Staff read every story.
    """
    ids = {d.message.related_story_id for d in deliveries} - {None}
    if not ids or user.is_staff:
        return ids
    sheet_ids = [] if persona is None else [persona.character_sheet_id]
    readable = stories_readable_by(user, sheet_ids).filter(pk__in=ids)
    return set(readable.values_list("pk", flat=True))


@extend_schema(parameters=[OpenApiParameter(CHARACTER_SHEET_PARAM, int, required=True)])
class MyNarrativeMessagesView(ActingPersonaMixin, ListAPIView):
    """List the story messages of one of the requester's characters.

    The character is named by ``?character_sheet=``: the sheet page shows any of the
    player's characters, not only the one the tab plays (ADR-5593, #5796).
    """

    serializer_class = NarrativeMessageDeliverySerializer
    permission_classes = [IsAuthenticated, PlaysCatalogSheet]
    swagger_fake_view = False
    pagination_class = StandardResultsSetPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = NarrativeMessageDeliveryFilter

    def get_queryset(self) -> "QuerySet[NarrativeMessageDelivery]":
        # Schema generation asks with no request to name a character.
        if self.swagger_fake_view:
            return NarrativeMessageDelivery.objects.none()
        return (
            NarrativeMessageDelivery.objects.filter(
                recipient_character_sheet_id=query_character_sheet_id(self.request),
            )
            .select_related(
                "message",
                "message__related_story",
                "recipient_character_sheet__character",
            )
            .order_by("-message__sent_at")
        )

    def list(self, request: "Request", *args: Any, **kwargs: Any) -> Response:
        page = self.paginate_queryset(self.filter_queryset(self.get_queryset()))
        context = self.get_serializer_context()
        context["openable_story_ids"] = openable_story_ids(
            cast("AccountDB", request.user), self.acting_persona, page or []
        )
        serializer = NarrativeMessageDeliverySerializer(page, many=True, context=context)
        return self.get_paginated_response(serializer.data)


class MarkNarrativeMessageAcknowledgedView(ActingPersonaMixin, APIView):
    """POST endpoint that marks a delivery acknowledged (idempotent)."""

    permission_classes = [IsAuthenticated, IsDeliveryRecipientOrStaff]

    def post(self, request: "Request", pk: int, *args: Any, **kwargs: Any) -> Response:
        delivery = get_object_or_404(NarrativeMessageDelivery, pk=pk)
        self.check_object_permissions(request, delivery)
        # Read before the write: a tab whose character is gone is refused here.
        persona = self.acting_persona
        if delivery.acknowledged_at is None:
            delivery.acknowledged_at = timezone.now()
            delivery.save(update_fields=["acknowledged_at"])
        openable = openable_story_ids(cast("AccountDB", request.user), persona, [delivery])
        serializer = NarrativeMessageDeliverySerializer(
            delivery, context={"openable_story_ids": openable}
        )
        return Response(serializer.data, status=status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# Task 7.2: Gemit ViewSet
# ---------------------------------------------------------------------------


class GemitViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    """Read-only list + staff-only create for Gemit records.

    GET /api/narrative/gemits/ — paginated list, any authenticated user.
    POST /api/narrative/gemits/ — staff-only broadcast.
    """

    queryset = (
        Gemit.objects.all().select_related("related_era", "related_story").order_by("-sent_at")
    )
    filterset_class = GemitFilter
    pagination_class = StandardResultsSetPagination
    filter_backends = [DjangoFilterBackend]

    def get_queryset(self) -> "QuerySet[Gemit]":
        """Scope the history so a scoped gemit only shows to its audience (#1450).

        Staff see everything. Everyone else sees game-wide gemits plus the specified gemits whose
        society/org targets a character of theirs belongs to — never another group's internal news.
        """
        qs = super().get_queryset()
        user = cast("AccountDB", self.request.user)
        if user.is_staff:
            return qs
        from django.db.models import Q  # noqa: PLC0415

        from world.societies.models import OrganizationMembership  # noqa: PLC0415

        memberships = OrganizationMembership.objects.active().filter(
            persona__character_sheet__roster_entry__in=RosterEntry.objects.for_account(user)
        )
        society_ids = memberships.values_list("organization__society_id", flat=True)
        org_ids = memberships.values_list("organization_id", flat=True)
        return qs.filter(
            Q(reach=GemitReach.GAME_WIDE)
            | Q(reach=GemitReach.SPECIFIED, reach_societies__in=society_ids)
            | Q(reach=GemitReach.SPECIFIED, reach_organizations__in=org_ids)
        ).distinct()

    def get_serializer_class(self) -> "type[BaseSerializer]":
        if self.action == "create":
            return GemitCreateSerializer
        return GemitSerializer

    def get_permissions(self) -> list[Any]:
        if self.action == "create":
            return [IsAuthenticated(), IsAdminUser()]
        return [IsAuthenticated()]

    def create(self, request: "Request", *args: Any, **kwargs: Any) -> Response:
        """Validate input, broadcast, and return GemitSerializer response."""
        serializer = GemitCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        gemit = broadcast_gemit(
            body=data["body"],
            sender_account=cast("AccountDB", request.user),
            reach=data.get("reach", GemitReach.GAME_WIDE),
            societies=data.get("reach_societies"),
            organizations=data.get("reach_organizations"),
            related_era=data.get("related_era"),
            related_story=data.get("related_story"),
        )
        return Response(GemitSerializer(gemit).data, status=status.HTTP_201_CREATED)


# ---------------------------------------------------------------------------
# Task 7.3: UserStoryMute ViewSet
# ---------------------------------------------------------------------------


class UserStoryMuteViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """Manage the requesting user's UserStoryMutes.

    GET    /api/narrative/story-mutes/      — list my mutes
    POST   /api/narrative/story-mutes/      — mute a story
    DELETE /api/narrative/story-mutes/{id}/ — unmute
    """

    filterset_class = UserStoryMuteFilter
    pagination_class = StandardResultsSetPagination
    filter_backends = [DjangoFilterBackend]
    permission_classes = [IsAuthenticated, IsOwnStoryMuteOrStaff]

    def get_queryset(self) -> "QuerySet[UserStoryMute]":
        """Scope to the requesting user's mutes."""
        return (
            UserStoryMute.objects.filter(account=self.request.user)
            .select_related("story")
            .order_by("-muted_at")
        )

    def get_serializer_class(self) -> "type[BaseSerializer]":
        if self.action == "create":
            return UserStoryMuteCreateSerializer
        return UserStoryMuteSerializer

    def create(self, request: "Request", *args: Any, **kwargs: Any) -> Response:
        """Create the mute and return a UserStoryMuteSerializer response."""
        serializer = UserStoryMuteCreateSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        mute = serializer.save(account=request.user)
        return Response(UserStoryMuteSerializer(mute).data, status=status.HTTP_201_CREATED)

    def destroy(self, request: "Request", *args: Any, **kwargs: Any) -> Response:
        """Delete the mute. IsOwnStoryMuteOrStaff enforces ownership via get_object()."""
        mute = self.get_object()
        mute.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# UserCategoryMute ViewSet (#1522 — squelch a whole narrative category, e.g. WEATHER echoes)
# ---------------------------------------------------------------------------


class UserCategoryMuteViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """Manage the requesting user's UserCategoryMutes — suppress a whole category's live push.

    The category-level analogue of the story-mute ViewSet (e.g. squelch the WEATHER echo). Muting
    does NOT gate read access; muted messages still create delivery rows and stay readable in the
    category's tab. Only the live push is skipped.

    GET    /api/narrative/category-mutes/      — list my category mutes
    POST   /api/narrative/category-mutes/      — mute a category
    DELETE /api/narrative/category-mutes/{id}/ — unmute
    """

    filterset_class = UserCategoryMuteFilter
    pagination_class = StandardResultsSetPagination
    filter_backends = [DjangoFilterBackend]
    permission_classes = [IsAuthenticated, IsOwnCategoryMuteOrStaff]

    def get_queryset(self) -> "QuerySet[UserCategoryMute]":
        """Scope to the requesting user's mutes."""
        return UserCategoryMute.objects.filter(account=self.request.user).order_by("-muted_at")

    def get_serializer_class(self) -> "type[BaseSerializer]":
        if self.action == "create":
            return UserCategoryMuteCreateSerializer
        return UserCategoryMuteSerializer

    def create(self, request: "Request", *args: Any, **kwargs: Any) -> Response:
        """Create the mute and return a UserCategoryMuteSerializer response."""
        serializer = UserCategoryMuteCreateSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        mute = serializer.save(account=request.user)
        return Response(UserCategoryMuteSerializer(mute).data, status=status.HTTP_201_CREATED)

    def destroy(self, request: "Request", *args: Any, **kwargs: Any) -> Response:
        """Delete the mute. IsOwnCategoryMuteOrStaff enforces ownership via get_object()."""
        mute = self.get_object()
        mute.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
