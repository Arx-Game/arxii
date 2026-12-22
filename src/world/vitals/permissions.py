"""Permissions for the vitals API."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from rest_framework.permissions import BasePermission

from world.vitals.wounds import shares_scene_or_fight

if TYPE_CHECKING:
    from rest_framework.request import Request
    from rest_framework.views import APIView

    from web.api.mixins import ActingPersonaMixin


class SharesSceneOrFightWithPatient(BasePermission):
    """The requesting character may read the wounds of the ``participant`` the query names.

    The requester is the character the view acts as (``ActingPersonaMixin.acting_persona``).
    A wound listing is open to the people at the table: the patient, a character in the same
    unfinished fight, and a character in a room with an active scene the patient is in
    (#5436). The query names the patient by combat participant, because the fight payload
    hides every other participant's sheet id; the sheet is resolved here. A participant that
    does not exist is refused like one the requester shares nothing with (403), so the answer
    never tells whether a participant is real. A request that names no patient, or a malformed
    one, passes here and is refused by the filter, which requires a number, before any wound
    is read.
    """

    message = "You are not in a scene or fight with that character."

    def has_permission(self, request: Request, view: APIView) -> bool:
        if not request.user or not request.user.is_authenticated:
            return False
        persona = cast("ActingPersonaMixin", view).acting_persona
        if persona is None:
            return False
        character = persona.character_sheet.character
        raw = request.query_params.get("participant")  # noqa: USE_FILTERSET - the patient id
        if raw is None:
            return True
        try:
            participant_id = int(raw)
        except ValueError:
            return True
        from world.combat.models import CombatParticipant  # noqa: PLC0415

        patient_sheet_id = (
            CombatParticipant.objects.filter(pk=participant_id)
            .values_list("character_sheet_id", flat=True)
            .first()
        )
        if patient_sheet_id is None:
            return False
        return shares_scene_or_fight(character, patient_sheet_id)
