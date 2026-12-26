"""Telnet ``wager`` command: tavern games coin-stakes gambling (#3292).

Thin wrapper: each verb is a REGISTRY action from ``actions.definitions.tavern_games``, the
same seam the web Place-bar game widget uses. A typed line names no table: each verb acts on
the open game at the place you sit at. No business logic here.
"""

from __future__ import annotations

from actions.definitions.tavern_games import (
    JoinGameAction,
    LeaveGameAction,
    OpenGameAction,
    RollGameAction,
    ShowGameAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdGame(ArxCommand):
    """Play a curated coin-stakes tavern game at your current Place.

    `wager` shows the open table at your place, `wager open <game>=<ante>` opens one,
    `wager join` antes in and takes a seat, `wager roll` rolls for the current hand and
    `wager leave` leaves the table. You take back your ante if you have not rolled. Once
    you have rolled, your ante stays in the pot.
    """

    key = "wager"
    locks = "cmd:all()"
    help_category = "Social"
    action = ShowGameAction()
    forms = (
        Form("", ShowGameAction),
        Form("<game>=<ante>", OpenGameAction, sub_verb="open"),
        Form("", JoinGameAction, sub_verb="join"),
        Form("", RollGameAction, sub_verb="roll"),
        Form("", LeaveGameAction, sub_verb="leave"),
    )
