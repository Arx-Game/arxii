"""Typed exceptions for the checks system.

Each carries a ``user_message`` safe to surface to a player; never pass ``str(exc)`` or
internal detail into an API response.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


class ChecksError(Exception):
    """Base for checks errors. Carries a player-safe message."""

    user_message = "That check could not be completed."

    def __init__(self, user_message: str | None = None) -> None:
        if user_message is not None:
            self.user_message = user_message
        super().__init__(self.user_message)


class ModifierConfigError(ChecksError):
    """A level the checks core needs has no authored row to read (#5093).

    Raised by the baseline readers when a lane has no ``ModifierLevelBaseline`` row at or
    below the requested level. Staff author the missing row; the required-content probe
    names it.
    """

    user_message = "The check scale is not fully configured."


def log_missing_row(source: str, who: object) -> None:
    """Log, with the traceback, that ``source`` needed an authored row that is missing.

    Called from inside an ``except ModifierConfigError`` block, by the action seam
    (``Action.run``) and by a page read that answers with what it can. One line for both, so
    staff search the log for one phrase.
    """
    logger.exception("%s needs an authored row that is missing, running for %s", source, who)
