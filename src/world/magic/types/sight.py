"""What a magical sight reads about a person, as the look draws it (#5403)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from world.forms.types import AppearanceReveal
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
    """What the sights up on a viewer add to one look at one character.

    ``aura``, ``scars`` and ``perks`` are empty when no sight up reads them or there is
    nothing to read. ``reveal`` goes to ``resolve_appearance`` and ``scar_oddity_lines``:
    what an earlier look found, plus what a true-nature sight draws. ``replaces_roll`` is
    True when a cast sight is up, so this look makes no look roll of its own (call 90).
    """

    reveal: AppearanceReveal
    replaces_roll: bool
    aura: str = ""
    scars: list[SightScarLine] = field(default_factory=list)
    perks: list[PerkSightLine] = field(default_factory=list)


@dataclass(frozen=True)
class SightTechnique:
    """A technique this character knows that puts a sight on themselves.

    ``name`` is the player's own name for the technique when there is one.
    """

    technique_id: int
    name: str
