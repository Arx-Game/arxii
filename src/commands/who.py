"""Telnet ``who`` command (#1463) — the online-presence roster.

A thin read over ``world.scenes.presence.who_listing``: currently-online characters by
active persona, with a **coarse** idle indicator (active / idle / away — never exact, so
identical idle times can't correlate an account's alts). The web frontend offers the same
data through the one service.
"""

from __future__ import annotations

from actions.definitions.presence_listings import WhoAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdWho(ArxCommand):
    """See who is currently online.

    Lists online characters with a rough idle indicator (active / idle / away).
    """

    key = "who"
    locks = "cmd:all()"
    help_category = "General"
    action = WhoAction()
    forms = (Form("", WhoAction),)
