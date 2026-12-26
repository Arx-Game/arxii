"""Telnet ``deed`` command: spread a tale or save a deed story (#1503).

A single namespace command reads its line through its forms, which reach two SCENE_ADAPTIVE
actions: ``SpreadTaleAction`` (``deed spread ...``) and ``SaveDeedStoryAction``
(``deed story ...``). Eligibility, scene participation and deed awareness all live in the
actions, just like the web endpoints.
"""

from __future__ import annotations

from actions.definitions.deeds import SaveDeedStoryAction, SpreadTaleAction
from commands.command import DispatchCommand
from commands.syntax.forms import Form


class CmdDeed(DispatchCommand):
    """Record or spread word of deeds your persona knows.

    The effort is low, medium or high, and medium if you leave it out. The specialization is
    a kind of Performance used for telling tales. The pose is what you do while you tell it.

    Examples:
        deed spread The Sinking of the Argent
        deed spread 47 effort=high pose=Singing a mournful ballad.
        deed story The Sinking of the Argent=I was there when she went down.
    """

    key = "deed"
    locks = "cmd:all()"
    forms = (
        Form(
            "<deed> [specialization=<specialization>] [pose=<pose>]",
            SpreadTaleAction,
            sub_verb="spread",
        ),
        Form("<deed>=<text>", SaveDeedStoryAction, sub_verb="story"),
    )
