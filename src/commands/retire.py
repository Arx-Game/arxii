"""Telnet face of the retire action (#2287).

Thin command over the REGISTRY ``RetireCharacterAction``: a dead character's
player fires ``retire`` when ready to let go; staff may force-retire another
dead character with ``retire <name>`` (offscreen deaths).
"""

from __future__ import annotations

from typing import ClassVar

from actions.definitions.vitals import RetireCharacterAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdRetire(ArxCommand):
    """Lay your dead character to rest."""

    key = "retire"
    aliases: ClassVar[list[str]] = []
    locks = "cmd:all()"
    help_category = "General"
    action = RetireCharacterAction()
    forms = (
        Form("", RetireCharacterAction),
        Form("<target>", RetireCharacterAction),
    )
