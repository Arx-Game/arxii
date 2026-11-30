"""Types for a place that tests a character's casts (#3771). Nothing here is stored."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import TYPE_CHECKING

from world.magic.constants import (
    AffinityInteractionKind,
    PlaceCardStyle,
    PlaceRollScope,
    PlaceStage,
    ResistResult,
)

if TYPE_CHECKING:
    from world.conditions.models import ConditionInstance
    from world.magic.models import AffinityInteraction, Resonance, ResonanceChargeStep

__all__ = ["AbyssAdded", "AbyssDraw", "PlaceLine", "PlaceResist", "PlaceTest", "ResistResult"]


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
        """Whether a failed second-stage resist here can add the place's resonance to a cast.

        Every line that warns of it reads this: the pairing corrupts and the step kindles.
        """
        return (
            self.pairing.kind == AffinityInteractionKind.CORRUPT
            and self.step.kindled_strength_id is not None
        )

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
    what the roll was made for, and ``effect_lines`` what a failed second stage then drew or
    dealt.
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

    @property
    def lines(self) -> tuple[str, ...]:
        """The text of ``toned_lines``, in order."""
        return tuple(line.text for line in self.toned_lines)


@dataclass(frozen=True)
class AbyssDraw:
    """What one failed resist draws from a place into a cast."""

    resonance: Resonance
    #: The cast power it adds, at the character's share there, before the worth roll.
    power: int
    #: The kindled cast power at the strength this result reads.
    strength: int
    #: The kindled cast power at the strength a Failure reads there.
    failure_strength: int

    def corruption_intensity(self, intensity: int) -> int:
        """The intensity the added resonance's corruption is charged on, for a cast of
        ``intensity``: all of it for a Failure, and more in proportion to the added power
        for a result that adds more than a Failure does (rounded up)."""
        if not self.failure_strength:
            return intensity
        return math.ceil(intensity * self.strength / self.failure_strength)


@dataclass(frozen=True)
class AbyssAdded:
    """What a failed resist added to a cast, as the caster is told it."""

    #: The roll that added it.
    resisted: PlaceResist
    #: The cast power it added; 0 says nothing about power.
    power: int = 0
    #: The corruption the added resonance brought; 0 says nothing about it.
    corruption: int = 0
