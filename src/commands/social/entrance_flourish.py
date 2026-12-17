"""Telnet commands for the scene-entrance + entry-flourish loop (#1339)."""

from __future__ import annotations

from actions.definitions.social import EntranceAction, ResolveFlourishOfferAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdEnter(ArxCommand):
    """Make a dramatic entrance into the scene."""

    key = "entry"
    locks = "cmd:all()"
    action = EntranceAction()
    forms = (
        Form("", EntranceAction),
        Form("<technique>=<aim>", EntranceAction),
        Form("<technique>", EntranceAction),
    )


class CmdFlourish(ArxCommand):
    """Broadcast a resonance from your pending entry-flourish offer."""

    key = "entry flourish"
    locks = "cmd:all()"
    action = ResolveFlourishOfferAction()
    forms = (Form("<resonance>", ResolveFlourishOfferAction),)
