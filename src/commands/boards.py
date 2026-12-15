"""Telnet bulletin board command (#3286, #5350).

One ``board`` command, scoped to the LOCATION board in the caller's current room: the telnet
parity surface for a play verb (org boards are read and posted from the web OrgPage Board tab;
the underlying Actions are shared either way). The lines are read against the actions' inputs.
"""

from __future__ import annotations

from actions.definitions.boards import (
    ListBoardAction,
    PostToBoardAction,
    ReadBoardPostAction,
    RemoveBoardPostAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdBoard(ArxCommand):
    """Read and post to the notice board in your current room.

    ``board`` lists the notices, ``board read <number>`` shows one, ``board remove <number>``
    takes one down, and ``board post <title> body=<body>`` pins a new one.
    """

    key = "board"
    locks = "cmd:all()"
    forms = (
        Form("", ListBoardAction),
        Form("<post>", ReadBoardPostAction, sub_verb="read"),
        Form("<post>", RemoveBoardPostAction, sub_verb="remove"),
    )


class CmdBoardPost(ArxCommand):
    """Pin a notice to the board in your current room.

    The title is what follows ``board post``, and ``body=`` carries the notice itself.
    """

    key = "board post"
    locks = "cmd:all()"
    action = PostToBoardAction()
    forms = (Form("<title> [body=<body>]", PostToBoardAction),)
