"""What each event input is also written as, for the body that reads the web's keys (#5350).

A ``wire`` is a callable from a bound value to the keys it is also written under; see
``actions.inputs.kinds.InputKind``.
"""

from __future__ import annotations

from typing import Any

from world.events.constants import RSVP_VERB_TO_RESPONSE, EventVisibility, InvitationTargetType


def as_event_id(value: int) -> dict[str, Any]:
    return {"event_id": value}


def as_invitation_id(value: int) -> dict[str, Any]:
    return {"invitation_id": value}


def as_description(value: str) -> dict[str, Any]:
    return {"description": value}


def as_public(value: EventVisibility) -> dict[str, Any]:
    return {"is_public": EventVisibility(value) == EventVisibility.PUBLIC}


def as_phase(value: str) -> dict[str, Any]:
    return {"time_phase": str(value)}


def as_response(value: str) -> dict[str, Any]:
    return {"response": RSVP_VERB_TO_RESPONSE[str(value)]}


def as_invitee(value: Any) -> dict[str, Any]:
    """A face as the invitation's target: ``value`` is a ``PersonInput``."""
    return {"target_type": InvitationTargetType.PERSONA, "target_id": value.persona.pk}


def invitee_organization(value: Any) -> dict[str, Any]:
    return {"target_type": InvitationTargetType.ORGANIZATION, "target_id": value.pk}


def invitee_society(value: Any) -> dict[str, Any]:
    return {"target_type": InvitationTargetType.SOCIETY, "target_id": value.pk}


def invited_by(value: Any) -> dict[str, Any]:
    """The face that invites, as ``invited_by_persona_id``: ``value`` is a ``PersonInput``."""
    return {"invited_by_persona_id": value.persona.pk}
