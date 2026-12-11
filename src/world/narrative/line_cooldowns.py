"""When a line last fired in a room, kept in memory: the cooldown mechanism for lines.

Owner ruling on PR #5505 (2026-12-11): "why isn't it a dict in a room that is in memory and
like records when lines fired or something and eventually clears? Like we'll clearly need
cooldown mechanics there". A room holds one :class:`LineCooldowns` (``Room.line_cooldowns``).
It records, per key, the moment a cooldown ends, and forgets a key once that moment has
passed. Nothing is written to the database, so a server restart, or the identity map
dropping the room, clears every cooldown in it; a line may then fire early, which is
harmless.

A key is anything hashable that names what waits. Entry lines (#2471, #5422) use
:func:`line_key` for the line itself, so a line shared by several rooms (an area line, a
library Mage Scar's line) waits in each room on its own, and :func:`scar_bearer_key` for a
bearer, so her several scars send one line per arrival between them. Another kind of line
with a cooldown adds a key function of its own here and uses the same record.
"""

from __future__ import annotations

from collections.abc import Hashable
from datetime import datetime, timedelta


def line_key(line_pk: int) -> tuple[str, int]:
    """The key an entry line waits under in a room."""
    return ("entry_line", line_pk)


def scar_bearer_key(character_pk: int) -> tuple[str, int]:
    """The key a bearer's Mage Scar lines share in a room: one line per wait between them."""
    return ("scar_bearer", character_pk)


class LineCooldowns:
    """One room's cooldowns: when each key's wait ends. In memory only."""

    def __init__(self) -> None:
        self._ends: dict[Hashable, datetime] = {}

    def is_waiting(self, key: Hashable, now: datetime) -> bool:
        """Whether ``key`` is still cooling down at ``now``. An ended wait is forgotten."""
        ends = self._ends.get(key)
        if ends is None:
            return False
        if now >= ends:
            del self._ends[key]
            return False
        return True

    def start(self, key: Hashable, now: datetime, minutes: int) -> None:
        """Start ``key``'s wait of ``minutes`` at ``now``; a wait of 0 records nothing.

        Every wait that has already ended is forgotten here, so the record never grows past
        what is cooling down.
        """
        self._ends = {other: ends for other, ends in self._ends.items() if ends > now}
        if minutes > 0:
            self._ends[key] = now + timedelta(minutes=minutes)
