"""Telnet face of ``DisarmTrapAction`` (#3011): the player half of the trap loop.

``trap disarm <trap name>`` names a trap among those the caller can currently see (armed, and
either not hidden or already in their own ``detected_by``, the visibility rule
``RoomTrapViewSet`` enforces on the web); ``DisarmTrapAction`` declares that as its input.
"""

from __future__ import annotations

from actions.definitions.traps import DisarmTrapAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdDisarm(ArxCommand):
    """Disarm a trap you can see in your current room.

    A failed disarm sets the trap off on you, the same risk as walking into
    one, just deliberately chosen.
    """

    key = "trap disarm"
    locks = "cmd:all()"
    help_category = "General"
    action = DisarmTrapAction()
    forms = (Form("<trap>", DisarmTrapAction),)
