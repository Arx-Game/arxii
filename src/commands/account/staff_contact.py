"""Telnet pointer for the staff-contact surfaces (#2288) — web-first, pointer-only."""

from typing import ClassVar

from actions.definitions.account_commands import PetitionStatusAction
from commands.account.base import AccountFormCommand
from commands.syntax.forms import Form


class CmdPetition(AccountFormCommand):
    """
    Find out how to tell staff about an emergency, or check on your petition.

    You send a petition on the website, under Profile menu > Petition Staff.
    The form asks what kind of emergency it is and attaches the scene or
    character it is about. This command only tells you where to go and shows
    the status of your petition. For anything that is not an emergency, use the
    feedback form on the website.
    """

    key = "petition"
    aliases: ClassVar[list[str]] = []
    locks = "cmd:all()"
    help_category = "Account"
    forms = (
        Form("", PetitionStatusAction),
        Form("", PetitionStatusAction, sub_verb="status"),
    )
