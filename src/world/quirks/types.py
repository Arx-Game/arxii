"""Type definitions for personality quirks (#5381)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, TypedDict

from world.secrets.constants import (
    GOAL_ENTRY_NAMES,
    LIKE_ENTRY_NAMES,
    STRUGGLE_ENTRY_NAMES,
    either_entry_name,
    one_of_entries,
)

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType
    from world.goals.models import CharacterGoal
    from world.magic.types.kindling import MomentChange
    from world.quirks.models import Quirk
    from world.secrets.entry_visibility import EntryVisibilityError


@dataclass(frozen=True)
class CheckContext:
    """What a player adds to one roll (#5381 rulings 22, 29 and 35): the goal it is about,
    the like or struggle it is about, and whether to spend a reverie on it.

    Effort and a thread pull are not here: each roll path keeps its own parameters for
    them. A context that names nothing is the same as no context.
    """

    goal: CharacterGoal | None = None
    quirk: Quirk | None = None
    spend_reverie: bool = False

    @property
    def is_empty(self) -> bool:
        return self.goal is None and self.quirk is None and not self.spend_reverie


@dataclass(frozen=True)
class OpenedCheckContext:
    """A check context made ready for its roll by ``open_check_context`` (#5381).

    The caller adds ``extra_modifiers`` to the roll's modifiers and ``difficulty_shift`` to
    its target difficulty, passes ``outcome_lift`` to ``perform_check``, and hands this
    back to ``settle_check_context`` with the result.
    """

    sheet: CharacterSheet
    check_type: CheckType | None
    goal: CharacterGoal | None = None
    quirk: Quirk | None = None
    #: The goal's bonus this roll is made with, counted against the day's budget when
    #: the context opened; 0 when the day's budget was already used.
    goal_bonus: int = 0
    #: Points added to the roll's target difficulty by the tag's lever.
    difficulty_shift: int = 0
    #: Whether the player asked to spend a reverie on this roll.
    reverie_requested: bool = False
    #: Whether a reverie was taken. False when one was asked for and none was held.
    reverie_spent: bool = False
    #: The id of the roller's newest ``RecordedAct`` when the context opened (0 for none),
    #: so the act the roll itself records can be told from the ones before it.
    last_recorded_act_id: int = 0
    #: Whether this try follows a failed roll about the same goal or quirk here (#5618).
    is_another_try: bool = False
    #: What opening the context changed for that other try, and for the goal, so that a
    #: stopped roll can put both back and a failed one the goal's.
    try_again_moments: tuple[MomentChange, ...] = ()
    goal_moments: tuple[MomentChange, ...] = ()

    @property
    def extra_modifiers(self) -> int:
        """Points the context adds to the roll: the goal's bonus."""
        return self.goal_bonus

    @property
    def outcome_lift(self) -> int:
        """Tiers the result is lifted: 1 for a reverie taken, else 0 (ruling 36)."""
        return 1 if self.reverie_spent else 0

    @property
    def is_tagged(self) -> bool:
        """Whether the roll is about a goal, a like or a struggle."""
        return self.goal is not None or self.quirk is not None

    @property
    def has_record(self) -> bool:
        """Whether there is anything for a ``TaggedCheck`` to say."""
        return self.is_tagged or self.reverie_spent


@dataclass(frozen=True)
class TaggedNominationAward:
    """A character's second nomination award of a game week, for the people who nominated
    interactions that carry a tagged check (#5381 ruling 50, as corrected on 2026-12-06):
    who is paid, how much, and the line for the XP record."""

    sheet_id: int
    amount: int
    description: str


class EntryTagPayload(TypedDict):
    """One entry a roll or an interaction is about, as its own player reads it."""

    entry_kind: str
    id: int
    name: str


class CheckContextPayload(TypedDict):
    """What one viewer reads of the check context on an interaction (#5381 rulings 27, 42).

    ``tags`` is for the writer and staff (the writer alone on a very private interaction);
    ``reverie_spent`` is for the roller, the scene's GM and staff. A viewer who may read
    neither gets no payload at all.
    """

    tagged_check_id: int | None
    tags: list[EntryTagPayload]
    reverie_spent: bool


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
        return cls(f"A quirk is {one_of_entries(LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES)}.")

    @classmethod
    def unknown_status(cls) -> QuirkError:
        return cls("A quirk is active, inactive or hidden.")

    @classmethod
    def unknown_quirk(cls) -> QuirkError:
        return cls(f"No such {either_entry_name(LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES)} found.")

    @classmethod
    def has_record(cls) -> QuirkError:
        return cls("It has a record and cannot be deleted. Make it inactive or hide it.")

    @classmethod
    def entry_about_one(cls) -> QuirkError:
        """A journal entry was asked to be about a goal and a quirk at once."""
        entries = one_of_entries(GOAL_ENTRY_NAMES, LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES)
        return cls(f"An entry is about one thing: {entries}.")

    @classmethod
    def unknown_goal(cls) -> QuirkError:
        return cls("No such goal found.")

    @classmethod
    def goal_not_active(cls) -> QuirkError:
        return cls("That goal is not active.")

    @classmethod
    def quirk_not_active(cls) -> QuirkError:
        quirk = either_entry_name(LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES)
        return cls(f"That {quirk} is not active.")

    @classmethod
    def unknown_record(cls) -> QuirkError:
        return cls("No such record found.")

    @classmethod
    def unknown_reverie_source(cls) -> QuirkError:
        entries = one_of_entries(LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES, GOAL_ENTRY_NAMES)
        return cls(f"A reverie is earned from {entries}.")

    @classmethod
    def from_visibility(cls, exc: EntryVisibilityError) -> QuirkError:
        return cls(exc.user_message)
