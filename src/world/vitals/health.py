"""Shared health movement for sheet vitals and opponents.

A character is hurt through ``world.vitals.harm.services.deal_harm``, never by moving health
here (#5691).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.mechanics.meters import advance, definition, keys as meter_keys, preview

if TYPE_CHECKING:
    from world.combat.models import CombatOpponent
    from world.vitals.models import CharacterVitals


def move_health(owner: CharacterVitals | CombatOpponent, event: str, amount: int = 0) -> int:
    """Write health once and return the signed change after applying the cap."""
    change = advance(
        owner,
        "health",
        event,
        owner.health,
        field="health",
        facts={"maximum": owner.max_health, "amount": amount, "points": owner.health},
    )
    return int(change.value - change.before)


def defeated_by_health(opponent: CombatOpponent, *, immune: bool) -> bool:
    """Check defeat after damage; the story layer still controls protection."""
    result = preview(
        definition(opponent, "health"),
        "defeat",
        opponent.health,
        facts={"maximum": opponent.max_health, "points": opponent.health, "immune": immune},
    )
    return meter_keys.DEFEAT in result.effects
