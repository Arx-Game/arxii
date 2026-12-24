"""Staff keep a player out with ``ban`` and end a session with ``boot`` (#5679).

Every way in checks one list of bans (``evennia_extensions.ban_list``). Our ``ban`` writes it in
the shape Evennia's ``unban`` reads. Evennia's own ``ban`` guesses from the line whether it holds
a name or an address, never says that a name is nobody's, and leaves open sessions open.
Evennia's ``boot`` closes a session without a reason, which the web client takes for a dropped
connection and reconnects, so ours ends the session through the session handler.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import evennia
from evennia.accounts.models import AccountDB
from evennia.commands.default.admin import (
    IPREGEX,
    CmdBan as EvenniaCmdBan,
    CmdBoot as EvenniaCmdBoot,
    CmdUnban as EvenniaCmdUnban,
    list_bans,
)
from evennia.utils import logger, search

from evennia_extensions.ban_list import add_ban, reread_bans, stored_bans
from server.conf.sessionhandler import BOOT_ONE_REASON, BOOT_REASON

if TYPE_CHECKING:
    from collections.abc import Generator

    from evennia.server.serversession import ServerSession

_BY_ADDRESS = "ip"
_BY_SESSION_ID = "sid"
_WITHOUT_A_LINE = "quiet"
_YES = ("y", "yes")
_NO = ("n", "no")


class CmdBan(EvenniaCmdBan):  # noqa: COMMAND_FORMS - Evennia's staff command with no Arx action
    """
    Keep an account or an address out of the game.

    Usage:
      ban
      ban <account name> [: reason]
      ban/ip <address> [: reason]

    ban alone lists the active bans with their numbers. The reason is for other
    staff. The player is never shown it.

    A ban takes the name of the account, not of a character. If no account has
    the name, ban says so and asks first. Such a ban keeps new players from
    signing up with that name.

    A banned account cannot sign in on the web or on telnet. A player who is in
    the game when the ban is made is taken out of it, and a browser that was
    signed in is treated as signed out.

    An address is four numbers with dots between them, and * stands for any
    number. An address ban refuses everybody who connects from that address, so
    a ban on many addresses can also refuse players who did nothing. It cannot
    match the newer IPv6 addresses. Ban those players by account name.

    Your own sessions stay open if the ban covers you, so that you can use unban.

    Examples:
      ban thomas : harassment
      ban/ip 134.233.2.111
      ban/ip 134.233.2.*
    """

    def func(self) -> Generator[str, str]:
        target, _, reason = (part.strip() for part in self.args.partition(":"))
        if not target:
            self.msg(list_bans(self, stored_bans()))
            return
        by_address = _BY_ADDRESS in self.switches
        if by_address and not IPREGEX.fullmatch(target):
            self.msg(
                "An address ban takes four numbers with dots between them, and * stands for any "
                "number. Ban a player on an IPv6 address by account name."
            )
            return
        kind = "IP" if by_address else "Name"
        if by_address or AccountDB.objects.filter(username__iexact=target).exists():
            answer = yield f"Are you sure you want to {kind}-ban '|w{target}|n' [Y]/N?"
            sure = str(answer).strip().lower() not in _NO
        else:
            answer = yield (
                f"No account is named {target}. A ban takes the name of an account, not of a "
                "character, and ban/ip takes an address. Ban the name anyway, so that nobody can "
                "sign up with it? Y/[N]"
            )
            sure = str(answer).strip().lower() in _YES
        if not sure:
            self.msg("Aborted.")
            return
        ban = add_ban(target, reason, by_address=by_address)
        self.msg(f"{kind}-ban '|w{target}|n' was added. Use |wunban|n to reinstate.")
        logger.log_sec(
            f"Banned {kind}: {target} (Caller: {self.caller}, IP: {self.session.address})."
        )
        evennia.SESSION_HANDLER.enforce_ban(ban, typed_by=self.account)


class CmdUnban(EvenniaCmdUnban):  # noqa: COMMAND_FORMS - Evennia's staff command with no Arx action
    """
    Lift a ban.

    Usage:
      unban
      unban <number>

    unban alone lists the active bans with their numbers. The player can sign in
    again at once.
    """

    def func(self) -> Generator[str, str]:
        yield from super().func()
        reread_bans()
        evennia.SESSION_HANDLER.release_unbanned_sessions()


class CmdBoot(EvenniaCmdBoot):  # noqa: COMMAND_FORMS - Evennia's staff command with no Arx action
    """
    End a player's session.

    Usage:
      boot <account name> [: reason]
      boot/sid <session id> [: reason]
      boot/quiet <account name> [: reason]

    Every session of the account ends, or the one session with boot/sid. The
    player reads that staff ended the session, and the reason when there is one.
    boot/quiet shows the player nothing.

    The player can sign in again. Use ban first to keep them out.
    """

    def func(self) -> None:
        target, _, reason = (part.strip() for part in self.args.partition(":"))
        if not target:
            self.msg("Usage: boot <account name> [: reason]")
            return
        by_id = _BY_SESSION_ID in self.switches
        sessions = self._session(target) if by_id else self._sessions_of(target)
        if not sessions:
            return
        line = None
        if _WITHOUT_A_LINE not in self.switches:
            line = "Staff ended this session."
            if reason:
                line += f" Reason given: {reason}"
        account = sessions[0].account
        for session in sessions:
            reason_for_client = BOOT_ONE_REASON if by_id else BOOT_REASON
            evennia.SESSION_HANDLER.end_session(session, line, reason_for_client)
        booted = account.key if account else f"session {target}"
        self.msg(f"Booted {booted}.")
        logger.log_sec(
            f"Booted: {booted} (Reason: {reason}, Caller: {self.caller}, "
            f"IP: {self.session.address})."
        )

    def _session(self, sessid: str) -> list[ServerSession] | None:
        """The one session with this id, as a list, or None once the caller has been told why."""
        session = evennia.SESSION_HANDLER.get(int(sessid)) if sessid.isdecimal() else None
        if session is None:
            self.msg(f"{sessid} is not the id of a connected session.")
            return None
        if session.account and not self._may_boot(session.account):
            return None
        return [session]

    def _sessions_of(self, name: str) -> list[ServerSession] | None:
        """The account's sessions, or None once the caller has been told why there are none."""
        account = search.account_search(name).first()
        if account is None:
            self.msg(f"No account is named {name}.")
            return None
        if not self._may_boot(account):
            return None
        sessions = evennia.SESSION_HANDLER.sessions_from_account(account)
        if not sessions:
            self.msg(f"{account.key} is not connected.")
        return sessions

    def _may_boot(self, account: AccountDB) -> bool:
        """Evennia's ``boot`` lock on the account; the caller is told when it refuses."""
        if account.access(self.caller, "boot"):
            return True
        self.msg(f"Permission to boot {account.key} is needed.")
        return False
