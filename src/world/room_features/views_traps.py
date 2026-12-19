"""Player-facing trap read surface (#3011) — the endpoint ``DisarmTrapAction``
(`actions/definitions/traps.py`) was missing: without a way to see a ``trap_id``,
the action was registered but unreachable.

Follows the ``ComfortViewSet``/``PortalDestinationsViewSet`` shape
(``world/locations/views.py``) exactly: the tab's own character (``acting_persona``,
#5593) is the viewer and no character is named in the request. The room isn't a
query param either, it's derived from that character's actual
``ObjectDB.location``, so a caller can never ask for a room they don't currently
occupy.
"""

from __future__ import annotations

from django.db.models import Q
from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from web.api.mixins import ActingPersonaMixin
from world.room_features.models import Trap
from world.room_features.serializers_traps import TrapSerializer

_CHARACTER_NOT_FOUND_MSG = "Character not found."


@extend_schema(tags=["room-features"])
class RoomTrapViewSet(ActingPersonaMixin, viewsets.ViewSet):
    """List-only: armed traps visible to a character in their current room (#3011).

    Personal like comfort/portal-destinations: only serves a character the
    tab acts as. Visibility leak table (per the #3011
    spec): armed traps that are ``is_hidden=False`` (authored obvious hazards,
    everyone sees them, #3011 gives this field its first readers) OR already in
    the viewer's own ``detected_by`` — never a hidden trap another character
    spotted, and never an unarmed (already-disarmed) trap.
    """

    serializer_class = TrapSerializer
    permission_classes = [IsAuthenticated]

    @extend_schema(responses=TrapSerializer(many=True))
    def list(self, request: Request) -> Response:
        """GET / — armed traps the acting character can currently see."""
        persona = self.acting_persona
        if persona is None:
            return Response({"detail": _CHARACTER_NOT_FOUND_MSG}, status=status.HTTP_404_NOT_FOUND)
        sheet = persona.character_sheet
        character = sheet.character
        if character.location is None:
            return Response([])

        traps = Trap.objects.filter(room_profile_id=character.location.pk, is_armed=True).filter(
            Q(is_hidden=False) | Q(detected_by=sheet)
        )
        serializer = TrapSerializer(traps, many=True)
        return Response(serializer.data)
