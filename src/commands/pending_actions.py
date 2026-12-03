"""In-memory transient stores (no DB): anti-spam floor + pending confirmations.

A pending confirmation is a soulfray cast or a challenge approach the player must send again.
"""

from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any

_LAST_ACTED: dict[int, float] = {}


def check_anti_spam(sheet_pk: int, seconds: int) -> float | None:
    """Return remaining cooldown seconds if still cooling down, else None."""
    last = _LAST_ACTED.get(sheet_pk)
    if last is None:
        return None
    remaining = seconds - (time.monotonic() - last)
    return remaining if remaining > 0 else None


def mark_acted(sheet_pk: int) -> None:
    _LAST_ACTED[sheet_pk] = time.monotonic()


@dataclass
class PendingCast:
    technique_id: int
    target_persona_id: int | None
    kwargs: dict[str, Any]


@dataclass(frozen=True)
class PendingChallenge:
    """A challenge approach the player has been shown and must send again to roll."""

    challenge_instance_id: int
    approach_id: int


PendingConfirmation = PendingCast | PendingChallenge

# One slot per character: registering either kind replaces whatever was waiting.
_PENDING: dict[int, PendingConfirmation] = {}


def register_pending(sheet_pk: int, pending: PendingConfirmation) -> None:
    _PENDING[sheet_pk] = pending


def pop_pending(sheet_pk: int) -> PendingCast | None:
    """Remove and return the character's waiting cast; a waiting challenge is left alone."""
    if isinstance(_PENDING.get(sheet_pk), PendingCast):
        return _PENDING.pop(sheet_pk)  # type: ignore[return-value]
    return None


def peek_pending(sheet_pk: int) -> PendingCast | None:
    pending = _PENDING.get(sheet_pk)
    return pending if isinstance(pending, PendingCast) else None


def pop_pending_challenge(sheet_pk: int, challenge_instance_id: int, approach_id: int) -> bool:
    """Remove the character's waiting challenge when it is this approach on this challenge.

    Returns True when it matched and was removed, False when nothing matching was waiting.
    """
    pending = _PENDING.get(sheet_pk)
    if (
        isinstance(pending, PendingChallenge)
        and pending.challenge_instance_id == challenge_instance_id
        and pending.approach_id == approach_id
    ):
        del _PENDING[sheet_pk]
        return True
    return False
