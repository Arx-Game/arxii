"""Door lock/unlock/pick/break telnet commands (#1866, #2176).

Real implementation replacing the former stubs — each reads its line through its form and
reaches LockAction/UnlockAction/PickLockAction/BreakExitAction
(actions/definitions/doors.py). Room-owner/tenant gated (enforced by the
Action's prerequisite, not here) for lock/unlock; pick/break are the
intruder path gated only on having a character sheet.
"""

from __future__ import annotations

from actions.definitions.apartments import (
    AllowDoorForcingAction,
    ForbidDoorForcingAction,
    ListVisitorEntriesAction,
    VisitAction,
)
from actions.definitions.doors import (
    BreakExitAction,
    KnockAction,
    LockAction,
    PickLockAction,
    UnlockAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form

# Repeated Evennia lock string, extracted to satisfy S1192 (duplicate string literals).
_CMD_ALL = "cmd:all()"


class CmdLock(ArxCommand):
    """Lock an exit in your current room."""

    key = "lock"
    locks = _CMD_ALL
    action = LockAction()
    forms = (Form("<exit>", LockAction),)


class CmdUnlock(ArxCommand):
    """Unlock an exit in your current room."""

    key = "unlock"
    locks = _CMD_ALL
    action = UnlockAction()
    forms = (Form("<exit>", UnlockAction),)


class CmdKnock(ArxCommand):
    """Knock at an exit, so the room behind it hears."""

    key = "knock"
    locks = _CMD_ALL
    action = KnockAction()
    forms = (Form("<exit>", KnockAction),)


class CmdVisit(ArxCommand):
    """Go into an apartment room you have a key to, from outside its building."""

    key = "visit"
    locks = _CMD_ALL
    action = VisitAction()
    forms = (Form("", ListVisitorEntriesAction), Form("<room>", VisitAction))


class CmdPick(ArxCommand):
    """Pick the lock on an exit in your current room."""

    key = "door pick"
    locks = _CMD_ALL
    action = PickLockAction()
    forms = (Form("<exit>", PickLockAction),)


class CmdBreak(ArxCommand):
    """Break through the lock on an exit in your current room."""

    key = "door break"
    locks = _CMD_ALL
    action = BreakExitAction()
    forms = (Form("<exit>", BreakExitAction),)


class CmdAllowForcing(ArxCommand):
    """Let others try to pick or break your apartment door."""

    key = "door allow"
    locks = _CMD_ALL
    action = AllowDoorForcingAction()
    forms = (Form("<exit>", AllowDoorForcingAction),)


class CmdForbidForcing(ArxCommand):
    """Stop anyone picking or breaking your apartment door."""

    key = "door forbid"
    locks = _CMD_ALL
    action = ForbidDoorForcingAction()
    forms = (Form("<exit>", ForbidDoorForcingAction),)
