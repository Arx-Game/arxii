"""Telnet ``resonance kindled`` (#5124): the "Your resonances" panel as lines.

Lists each resonance the character holds, whether it is kindled, how strongly (in the
strength's own word) and why. The read and the lines live in ``ShowKindledResonancesAction``;
no numbers and no game logic live here.
"""

from __future__ import annotations

from actions.definitions.kindled_resonances import ShowKindledResonancesAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdKindledResonances(ArxCommand):
    """See which of your resonances are kindled, how strongly, and why."""

    key = "resonance kindled"
    locks = "cmd:all()"
    help_category = "Magic"
    action = ShowKindledResonancesAction()
    forms = (Form("", ShowKindledResonancesAction),)
