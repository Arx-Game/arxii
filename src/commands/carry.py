"""Telnet face of the body-carry actions (#2852).

Thin commands delegating to ``CarryBodyAction`` / ``SetDownBodyAction`` —
picking up a downed character (consent-gated for PCs) and setting them down.
"""

from __future__ import annotations

from typing import ClassVar

from actions.definitions.vitals import CarryBodyAction, SetDownBodyAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdCarry(ArxCommand):
    """Pick up and carry someone who is unconscious or dead.

    They must be in the same room as you. A player character must have allowed Body Handling in
    their consent settings. While you carry someone, they come with you when you move. To put
    them down, type 'carry release'.
    """

    key = "carry"
    aliases: ClassVar[list[str]] = []
    locks = "cmd:all()"
    help_category = "General"
    action = CarryBodyAction()
    forms = (Form("<target>", CarryBodyAction),)


class CmdSetDown(ArxCommand):
    """Set down the body you are carrying."""

    key = "carry release"
    aliases: ClassVar[list[str]] = []
    locks = "cmd:all()"
    help_category = "General"
    action = SetDownBodyAction()
    forms = (Form("", SetDownBodyAction),)
