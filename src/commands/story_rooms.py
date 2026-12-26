"""Telnet faces of the story-room play verbs (#2450).

Thin commands over the registry actions in ``actions/definitions/story_builder.py``:
``SpinUpSceneRoomAction`` / ``CloseSceneRoomAction`` (GM lifecycle, gated by
``MinimumGMLevelPrerequisite`` inside the action) and ``JoinStoryRoomAction`` /
``LeaveStoryRoomAction`` (open to any character with a sheet; authorization is the grant
itself, checked inside the service). Locks are ``cmd:all()`` throughout; real authorization
lives in the actions and services, the same seam ``setstage.py`` (``stage positions``) uses.
"""

from __future__ import annotations

from actions.definitions.story_builder import (
    CloseSceneRoomAction,
    JoinStoryRoomAction,
    LeaveStoryRoomAction,
    ListStoryRoomGrantsAction,
    SpinUpSceneRoomAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form

# Shared lock string for story-room commands (authorization lives in the actions).
_ALL_LOCK = "cmd:all()"


class CmdSceneRoom(ArxCommand):
    """Open a temporary GM-owned scene room.

    The room is yours to let characters into and to close.
    """

    key = "storyroom open"
    locks = _ALL_LOCK
    help_category = "Building"
    action = SpinUpSceneRoomAction()
    forms = (Form("<name> [description=<description>]", SpinUpSceneRoomAction),)


class CmdCloseSceneRoom(ArxCommand):
    """Close a scene room you own, returning any characters inside it."""

    key = "storyroom close"
    locks = _ALL_LOCK
    help_category = "Building"
    action = CloseSceneRoomAction()
    forms = (Form("<room>", CloseSceneRoomAction),)


class CmdJoinRoom(ArxCommand):
    """Join a story room or a temporary scene room you have been let into.

    A bare `storyroom join` lists the rooms you may join. Name a room by its name or its number.
    Only rooms you may join count. If several share a name, you get a numbered list.
    """

    key = "storyroom join"
    locks = _ALL_LOCK
    help_category = "Building"
    action = JoinStoryRoomAction()
    forms = (
        Form("", ListStoryRoomGrantsAction),
        Form("<room>", JoinStoryRoomAction),
    )


class CmdLeaveRoom(ArxCommand):
    """Leave the story room you're currently in, returning to where you joined from."""

    key = "storyroom leave"
    locks = _ALL_LOCK
    help_category = "Building"
    action = LeaveStoryRoomAction()
    forms = (Form("", LeaveStoryRoomAction),)
