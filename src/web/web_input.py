"""Count a choice made on the web page as input, for the idle time (#5840).

The Who list, and ``player_is_away``, read each session's last input. Evennia stamps it for a
typed line only, so a player who played by clicking read as idle. This is the one place every
REST request passes: a request that writes is a choice, and it stamps the sessions that play
the character the request names. A read (GET) is the page asking for news and stamps nothing.
The websocket's own choices are stamped in ``server.conf.inputfuncs.execute_action``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from evennia.objects.models import ObjectDB

from web.api.mixins import ACTING_CHARACTER_HEADER

if TYPE_CHECKING:
    from collections.abc import Callable

    from django.http import HttpRequest, HttpResponse

_READS = frozenset({"GET", "HEAD", "OPTIONS"})

#: POSTs an open page sends by itself when news arrives, with nobody at the keyboard: the
#: read marks of a channel and of poses on screen, the lookup of which pulls apply, and the
#: preview of a chosen pull.
_SENT_BY_THE_PAGE = frozenset(
    {"channel-subscription-mark-read", "play-read", "applicable-pulls", "thread-pull-preview"}
)


class WebInputMiddleware:
    """Must come after the middleware that signs a request in."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        return self.get_response(request)

    def process_view(self, request: HttpRequest, *_view: object) -> None:
        # Before the view runs: a declaration can resolve a whole round, and its player
        # must not read as away meanwhile.
        if request.method not in _READS and request.user.is_authenticated:
            self._stamp(request)

    @staticmethod
    def _stamp(request: HttpRequest) -> None:
        match = request.resolver_match
        if match is not None and match.url_name in _SENT_BY_THE_PAGE:
            return
        # Only the named character's sessions: stamping the player's other characters too
        # would make their idle states move together on the Who list.
        character_id = request.headers.get(ACTING_CHARACTER_HEADER, "")
        if not (character_id.isascii() and character_id.isdigit()):
            return
        # A character somebody plays is in the identity map; one that is not has no session.
        character = ObjectDB.get_cached_instance(int(character_id))
        if character is None or character.db_account_id != request.user.pk:
            return
        for session in character.sessions.all():
            session.update_session_counters()
