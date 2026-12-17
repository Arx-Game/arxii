"""Telnet face of the GM species-condition grants (#2862 gap close)."""

from __future__ import annotations

from typing import ClassVar

from actions.definitions.species_gm import ApplyShadeUndeathAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdMakeShade(ArxCommand):
    """Make a character a Shade (GM tool).

    Grants the undead condition and its economy anchor: no natural anima
    recovery, a daily leak, and the ability to drain essence from others.
    """

    key = "gm shade"
    aliases: ClassVar[list[str]] = []
    locks = "cmd:all()"
    help_category = "GM"
    action = ApplyShadeUndeathAction()
    forms = (Form("<target>", ApplyShadeUndeathAction),)
