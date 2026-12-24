"""Treat every signed-in web request from a banned account as signed out (#5679).

Signing in is refused at the door (``ArxAccountAdapter.pre_login``), but a browser that signed
in before the ban still holds a good session. This is the one place all of its requests pass:
the REST API, the staff pages and the account pages alike read ``request.user``. The session
itself is kept, so ``unban`` lets the browser straight back in.

Staff whose own ban covers them keep the sessions they had open, and their web requests with
them, until those sessions end.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from allauth.account.adapter import get_adapter
from django.contrib.auth.models import AnonymousUser
import evennia

from evennia_extensions.ban_list import is_banned

if TYPE_CHECKING:
    from collections.abc import Callable

    from django.http import HttpRequest, HttpResponse


class BannedAccountMiddleware:
    """Must come after ``SharedLoginMiddleware``, which can sign a request in."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        user = request.user
        if (
            user.is_authenticated
            and is_banned(user.username, get_adapter().get_client_ip(request))
            and not evennia.SESSION_HANDLER.kept_through_ban(user)
        ):
            request.user = AnonymousUser()
        return self.get_response(request)
