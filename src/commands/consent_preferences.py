"""Telnet consent preference management namespace (#1487).

One ``consent`` command reads a leading sub-verb through its forms and reaches the consent
actions in ``actions/definitions/consent_preferences.py``: the same ones the web settings page
dispatches. No business logic lives here.
"""

from __future__ import annotations

from actions.definitions.consent_preferences import (
    AddSocialConsentBlacklistAction,
    AddSocialConsentWhitelistAction,
    AllowSocialActionsAction,
    BlockSocialActionsAction,
    RemoveSocialConsentBlacklistAction,
    RemoveSocialConsentWhitelistAction,
    SetSocialConsentCategoryRuleAction,
    ShowConsentModesAction,
    ShowSocialConsentAction,
)
from commands.command import DispatchCommand
from commands.syntax.forms import Form


class CmdConsent(DispatchCommand):
    """Manage your social-consent preferences.

    ``consent`` shows your settings and ``consent modes`` explains each mode. ``on`` or
    ``off`` allows or blocks all social actions. ``category`` sets a category to everyone,
    whitelist, blacklist, friends, rivals or default. The whitelist is the people you always
    allow, and the blacklist the people barred in every mode.
    """

    key = "consent"
    locks = "cmd:all()"
    forms = (
        Form("", ShowSocialConsentAction),
        Form("", ShowConsentModesAction, sub_verb="modes"),
        Form("", AllowSocialActionsAction, sub_verb="on"),
        Form("", BlockSocialActionsAction, sub_verb="off"),
        Form("<category>=<mode>", SetSocialConsentCategoryRuleAction, sub_verb="category"),
        Form("add <persona> to <category>", AddSocialConsentWhitelistAction, sub_verb="whitelist"),
        Form(
            "remove <entry> from <category>",
            RemoveSocialConsentWhitelistAction,
            sub_verb="whitelist",
        ),
        Form("list", ShowSocialConsentAction, sub_verb="whitelist"),
        Form("list <category>", ShowSocialConsentAction, sub_verb="whitelist"),
        Form("add <persona> to <category>", AddSocialConsentBlacklistAction, sub_verb="blacklist"),
        Form(
            "remove <entry> from <category>",
            RemoveSocialConsentBlacklistAction,
            sub_verb="blacklist",
        ),
        Form("list", ShowSocialConsentAction, sub_verb="blacklist"),
        Form("list <category>", ShowSocialConsentAction, sub_verb="blacklist"),
    )
