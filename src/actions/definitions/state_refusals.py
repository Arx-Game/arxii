"""The refusal for an act the actor cannot do in the state things are in now (#5350)."""

from __future__ import annotations

from actions.errors import TARGET_UNAVAILABLE_MESSAGE, InputRefused, RefusalReason
from actions.types import ActionResult


def cannot_now(reason: RefusalReason, **values: str) -> ActionResult:
    """The shared "cannot be done now" line with the reason it cannot, as a failed result."""
    return ActionResult(
        success=False,
        message=InputRefused(TARGET_UNAVAILABLE_MESSAGE, reason, dict(values)).user_message,
    )
