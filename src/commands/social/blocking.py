"""Telnet block/mute commands (#1278).

Thin wrappers over ``world.scenes.block_services`` / ``mute_services`` — the telnet-compatibility
face of the same controls the web persona menu uses. No business logic here.
"""

from __future__ import annotations

from actions.definitions.blocking import (
    BlockAction,
    LiftBlockAction,
    LiftMuteAction,
    ListBlocksAction,
    MuteAction,
    ShareBlockAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form

_LOCK_ALL = "cmd:all()"


class CmdBlock(ArxCommand):
    """Stop you and a character's player from seeing each other in the game.

    A block is for harassment and abuse. To stop seeing what somebody writes, use mute instead.
    You must give a reason, which staff can read, and add the /confirm switch. After you lift a
    block, you cannot block the same character again for a week. Use the /persona switch to
    block only this one character.
    """

    key = "block"
    locks = _LOCK_ALL
    forms = (Form("<target>=<reason>", BlockAction),)


class CmdUnblock(ArxCommand):
    """Lift a block. It ends in an hour. You cannot block them again for a week after that."""

    key = "block lift"
    locks = _LOCK_ALL
    forms = (Form("<blocked>", LiftBlockAction),)


class CmdShareBlock(ArxCommand):
    """Extend a block on one character to their player."""

    key = "block share"
    locks = _LOCK_ALL
    forms = (Form("<blocked>", ShareBlockAction),)


class CmdMute(ArxCommand):
    """Stop seeing what a character says. They are never told.

    It mutes this one character only. The scope is ic, ooc or both, and is both when left out.
    """

    key = "mute"
    locks = _LOCK_ALL
    forms = (Form("<target>[=<scope>]", MuteAction),)


class CmdUnmute(ArxCommand):
    """Stop muting a character."""

    key = "mute lift"
    locks = _LOCK_ALL
    forms = (Form("<muted>", LiftMuteAction),)


class CmdBlockList(ArxCommand):
    """List the characters you've blocked and muted."""

    key = "block list"
    locks = _LOCK_ALL
    forms = (Form("", ListBlocksAction),)
