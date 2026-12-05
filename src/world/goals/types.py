"""Type definitions for the goals system."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, NotRequired, TypedDict

if TYPE_CHECKING:
    from world.goals.models import CharacterGoal
    from world.secrets.entry_visibility import EntryVisibilityError


class GoalInputData(TypedDict):
    """
    Input shape for one active goal (#5381).

    ``id`` names a goal the character already holds, which is then changed in place
    so its journal entries and its record stay with it; a row with no ``id`` is a
    new goal.
    """

    id: NotRequired[int | None]
    title: str
    description: NotRequired[str]
    points: int
    horizon: NotRequired[str]  # GoalHorizon value; short term when absent (#3621)
    # Who can see the goal (#5381): the four keys of
    # ``world.secrets.entry_visibility.clean_visibility_choice``, read together. A row
    # that sends none of them keeps the visibility its goal has (private for a new goal).
    visibility: NotRequired[str]
    is_shareable: NotRequired[bool]
    public_reach: NotRequired[str]
    secret_level: NotRequired[int | None]


@dataclass(frozen=True)
class GoalPointRules:
    """The two numbers a set of active goals is checked against (#5381)."""

    total: int
    limit: int


@dataclass(frozen=True)
class GoalCompletion:
    """What completing a goal did: the goal, and the XP it paid (0 after the month's first)."""

    goal: CharacterGoal
    xp_awarded: int


class GoalError(Exception):
    """User-safe validation error from goal operations.

    Always built by one of the class methods below, so ``user_message`` is text this
    module wrote. Use ``exc.user_message`` in API responses instead of ``str(exc)`` to
    avoid CodeQL information-exposure warnings. Mirrors ``JournalError``.
    """

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message

    @classmethod
    def over_total(cls, total: int) -> GoalError:
        return cls(f"Total goal points exceed the maximum of {total}.")

    @classmethod
    def over_limit(cls, limit: int) -> GoalError:
        return cls(f"Points on one goal exceed the maximum of {limit}.")

    @classmethod
    def under_minimum(cls, minimum: int) -> GoalError:
        return cls(f"Points on an active goal must be at least {minimum}.")

    @classmethod
    def title_required(cls) -> GoalError:
        return cls("title is required.")

    @classmethod
    def unknown_goal(cls) -> GoalError:
        return cls("No such goal found.")

    @classmethod
    def not_active(cls) -> GoalError:
        return cls("That goal is not active.")

    @classmethod
    def from_visibility(cls, exc: EntryVisibilityError) -> GoalError:
        """A visibility choice the shared rule refused, in its own words (#5381)."""
        return cls(exc.user_message)
