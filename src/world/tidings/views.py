"""Public-reaction tidings feed API (#1450).

Read-only: returns the recent public events (deeds + scandals) the **active viewing character**
would have heard, newest first. IC awareness scopes to the active character, never the account —
the tab's own character (``acting_persona``, #5593) is the one viewing.
"""

from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from web.api.mixins import ActingPersonaMixin
from world.tidings.serializers import PublicFeedItemSerializer
from world.tidings.services import public_feed_for


class PublicFeedView(ActingPersonaMixin, APIView):
    """The active character's public tidings feed — deeds + scandals its societies are aware of."""

    permission_classes = [IsAuthenticated]

    @extend_schema(responses=PublicFeedItemSerializer(many=True))
    def get(self, request: Request) -> Response:
        persona = self.acting_persona
        if persona is None:
            return Response([])
        feed = public_feed_for(persona)
        return Response(PublicFeedItemSerializer(feed, many=True).data)
