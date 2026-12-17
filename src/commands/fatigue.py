"""Telnet face of the fatigue-rest action (#1491).

Thin command: it takes no input and runs the REGISTRY ``RestAction``, so telnet players can
spend AP to wipe their fatigue (#5381).
"""

from __future__ import annotations

from typing import ClassVar

from actions.definitions.fatigue import RestAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdRest(ArxCommand):
    """Spend AP to rest, which wipes your fatigue."""

    key = "rest"
    aliases: ClassVar[list[str]] = []
    locks = "cmd:all()"
    help_category = "General"
    action = RestAction()
    forms = (Form("", RestAction),)
