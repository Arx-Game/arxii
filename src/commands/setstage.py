"""Telnet face of SetTheStageAction (#1498, #5350).

Thin command: a STARTING-tier-or-higher GM (or staff) caller instantiates a
``PositionBlueprint`` into their current room. Delegates to ``SetTheStageAction`` via
``action.run()`` -- the same seam the web quick-action (``_set_the_stage_actions``) reaches. The
command lock is ``cmd:all()`` -- real authorization lives entirely in the Action's
``MinimumGMLevelPrerequisite`` (#2117).
"""

from __future__ import annotations

from actions.definitions.positioning import (
    ListBlueprintsAction,
    ListStagedPositionsAction,
    SetTheStageAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdSetStage(ArxCommand):
    """Set the stage in your current room -- apply a position blueprint.

    Requires STARTING-tier GM trust or higher (or staff). You must be
    standing in the room to stage. Bare ``stage positions`` shows this room's positions,
    ``stage positions list`` lists all position blueprints, and a blueprint's name or number
    instantiates it into this room; with ``/replace`` it replaces the existing positions.
    """

    key = "stage positions"
    aliases: list[str] = []
    locks = "cmd:all()"
    help_category = "Building"
    forms = (
        Form("", ListStagedPositionsAction),
        Form("", ListBlueprintsAction, sub_verb="list"),
        Form("<blueprint>", SetTheStageAction),
    )
