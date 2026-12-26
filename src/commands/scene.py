"""Telnet command for scene administration.

Each verb is a form over one thin action (``actions/definitions/scenes.py`` and ``rounds.py``),
the same actions the web calls. No business logic lives here.
"""

from __future__ import annotations

from actions.definitions.rounds import (
    InterposeForAllyAction,
    SetSceneRoundAction,
    SuccorAllyAction,
)
from actions.definitions.scenes import (
    CancelDecisiveAction,
    DecisiveStatusAction,
    DropPrecapturedAction,
    FinishSceneAction,
    GrantSceneGMByNameAction,
    ListPrecapturedAction,
    MarkDecisiveBeatAction,
    SceneStatusAction,
    StartSceneAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdScene(ArxCommand):
    """Manage a scene in your current room.

    `scene` or `scene status` shows the scene here and its round. `scene start [name]` starts
    one and `scene finish` finishes it. `scene gm <name>` grants GM status to a present
    approved GM when auto-enrollment missed them (you must already administer the scene).
    `scene round [open|pose_order|strict] [quorum=<pct>] [cap=<n>] [lock=on|off]` sets the round
    mode and its knobs. `scene succor <ally>` shelters an ally from a hazard this round and
    `scene interpose <ally>` guards one from sudden harm. `scene capture` lists the poses
    captured before the scene began and `scene capture <n>` drops everything before the nth.
    `scene decisive <beat>` marks the next graded check as decisive for a beat, `scene decisive
    cancel` cancels the marker and `scene decisive status` shows it.
    """

    key = "scene"
    locks = "cmd:all()"
    forms = (
        Form("", SceneStatusAction),
        Form("", SceneStatusAction, sub_verb="status"),
        Form("<name>", StartSceneAction, sub_verb="start"),
        Form("", FinishSceneAction, sub_verb="finish"),
        Form("<person>", GrantSceneGMByNameAction, sub_verb="gm"),
        Form("<mode>", SetSceneRoundAction, sub_verb="round"),
        Form("<ally>", SuccorAllyAction, sub_verb="succor"),
        Form("<ally>", InterposeForAllyAction, sub_verb="interpose"),
        Form("", ListPrecapturedAction, sub_verb="capture"),
        Form("<position>", DropPrecapturedAction, sub_verb="capture"),
        Form("cancel", CancelDecisiveAction, sub_verb="decisive"),
        Form("status", DecisiveStatusAction, sub_verb="decisive"),
        Form("<beat>", MarkDecisiveBeatAction, sub_verb="decisive"),
    )
