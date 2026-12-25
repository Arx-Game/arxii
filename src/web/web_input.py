"""Count a choice made on the web page as input, for the idle time (#5840).

The Who list, and ``player_is_away``, read each session's last input. Evennia stamps it for a
typed line only, so a player who played by clicking read as idle. This is the one place every
REST request passes: a request that writes is a choice, and it stamps the sessions that play
the character the request names. A read (GET) is the page asking for news and stamps nothing.
The websocket's own choices are stamped in ``server.conf.inputfuncs.execute_action``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from web.api.mixins import ACTING_CHARACTER_HEADER

if TYPE_CHECKING:
    from collections.abc import Callable

    from django.http import HttpRequest, HttpResponse

_READS = frozenset({"GET", "HEAD", "OPTIONS"})

#: Writes an open page sends by itself when news arrives, with nobody at the keyboard: the
#: read marks of a channel and of poses on screen.
_SENT_BY_THE_PAGE = frozenset({"channel-subscription-mark-read", "play-read"})


class WebInputMiddleware:
    """Must come after the middleware that signs a request in."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        if request.method not in _READS and request.user.is_authenticated:
            self._stamp(request)
        return response

    @staticmethod
    def _stamp(request: HttpRequest) -> None:
        match = request.resolver_match
        if match is not None and match.url_name in _SENT_BY_THE_PAGE:
            return
        # Only the named character's sessions: stamping the player's other characters too
        # would make their idle states move together on the Who list.
        character_id = request.headers.get(ACTING_CHARACTER_HEADER, "")
        for session in request.user.sessions.all():
            if session.puppet is not None and str(session.puppet.pk) == character_id:
                session.update_session_counters()
