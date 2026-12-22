"""What a magical sight reads about a person, as the look draws it (#5403)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from world.forms.types import AppearanceReveal, FindingLine
    from world.magic.types.aura_picture import AuraReading
    from world.magic.types.perks import PerkSightLine


@dataclass(frozen=True)
class SightScarLine:
    """One Mage Scar as a scar-detail sight reads it. Either line may be empty, not both.

    ``eye_line`` is the scar's text for the eye; ``sight_line`` its text for a sight.
    """

    eye_line: str
    sight_line: str


@dataclass(frozen=True)
class SightRead:
    """What one look the player chose reads of one character (#5403, #5423).

    ``reveal`` goes to ``resolve_appearance`` and ``scar_oddity_lines``: what the one roll
    turns up, raised by true sight. ``aura``, ``scars`` and ``perks`` are what the viewer's
    sight capabilities read whole; empty when no sight reads them or there is nothing to
    read, and None for the aura (#5642). ``findings`` are the category lines for hidden things
    a sense caught, each with an opaque handle a study names.
    """

    reveal: AppearanceReveal
    aura: AuraReading | None = None
    scars: list[SightScarLine] = field(default_factory=list)
    perks: list[PerkSightLine] = field(default_factory=list)
    findings: list[FindingLine] = field(default_factory=list)


@dataclass(frozen=True)
class SightTechnique:
    """A technique this character knows that puts a sight on themselves.

    ``name`` is the player's own name for the technique when there is one.
    """

    technique_id: int
    name: str
