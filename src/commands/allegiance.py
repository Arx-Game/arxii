"""Telnet verbs for after-fight allegiance choices (#4091): the ``sway`` verbs."""

from __future__ import annotations

from actions.definitions.allegiance import SendAwayAction
from actions.definitions.charm_asset import CharmAssetAction
from actions.definitions.social_requests import SettleRequestAction
from commands.command import ArxCommand
from commands.consent import REQUEST_LINE
from commands.syntax.forms import Form


class CmdSettle(ArxCommand):
    """Settle a charm, turn or calm on an NPC. Anyone in the scene may try."""

    key = "sway settle"
    locks = "cmd:all()"
    help_category = "Social"
    action = SettleRequestAction()
    forms = (Form(REQUEST_LINE, SettleRequestAction),)


class CmdSendAway(ArxCommand):
    """Send an NPC under your sway out of the scene."""

    key = "sway dismiss"
    locks = "cmd:all()"
    help_category = "Social"
    forms = (
        Form("<target>", SendAwayAction),
        Form("<opponent>", SendAwayAction),
    )


class CmdRetain(ArxCommand):
    """Take a won-over NPC into service as a charm-acquired asset."""

    key = "sway retain"
    locks = "cmd:all()"
    help_category = "Social"
    forms = (Form("<target>=<role_context>", CharmAssetAction),)
