"""Telnet command for NPC guard assignment (#2178).

Only the room's owner can assign/unassign (gated by IsRoomOwnerPrerequisite
on the underlying actions).
"""

from __future__ import annotations

from actions.definitions.npc_assignments import (
    AssignGuardAction,
    ListGuardAssignmentsAction,
    UnassignGuardAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdGuard(ArxCommand):
    """Manage NPC guards in the current room.

    Assigns or removes NPC guards. Only the room owner may assign/unassign.
    """

    key = "guard"
    aliases = ("guards",)
    locks = "cmd:all()"
    help_category = "Building"
    forms = (
        Form("", ListGuardAssignmentsAction),
        Form("", ListGuardAssignmentsAction, sub_verb="list"),
        Form("", ListGuardAssignmentsAction, sub_verb="status"),
        Form("<npc>", AssignGuardAction, sub_verb="assign"),
        Form("", UnassignGuardAction, sub_verb="unassign"),
    )
