"""Staff keep a player out with ``ban`` and end a session with ``boot`` (#5679).

Evennia's ``ban`` and ``unban`` write the ban list. Ours run them unchanged and then have the
copy in memory read again, which is what every way in checks (``evennia_extensions.ban_list``).
A new ban also ends the sessions it covers, which Evennia leaves open.
Evennia's ``boot`` closes a session without a reason, which the web client takes for a dropped
connection and reconnects, so ours ends the session through the session handler.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import evennia
from evennia.commands.default.admin import (
    IPREGEX,
    CmdBan as EvenniaCmdBan,
    CmdBoot as EvenniaCmdBoot,
    CmdUnban as EvenniaCmdUnban,
)
from evennia.utils import logger, search

from evennia_extensions.ban_list import reread_bans
from server.conf.sessionhandler import BOOT_ONE_REASON, BOOT_REASON

if TYPE_CHECKING:
    from collections.abc import Generator

    from evennia.accounts.models import AccountDB
    from evennia.server.serversession import ServerSession

_BY_ADDRESS = "ip"
_BY_SESSION_ID = "sid"
_WITHOUT_A_LINE = "quiet"


class CmdBan(EvenniaCmdBan):  # noqa: COMMAND_FORMS - Evennia's staff command with no Arx action
    """
    Keep an account or an address out of the game.

    Usage:
      ban
      ban <account name> [: reason]
      ban/ip <address> [: reason]

    ban alone lists the active bans with their numbers. The reason is for other
    staff. The player is never shown it.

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
        # Evennia takes the line apart at its last colon and bans the first address it finds
        # in the rest, so a colon in the reason could ban something else than the target.
        target, colon, reason = (part.strip() for part in self.args.partition(":"))
        if _BY_ADDRESS in self.switches and target and not IPREGEX.fullmatch(target):
            self.msg(
                "An address ban takes four numbers with dots between them, and * stands for any "
                "number. Ban a player on an IPv6 address by account name."
            )
            return
        self.args = target + colon + reason.replace(":", ";")
        yield from super().func()
        if reread_bans():
            evennia.SESSION_HANDLER.end_banned_sessions(keep=self.account)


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
