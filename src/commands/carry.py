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
    """Pick up and carry an unconscious character.

    The target must be here and out cold (or dead). Player characters must
    have consented to body handling. While you carry them, they come with
    you when you move; use ``carry release`` to put them down.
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
