"""Types for a place that tests a character's casts (#3771). Nothing here is stored."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from world.magic.constants import (
    AffinityInteractionKind,
    PlaceCardStyle,
    PlaceRollScope,
    PlaceStage,
    ResistResult,
)

if TYPE_CHECKING:
    from world.checks.types import CheckResult
    from world.conditions.models import ConditionInstance
    from world.magic.models import AffinityInteraction, ResonanceChargeStep

__all__ = ["PlaceLine", "PlaceResist", "PlaceTest", "ResistResult"]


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

    @property
    def adds_on_failure(self) -> bool:
        """Whether a failed second-stage resist here can force the place's resonance into a
        cast as a burn part (#5347).

        Every line that warns of it reads this: the pairing corrupts.
        """
        return self.pairing.kind == AffinityInteractionKind.CORRUPT

    @property
    def harms_on_failure(self) -> bool:
        """Whether a failed second-stage resist here can harm her.

        Every line that warns of it reads this: the pairing does not corrupt, it names a harm
        condition and the step sets a harm.
        """
        return (
            self.pairing.kind != AffinityInteractionKind.CORRUPT
            and self.pairing.harm_condition_id is not None
            and bool(self.step.failure_harm or self.step.botch_harm)
        )


@dataclass(frozen=True)
class PlaceLine:
    """One line a character reads about a place, and how each surface draws it."""

    text: str
    #: The game feed's colour: ``PLACE_LINE_GOOD_TONE``, ``PLACE_LINE_BAD_TONE``, or "" for
    #: a plain warning.
    tone: str = ""
    #: How the cast card draws the same line.
    card_style: PlaceCardStyle = PlaceCardStyle.PLAIN


@dataclass(frozen=True)
class PlaceResist:
    """One roll to resist a place.

    ``test`` is the test as it stood before the roll. ``severe`` is true when the second stage
    was failed, and false for the roll that worsens a character to it. ``toned_lines`` are what
    the character reads about the roll (``lines`` is their text), composed from the other
    fields: ``change_line`` names what the roll did to the stage ("" when it held), ``scope``
    what the roll was made for, and ``effect_lines`` what a failed second stage then dealt.
    ``check_result`` is the roll itself: its outcome is the cast's one resist roll, which
    reads the struggle rows for what is forced (#5347).
    """

    test: PlaceTest
    result: ResistResult
    stage_before: PlaceStage
    stage_after: PlaceStage
    severe: bool
    fatigue_charged: int
    toned_lines: tuple[PlaceLine, ...] = ()
    change_line: str = ""
    scope: PlaceRollScope = PlaceRollScope.CAST
    effect_lines: tuple[PlaceLine, ...] = ()
    check_result: CheckResult | None = None

    @property
    def lines(self) -> tuple[str, ...]:
        """The text of ``toned_lines``, in order."""
        return tuple(line.text for line in self.toned_lines)
