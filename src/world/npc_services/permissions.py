"""NPC-service permission classes."""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.gm.permissions import IsGMOrStaff

if TYPE_CHECKING:
    from rest_framework.request import Request
    from rest_framework.views import APIView

    from world.npc_services.models import OfferSummons


class IsSummonsCreatorOrStaff(IsGMOrStaff):
    """A GM changes the summonses they sent; staff change any (#5034)."""

    message = "Only the GM who sent this summons or staff may change it."

    def has_object_permission(self, request: Request, view: APIView, obj: OfferSummons) -> bool:
        if request.user.is_staff:
            return True
        return obj.created_by_id == request.user.gm_profile.pk
