"""Open/close window telnet commands (#2175).

Each reads its line through its form and reaches OpenWindowAction/CloseWindowAction,
mirroring the #1866 door lock/unlock command pattern.
"""

from __future__ import annotations

from actions.definitions.windows import CloseWindowAction, OpenWindowAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdOpenWindow(ArxCommand):
    """Open a window exit in your current room."""

    key = "window open"
    locks = "cmd:all()"
    action = OpenWindowAction()
    forms = (Form("<exit>", OpenWindowAction),)


class CmdCloseWindow(ArxCommand):
    """Close a window exit in your current room."""

    key = "window close"
    locks = "cmd:all()"
    action = CloseWindowAction()
    forms = (Form("<exit>", CloseWindowAction),)
