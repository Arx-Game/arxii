"""A heal's level and amount, read from the cast roll (#5424).

A heal makes only the cast roll. It never rolls a treatment check of its own: the cast roll is
the impact roll. The wound's difficulty, the bond bonus and the treatment skills ride that roll
(``heal_roll_inputs`` in ``condition_application``), and its grade then does for a heal what an
impact roll's grade does for a blow:

1. The heal's level is the healer's own level on the cast check (points become a level once),
   plus every boost that reaches healing (``collect_level_terms`` with ``LevelTarget.HEALING``:
   pulls, kindling, burned resonance, covenant bonuses), plus the share of a level the roll's
   grade adds (``impact_share``, the same table a blow's impact roll reads).
2. The amount is read from the healing range at that level, ``roll_fraction`` of the way from
   its minimum to its maximum. The roll supplies the fraction, so no new random roll is made.

The scene ``treat`` command keeps its own roll and its own authored mend amounts.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from world.checks.constants import LevelTarget
from world.checks.levels import healing_range
from world.checks.types import round_half_up

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.checks.types import CheckResult, ExtraTraitTerm
    from world.mechanics.level_terms import LevelTermContext


@dataclass(frozen=True)
class CastRoll:
    """The cast roll a heal rides: its result, the skill terms the roll counted and the context
    its boost terms are read in."""

    result: CheckResult
    extra_traits: tuple[ExtraTraitTerm, ...]
    context: LevelTermContext
    stat_override: str | int | None = None


@dataclass(frozen=True)
class HealRollInputs:
    """What a heal's patients add to the cast roll before it is made (#5424).

    ``difficulty_points`` is the hardest wound among the patients (0 when no heal applies),
    ``extra_modifiers`` the smallest bond bonus among them (the one roll has to serve every
    patient) and ``extra_traits`` the Magical treatment skills.
    """

    difficulty_points: int = 0
    extra_modifiers: int = 0
    extra_traits: tuple[ExtraTraitTerm, ...] = ()


@dataclass(frozen=True)
class HealAmount:
    """What a heal came to: its level, and the amount read from the healing range at it."""

    level: Decimal
    amount: int


def heal_amount(sheet: CharacterSheet, roll: CastRoll) -> HealAmount:
    """The level of ``sheet``'s heal on ``roll`` and the amount it reads in the healing range.

    A heal's cast roll plays the part of a strike's attack roll and its healing level the part
    of a hit's damage level, so a pull reaches both the roll and the level, as it does for
    damage (#5424).

    Raises ``ModifierConfigError`` when the healing lanes are not seeded, as a blow's damage
    does.
    """
    from world.combat.services.damage_level import (  # noqa: PLC0415
        attacker_base_level,
        impact_share,
        roll_fraction,
    )
    from world.mechanics.level_terms import collect_level_terms  # noqa: PLC0415

    result = roll.result
    base = attacker_base_level(
        sheet,
        result.check_type,
        stat_override=roll.stat_override,
        extra_traits=roll.extra_traits,
    )
    boosts = collect_level_terms(sheet, target=LevelTarget.HEALING, context=roll.context)
    level = base + sum((term.levels for term in boosts), Decimal(0))
    level += impact_share(result.success_level or 0)
    low, high = healing_range(level)
    fraction = roll_fraction(result)
    return HealAmount(
        level=level, amount=round_half_up(Decimal(low) + (Decimal(high) - Decimal(low)) * fraction)
    )
