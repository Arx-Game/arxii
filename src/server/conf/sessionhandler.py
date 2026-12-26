"""The Server's session handler: who may sign in, and ending a session on purpose (#5679).

Wired by ``settings.SERVER_SESSION_HANDLER_CLASS``; live as ``evennia.SESSION_HANDLER``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import evennia
from evennia.server.portal import amp
from evennia.server.sessionhandler import ServerSessionHandler as BaseServerSessionHandler
from evennia.utils import logger

from evennia_extensions.ban_list import REFUSED_LINE, is_banned

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB
    from evennia.server.serversession import ServerSession

    from evennia_extensions.ban_list import Bans

# The web client reconnects after every close except one that carries a reason it knows
# (``SERVER_QUIT_CLOSE_REASONS`` in ``frontend/src/hooks/types.ts``, pinned by
# ``web/tests/test_quit_close_reason_parity.py``).
BOOT_REASON = "boot"
#: One session of an account, where ``boot`` is all of them.
BOOT_ONE_REASON = "boot/sid"
BAN_REASON = "ban"

#: In a session's ``server_data``: its account typed the ban that covers it, so it stays open.
#: Whoever bans their own address by mistake must still be able to type ``unban``. The Portal
#: keeps ``server_data`` and hands it to the next Server, so the mark survives a restart.
KEPT_KEY = "kept_through_own_ban"


class ServerSessionHandler(BaseServerSessionHandler):
    """Evennia's handler, with a ban check at sign-in and a close the web client keeps to."""

    #: Set by ``at_server_cold_start`` and read by the session sync that follows it.
    started_cold = False

    def login(self, session, account, force=False, testmode=False):
        """Refuse a banned account; every other sign-in is Evennia's.

        Each websocket and telnet sign-in ends here. A browser's socket arrives already
        signed in from its cookie, and telnet's ``connect`` takes an email address, which the
        name check in ``Account.authenticate`` cannot know.
        """
        if not is_banned(account.username, session.address):
            super().login(session, account, force=force, testmode=testmode)
            return
        logger.log_sec(f"Sign-in refused (banned): {account} (IP: {session.address}).")
        # The Portal marked a browser's session as signed in. The account never was, so its
        # disconnect hooks must not run.
        session.logged_in = False
        session.uid = None
        self.end_session(session, REFUSED_LINE, BAN_REASON)

    def portal_sessions_sync(self, portalsessionsdata):
        """Bring the Portal's sessions back after a restart, then end the ones a ban covers.

        Evennia restores a session with its account and never calls ``login``, so the check a
        sign-in gets is made here, also when something else in the restart goes wrong.
        """
        try:
            super().portal_sessions_sync(portalsessionsdata)
        finally:
            self._end_banned_sessions()
        if self.started_cold:
            self.started_cold = False
            self._reconnect_web_sessions_without_a_character()

    def _reconnect_web_sessions_without_a_character(self) -> None:
        """Close the web sockets a stopped Server left signed in and out of the world.

        A Server that stops takes every character out of play, and the Portal keeps the
        sockets. The web client takes its character up on a new socket only, so an idle page
        would miss every new line while it still said "In world". No reason goes with the
        close, so the client connects again.
        """
        for session in self._account_sessions():
            if not session.puppet and self._on_web(session):
                self._ended(session, "", "")

    def enforce_ban(self, ban: Bans, typed_by: AccountDB) -> None:
        """End the open sessions a ban covers, except those of the account that typed it.

        The exception is for a staff member's own ban only: a ban by somebody else on the same
        account takes it away.
        """
        for session in self._account_sessions():
            if ban.cover(session.account.username, session.address):
                self._set_kept(session, session.account == typed_by)
        self._end_banned_sessions()

    def release_unbanned_sessions(self) -> None:
        """Take the mark off every session no ban covers any more, once ``unban`` has run."""
        for session in self._account_sessions():
            if not is_banned(session.account.username, session.address):
                self._set_kept(session, False)

    def kept_through_ban(self, account: AccountDB) -> bool:
        """Whether ``account`` has a session that its own ban left open.

        A staff member's web client needs its web requests as well as its socket, or it leaves
        the game screen and ``unban`` with it.
        """
        return any(self._is_kept(session) for session in self.sessions_from_account(account))

    def _end_banned_sessions(self) -> None:
        for session in self._account_sessions():
            if self._is_kept(session) or not is_banned(session.account.username, session.address):
                continue
            if not self._ended(session, REFUSED_LINE, BAN_REASON):
                self._drop_session(session)

    def _ended(self, session: ServerSession, line: str, reason: str) -> bool:
        """Run ``end_session`` and say whether it went through; one failure stops no other."""
        try:
            self.end_session(session, line, reason)
        except Exception:  # noqa: BLE001 - the game's own sign-out steps can fail in any way
            logger.log_trace(f"The sign-out of a session went wrong: {session}")
            return False
        return True

    def _drop_session(self, session: ServerSession) -> None:
        """Take ``session`` out of the game and have the Portal close it, and run no hook."""
        session.logged_in = False
        self.pop(session.sessid, None)
        evennia.EVENNIA_SERVER_SERVICE.amp_protocol.send_AdminServer2Portal(
            session, operation=amp.SDISCONN, reason=BAN_REASON if self._on_web(session) else ""
        )

    @staticmethod
    def _on_web(session: ServerSession) -> bool:
        from world.scenes.interaction_services import WEB_PROTOCOL_KEYS  # noqa: PLC0415

        return str(session.protocol_key or "") in WEB_PROTOCOL_KEYS

    def _account_sessions(self) -> list[ServerSession]:
        """Every signed-in session. One restored for an account since deleted has none."""
        return [session for session in self.get_sessions() if session.account]

    @staticmethod
    def _is_kept(session: ServerSession) -> bool:
        return KEPT_KEY in session.server_data

    def _set_kept(self, session: ServerSession, kept: bool) -> None:
        """Mark ``session`` or take its mark off, here and in the Portal.

        The Portal is told at once, because a Server that stops without a reload tells it
        nothing.
        """
        if kept == self._is_kept(session):
            return
        if kept:
            session.server_data[KEPT_KEY] = True
        else:
            del session.server_data[KEPT_KEY]
        self.session_portal_partial_sync({session.sessid: {"server_data": session.server_data}})

    def end_session(self, session, line, reason):
        """Show ``line``, if there is one, and end ``session`` so its client stays out.

        The web client gets the line as a ``session_ended`` frame, since the game screen that
        prints text is about to close, and ``reason`` on the close frame. Telnet gets the line
        as text and no reason, because it would print the reason to the player.
        """
        on_web = self._on_web(session)
        if line and on_web:
            session.msg(session_ended=((), {"message": line}))
        elif line:
            session.msg(line)
        self.disconnect(session, reason=reason if on_web else "")
