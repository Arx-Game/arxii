"""Anima against lethal damage (#5664).

Lethal damage is damage that takes health below 0. The character rolls the magic check of
their Path, and staff's ``LethalDamageAnimaAward`` row for the result says how much of it
their anima blocks and what that costs. The roll has no other effect: it causes no
Soulfray, no mishap and no death. ``world.vitals.harm.services`` calls it for
every harm.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import TYPE_CHECKING

from world.magic.models import CharacterAnima, LethalDamageAnimaAward

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet


@dataclass(frozen=True)
class AnimaBlock:
    """What anima did against one hit: the damage blocked and the anima it took."""

    blocked: int = 0
    spent: int = 0


def block_lethal_damage(sheet: CharacterSheet, lethal_damage: int) -> AnimaBlock:
    """Roll to block ``lethal_damage`` with anima, spend it and tell the character.

    No roll and no line for a character with no anima, or while staff have written no
    ``LethalDamageAnimaAward`` row.
    """
    from world.checks.outcome_tiers import nearest_tier_row  # noqa: PLC0415
    from world.checks.services import (  # noqa: PLC0415
        collect_check_modifiers,
        difficulty_points,
        perform_check,
    )
    from world.checks.text import result_text  # noqa: PLC0415
    from world.conditions.services import spend_contributing_conditions  # noqa: PLC0415
    from world.magic.seeds_cast import get_magic_check_type  # noqa: PLC0415
    from world.magic.services.anima import deduct_anima  # noqa: PLC0415
    from world.magic.services.magic_skills import (  # noqa: PLC0415
        path_skill_terms,
        path_stat_terms,
    )
    from world.progression.selectors import current_path_for_character  # noqa: PLC0415
    from world.vitals.services import death_check_level  # noqa: PLC0415

    try:
        held = sheet.anima.effective_current
    except CharacterAnima.DoesNotExist:
        return AnimaBlock()
    if held <= 0 or not LethalDamageAnimaAward.objects.exists():
        return AnimaBlock()

    character = sheet.character
    check_type = get_magic_check_type()
    path = current_path_for_character(character)
    # One tuple for the gathering and the roll, so a once-only condition that counted is
    # the one the roll spends.
    terms = (*path_stat_terms(path), *path_skill_terms(path))
    breakdown = collect_check_modifiers(sheet, check_type, extra_traits=terms)
    result = perform_check(
        character,
        check_type,
        difficulty_points(death_check_level(sheet, None)),
        breakdown.extra_modifiers_total,
        extra_traits=terms,
    )
    spend_contributing_conditions(breakdown)

    block = AnimaBlock()
    row = (
        nearest_tier_row(LethalDamageAnimaAward.objects.all(), result.outcome)
        if result.outcome is not None
        else None
    )
    if row is not None:
        wanted = math.ceil(lethal_damage * row.percent_blocked / 100)
        cost = math.ceil(wanted * row.anima_per_ten_blocked / 10)
        if cost <= held:
            block = AnimaBlock(blocked=wanted, spent=cost)
        else:
            affordable = held * 10 // row.anima_per_ten_blocked
            # Anima that buys no whole point is not taken.
            block = AnimaBlock(blocked=affordable, spent=held) if affordable else AnimaBlock()
    deduct_anima(character, block.spent, lethal=False)

    outcome_line = (
        f"Your anima blocks {block.blocked} damage. Cost: {block.spent} anima."
        if block.blocked
        else "Your anima blocks no damage."
    )
    character.msg(f"{result_text(result, who='You')} {outcome_line}")
    return block
