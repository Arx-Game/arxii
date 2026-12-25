"""The answer at ``/webclientdata``, where Evennia mounts its long-polling client (#5679)."""

from twisted.web.resource import Resource


class NoAjaxClient(Resource):
    """404 for every request. The game websocket is the one way in from a browser.

    Wired by ``settings.AJAX_CLIENT_CLASS``. Evennia mounts whatever that names whenever its
    web client is on, and the websocket needs the web client to be on.
    """

    isLeaf = True  # noqa: N815 - Twisted's name

    def render(self, request):
        """Answer any method with 404 and an empty body."""
        request.setResponseCode(404)
        return b""
