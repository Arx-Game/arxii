"""List the wheels a request sent to its own account in the response (#5373).

A roll made through a REST endpoint sends its wheel to the page on the websocket while the
response travels on HTTP, and either can arrive first. A page that shows the roll's result
when the response comes would name it while the wheel is still on its way. Every response
therefore carries ``X-Wheels``: the id of each wheel the request sent to the requesting
account, so the page holds the result until those wheels have landed.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.checks.theater import WHEELS_HEADER, collecting_wheels, format_wheels_header

if TYPE_CHECKING:
    from collections.abc import Callable

    from django.http import HttpRequest, HttpResponse


class WheelHeaderMiddleware:
    """Wraps each signed-in request in ``collecting_wheels`` and lists what it collected."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        user = request.user
        if not user.is_authenticated:
            return self.get_response(request)
        with collecting_wheels(user.pk) as sent:
            response = self.get_response(request)
        if sent:
            response[WHEELS_HEADER] = format_wheels_header(sent)
        return response
