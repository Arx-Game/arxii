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
    """Block a character's entire account so you can't see or be targeted by any of their faces.

    A reason is required and goes to staff, and a block only clears a full cron cycle after you
    lift it, so blocks are deliberate. Blocks the whole account by default (#2996) — use the
    /persona switch for the advanced, narrower option of blocking only this one face.
    """

    key = "block"
    locks = _LOCK_ALL
    forms = (Form("<target>=<reason>", BlockAction),)


class CmdUnblock(ArxCommand):
    """Lift a block. It stays in effect until the next cron sweep clears it."""

    key = "block lift"
    locks = _LOCK_ALL
    forms = (Form("<blocked>", LiftBlockAction),)


class CmdShareBlock(ArxCommand):
    """Extend an existing block so ALL your characters block them.

    They may then realize those characters share a player.
    """

    key = "block share"
    locks = _LOCK_ALL
    forms = (Form("<blocked>", ShareBlockAction),)


class CmdMute(ArxCommand):
    """Quietly filter a character's whole account out of your own feed (they're never aware).

    Mutes the whole account by default (#2996) — every face that player currently plays — for
    symmetry with block. Use the /persona switch for the advanced, narrower option of muting
    only this one face. The scope is ic, ooc or both, and is both when left out.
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
