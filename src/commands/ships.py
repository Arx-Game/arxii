"""Ship telnet command: the ``ship <subverb>`` namespace (#1832 Task 9).

The command declares where each action's inputs sit in the typed line and the shared parser
reads it, reaching the Actions in ``actions/definitions/ships.py``. No game logic lives here.
"""

from __future__ import annotations

from actions.definitions.ships import (
    CommissionShipAction,
    RepairShipAction,
    ShipStatusAction,
    UpgradeShipAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdShip(ArxCommand):
    """Commission, upgrade, repair, or check a ship.

    Typed alone it reports the ship you stand aboard. ``ship=``, ``covenant=`` and
    ``name=`` may hold spaces: each runs to the next ``name=`` word, in any order. On
    ``commission`` ``ship=`` names the kind of ship to build; on the other verbs it names a ship
    you or your covenant own by its name or its number, and may be left out aboard it.
    """

    key = "ship"
    locks = "cmd:all()"
    forms = (
        Form("", ShipStatusAction),
        Form("[ship=<ship>]", ShipStatusAction, sub_verb="status"),
        Form(
            "ship=<ship> [covenant=<covenant>] name=<name>",
            CommissionShipAction,
            sub_verb="commission",
        ),
        Form("[ship=<ship>]", UpgradeShipAction, sub_verb="upgrade"),
        Form("[ship=<ship>]", RepairShipAction, sub_verb="repair"),
    )
