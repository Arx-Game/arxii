"""Types for vitals service layer."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class WakeResult:
    """Result of an unconscious character's attempt to wake (#2287).

    ``attempted`` is False when no roll happened (not unconscious, dying,
    or rate-limited); ``woke`` is True when the Unconscious condition was
    removed (check passed or the guaranteed-wake deadline lapsed).
    """

    attempted: bool = False
    woke: bool = False
    message: str = ""
