"""Repair telnet command (#5350): open a project to repair what a thing in the room has taken.

No business logic lives here. The line is read through its form and reaches
``StartStructureRepairAction`` in ``actions/definitions/room_features.py``.
"""

from __future__ import annotations

from actions.definitions.room_features import StartStructureRepairAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdRepair(ArxCommand):
    """Open a project to repair the damage a door, a wall or another thing here has taken.

    The owner or a tenant of the room opens it. It is funded like any project, and when it is
    funded the damage is gone.
    """

    key = "repair"
    locks = "cmd:all()"
    help_category = "Building"
    action = StartStructureRepairAction()
    forms = (Form("<thing>", StartStructureRepairAction),)
