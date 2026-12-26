"""Event lifecycle + invitation RSVP telnet command: the ``event <subverb>`` namespace (#1499).

A single ``ArxCommand`` routes the host event verbs, the invitee RSVP and the read surfaces
through ``action.run()``, the same seam the web ``EventViewSet`` / ``EventInvitationViewSet``
use. Each verb is a form of its own action (``actions/definitions/events.py``):

- ``event create`` -> ``CreateEventAction``; ``event schedule`` / ``start`` / ``complete`` /
  ``cancel`` -> the lifecycle actions; ``event invite`` -> ``InviteToEventAction``
- ``event rsvp <invitation> answer=accept|decline`` -> ``RespondInvitationAction`` (the invitee's
  character answers, under any face)
- ``event grandeur`` -> ``ContributeGrandeurAction`` (#2357, spend on a once-in-a-lifetime
  event's grandeur budget; ``org=`` sources a treasury spend, checked for spend authority in
  the action)
- ``event cater`` -> ``CaterEventAction`` (#2869)
- bare ``event`` / ``event list`` -> ``ListEventsAction``; ``event show`` -> ``ShowEventAction``

The verbs live under the ``event`` namespace rather than as bare top-level keys (``accept`` /
``decline``) to avoid exit/channel/alias collisions, as ``CmdRelationship`` / ``CmdDuel`` /
``CmdRitual`` do.

The host lifecycle and invite actions are **account-authorized** (a staffer or scene GM can
manage an event with no character), so they take the account of whoever acts: a typed line is
run as the character, under that character's own account, and the web passes an ``account``
with no character. ``create`` and ``rsvp`` act *as* a persona. No consent gate (ADR-0024:
events are calendaring; an invitation does not compel behavior).
"""

from __future__ import annotations

from actions.definitions.events import (
    CancelEventAction,
    CaterEventAction,
    CompleteEventAction,
    ContributeGrandeurAction,
    CreateEventAction,
    InviteToEventAction,
    ListEventsAction,
    RespondInvitationAction,
    ScheduleEventAction,
    ShowEventAction,
    StartEventAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdEvent(ArxCommand):
    """Schedule and run roleplay gatherings, and answer invitations.

    'event' by itself lists the events that are coming or running now, and your drafts. 'show'
    gives the details of one event, with its hosts and invitations.

    'create' makes a draft with you as host. 'visibility=' is public or private, and public if
    you leave it out. 'phase=' is dawn, day, dusk or night, and day if you leave it out. 'when='
    takes a date and time as YYYY-MM-DD HH:MM, and ISO 8601 also works. 'room=' is a room's name
    or number. You can name a persona, society or organization by name or number.

    'schedule' puts a draft on the calendar. 'start' begins the event and opens its scene.
    'complete' ends a running event, and only the host, the scene's GM or staff can do it.
    'cancel' ends a draft or scheduled event, and only the host or staff can do it. Staff and
    scene GMs can use these without a character.

    'rsvp' takes 'answer=accept' or 'answer=decline'. You can answer an invitation sent to any
    of your character's faces.

    'grandeur' spends on the event's grandeur budget. 'category=' is venue, entertainment,
    favors or decor. With 'org=' you pay from an organization's treasury, if you may spend from
    it. 'cater' sets out a container for the event in your room. Food and drink you put into it
    count for the event.
    """

    key = "event"
    aliases = ["events"]
    locks = "cmd:all()"
    action = ListEventsAction()
    forms = (
        Form("", ListEventsAction),
        Form("", ListEventsAction, sub_verb="list"),
        Form("<event>", ShowEventAction, sub_verb="show"),
        Form(
            "[name=<name>] [room=<room>] [when=<when>] [desc=<desc>]",
            CreateEventAction,
            sub_verb="create",
        ),
        Form("<event>", ScheduleEventAction, sub_verb="schedule"),
        Form("<event>", StartEventAction, sub_verb="start"),
        Form("<event>", CompleteEventAction, sub_verb="complete"),
        Form("<event>", CancelEventAction, sub_verb="cancel"),
        Form(
            "<event> [persona=<persona>] [org=<org>] [society=<society>] [by=<by>]",
            InviteToEventAction,
            sub_verb="invite",
        ),
        Form("<invitation>", RespondInvitationAction, sub_verb="rsvp"),
        Form("<container>", CaterEventAction, sub_verb="cater"),
        Form("<event> [org=<org>]", ContributeGrandeurAction, sub_verb="grandeur"),
    )
