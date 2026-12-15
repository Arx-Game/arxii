"""Telnet command for the unresistable expulsion valve (#2989).

    expel <character>       - show a disruptive character out and bar re-entry
    expel/lift <character>  - lift an active bar in this room

Owner-gated (``IsRoomOwnerPrerequisite``). Not a check, not a fight — the
ratified #2989 amendments make this an OOC soft gate the target cannot
resist, regardless of their character's power.
"""

from __future__ import annotations

from actions.definitions.npc_ambience import ExpelCharacterAction, LiftExpulsionBarAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdExpel(ArxCommand):
    """Show a disruptive character out of the room, unresistable.

    Only the room owner may expel or lift a bar.
    """

    key = "expel"
    locks = "cmd:all()"
    help_category = "Building"
    action = ExpelCharacterAction()
    forms = (
        Form("<bar>", LiftExpulsionBarAction, sub_verb="lift"),
        Form("<target>", ExpelCharacterAction),
    )
