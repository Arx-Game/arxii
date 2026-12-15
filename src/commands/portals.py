"""Telnet `portal` command (#2222): Install/DissolvePortalAnchorAction.

Switch-routed, mirrors ``CmdRoom``'s manual switch dispatch (`locations.py`). The command only
declares where each action's inputs sit in the line; all business logic lives in
``actions/definitions/portals.py``.
"""

from __future__ import annotations

from actions.definitions.portals import DissolvePortalAnchorAction, InstallPortalAnchorAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdPortalAnchor(ArxCommand):
    """Install or dissolve a portal anchor in your current room."""

    key = "portal"
    locks = "cmd:all()"
    forms = (
        Form("<kind>=<name>", InstallPortalAnchorAction, sub_verb="install"),
        Form("", DissolvePortalAnchorAction, sub_verb="dissolve"),
        Form("<anchor>", DissolvePortalAnchorAction, sub_verb="dissolve"),
    )
