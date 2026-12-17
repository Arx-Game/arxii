"""Lab station telnet command — the ``lab <subverb>`` namespace (#1234).

Mirrors ``CmdSanctum``'s subverb-routing shape. No business logic lives here — the command
only reads its line through its forms, which reach ``StartLabStationProjectAction`` /
``RepairLabStationAction`` / ``ShowLabStationAction`` in ``actions/definitions/room_features.py``
through the same dispatcher the web ``LabStationViewSet`` (Task 11) uses.
"""

from __future__ import annotations

from actions.definitions.room_features import (
    RepairLabStationAction,
    ShowLabStationAction,
    StartLabStationProjectAction,
    UpgradeLabStationProjectAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdLabStation(ArxCommand):
    """Interact with the Lab crafting station in your current room.

    Bare ``lab`` is the status hub. ``lab install`` starts an install project (level 1 unless
    ``level=<n>`` is given), ``lab upgrade level=<n>`` an upgrade project to level <n>, and
    ``lab repair points=<n>`` pays coppers to restore durability.
    """

    key = "lab"
    locks = "cmd:all()"
    forms = (
        Form("", ShowLabStationAction),
        Form("", StartLabStationProjectAction, sub_verb="install"),
        Form("", UpgradeLabStationProjectAction, sub_verb="upgrade"),
        Form("", RepairLabStationAction, sub_verb="repair"),
    )
