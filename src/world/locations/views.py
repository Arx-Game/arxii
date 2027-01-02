"""API views for the locations system (#1522, #2222).

The per-character comfort read: the web face of the ``comfort`` command. Comfort is *personal*
(it depends on what you're wearing, your wards, and your injuries), so the endpoint serves the
tab's own character (``acting_persona``, #5593) and takes no character parameter.

The portal-destinations read (#2222) follows the identical character-scoping shape (mirrors
``ComfortViewSet``, the closest sibling in this app).
"""

from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from web.api.mixins import ActingPersonaMixin
from world.locations.character_comfort import character_comfort_summary
from world.locations.serializers import (
    CharacterComfortSerializer,
    PortalDestinationSerializer,
)

# Repeated failure detail, extracted to satisfy S1192 (duplicate string literals).
_CHARACTER_NOT_FOUND_MSG = "Character not found."


@extend_schema(tags=["comfort"])
class ComfortViewSet(ActingPersonaMixin, viewsets.ViewSet):
    """Read-only per-character comfort. Personal data — only the tab's own character."""

    serializer_class = CharacterComfortSerializer
    permission_classes = [IsAuthenticated]

    @extend_schema(responses=CharacterComfortSerializer)
    def summary(self, request: Request) -> Response:
        """GET /summary/ — how uncomfortable the acting character is, and why."""
        persona = self.acting_persona
        if persona is None:
            return Response({"detail": _CHARACTER_NOT_FOUND_MSG}, status=status.HTTP_404_NOT_FOUND)
        sheet = persona.character_sheet
        summary = character_comfort_summary(sheet.character)
        return Response(CharacterComfortSerializer(summary).data)


class PortalDestinationsPagination(PageNumberPagination):
    """Small default page — a character's reachable anchor network is not expected to be huge."""

    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 200


@extend_schema(tags=["locations"])
class PortalDestinationsViewSet(ActingPersonaMixin, viewsets.ViewSet):
    """Read-only: portal-network destinations reachable by a character right now (#2222).

    List-only — discovery, not action dispatch (travel itself rides the existing
    ``travel_to`` action, unchanged by this endpoint). Personal like comfort: only serves a
    character the tab acts as.
    """

    serializer_class = PortalDestinationSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = PortalDestinationsPagination

    @extend_schema(responses=PortalDestinationSerializer)
    def list(self, request: Request) -> Response:
        """GET / — every anchor the acting character could portal-travel to now.

        Rides ``world.magic.services.portal_travel.portal_destinations`` unmodified — the
        service already applies the full leak-safe visibility contract (anchor kinds narrowed
        to the character's travel techniques and the gates; a locked anchor visible only with
        owner/tenant standing at its room; the current room's own anchors excluded, since
        that's not a destination). This view adds no filtering of its own.
        """
        persona = self.acting_persona
        if persona is None:
            return Response({"detail": _CHARACTER_NOT_FOUND_MSG}, status=status.HTTP_404_NOT_FOUND)
        sheet = persona.character_sheet

        from world.magic.services.portal_travel import portal_destinations  # noqa: PLC0415

        destinations = portal_destinations(sheet.character)

        paginator = self.pagination_class()
        # DRF paginators accept any sized iterable at runtime; the stubs demand a QuerySet
        # (same suppression as the list-paginating catalog views in world/items/views.py).
        page = paginator.paginate_queryset(destinations, request, view=self)  # ty: ignore[invalid-argument-type]
        serializer = PortalDestinationSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)
