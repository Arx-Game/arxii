"""Character creation permission classes."""

from __future__ import annotations

from typing import TYPE_CHECKING

from rest_framework.permissions import SAFE_METHODS, BasePermission

from world.character_creation.constants import ApplicationStatus
from world.character_creation.models import DraftApplication

if TYPE_CHECKING:
    from rest_framework.request import Request
    from rest_framework.views import APIView

_PARTIAL_UPDATE_ACTION = "partial_update"
#: What a turn of the creation pages saves: the stage shown, and nothing of the character.
_PAGE_TURN_FIELDS = ["current_stage"]
_IN_REVIEW = "Staff are reviewing your character, so you can't change it until they answer."
_SUBMITTED = (
    "Your character is submitted for review, so you can't change it now. "
    "Un-submit it on the Review page to edit it."
)


class DraftNotUnderReview(BasePermission):
    """Refuse an edit to the requester's draft while staff review it (#5034).

    A draft is read-only for its player from the submission until staff answer or the
    player un-submits it (``DraftApplication.is_locked``). On every endpoint that writes a
    draft or one of its rows. Reads pass, and so does a PATCH of ``current_stage`` alone,
    which is how the player turns the pages of a submitted draft.
    """

    message = _IN_REVIEW

    def has_permission(self, request: Request, view: APIView) -> bool:
        if request.method in SAFE_METHODS:
            return True
        if view.action == _PARTIAL_UPDATE_ACTION and list(request.data) == _PAGE_TURN_FIELDS:
            return True
        applications = DraftApplication.objects.filter(draft__account_id=request.user.pk)
        locked = [application for application in applications if application.is_locked]
        # Only an application nobody has opened yet can be taken back.
        if any(application.status == ApplicationStatus.SUBMITTED for application in locked):
            self.message = _SUBMITTED
        return not locked
