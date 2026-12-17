"""Telnet command for voluntary asset introduction (#2295, #5350)."""

from __future__ import annotations

from actions.definitions.assets import IntroduceAssetAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdIntroduce(ArxCommand):
    """Introduce one of your assets to a co-present ally.

    Creates a co-ownership NPCAsset for the ally, allowing them to task
    the same NPC independently. Both you and the ally must be in the
    same room.
    """

    key = "asset introduce"
    aliases = []
    locks = "cmd:all()"
    help_category = "Social"
    forms = (Form("<asset>=<ally>", IntroduceAssetAction),)
