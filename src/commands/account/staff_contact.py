"""Telnet pointer for the staff-contact surfaces (#2288) — web-first, pointer-only."""

from typing import ClassVar

from actions.definitions.account_commands import PetitionStatusAction
from commands.account.base import AccountFormCommand
from commands.syntax.forms import Form


class CmdPetition(AccountFormCommand):
    """
    Reach staff about an emergency, or check your petition's status.

    Filing happens on the website (Profile menu > Petition Staff) - the
    form walks you through the emergency categories and attaches the
    scene or character it is about. This command is a pointer plus a
    read-only status check, not a filing surface. For non-emergencies
    use the website's feedback form instead.
    """

    key = "petition"
    aliases: ClassVar[list[str]] = []
    locks = "cmd:all()"
    help_category = "Account"
    forms = (
        Form("", PetitionStatusAction),
        Form("", PetitionStatusAction, sub_verb="status"),
    )
