"""Urgent alerts to staff: a line on Discord with a link to the staff page (#6242)."""

from __future__ import annotations

import logging
import re

from django.conf import settings
import requests

logger = logging.getLogger(__name__)

#: Seconds the player's own request waits for Discord before it goes on without it.
_TIMEOUT = 5

#: What may not stand in the line. It can hold a name a player typed, and Discord would draw
#: a link, a line break or other Markdown in it as if staff's own alert said so.
_NOT_PLAIN = re.compile(r"[^\w '’:-]+")
_LONGEST_LINE = 200


def alert_staff(text: str, path: str) -> None:
    """Post ``text`` and the address of ``path`` to the staff Discord channel. Never raises.

    Does nothing while ``STAFF_ALERT_DISCORD_WEBHOOK`` is empty. It waits on the network, so
    call it from a web request and never from the game's reactor thread.
    """
    webhook = settings.STAFF_ALERT_DISCORD_WEBHOOK
    if not webhook:
        return
    line = _NOT_PLAIN.sub(" ", text)[:_LONGEST_LINE]
    payload = {
        # Angle brackets keep Discord from adding a preview of a page it cannot open.
        "content": f"{line}\n<{settings.SITE_URL}{path}>",
        # A name a player wrote, such as "@everyone", must not ping the channel.
        "allowed_mentions": {"parse": []},
    }
    try:
        response = requests.post(webhook, json=payload, timeout=_TIMEOUT)
    except requests.RequestException as exc:
        # The error's own text holds the webhook address, which is a secret.
        reason = type(exc).__name__
        logger.error("Could not reach Discord for a staff alert (%s)", reason)  # noqa: TRY400 # NOSONAR
        return
    if not response.ok:
        logger.error("Discord refused a staff alert (HTTP %s)", response.status_code)
