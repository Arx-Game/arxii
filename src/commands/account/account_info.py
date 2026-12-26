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
    Show your account information, or set your account email.

    Typed alone, ``@account`` (or ``account``) shows your account information,
    preferences and current session. It is about your account and not your
    character.

    ``account email <address>`` sets your main email address and sends a
    verification link to it. You need a verified email to apply for a character.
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
    Check the roster applications you have sent.

    It lists your pending applications and their status. You browse the roster
    and apply for a character on the website. The connection screen and
    ``@account`` show its address.
    """

    key = "roster"
    aliases: ClassVar[list[str]] = []
    locks = "cmd:all()"
    help_category = "Account"
    forms = (
        Form("", RosterStatusAction),
        Form("", RosterStatusAction, sub_verb="status"),
    )
