from django.db.models import Count, QuerySet
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import action
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated, IsAuthenticatedOrReadOnly
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ReadOnlyModelViewSet

from evennia_extensions.models import RoomProfile
from web.api.mixins import ActingPersonaMixin
from world.areas.city_map import player_map_payload
from world.areas.constants import GridOrigin
from world.areas.filters import AreaFilter, FeatureTypeFilter, RoomProfileFilter
from world.areas.models import Area
from world.areas.positioning.models import FeatureType
from world.areas.positioning.serializers import FeatureTypeSerializer
from world.areas.public_rooms import open_rooms
from world.areas.serializers import (
    AreaListSerializer,
    AreaRoomSerializer,
    PlayerMapSerializer,
    WhereRoomSerializer,
    WhoEntrySerializer,
)
from world.gm.permissions import IsGMOrStaff


class AreaPagination(PageNumberPagination):
    """Large page size for hierarchical browsing.

    Drill-down navigation naturally limits results (children of one area
    is typically <20), so this acts as a safety cap rather than UX pagination.
    """

    page_size = 200
    page_size_query_param = "page_size"
    max_page_size = 200


class RoomPagination(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 200


class FeatureTypePagination(PageNumberPagination):
    page_size = 100
    page_size_query_param = "page_size"
    max_page_size = 200


class FeatureTypeViewSet(ReadOnlyModelViewSet):
    """The feature types a GM can add to a place mid-scene (#4675, slice 3 of #4651).

    Read-only: staff author feature types in the admin. GMs and staff only, since
    the list feeds the GM attach control.
    """

    serializer_class = FeatureTypeSerializer
    permission_classes = [IsAuthenticated, IsGMOrStaff]
    filter_backends = [DjangoFilterBackend]
    filterset_class = FeatureTypeFilter
    pagination_class = FeatureTypePagination

    def get_queryset(self) -> QuerySet[FeatureType]:
        return FeatureType.objects.select_related("art").order_by("name")


class AreaViewSet(ReadOnlyModelViewSet):
    """Browse the area hierarchy for room selection.

    STORY-origin areas are excluded — those are a GM's own scratch space
    (world.gm.story_views.StoryBuilderViewSet), not part of the canonical
    world an ordinary player browses (#2450).
    """

    serializer_class = AreaListSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]
    filter_backends = [DjangoFilterBackend]
    filterset_class = AreaFilter
    pagination_class = AreaPagination

    def get_queryset(self) -> QuerySet[Area]:
        return (
            Area.objects.exclude(origin=GridOrigin.STORY)
            .annotate(children_count=Count("children"))
            .order_by("name")
        )

    @extend_schema(responses={200: PlayerMapSerializer})
    @action(detail=True, methods=["get"], url_path="city-map", permission_classes=[IsAuthenticated])
    def city_map(self, request: Request, pk: str | None = None) -> Response:
        """GET /api/areas/<id>/city-map/ — the map of the city this area is in (#6062)."""
        payload = player_map_payload(self.get_object())
        if payload is None:
            return Response({"detail": "This area is not part of a city's map."}, status=404)
        return Response(PlayerMapSerializer(payload).data)


class RoomProfileViewSet(ReadOnlyModelViewSet):
    """Browse public rooms, filterable by area (includes descendant areas).

    STORY-origin rooms are excluded even when ``is_public=True`` — defense in
    depth alongside the STORY area exclusion above, since a room's own
    ``is_public`` flag says nothing about its area's origin (#2450).
    """

    serializer_class = AreaRoomSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]
    filter_backends = [DjangoFilterBackend]
    filterset_class = RoomProfileFilter
    pagination_class = RoomPagination

    def get_queryset(self) -> QuerySet[RoomProfile]:
        return open_rooms()


class PresenceView(ActingPersonaMixin, APIView):
    """Online presence for the web `who`/`where` surfaces (#1463).

    GET → ``{"who": [...], "where": [...]}``. ``who`` lists online characters by active
    persona + a coarse idle state; ``where`` lists the public rooms with people in them, each
    with the areas it is in, names in Evennia color codes (the frontend renders the colors).
    The friends marked are those of the character this tab plays (#6062). Both are read-only.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        from world.areas.services import where_listing  # noqa: PLC0415
        from world.scenes.presence import who_listing  # noqa: PLC0415

        # The requesting account drives quiet-mode exemptions (#1463): people who've gone
        # hidden still show to themselves and to viewers on their allowlist.
        viewer = request.user
        persona = self.acting_persona
        tenure = persona.character_sheet.roster_entry.current_tenure if persona else None
        return Response(
            {
                "who": WhoEntrySerializer(who_listing(viewer), many=True).data,
                "where": WhereRoomSerializer(where_listing(viewer, tenure), many=True).data,
            }
        )
