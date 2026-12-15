"""Telnet commands for item-specific actions: equip, unequip, put_in, take_out, use."""

from __future__ import annotations

from typing import ClassVar

from actions.definitions.currency import WithdrawCoinsAction
from actions.definitions.items import (
    EquipAction,
    PutInAction,
    TakeOutAction,
    UnequipAction,
    UseItemAction,
)
from actions.definitions.outfits import ApplyOutfitAction, UndressAction
from commands.command import ArxCommand
from commands.syntax.forms import Form

_CMD_ALL_LOCK = "cmd:all()"


class CmdWear(ArxCommand):
    """Equip an item from your inventory, or wear a saved outfit."""

    key = "wear"
    locks = _CMD_ALL_LOCK
    action = EquipAction()
    feed_kind = "item"
    forms = (
        Form("outfit <outfit>", ApplyOutfitAction),
        Form("<target>", EquipAction),
    )


class CmdUndress(ArxCommand):
    """Remove all worn items at once. They go back to your inventory."""

    key = "undress"
    locks = _CMD_ALL_LOCK
    action = UndressAction()
    forms = (Form("", UndressAction),)


class CmdRemove(ArxCommand):
    """Unequip (remove) a worn item."""

    key = "remove"
    locks = _CMD_ALL_LOCK
    action = UnequipAction()
    feed_kind = "item"
    forms = (Form("<target>", UnequipAction),)


class CmdPut(ArxCommand):
    """Put an item from your inventory into a container."""

    key = "put"
    locks = _CMD_ALL_LOCK
    action = PutInAction()
    feed_kind = "item"
    forms = (Form("<target> in <container>", PutInAction),)


class CmdWithdraw(ArxCommand):
    """Take an item out of a container in your inventory, or pull loose coins.

    Uses the key ``withdraw`` to avoid colliding with ``CmdGet``'s ``take`` alias. Loose cash
    rides a ``coins`` word on the same verb (#1909), as ``withdraw coins 3s 5c``.
    """

    key = "withdraw"
    locks = _CMD_ALL_LOCK
    action = TakeOutAction()
    feed_kind = "item"
    forms = (
        Form("coins <amount>", WithdrawCoinsAction),
        Form("<target> from <container>", TakeOutAction),
    )


class CmdUse(ArxCommand):
    """Use an item from your inventory, optionally on a target."""

    key = "use"
    aliases: ClassVar[list[str]] = []
    locks = _CMD_ALL_LOCK
    arg_regex = r"\s|$"
    action = UseItemAction()
    forms = (Form("<item> [on <target>]", UseItemAction),)
