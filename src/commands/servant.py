"""Telnet command for NPC servant assignment + pampering ambience (#2989).

Assign/unassign are owner-gated (``IsRoomOwnerPrerequisite``, mirrors ``CmdGuard``);
meal/bath are gated like servant fetch (owner/tenant standing + an active servant in
reach), so any resident with standing may be pampered.
"""

from __future__ import annotations

from actions.definitions.npc_ambience import ServantPrepareBathAction, ServantPrepareMealAction
from actions.definitions.npc_assignments import (
    AssignServantAction,
    ListServantAssignmentsAction,
    UnassignServantAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdServant(ArxCommand):
    """Manage household servants and ask them for pampering.

    Assigns/removes the room's household servant (owner-only). Any resident
    with standing here may ask the servant for a meal or a bath.
    """

    key = "servant"
    aliases = ("servants",)
    locks = "cmd:all()"
    help_category = "Building"
    forms = (
        Form("", ListServantAssignmentsAction),
        Form("", ListServantAssignmentsAction, sub_verb="list"),
        Form("", ListServantAssignmentsAction, sub_verb="status"),
        Form("<npc>", AssignServantAction, sub_verb="assign"),
        Form("", UnassignServantAction, sub_verb="unassign"),
        Form("", ServantPrepareMealAction, sub_verb="meal"),
        Form("", ServantPrepareBathAction, sub_verb="bath"),
    )
