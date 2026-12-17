"""Evennia command overrides related to perception."""

from __future__ import annotations

from typing import ClassVar

from actions.definitions.perception import (
    GlanceAction,
    InventoryAction,
    LookAction,
    LookAtItemAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdLook(ArxCommand):
    """Examine a location, character, or item.

    Looking at a character, an item or a part of a room is one look. ``look <owner>'s <item>``
    and ``look <item> on <owner>`` examine an item worn on someone, and ``look <item> in
    <container>`` one inside an open container.
    """

    key = "look"
    aliases: ClassVar[list[str]] = ["l", "ls"]
    locks = "cmd:all()"
    arg_regex = r"\s|$"
    action = LookAction()
    feed_kind = "look"
    forms = (
        Form("", LookAction),
        Form("<owner>'s <item>", LookAtItemAction),
        Form("<item> on <owner>", LookAtItemAction),
        Form("<item> in <container>", LookAtItemAction),
        Form("<target>", LookAction),
    )


class CmdGlance(ArxCommand):
    """Take a short look: physical details and health."""

    key = "glance"
    locks = "cmd:all()"
    arg_regex = r"\s|$"
    action = GlanceAction()
    feed_kind = "look"
    forms = (
        Form("", GlanceAction),
        Form("<target>", GlanceAction),
    )


class CmdInventory(ArxCommand):
    """View inventory."""

    key = "inventory"
    aliases: ClassVar[list[str]] = ["inv", "i"]
    locks = "cmd:all()"
    action = InventoryAction()
    forms = (Form("", InventoryAction),)
