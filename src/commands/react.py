"""Telnet reaction and favorite namespace command (#1341).

``react favorite <face>``, ``react emoji <face> emoji=<emoji>`` and ``react <kind> <face>`` read
their lines through forms and run thin actions over the reaction services
(``actions/definitions/scene_reactions.py``). A pose is the face's first in the running scene,
or the one ``pose=N`` names, numbered as ``endorse poses`` lists them. Bare ``react`` lists the
open reactable events in the scene.
"""

from __future__ import annotations

from actions.definitions.scene_reactions import (
    EmojiPoseAction,
    FavoritePoseAction,
    ListReactionWindowsAction,
    ReactEntranceAction,
    ReactKudosAction,
    ReactSpreadAssistAction,
    ReactWitnessAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdReact(ArxCommand):
    """React to a pose, or favorite one.

    `react favorite <face> [pose=<n>]` toggles a favorite, and `react emoji <face> [pose=<n>]
    emoji=<emoji>` toggles an emoji. `react kudos <face>` and `react entrance <face>
    choice=<resonance>` react to a moment on a pose, as do `spread_assist` and `witness`.
    Use `endorse poses <face>` to see the pose numbers. Bare `react` shows the open
    reactable events in the current scene.
    """

    key = "react"
    locks = "cmd:all()"
    forms = (
        Form("", ListReactionWindowsAction),
        Form("<face>", FavoritePoseAction, sub_verb="favorite"),
        Form("<face> [emoji=<emoji>]", EmojiPoseAction, sub_verb="emoji"),
        Form("<face> [choice=<choice>]", ReactEntranceAction, sub_verb="entrance"),
        Form("<face> [choice=<choice>]", ReactKudosAction, sub_verb="kudos"),
        Form("<face> [choice=<choice>]", ReactSpreadAssistAction, sub_verb="spread_assist"),
        Form("<face> [choice=<choice>]", ReactWitnessAction, sub_verb="witness"),
    )
