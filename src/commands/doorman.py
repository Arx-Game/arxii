"""Telnet command for NPC doorman assignment (#2989).

    doorman              - list active doorman assignments in this room
    doorman assign <npc> - assign the named NPC as doorman
    doorman unassign     - retire the room's active doorman

Only the room's owner can assign/unassign (gated by ``IsRoomOwnerPrerequisite``
on the underlying actions — mirrors ``CmdGuard``). A posted doorman
announces every arrival (``world.npc_services.doorman_services
.announce_arrival``, wired at ``Character.at_post_move``) — announcement
only, no access challenge (see the #2989 spec's Decision 4).
"""

from __future__ import annotations

from actions.definitions.npc_assignments import (
    AssignDoormanAction,
    ListDoormanAssignmentsAction,
    UnassignDoormanAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdDoorman(ArxCommand):
    """Manage the room's NPC doorman.

    Assigns or removes the room's doorman. Only the room owner may
    assign/unassign.
    """

    key = "doorman"
    aliases = ("doormen",)
    locks = "cmd:all()"
    help_category = "Building"
    forms = (
        Form("", ListDoormanAssignmentsAction),
        Form("", ListDoormanAssignmentsAction, sub_verb="list"),
        Form("", ListDoormanAssignmentsAction, sub_verb="status"),
        Form("<npc>", AssignDoormanAction, sub_verb="assign"),
        Form("", UnassignDoormanAction, sub_verb="unassign"),
    )
