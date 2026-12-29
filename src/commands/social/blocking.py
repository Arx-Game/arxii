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
    """Block a character's player so that you do not see each other in the game.

    A block is for harassment and abuse. To stop seeing what somebody writes, use mute instead.
    Staff can read the reason you give. After you lift a block, you cannot block the same
    character again for a week. The persona switch blocks only this one character.
    """

    key = "block"
    locks = _LOCK_ALL
    forms = (Form("<target>=<reason>", BlockAction),)


class CmdUnblock(ArxCommand):
    """Lift a block. The block ends in an hour. You cannot block them again for a week after."""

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

    Only this one character is muted. You can mute what they say in character (ic), out of
    character (ooc) or both. Both is the default.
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
