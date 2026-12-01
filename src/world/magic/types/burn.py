"""Result types for burning resonance as a Strain option (#4736)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from decimal import Decimal

    from world.checks.types import CheckResult
    from world.magic.models import Resonance, Thread
    from world.magic.services.forced_burn import ForcedBurn


@dataclass(frozen=True)
class BurnValuation:
    """What a number of burned points is worth to one caster.

    ``valued_points`` are the points after a hasty fall's conversion at the Fall pair
    rate (equal to the burned points otherwise). ``strain_units`` are what enter the
    strain curve beside the anima strain. ``hasty_fall`` is True when an Abyssal caster
    burned Celestial or Primal resonance: the points were valued as Abyssal and the
    cast's corruption for them is multiplied.
    """

    points: int
    valued_points: int
    strain_units: int
    hasty_fall: bool


@dataclass(frozen=True)
class BurnPartRequest:
    """One resonance she asks to burn into a cast, and how many points of it (#5347).

    ``forced`` is set only by a failed resist (a Compulsion's or a place's), never by a
    player's request. ``from_place`` marks a place's forced part: the place supplies the
    resonance, so no balance caps it and nothing is debited for it (#3771, #5347).
    """

    resonance: Resonance
    points: int
    forced: bool = False
    from_place: bool = False


@dataclass(frozen=True)
class BurnPartResult:
    """One resonance's part of a resolved burn.

    ``capped`` is the request after the balance left once the pull's own cost is paid and
    after its share of the one ceiling. ``reached`` is the burn's reach percent of
    ``capped`` and is the only amount debited from this resonance; a ``from_place`` part
    (the place supplied it) is capped by the ceiling alone and debits nothing.
    """

    resonance: Resonance
    requested: int
    capped: int
    reached: int
    valuation: BurnValuation
    forced: bool = False
    from_place: bool = False

    @property
    def strain_units(self) -> int:
        return self.valuation.strain_units

    @property
    def hasty_fall(self) -> bool:
        return self.valuation.hasty_fall


@dataclass(frozen=True)
class BurnResult:
    """The resolved burn for one action: every part under one ceiling and one strain roll.

    ``ceiling`` is the one most she may burn at this intensity, shared by every part.
    ``capped`` is the capped total of the parts. ``reach_percent`` is what the one strain
    roll let her reach of each part. ``check_result`` is None when nothing could be reached
    (a zero cap), so no check was rolled. ``forced`` is every burn a failed resist added (#5347):
    a resonance Compulsion's and a place's, which add; ``announce_burn`` tells her of them with
    the debit, so a refused or cancelled cast never does.
    """

    parts: tuple[BurnPartResult, ...]
    ceiling: int
    capped: int
    reach_percent: int
    check_result: CheckResult | None = None
    forced: tuple[ForcedBurn, ...] = ()

    @property
    def reached(self) -> int:
        return sum(part.reached for part in self.parts)

    @property
    def strain_units(self) -> int:
        return sum(part.strain_units for part in self.parts)

    def reached_by_affinity(self) -> dict[int, int]:
        """Reached points keyed by the affinity id of each part's resonance."""
        by_affinity: dict[int, int] = {}
        for part in self.parts:
            key = part.resonance.affinity_id
            by_affinity[key] = by_affinity.get(key, 0) + part.reached
        return by_affinity

    def part_for(self, resonance_id: int) -> BurnPartResult | None:
        """The part burning ``resonance_id``, or None."""
        return next((part for part in self.parts if part.resonance.pk == resonance_id), None)


@dataclass(frozen=True)
class BurnPartPreview:
    """One resonance's row in the burn preview.

    ``ceiling`` is the most of this resonance she may burn now (the intensity ceiling,
    capped by the balance left after the pull's cost). ``strain_units_per_point`` is what
    one burned point is worth to her (after a hasty fall's conversion). The labels the
    Strain area shows: ``resonance_name``; ``off_affinity`` (the resonance is not of the
    caster's affinity); ``corruption_affinity_name`` (the affinity whose corruption the
    burn leaves, the Abyssal on a hasty fall, None when it leaves none).
    ``balance`` is what she holds of it once the pull's own cost is paid. ``requested`` is the
    points asked about, and ``capped`` is what they come to after that balance and the one
    ceiling shared by every part (0 when nothing was asked).
    """

    resonance_id: int
    ceiling: int
    strain_units_per_point: Decimal
    hasty_fall: bool
    resonance_name: str = ""
    off_affinity: bool = False
    corruption_affinity_name: str | None = None
    balance: int = 0
    requested: int = 0
    capped: int = 0


@dataclass(frozen=True)
class BurnPreview:
    """The burn numbers the pull preview shows before anything is committed.

    ``ceiling`` is the one most she may burn now across every part: the intensity ceiling.
    ``available`` is False when no strain check is designated, so a burn would be
    refused. ``ceiling_tier_name`` is the intensity tier the ceiling is read at (None
    below every tier). ``parts`` has one row per resonance asked about. ``capped`` is the
    points every part comes to after the balances and the one ceiling.
    """

    ceiling: int
    available: bool
    parts: tuple[BurnPartPreview, ...] = ()
    ceiling_tier_name: str | None = None
    capped: int = 0


@dataclass(frozen=True)
class SafeAmount:
    """How much of the Abyss one cast may burn safely, and what is past it (#5347).

    ``thread_share_percent`` is the Abyss's share of everything imbued in the threads she
    pulled, own-character threads left out. ``spare_control`` is her control over her
    intensity. ``safe`` is the thread share of the points she reached plus the spare control
    at ``StrainConfig.safe_burn_per_spare_control`` each. ``abyss_reached`` is the Abyssal
    points the burn reached, and ``surplus`` is what is past ``safe`` (0 when ``waived``).
    ``waived`` is True in a non-lethal combat encounter, where the surplus costs nothing.
    """

    thread_share_percent: int
    spare_control: int
    safe: int
    abyss_reached: int
    surplus: int
    waived: bool


@dataclass
class SurplusDraw:
    """What one cast's surplus carries into the draws that spread it (#5347).

    The mishap draw and every Soulfray stage draw of the cast share one ``SurplusDraw``:
    ``containment`` is the one roll they all use (None when no Soulfray configuration names
    a resilience check, so each draw falls back to the cast's own roll). ``burned_resonance``
    is the resonance whose burn reached the most Abyssal points, the origin of a Mage Scar and
    the resonance a corruption infection lands on. ``lines`` is where each draw writes the
    sentence for an infection that landed, in the order they landed.
    """

    surplus: int
    containment: CheckResult | None
    burned_resonance: Resonance | None
    pulled_threads: tuple[Thread, ...]
    lines: list[str] = field(default_factory=list)
