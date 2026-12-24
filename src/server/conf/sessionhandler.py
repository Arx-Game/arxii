"""The Server's session handler: who may sign in, and ending a session on purpose (#5679).

Wired by ``settings.SERVER_SESSION_HANDLER_CLASS``; live as ``evennia.SESSION_HANDLER``.
"""

from evennia.server.sessionhandler import ServerSessionHandler as BaseServerSessionHandler
from evennia.utils import logger

from evennia_extensions.ban_list import REFUSED_LINE, is_banned

# The web client reconnects after every close except one that carries a reason it knows
# (``SERVER_QUIT_CLOSE_REASONS`` in ``frontend/src/hooks/types.ts``, pinned by
# ``web/tests/test_quit_close_reason_parity.py``).
BOOT_REASON = "boot"
#: One session of an account, where ``boot`` is all of them.
BOOT_ONE_REASON = "boot/sid"
BAN_REASON = "ban"


class ServerSessionHandler(BaseServerSessionHandler):
    """Evennia's handler, with a ban check at sign-in and a close the web client keeps to."""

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

    def end_banned_sessions(self, keep):
        """End every open session the ban list refuses, except those of the account ``keep``.

        ``keep`` is the staff member who typed ``ban``: whoever bans their own address by
        mistake must still be able to type ``unban``.
        """
        for session in list(self.values()):
            account = session.account
            if not session.logged_in or account == keep:
                continue
            if is_banned(account.username, session.address):
                self.end_session(session, REFUSED_LINE, BAN_REASON)

    def kept_through_ban(self, account):
        """Whether ``account`` is banned and still has a session that the ban left open.

        Only the staff member who typed the ban does. Their web client needs its web requests
        as well as its socket, or it leaves the game screen and ``unban`` with it.
        """
        return any(
            is_banned(account.username, session.address)
            for session in self.sessions_from_account(account)
        )

    def end_session(self, session, line, reason):
        """Show ``line``, if there is one, and end ``session`` so its client stays out.

        The web client gets the line as a ``session_ended`` frame, since the game screen that
        prints text is about to close, and ``reason`` on the close frame. Telnet gets the line
        as text and no reason, because it would print the reason to the player.
        """
        from world.scenes.interaction_services import WEB_PROTOCOL_KEYS  # noqa: PLC0415

        on_web = str(session.protocol_key or "") in WEB_PROTOCOL_KEYS
        if line and on_web:
            session.msg(session_ended=((), {"message": line}))
        elif line:
            session.msg(line)
        self.disconnect(session, reason=reason if on_web else "")
