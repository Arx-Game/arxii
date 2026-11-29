"""Types for a place that tests a character's casts (#3771). Nothing here is stored."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from world.magic.constants import PlaceStage, ResistResult

if TYPE_CHECKING:
    from world.conditions.models import ConditionInstance
    from world.magic.models import AffinityInteraction, ResonanceChargeStep

__all__ = ["PlaceResist", "PlaceTest", "ResistResult"]


@dataclass(frozen=True)
class PlaceTest:
    """One pairing that tests a character where they stand.

    ``instance`` is the place condition the character carries, or None when they are Fortified
    or the condition could not be laid. ``stage`` is where they stand against the place.
    """

    pairing: AffinityInteraction
    step: ResonanceChargeStep
    instance: ConditionInstance | None
    stage: PlaceStage


@dataclass(frozen=True)
class PlaceResist:
    """One roll to resist a place.

    ``test`` is the test as it stood before the roll. ``severe`` is true when the second stage
    was failed, and false for the roll that worsens a character to it. ``lines`` are what the
    character reads about the roll.
    """

    test: PlaceTest
    result: ResistResult
    stage_before: PlaceStage
    stage_after: PlaceStage
    severe: bool
    lines: tuple[str, ...]
    fatigue_charged: int
