"""Speaker queue telnet command: the ``queue`` namespace (#2356).

Bare ``queue`` shows the current queue. Each sub-verb is a thin action, the same one the web
dispatches.
"""

from __future__ import annotations

from actions.definitions.speaker_queue import (
    AdvanceSpeakerQueueAction,
    CloseSpeakerQueueAction,
    JoinSpeakerQueueAction,
    LeaveSpeakerQueueAction,
    OpenSpeakerQueueAction,
    ShowSpeakerQueueAction,
    SkipSpeakerAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdLine(ArxCommand):
    """Manage a speaker queue in your current room."""

    key = "queue"
    locks = "cmd:all()"
    forms = (
        Form("", ShowSpeakerQueueAction),
        Form("", ShowSpeakerQueueAction, sub_verb="status"),
        Form("", OpenSpeakerQueueAction, sub_verb="open"),
        Form("", CloseSpeakerQueueAction, sub_verb="close"),
        Form("", JoinSpeakerQueueAction, sub_verb="join"),
        Form("", LeaveSpeakerQueueAction, sub_verb="leave"),
        Form("", AdvanceSpeakerQueueAction, sub_verb="next"),
        Form("<speaker>", SkipSpeakerAction, sub_verb="skip"),
    )
