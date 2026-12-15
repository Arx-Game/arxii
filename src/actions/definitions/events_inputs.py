"""What the event verbs are typed with (#1499, #5350).

``event schedule <event>``, ``event invite <event> persona=<name>``, ``event rsvp <invitation>
accept``. The web names the same things by row (``event_id``, ``invitation_id``,
``location_id``, ``is_public``, ``time_phase``, ``organization_id``), which the event actions
also read, so each input here writes what it found under those keys (``wire``) and keeps the
web's own key where it differs (``kwarg_for_web``). Every input is optional on the action: the
web names only some, and a typed line is held to its form's pattern, which places the ones it
needs.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from actions.definitions.events_wires import (
    as_description,
    as_event_id,
    as_invitation_id,
    as_invitee,
    as_phase,
    as_public,
    as_response,
    invited_by,
    invitee_organization,
    invitee_society,
)
from actions.inputs.kinds import Choice, IdUnder, Number, Record, Target, Text
from actions.inputs.shapes import ContainerInReach, FaceScope, KnownFace, NamedRow
from evennia_extensions.models import RoomProfile
from world.events.constants import EventVisibility, GrandeurCategory, RsvpAnswer
from world.game_clock.constants import TimePhase
from world.societies.models import Organization, Society

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

# The host verbs run with no actor on the web, so their event is required of a typed line only;
# the web verbs that run as a character (a grandeur spend) name the event by ``event_id``.
EVENT = Number(minimum=1, wire=as_event_id)
EVENT_BY_ROW = Number(minimum=1, optional=True, wire=as_event_id)
INVITATION = Number(minimum=1, optional=True, wire=as_invitation_id)

TEXT = Text(optional=True)
DESC = Text(optional=True, wire=as_description)
WHEN = Text(optional=True)
VISIBILITY = Choice(EventVisibility, optional=True, wire=as_public)
PHASE = Choice(TimePhase, optional=True, wire=as_phase)
ANSWER = Choice(RsvpAnswer, optional=True, wire=as_response)

GRANDEUR_CATEGORY = Choice(GrandeurCategory)
GRANDEUR_AMOUNT = Number(minimum=1)


def _all_rooms(_actor: ObjectDB) -> Any:
    return RoomProfile.objects.all()


def _all_organizations(_actor: ObjectDB) -> Any:
    return Organization.objects.all()


def _all_societies(_actor: ObjectDB) -> Any:
    return Society.objects.all()


# A room that can host an event, by its name or its number: events anchor on its profile.
ROOM = Record(
    NamedRow(RoomProfile, _all_rooms, name_field="objectdb.db_key"),
    optional=True,
    wire=IdUnder("location_id"),
)
# Who an invitation goes to: one of a face (known as contact, a temporary face taken off is not
# found, #5403), an organization or a society.
PERSONA = Record(KnownFace(scope=FaceScope.CONTACT), optional=True, wire=as_invitee)
INVITE_ORGANIZATION = Record(
    NamedRow(Organization, _all_organizations), optional=True, wire=invitee_organization
)
SOCIETY = Record(NamedRow(Society, _all_societies), optional=True, wire=invitee_society)
BY = Record(KnownFace(scope=FaceScope.RECORD), optional=True, wire=invited_by)
# The organization a grandeur spend is paid from; none spends from the actor's own purse.
GRANDEUR_ORGANIZATION = Record(
    NamedRow(Organization, _all_organizations),
    optional=True,
    kwarg_for_web="organization_id",
    wire=IdUnder("organization_id"),
)
CONTAINER = Target(ContainerInReach())
