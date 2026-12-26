"""ViewSets for place management."""

from __future__ import annotations

from http import HTTPMethod

from django.db.models import QuerySet
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import MethodNotAllowed
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from web.api.mixins import ActingPersonaMixin
from world.scenes.place_filters import PlaceFilter
from world.scenes.place_models import Place, PlacePresence
from world.scenes.place_services import active_places, counted_seats, current_place_for


class PlaceSerializer(serializers.ModelSerializer):
    presence_count = serializers.SerializerMethodField()
    viewer_is_present = serializers.SerializerMethodField()

    class Meta:
        model = Place
        fields = [
            "id",
            "name",
            "description",
            "room",
            "status",
            "created_at",
            "presence_count",
            "viewer_is_present",
        ]
        read_only_fields = ["id", "created_at"]

    def get_presence_count(self, obj: Place) -> int:
        if obj.room_id is None:
            return PlacePresence.objects.filter(place=obj).count()
        return counted_seats(obj.room_id).filter(place=obj).count()

    def get_viewer_is_present(self, obj: Place) -> bool:
        """Whether the character the tab plays sits here, under any face (#2156, #5774)."""
        view: ActingPersonaMixin | None = self.context.get("view")
        persona = view.acting_persona if view is not None else None
        return persona is not None and current_place_for(persona) == obj


class PlacePresenceSerializer(serializers.ModelSerializer):
    persona_name = serializers.CharField(source="persona.name", read_only=True)

    class Meta:
        model = PlacePresence
        fields = ["id", "place", "persona", "persona_name", "arrived_at"]
        read_only_fields = ["id", "arrived_at"]


class PlacePagination(PageNumberPagination):
    page_size = 20


class PlaceViewSet(ActingPersonaMixin, viewsets.ModelViewSet):
    """ViewSet for managing places within rooms, for the character the tab plays (#5774)."""

    serializer_class = PlaceSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = PlacePagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = PlaceFilter
    http_method_names = ["get", "post"]

    def get_queryset(self) -> QuerySet[Place]:
        return active_places()

    def create(self, request: Request, *args: object, **kwargs: object) -> Response:
        """Place creation is staff authoring, not a player verb (#3269).

        The ModelViewSet POST previously let ANY authenticated player mint
        authored Places. Creation now lives in the world-builder
        ``staff_add_place`` action; join/leave (the actual player verbs)
        keep their own POST routes below.
        """
        method = "POST"
        raise MethodNotAllowed(method)

    @action(detail=True, methods=[HTTPMethod.POST], url_path="join")
    def join(self, request: Request, pk: int | None = None) -> Response:
        """Join a place, via JoinPlaceAction."""
        from actions.definitions.places import JoinPlaceAction  # noqa: PLC0415

        try:
            place = Place.objects.get(pk=pk, status="active")
        except Place.DoesNotExist:
            return Response({"detail": "Place not found."}, status=status.HTTP_404_NOT_FOUND)
        persona = self.acting_persona
        if persona is None:
            return Response(
                {"detail": "No personas found for your account."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        action_result = JoinPlaceAction().run(actor=persona.character_sheet.character, place=place)
        if not action_result.success:
            return Response({"detail": action_result.message}, status=status.HTTP_400_BAD_REQUEST)
        presence = action_result.data["presence"]
        return Response(PlacePresenceSerializer(presence).data, status=status.HTTP_200_OK)

    @action(detail=True, methods=[HTTPMethod.POST], url_path="leave")
    def leave(self, request: Request, pk: int | None = None) -> Response:
        """Leave a place, via LeavePlaceAction."""
        from actions.definitions.places import LeavePlaceAction  # noqa: PLC0415

        try:
            place = Place.objects.get(pk=pk, status="active")
        except Place.DoesNotExist:
            return Response({"detail": "Place not found."}, status=status.HTTP_404_NOT_FOUND)
        persona = self.acting_persona
        if persona is None:
            return Response(
                {"detail": "No personas found for your account."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        action_result = LeavePlaceAction().run(actor=persona.character_sheet.character, place=place)
        if not action_result.success:
            return Response({"detail": action_result.message}, status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_204_NO_CONTENT)
