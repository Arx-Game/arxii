"""Telnet face of the wake action (#2287).

Thin command: reads no input and delegates directly to the REGISTRY
``WakeAction`` so an unconscious telnet player can attempt to wake (one
check per round-equivalent; guaranteed past the config deadline).
"""

from __future__ import annotations

from typing import ClassVar

from actions.definitions.vitals import WakeAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdWake(ArxCommand):
    """Try to wake up.

    You get one try per round. Waking from unconsciousness gets easier the
    longer you have been out, and as you are healed.
    """

    key = "wake"
    aliases: ClassVar[list[str]] = []
    locks = "cmd:all()"
    help_category = "General"
    action = WakeAction()
    forms = (Form("", WakeAction),)
