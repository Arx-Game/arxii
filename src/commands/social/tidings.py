"""Telnet ``tidings`` command (#1450): the pull and browse face of the public-reaction feed.

Two thin actions over ``world.tidings.services``: recent public events (deeds your societies
celebrate, scandals they whisper about) scoped to what your active character would have heard.
The web frontend offers the same feed; both converge on the one service.
"""

from __future__ import annotations

from actions.definitions.tidings import LocalTidingsAction, TidingsAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdTidings(ArxCommand):
    """Catch up on the tidings your character's circles would have heard.

    Deeds your societies celebrate and scandals they whisper about, newest first, scoped to the
    societies and organizations your active character belongs to. In a room with a notice board
    or town crier, ``tidings local`` reads the local slice instead.
    """

    key = "tidings"
    locks = "cmd:all()"
    forms = (
        Form("", TidingsAction),
        Form("", LocalTidingsAction, sub_verb="local"),
    )
