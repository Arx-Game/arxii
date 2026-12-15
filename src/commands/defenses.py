"""Defense (bars/ward/alarm) telnet command — the ``defense <subverb>``
namespace (#2177). Mirrors ``CmdLabStation``'s subverb-routing shape
(``commands/crafting_station.py``). No business logic lives here — the
command only reads its line through its forms, which reach
``StartDefenseInstallationAction`` / ``FundRoomWardAction`` / ``ShowDefensesAction`` in
``actions/definitions/room_features.py`` through the same dispatcher the web
``DefenseInstallViewSet`` uses.
"""

from __future__ import annotations

from actions.definitions.room_features import (
    FundRoomWardAction,
    ShowDefensesAction,
    StartDefenseInstallationAction,
    UpgradeDefenseInstallationAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form

_INSTALL = "<kind> [exit=<exit>] [resonance=<resonance>] [condition=<condition>]"


class CmdDefense(ArxCommand):
    """Install, upgrade, or fund an exit/room defense.

    Bars are set on an exit (``exit=<name>``); a ward needs a resonance (``resonance=<name>``)
    and may react with a harmful condition (``condition=<name>``) and ``damage=<n>``. The level
    is 1 unless ``level=<n>`` is given. ``defense fund amount=<n>`` funds the room's ward.
    """

    key = "defense"
    locks = "cmd:all()"
    forms = (
        Form("", ShowDefensesAction),
        Form(_INSTALL, StartDefenseInstallationAction, sub_verb="install"),
        Form(_INSTALL, UpgradeDefenseInstallationAction, sub_verb="upgrade"),
        Form("", FundRoomWardAction, sub_verb="fund"),
    )
