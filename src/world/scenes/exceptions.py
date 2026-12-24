"""Typed exceptions for the scenes app. Views read ``user_message``, never ``str(exc)``."""

from __future__ import annotations

from typing import ClassVar


class SceneHoldsLinesError(Exception):
    """A scene that is not public still holds lines, so it was not deleted (#5741)."""

    user_message: str = (
        "This scene is not public and holds lines, so it cannot be deleted. "
        "Its privacy is what keeps those lines from other readers."
    )
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({user_message})

    def __init__(self) -> None:
        super().__init__(self.user_message)
