"""When a line last fired in a room, kept in memory: the cooldown mechanism for lines.

Owner ruling on PR #5505 (2026-12-11): "why isn't it a dict in a room that is in memory and
like records when lines fired or something and eventually clears? Like we'll clearly need
cooldown mechanics there". A room holds one :class:`LineCooldowns` (``Room.line_cooldowns``).
It records, per key, the moment a cooldown ends, and forgets a key once that moment has
passed. Nothing is written to the database, so a server restart, or the identity map
dropping the room, clears every cooldown in it; a line may then fire early, which is
harmless.

A key is anything hashable that names what waits. A room or area entry line (an
``AmbientEmoteLine`` row, #2471) uses :func:`ambient_emote_line_key`, so an area line waits in
each of its rooms on its own. A Mage Scar's line (#5422) uses :func:`scar_line_key`, so a
library scar's line borne by several characters waits only in the room it fired in, and
:func:`scar_bearer_key` for its bearer, so her several scars send one line per arrival between
them. Another kind of line with a cooldown adds a key function of its own here and uses the
same record.

A study (#5423) records a finding already studied on one stored look roll under
:func:`studied_finding_key`, in the room the viewer studied in, for
:data:`STUDIED_FINDING_MINUTES` (owner ruling on PR #5508, 2026-12-11: per-scene "already
studied" state is kept like these cooldowns, not in a table). A finished scene forgets them
(:meth:`LineCooldowns.forget_kind`). A restart forgets them too, so a repeat study may give
the target another notice roll.

A character's attempt at a challenge flagged "once per scene" is recorded the same way under
:func:`challenge_attempt_key`, in the room the challenge stands in, and forgotten when the scene
finishes. The limit is each character's own; the room's record never names a second character.
"""

from __future__ import annotations

from collections.abc import Hashable
from datetime import datetime, timedelta


def ambient_emote_line_key(line_pk: int) -> tuple[str, int]:
    """The key a room or area entry line (an ``AmbientEmoteLine`` row) waits under in a room."""
    return ("ambient_emote_line", line_pk)


def scar_line_key(scar_pk: int) -> tuple[str, int]:
    """The key a Mage Scar's entry line waits under in a room (its text lives on the scar)."""
    return ("scar_line", scar_pk)


#: The kind of key a studied finding waits under.
STUDIED_FINDING = "studied_finding"
#: How long a studied finding stays studied in a room: a day, the life of a look roll made
#: outside a scene. A scene's own rolls are forgotten sooner, when the scene finishes.
STUDIED_FINDING_MINUTES = 24 * 60


def studied_finding_key(look_result_pk: int, finding_key: str) -> tuple[str, int, str]:
    """The key a finding already studied on one stored look roll waits under in a room."""
    return (STUDIED_FINDING, look_result_pk, finding_key)


#: The kind of key a challenge attempt waits under, for a template flagged once a scene.
CHALLENGE_ATTEMPT = "challenge_attempt"
#: How long an attempt stays remembered in a room when no scene ends it first.
CHALLENGE_ATTEMPT_MINUTES = STUDIED_FINDING_MINUTES


def challenge_attempt_key(character_pk: int, instance_pk: int) -> tuple[str, int, int]:
    """The key one character's attempt at one challenge instance waits under in a room."""
    return (CHALLENGE_ATTEMPT, character_pk, instance_pk)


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

    def forget_kind(self, kind: str) -> None:
        """Forget every wait whose key is a tuple naming ``kind`` first (a scene's end)."""
        self._ends = {
            key: ends
            for key, ends in self._ends.items()
            if not (isinstance(key, tuple) and key and key[0] == kind)
        }
