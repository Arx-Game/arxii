"""Telnet ``fightingstyle`` command (#6214): list the fighting styles, or choose one."""

from __future__ import annotations

from actions.definitions.fighting_style import (
    ChooseFightingStyleAction,
    ListFightingStylesAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdFightingStyle(ArxCommand):
    """Choose how your character fights.

    Type 'fightingstyle' by itself to see every style and the vows each works with. A vow gives
    you nothing unless your style works with that vow.
    """

    key = "fightingstyle"
    locks = "cmd:all()"
    help_category = "Covenants"
    forms = (
        Form("", ListFightingStylesAction),
        Form("<style>", ChooseFightingStyleAction),
    )
