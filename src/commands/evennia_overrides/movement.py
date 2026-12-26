"""Evennia command overrides related to movement and item manipulation."""

from __future__ import annotations

from typing import ClassVar

from actions.definitions.currency import GiveCoinsAction
from actions.definitions.items import TakeOutAction
from actions.definitions.locations import SetPrimaryHomeAction
from actions.definitions.movement import DropAction, GetAction, GiveAction, HomeAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdGet(ArxCommand):
    """Pick up an item from the room or take an item out of a container."""

    key = "get"
    aliases: ClassVar[list[str]] = ["take"]
    locks = "cmd:all()"
    action = GetAction()
    feed_kind = "item"
    forms = (
        Form("<target>", GetAction),
        Form("<target> from <container>", TakeOutAction),
    )


class CmdDrop(ArxCommand):
    """Drop an item."""

    key = "drop"
    locks = "cmd:all()"
    action = DropAction()
    feed_kind = "item"
    forms = (Form("<target>", DropAction),)


class CmdGive(ArxCommand):
    """Give an item to someone, or hand them coppers directly.

    An amount such as ``3s 5c`` is read as coppers first, and anything else as an item you
    carry.
    """

    key = "give"
    locks = "cmd:all()"
    action = GiveAction()
    feed_kind = "item"
    forms = (
        Form("<amount> to <recipient>", GiveCoinsAction),
        Form("<item> to <recipient>", GiveAction),
    )


class CmdHome(ArxCommand):
    """Return to your home, or set it.

    Your home is where ``home`` recalls you to; a residence defaults to the first room you
    rent or acquire until you change it here (#1514). Setting it needs owner or tenant
    standing, directly or via family, organization or Academy standing.
    """

    key = "home"
    aliases: ClassVar[list[str]] = ["recall"]
    locks = "cmd:all()"
    action = HomeAction()
    forms = (
        Form("", SetPrimaryHomeAction, sub_verb="set"),
        Form("", HomeAction),
    )
