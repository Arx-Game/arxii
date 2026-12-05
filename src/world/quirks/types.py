"""Type definitions for personality quirks (#5381)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from world.secrets.entry_visibility import EntryVisibilityError


class QuirkError(Exception):
    """User-safe refusal from a quirk operation.

    Always built by one of the class methods below, so ``user_message`` is text this
    module wrote. Use ``exc.user_message`` in API responses, never ``str(exc)``.
    Mirrors ``GoalError``.
    """

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message

    @classmethod
    def name_required(cls) -> QuirkError:
        return cls("name is required.")

    @classmethod
    def name_too_long(cls, limit: int) -> QuirkError:
        return cls(f"name must be {limit} characters or fewer.")

    @classmethod
    def unknown_kind(cls) -> QuirkError:
        return cls("A quirk is a like or a hang-up.")

    @classmethod
    def unknown_status(cls) -> QuirkError:
        return cls("A quirk is active, inactive or hidden.")

    @classmethod
    def unknown_quirk(cls) -> QuirkError:
        return cls("No such like or hang-up found.")

    @classmethod
    def has_record(cls) -> QuirkError:
        return cls("It has a record and cannot be deleted. Make it inactive or hide it.")

    @classmethod
    def unknown_reverie_source(cls) -> QuirkError:
        return cls("A reverie is earned from a like, a hang-up or a goal.")

    @classmethod
    def from_visibility(cls, exc: EntryVisibilityError) -> QuirkError:
        return cls(exc.user_message)
