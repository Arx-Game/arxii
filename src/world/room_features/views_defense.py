"""Defense (bars/ward/alarm) web surfaces (#2177). Mirrors
world/items/views_station.py's shape — POST actions converge on
Action().run() via StartDefenseInstallationAction/FundRoomWardAction.
"""

from __future__ import annotations

from http import HTTPMethod
from typing import TYPE_CHECKING

from django.db.models import QuerySet
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from actions.definitions.room_features import (
    DEFENSE_WORDS,
    FundRoomWardAction,
    StartDefenseInstallationAction,
)
from web.api.mixins import ActingPersonaMixin, acting_sheet
from world.items.views import ItemTemplatePagination
from world.room_features.filters import ExitBarsFilter, RoomAlarmFilter, RoomWardFilter
from world.room_features.models import ExitBarsDetails, RoomAlarmDetails, RoomWardDetails
from world.room_features.serializers_defense import (
    DefenseInstallResultSerializer,
    DefenseInstallSerializer,
    ExitBarsDetailsSerializer,
    FundWardResultSerializer,
    FundWardSerializer,
    RoomAlarmDetailsSerializer,
    RoomWardDetailsSerializer,
)
from world.room_features.services import can_modify_room_features

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.scenes.models import Persona


class OwnDefensesMixin(ActingPersonaMixin):
    """A room's defenses are read by whoever may build in it, and by staff (#5692).

    The standing is the one installing a defense asks for (``can_modify_room_features``).
    It walks ownership up the area tree, so it is asked in Python for each installed row.
    """

    def get_queryset(self) -> QuerySet:
        queryset = super().get_queryset()
        if self.request.user.is_staff:
            return queryset
        persona = self.acting_persona
        if persona is None:
            return queryset.none()
        own = [row.pk for row in queryset if self._may_read(persona, self.defended_room(row))]
        return queryset.filter(pk__in=own)

    def _may_read(self, persona: Persona, room: ObjectDB | None) -> bool:
        return room is not None and can_modify_room_features(persona, room)

    def defended_room(self, row: RoomWardDetails | RoomAlarmDetails) -> ObjectDB | None:
        return row.room_profile.objectdb


class ExitBarsViewSet(OwnDefensesMixin, viewsets.ReadOnlyModelViewSet):
    """Status endpoint for installed exit bars.

    ``pagination_class``/``filter_backends`` (#2177 whole-branch review,
    Important #4) mirror ``world.items.views_station.LabStationViewSet`` --
    reuse the repo's shared page-size-50 convention (``ItemTemplatePagination``)
    and let a caller scope the list to a single exit via ``ExitBarsFilter``
    rather than listing every installation in the game unscoped.
    """

    serializer_class = ExitBarsDetailsSerializer
    permission_classes = [IsAuthenticated]
    queryset = (
        ExitBarsDetails.objects.active()
        .select_related("exit_profile__objectdb")
        .order_by("exit_profile_id")
    )
    lookup_field = "exit_profile_id"
    lookup_value_regex = r"\d+"
    pagination_class = ItemTemplatePagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = ExitBarsFilter

    def defended_room(self, row: ExitBarsDetails) -> ObjectDB | None:
        return row.exit_profile.objectdb.location


class RoomWardViewSet(OwnDefensesMixin, viewsets.ReadOnlyModelViewSet):
    """Status endpoint for installed room wards. See ``ExitBarsViewSet`` docstring."""

    serializer_class = RoomWardDetailsSerializer
    permission_classes = [IsAuthenticated]
    queryset = (
        RoomWardDetails.objects.active()
        .select_related("room_profile__objectdb")
        .order_by("room_profile_id")
    )
    lookup_field = "room_profile_id"
    lookup_value_regex = r"\d+"
    pagination_class = ItemTemplatePagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = RoomWardFilter


class RoomAlarmViewSet(OwnDefensesMixin, viewsets.ReadOnlyModelViewSet):
    """Status endpoint for installed room alarms. See ``ExitBarsViewSet`` docstring."""

    serializer_class = RoomAlarmDetailsSerializer
    permission_classes = [IsAuthenticated]
    queryset = (
        RoomAlarmDetails.objects.active()
        .select_related("room_profile__objectdb")
        .order_by("room_profile_id")
    )
    lookup_field = "room_profile_id"
    lookup_value_regex = r"\d+"
    pagination_class = ItemTemplatePagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = RoomAlarmFilter


class DefenseInstallViewSet(ActingPersonaMixin, viewsets.ViewSet):
    """Write-only install/upgrade/fund routes spanning all three defense kinds."""

    permission_classes = [IsAuthenticated]

    def _dispatch_install_or_upgrade(self, request: Request) -> Response:
        serializer = DefenseInstallSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        actor = acting_sheet(self).character
        # The action reads the defense as ``kind`` (bars, ward or alarm), the level as ``level``,
        # the reaction condition as ``condition`` and its damage as ``damage``.
        kwargs = {
            "kind": DEFENSE_WORDS[serializer.validated_data["defense_kind"]],
            "level": serializer.validated_data["target_level"],
        }
        if "exit_id" in serializer.validated_data:  # noqa: STRING_LITERAL
            kwargs["exit_id"] = serializer.validated_data["exit_id"]
        if "resonance_id" in serializer.validated_data:  # noqa: STRING_LITERAL
            kwargs["resonance_id"] = serializer.validated_data["resonance_id"]
        if "reaction_condition_id" in serializer.validated_data:  # noqa: STRING_LITERAL
            kwargs["condition_id"] = serializer.validated_data["reaction_condition_id"]
        # A damage of 0 is no damage, which is what the action reads when ``damage`` is left out.
        if serializer.validated_data.get("reaction_damage_amount"):  # noqa: STRING_LITERAL
            kwargs["damage"] = serializer.validated_data["reaction_damage_amount"]
        result = StartDefenseInstallationAction().run(actor=actor, **kwargs)
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            DefenseInstallResultSerializer(result.data).data,
            status=status.HTTP_201_CREATED,
        )

    @extend_schema(responses={201: DefenseInstallResultSerializer})
    @action(detail=False, methods=[HTTPMethod.POST], url_path="install")
    def install(self, request: Request) -> Response:
        return self._dispatch_install_or_upgrade(request)

    @extend_schema(responses={201: DefenseInstallResultSerializer})
    @action(detail=False, methods=[HTTPMethod.POST], url_path="upgrade")
    def upgrade(self, request: Request) -> Response:
        return self._dispatch_install_or_upgrade(request)

    @extend_schema(responses={200: FundWardResultSerializer})
    @action(detail=False, methods=[HTTPMethod.POST], url_path="fund-ward")
    def fund_ward(self, request: Request) -> Response:
        serializer = FundWardSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        actor = acting_sheet(self).character
        result = FundRoomWardAction().run(actor=actor, amount=serializer.validated_data["amount"])
        if not result.success:
            return Response({"detail": result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response(FundWardResultSerializer(result.data).data, status=status.HTTP_200_OK)
