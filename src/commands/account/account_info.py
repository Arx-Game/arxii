"""
Account information commands for ArxII.
"""

from typing import ClassVar

from actions.definitions.account_commands import (
    AccountEmailAction,
    AccountInfoAction,
    RosterStatusAction,
)
from commands.account.base import AccountFormCommand
from commands.syntax.forms import Form


class CmdAccount(AccountFormCommand):
    """
    Show account information, or set/update your account email.

    Bare ``@account``/``account`` shows your account information, preferences,
    and current session status (OOC account-level info, not character info).

    ``account email <address>`` sets your account's primary email address and
    (re)sends a verification link, the same allauth confirmation flow the web
    signup form uses. Telnet-registered accounts (``create <user> <pass>``
    collects no email) have no other way to satisfy the verified-email gate
    that character applications require (#2122).
    """

    key = "@account"
    aliases: ClassVar[list[str]] = ["account"]
    locks = "cmd:all()"
    help_category = "Account"
    forms = (
        Form("", AccountInfoAction),
        Form("<address>", AccountEmailAction, sub_verb="email"),
    )


class CmdRoster(AccountFormCommand):
    """
    Check your own pending roster application(s).

    Shows the status of applications you've already submitted. Roster
    browsing and applying for new characters happens on the website
    (see the connection screen or ``@account`` for the URL) - this
    command is a read-only status check, not a browse/apply surface
    (#2122).
    """

    key = "roster"
    aliases: ClassVar[list[str]] = []
    locks = "cmd:all()"
    help_category = "Account"
    forms = (
        Form("", RosterStatusAction),
        Form("", RosterStatusAction, sub_verb="status"),
    )
