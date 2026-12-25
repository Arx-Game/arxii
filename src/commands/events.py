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
    """Schedule and manage RP gatherings, and RSVP to invitations.

    `event` on its own lists the events to come and running now, and your drafts. `show` details
    one event with its hosts and invitations. `create` makes a draft with you as host;
    `visibility=` is public or private (public when left off) and `phase=` is dawn, day, dusk or
    night (day when left off). `when=` accepts ISO 8601 or `YYYY-MM-DD HH:MM`. `room=` is a room's
    name or number. Persona and society targets resolve by name or number, an organization too.
    `schedule` moves a draft to scheduled, `start` makes it active and spawns the scene,
    `complete` ends an active event (host, scene GM or staff), and `cancel` ends a draft or
    scheduled one (host or staff). The lifecycle verbs are account-authorized: staff and scene GMs
    can manage an event with no character. `rsvp` takes `answer=accept` or `answer=decline`, and
    works on an invitation sent to your character under any face. `grandeur` spends on the event's
    grandeur budget: `category=` is venue, entertainment, favors or decor, and `org=` pays from an
    organization's treasury where you may spend. `cater` flags a vessel for the event in your
    room.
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
