"""Declared-mood result types (#5614). Nothing here is stored.

``MoodDeclared`` is what ``declare_mood`` did. ``PendingMood`` is a mood a pose asked for,
checked and waiting for the pose to post. ``MoodChoice`` is one word of the composer's Feeling
row. ``FeelingFelt`` is one feeling she carries now.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from world.character_sheets.models import MoodOption


@dataclass(frozen=True)
class MoodDeclared:
    """What one declaration did.

    ``added`` is the levels that landed (0 for a plain word, or one with no reason),
    ``carried`` the depth she carries of the word's condition afterwards (0 when it has none),
    ``cap`` the most it can reach (0 when it has none), ``fatigue_charged`` the total fatigue the
    levels cost her and ``fatigue_kind`` the kind it was charged in (blank when none was).
    """

    mood: MoodOption
    added: int
    carried: int
    cap: int
    fatigue_charged: int
    fatigue_kind: str


@dataclass(frozen=True)
class PendingMood:
    """A checked mood a pose carries, waiting for the pose to post.

    ``reason`` is blank for a word declared with no reason (it sets the word only).
    """

    mood_id: int
    reason: str
    depth: int


@dataclass(frozen=True)
class MoodChoice:
    """One word of the Feeling row: what it is, what a level costs her and how deep she is.

    ``fatigue_category`` is blank, and ``level_cost`` and ``cap`` are 0, for a plain word with
    no condition: it sets the word and nothing else. ``resonance_names`` are the resonances in
    her aura that the word's condition carries the feeling of. ``carried`` is the depth she
    carries now and ``cap`` the most the word can reach. ``description`` is the staff's text for
    the word, blank when none.
    """

    id: int
    name: str
    fatigue_category: str
    level_cost: int
    description: str
    resonance_names: tuple[str, ...]
    carried: int
    cap: int


@dataclass(frozen=True)
class FeelingFelt:
    """One feeling she carries now, as her ``feel`` list and her conditions panel show it.

    ``name`` is the word she declared it with, or the first word that names the condition for
    a feeling she did not declare. ``depth`` is the condition's severity and ``cap`` the most it
    can reach. ``reason`` is her latest reason, blank when she declared none. A free feeling
    has no condition: ``instance_id`` is None and its depth and cap are 0.
    """

    instance_id: int | None
    name: str
    depth: int
    cap: int
    reason: str
