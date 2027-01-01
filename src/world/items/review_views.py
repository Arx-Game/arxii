"""``GET /api/items/fashion-review/``: the yearly Fashion Review as one page (#6166).

Nominating and voting go through the actions, like the ``fashion`` command.
"""

from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from web.api.mixins import ActingPersonaMixin, acting_sheet
from world.items.constants import FASHION_REVIEW_FEE_GOLD
from world.items.models import FashionVote
from world.items.serializers import FashionReviewSerializer
from world.items.services.fashion_review import (
    acclaimed_outfits,
    is_at_review,
    last_review,
    open_nominations,
    outfits_to_nominate,
    review_calendar,
)


class FashionReviewView(ActingPersonaMixin, APIView):
    """This year's Review as the acting character sees it, and the list of the last one."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["items"], responses=FashionReviewSerializer)
    def get(self, request: Request) -> Response:
        sheet = acting_sheet(self)
        calendar = review_calendar()
        last = last_review()
        own_vote = None
        if calendar is not None and calendar.voting_open:
            own_vote = FashionVote.objects.filter(
                voter=sheet, review__ic_year=calendar.year
            ).first()
        page = {
            "year": calendar.year if calendar is not None else None,
            "summary": calendar.summary if calendar is not None else "",
            "nominations_open": calendar is not None and calendar.nominations_open,
            "voting_open": calendar is not None and calendar.voting_open,
            "fee": FASHION_REVIEW_FEE_GOLD,
            "is_here": is_at_review(sheet),
            "nominations": open_nominations(),
            "outfits_to_nominate": outfits_to_nominate(sheet),
            "own_vote": own_vote,
            "last_year": last.ic_year if last is not None else None,
            "acclaimed": acclaimed_outfits(last) if last is not None else [],
        }
        return Response(FashionReviewSerializer(page).data)
