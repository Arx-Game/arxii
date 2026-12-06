"""Sustained-action concentration: a pool of damage a held commitment can take."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from world.checks.constants import ModifierLane
from world.checks.levels import value_at_level
from world.checks.services import perform_check_with_modifiers
from world.checks.types import round_half_up
from world.combat.models import CombatParticipant
from world.combat.services.damage_level import impact_share
from world.combat.services.encounter.check_types import get_concentration_check_type
from world.mechanics.level_terms import holder_level_of

if TYPE_CHECKING:
    from world.traits.models import CheckOutcome


def roll_sustained_absorption_budget(
    participant: CombatParticipant,
    *,
    level: int | None = None,
) -> tuple[int, CheckOutcome | None]:
    """Roll Concentration once to size a held commitment's pool of damage (#2705, #5424).

    The pool is read from the barrier-pool lane (a placeholder for a lane of its own) at the
    commitment's level: the winding-up technique's level, or the performer's own level for a
    ritual, plus the share of a level the Concentration roll's grade adds (``impact_share``, the
    one table every roll's grade reads). Every landing hit then wears the pool down by its
    damage (``_apply_sustained_erosion_rider``), and the commitment breaks when the pool is
    spent. A big hit breaks it, and so do several small ones that add up to the pool.

    Uses ``perform_check_with_modifiers`` - NOT plain ``perform_check`` - because only the
    ``_with_modifiers`` wrapper calls ``collect_check_modifiers``, which folds in
    ``ConditionCheckModifier`` rows via ``condition_contributions``. 26 authored Concentration
    modifier rows exist across the lore fixtures (blinded, stressed, focused, etc.) and they
    are the entire payoff of rolling this check at all.

    Returns the pool and the CheckOutcome the roll produced (or None if the check produced no
    outcome), so the caller can snapshot the outcome on the SustainedAction row. Raises
    ``ModifierConfigError`` when the barrier-pool lane is not seeded.
    """
    from world.magic.constants import MagicActivity  # noqa: PLC0415
    from world.magic.services.magic_skills import activity_skill_terms  # noqa: PLC0415

    result = perform_check_with_modifiers(
        participant.character_sheet.character,
        get_concentration_check_type(),
        target_difficulty=0,
        extra_traits=activity_skill_terms(MagicActivity.SUSTAINING_MAGIC),
    )
    base_level = holder_level_of(participant.character_sheet) if level is None else level
    pool_level = Decimal(max(1, base_level)) + impact_share(result.success_level or 0)
    pool = round_half_up(value_at_level(pool_level, ModifierLane.BARRIER_POOL))
    return max(0, pool), result.outcome
