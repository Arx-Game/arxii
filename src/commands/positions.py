"""Positions telnet command — the ``position`` namespace (#2005, #3385, #5350).

Bare ``position`` lists the caller's current room's staged positions with their occupants and
ADJACENT-reach adjacency, or reports the room as unstaged. ``position <name>`` takes a place
when the caller is not yet placed anywhere (``TakePositionAction``) and moves when she is
(``MoveToPositionAction``); each form's input finds a name only for the caller in its state.
``position/fly`` and ``position/land`` dispatch ``TakeFlightAction`` and ``LandAction``
(#4663), ``position/pass <name>`` ``PassHeldGroundAction`` (#4663), ``position/stunt <feature>
to <place>`` ``PerformStuntAction`` (#4675) and ``position/place <target>=<place>``
``GMPlaceInPositionAction`` (#3385), which re-checks the GM gate server-side.
"""

from __future__ import annotations

from actions.definitions.positioning import (
    GMPlaceInPositionAction,
    LandAction,
    ListPositionsAction,
    MoveToPositionAction,
    PassHeldGroundAction,
    PerformStuntAction,
    TakeFlightAction,
    TakePositionAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdPosition(ArxCommand):
    """Enter or move within your current room's tactical position graph.

    Bare ``position`` lists the places here, who stands in each, and which an enemy
    holds against you in a fight ("held by <name>": stepping in stops you there).

    Switches:
        /fly    take flight into the air above where you stand.
        /land   come down onto the ground below you.
        /pass   roll to get past the enemy holding <position>, a place next to you.
        /stunt  use a feature where you stand (a chandelier, a rope) to reach <position>.
        /place  (GM) set <target> in <position>.
    """

    key = "position"
    locks = "cmd:all()"
    forms = (
        Form("", ListPositionsAction),
        Form("", TakeFlightAction, sub_verb="fly"),
        Form("", LandAction, sub_verb="land"),
        Form("<position>", PassHeldGroundAction, sub_verb="pass"),
        Form("<feature> to <position>", PerformStuntAction, sub_verb="stunt"),
        Form("<target>=<position>", GMPlaceInPositionAction, sub_verb="place"),
        Form("<position>", TakePositionAction),
        Form("<position>", MoveToPositionAction),
    )
