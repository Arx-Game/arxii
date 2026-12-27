"""The actions behind the account-level telnet commands (#2122, #2288, #4001, #5350).

An account command runs before any character acts (puppeting one, listing them, answering a
prompt, a staffer's reboot), so these actions are account-authorized: ``run(actor=None,
account=<the account>)``, the same shape as the event and ceremony actions. The command that
types them (``commands.account.base.AccountFormCommand``) reads the line through its forms and
passes the account, the object it was typed at (``viewer``) and the session; none of those
comes from a client, and none of these actions is in the registry, so the web never reaches
them.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import TYPE_CHECKING, Any, ClassVar

from allauth.account.models import EmailAddress

from actions.definitions.command_lines import CommandLinesAction
from actions.inputs.kinds import InputKind, Text
from commands.exceptions import CommandError
from evennia_extensions.reboot import request_reboot
from flows.execution.prompts import resolve_pending_prompt

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

# Minimal sanity check: full validation (deliverability, MX, etc.) is out of scope;
# allauth's own EmailAddress field validation runs on save.
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+$")

MSG_NO_ACCOUNT = "This can only be done from an account."


def account_of(kwargs: dict[str, Any]) -> Any:
    """The account the command passed, or a refusal when it passed none."""
    account = kwargs.get("account")
    if account is None:
        raise CommandError(MSG_NO_ACCOUNT)
    return account


@dataclass
class AccountCommandAction(CommandLinesAction):
    """The base of the account-level actions: no acting character, the account is the actor."""

    icon: str = "user"
    category: str = "account"


# ---------------------------------------------------------------------------
# Petition
# ---------------------------------------------------------------------------


@dataclass
class PetitionStatusAction(AccountCommandAction):
    """Point to the website's petition form and show the account's own open petition, if any.

    Filing happens on the website; this is a read-only status check scoped to the account, so
    no id-based lookup exists (#2288).
    """

    key: str = "petition_status"
    name: str = "Petition Status"

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - no acting character
        from world.player_submissions.constants import SubmissionStatus  # noqa: PLC0415
        from world.player_submissions.models import Petition  # noqa: PLC0415

        open_petition = Petition.objects.filter(
            account=account_of(kwargs), status=SubmissionStatus.OPEN
        ).first()
        if open_petition is None:
            return [
                "You have no open petition. Emergencies are filed on the website: "
                "Profile menu > Petition Staff (Emergency)."
            ]
        return [
            f"Your open petition ({open_petition.get_category_display()}) is awaiting staff. "
            "Details and staff notes are on the website under Petition Staff."
        ]


# ---------------------------------------------------------------------------
# Account and roster
# ---------------------------------------------------------------------------


@dataclass
class AccountInfoAction(AccountCommandAction):
    """Show the account's information, preferences and session status (OOC)."""

    key: str = "account_info"
    name: str = "Account Information"

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - no acting character
        account = account_of(kwargs)
        player_data = account.player_data
        lines = [
            f"Account Information for {account.username}",
            "=" * 50,
            f"Display Name: {player_data.display_name}",
            f"Email: {account.email}",
            f"Last Login: {account.last_login}",
            f"Account Created: {account.date_created}",
        ]
        sessions = account.sessions.all()
        lines.append(f"\nActive Sessions: {len(sessions)}")
        for i, session in enumerate(sessions, 1):
            puppet_info = f" (controlling {session.puppet.name})" if session.puppet else " (OOC)"
            lines.append(f"  Session {i}: {session.protocol_key}{puppet_info}")

        available_chars = account.get_available_characters()
        puppeted_chars = account.get_puppeted_characters()
        lines.append(f"\nCharacter Access: {len(available_chars)} character(s)")
        lines.extend(
            f"  {char.name}{' (currently playing)' if char in puppeted_chars else ''}"
            for char in available_chars
        )
        lines.extend(
            [
                "\nPreferences:",
                f"  Hide from watch lists: {player_data.hide_from_watch}",
                f"  Private mode: {player_data.private_mode}",
            ]
        )
        if account.is_staff:
            lines.append("\nStaff Information:")
            lines.append(f"  Karma: {player_data.karma}")
            lines.append(f"  GM Notes: {player_data.gm_notes or 'None'}")
        return lines


@dataclass
class AccountEmailAction(AccountCommandAction):
    """Set or update the account's primary email and send a verification link.

    The same allauth confirmation flow the web signup form uses. Telnet-registered accounts
    (``create <user> <pass>`` collects no email) have no other way to satisfy the
    verified-email gate that character applications require (#2122). It operates on the
    account the command passed only, so no caller can touch another account's email.

    allauth's higher-level ``add_email`` path calls ``django.contrib.messages.add_message``,
    which needs a real ``HttpRequest``; this calls ``EmailAddress.set_as_primary()`` and
    ``send_confirmation(request=None)`` directly, a supported shape here because
    ``HEADLESS_FRONTEND_URLS`` / ``settings.FRONTEND_URL`` is always an absolute URL.
    """

    key: str = "account_email"
    name: str = "Set Account Email"
    inputs: ClassVar[dict[str, InputKind]] = {"address": Text()}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - no acting character
        account = account_of(kwargs)
        address = str(kwargs["address"]).strip()
        if not address or not _EMAIL_RE.match(address):
            return [f"'{address}' doesn't look like a valid email address."]
        address = address.lower()
        email_address, _created = EmailAddress.objects.get_or_create(
            user=account, email=address, defaults={"email": address}
        )
        email_address.set_as_primary()
        if email_address.verified:
            return [f"Your account email is already set and verified: {address}"]
        email_address.send_confirmation(request=None, signup=False)
        return [
            f"Account email set to {address}. A verification link has been sent. "
            "Verify the address to unlock character applications."
        ]


@dataclass
class RosterStatusAction(AccountCommandAction):
    """Show the account's own pending roster applications (#2122).

    Scoped to the account's own player data, mirroring ``RosterEntryViewSet``'s owned scope;
    browsing and applying happen on the website.
    """

    key: str = "roster_status"
    name: str = "Roster Application Status"

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - no acting character
        pending = account_of(kwargs).player_data.get_pending_applications()
        if not pending:
            return ["You have no pending roster applications."]
        return [
            "Your pending roster applications:",
            *(
                f"  {application.character.character.db_key}: "
                f"{application.get_status_display()} "
                f"(applied {application.applied_date:%Y-%m-%d})"
                for application in pending
            ),
        ]


# ---------------------------------------------------------------------------
# Characters
# ---------------------------------------------------------------------------


@dataclass
class PuppetCharacterAction(AccountCommandAction):
    """Switch the session to control one of the account's available characters.

    A retired honoree with an accepted, open seance offer is reachable too, even though
    ``get_available_characters()`` excludes them (#2393). The name is the character's whole
    name, else the start of exactly one.
    """

    key: str = "puppet_character"
    name: str = "Control A Character"
    inputs: ClassVar[dict[str, InputKind]] = {"character": Text()}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - no acting character
        account = account_of(kwargs)
        char_name = str(kwargs["character"]).strip()
        available = (
            account.get_available_characters() + account.get_seance_manifestable_characters()
        )
        wanted = char_name.lower()
        target = next((char for char in available if char.name.lower() == wanted), None)
        if target is None:
            matches = [char for char in available if char.name.lower().startswith(wanted)]
            if len(matches) > 1:
                msg = f"Multiple matches: {', '.join(char.name for char in matches)}"
                raise CommandError(msg)
            if not matches:
                names = ", ".join(char.name for char in available)
                msg = f"Character '{char_name}' not found. Available: {names}"
                raise CommandError(msg)
            target = matches[0]
        _success, message = account.puppet_character_in_session(target, kwargs.get("session"))
        return [message]


@dataclass
class CharacterListAction(AccountCommandAction):
    """List the characters the account may play, with the slots it has used (#3996)."""

    key: str = "character_list"
    name: str = "List Characters"

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - no acting character
        from world.roster.services.slots import character_slots  # noqa: PLC0415

        account = account_of(kwargs)
        available = account.get_available_characters()
        puppeted = account.get_puppeted_characters()
        if not available:
            return ["You have no available characters. Contact staff for character access."]
        lines = ["Your available characters:"]
        lines.extend(
            f"  {char.name}{' (playing)' if char in puppeted else ''}" for char in available
        )
        # The same ledger the Hall shows. Exempt (staff) accounts have no total and no line.
        slots = character_slots(account)
        if not slots.exempt:
            lines.append(f"Slots: {slots.used} of {slots.total}")
        sessions = account.get_available_sessions()
        if sessions:
            lines.append(f"\nYou have {len(sessions)} session(s) available for character control.")
            lines.append("Use '@ic <character>' to control a character.")
        return lines


# ---------------------------------------------------------------------------
# Prompts and reboot
# ---------------------------------------------------------------------------


@dataclass
class PromptReplyAction(AccountCommandAction):
    """Send an answer to the suspended flow waiting on the prompt with this key."""

    key: str = "prompt_reply"
    name: str = "Reply To A Prompt"
    inputs: ClassVar[dict[str, InputKind]] = {"prompt": Text(), "answer": Text()}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - no acting character
        found = resolve_pending_prompt(
            account_id=account_of(kwargs).pk,
            prompt_key=str(kwargs["prompt"]).strip(),
            answer=str(kwargs["answer"]).strip(),
        )
        return ["Reply sent."] if found else ["No prompt is waiting with that key."]


@dataclass
class RebootAction(AccountCommandAction):
    """Restart both Evennia daemons (#4001): a staffer's, before any character acts."""

    key: str = "reboot"
    name: str = "Reboot The Game"

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - no acting character
        viewer = kwargs.get("viewer")
        # Same guard as Evennia's @shutdown: only a connected staffer reboots.
        if viewer is None or not viewer.sessions.get():
            return []
        # Told first: the request may stop this process before a reply could be sent.
        viewer.msg("Restarting the game: both daemons stop now and come back shortly.")
        request_reboot(requested_by=viewer.name)
        return []
