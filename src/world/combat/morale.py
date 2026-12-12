"""Party-NPC morale state + mutation (#2015).

Mirrors war-scale ``BattleUnit.morale`` (world.battles) at party scale.
Morale is a first-class depletable resource on ``CombatOpponent``; the
derived state (STEADY/FALTER/BREAK) is read via ``morale_state_for`` —
never stored. ``select_npc_actions`` consults the state to weaken
(falter) faltering opponents; a broken one retreats over the map and then
flees, or flees at once when it is off the map (``npc_tactics.plan_retreat``,
#4609). An attacker it cannot answer also shakes it (``unanswered_hit_morale``).

Mindless opponents (``OpponentTierTemplate.has_morale == False``) are NOT
immune — a powerful enough morale check breaks through and imposes morale
damage anyway (Arx's "power can do the impossible" tenet). The mindless flag
adds ``MINDLESS_MORALE_RESISTANCE`` to the check difficulty, not a gate.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import models

from world.mechanics.meters import advance, definition, keys as meter_keys
from world.mechanics.meters.expressions import number

if TYPE_CHECKING:
    from world.combat.models import CombatOpponent


class OpponentMoraleState(models.TextChoices):
    """Derived morale state of a party-scale opponent (#2015)."""

    STEADY = "steady", "Steady"
    FALTER = "falter", "Falter"
    BREAK = "break", "Break"


def tier_has_morale(opponent: CombatOpponent) -> bool:
    """Return whether the opponent's tier template has morale (is not mindless).

    Resolves the ``OpponentTierTemplate`` by ``opponent.tier`` (the tier is a
    CharField, not a FK). Returns ``True`` when the template is missing — a
    missing template should not silently make an opponent mindless.

    Args:
        opponent: The combat opponent whose tier template to check.

    Returns:
        True if the tier has morale (the default), False if mindless.
    """
    from world.combat.models import OpponentTierTemplate  # noqa: PLC0415

    tpl = OpponentTierTemplate.objects.filter(tier=opponent.tier).first()
    return tpl.has_morale if tpl is not None else True


def tier_morale_map() -> dict[str, bool]:
    """``{tier: has_morale}`` in one query; a tier with no template keeps its morale.

    The batch form of ``tier_has_morale`` for a loop over many opponents
    (spectacle witnesses, a technique's morale targets).
    """
    from world.combat.models import OpponentTierTemplate  # noqa: PLC0415

    return dict(OpponentTierTemplate.objects.values_list("tier", "has_morale"))


def mindless_share(amount: int, *, mindless_percent: int) -> int:
    """The share of a morale hit a mindless tier still takes (#4619).

    An amount of 0 or less stays 0; a positive amount never rounds down to
    nothing, so a mindless opponent is resistant, never immune.

    Args:
        amount: The hit a tier with morale would take.
        mindless_percent: ``SpectacleConfig.mindless_percent``.

    Returns:
        The reduced hit.
    """
    if amount <= 0:
        return 0
    return max(1, amount * mindless_percent // 100)


def morale_state_for(opponent: CombatOpponent) -> OpponentMoraleState:
    """Return the opponent's derived morale state (STEADY/FALTER/BREAK).

    Reads the raw ``morale`` value regardless of the mindless flag — a mindless
    opponent whose morale has been driven low by a breakthrough still falters
    and breaks (the rock has been made to feel fear).

    Args:
        opponent: The combat opponent whose morale state to derive.

    Returns:
        The derived ``OpponentMoraleState``.
    """
    for ceiling, state in morale_bands(opponent):
        if opponent.morale <= ceiling:
            return state
    return OpponentMoraleState.STEADY


def morale_bands(opponent: CombatOpponent) -> list[tuple[int, OpponentMoraleState]]:
    """Read inclusive band ceilings from this opponent's pinned milestones."""
    facts = {"maximum": opponent.max_morale}
    return sorted(
        (int(number(rule.threshold, facts)), OpponentMoraleState(effect))
        for rule in definition(opponent, "morale").rules
        if rule.event == meter_keys.CROSS
        and rule.direction == meter_keys.DOWN
        and rule.threshold is not None
        for effect in rule.effects
        if effect in OpponentMoraleState.values
    )


def move_morale(opponent: CombatOpponent, event: str, amount: int) -> int:
    """Apply recovery, a ruling or damage. Only damage scatters swarm bodies."""
    change = advance(
        opponent,
        "morale",
        event,
        opponent.morale,
        field="morale",
        facts={"amount": amount, "maximum": max(1, opponent.max_morale)},
    )
    return int(change.value - change.before)


def apply_morale_damage(opponent: CombatOpponent, amount: int) -> int:
    """Deplete ``opponent.morale`` by ``amount`` (clamped at 0).

    For SWARM tier, morale loss also clears bodies (``swarm_count``) to
    represent bodies fleeing — ``bodies_fled = amount // body_toughness``,
    the same per-body cost ``apply_damage_to_opponent`` uses for raw damage.
    Non-swarm tiers ignore the body-clearing path (morale just depletes).

    Args:
        opponent: The combat opponent whose morale to deplete.
        amount: The morale damage to apply (clamped to ``[0, morale]``).

    Returns:
        The actual morale damage applied (post-clamp).
    """
    from world.combat.constants import OpponentTier  # noqa: PLC0415

    actual = -move_morale(opponent, "damage", amount)

    if (
        opponent.tier == OpponentTier.SWARM
        and opponent.swarm_count is not None
        and opponent.body_toughness
    ):
        bodies_fled = actual // opponent.body_toughness
        if bodies_fled > 0:
            opponent.swarm_count = max(0, opponent.swarm_count - bodies_fled)
            opponent.save(update_fields=["swarm_count"])
    return actual
