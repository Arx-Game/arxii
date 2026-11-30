"""Types for a room's resonance charge and who senses it (#3771). Nothing here is stored."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from world.magic.models import Resonance, Substance


@dataclass(frozen=True)
class ChargeSense:
    """One resonance a character senses in a room, and the band its charge reads at.

    ``step_name`` is the staff-authored band word; no magnitude is carried. ``from_sighting``
    is true when she senses it only through a sighting here (a Magesight check) and not
    because she holds the resonance herself: she loses it when she leaves.
    """

    resonance_id: int
    resonance_name: str
    affinity_name: str
    step_name: str
    from_sighting: bool


@dataclass(frozen=True)
class Revealed:
    """What a Magesight check named: the substances and the resonances now sensed here."""

    substances: tuple[Substance, ...] = ()
    resonances: tuple[Resonance, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.substances or self.resonances)
