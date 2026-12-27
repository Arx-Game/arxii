"""Shared health movement for sheet vitals and opponents, and a character's damage."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from world.mechanics.meters import advance, definition, keys as meter_keys, preview

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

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


@dataclass(frozen=True)
class DamageTaken:
    """What ``take_damage`` reports of one blow."""

    dealt: int  # the whole blow, the part anima blocked included
    got_through: int  # what took health below 0: 0 = not lethal, or all of it blocked


def take_damage(
    vitals: CharacterVitals,
    amount: int,
    *,
    source_character: ObjectDB | None = None,  # noqa: OBJECTDB_PARAM - any attacker object
) -> DamageTaken:
    """Lower a character's health by a blow, and roll no injury.

    The old first half of ``deal_harm`` (#5691), kept for the callers that have not moved. Never
    call it from new code.
    """
    from world.vitals.harm.services import lower_health  # noqa: PLC0415
    from world.vitals.harm.types import Harm  # noqa: PLC0415

    harm = Harm(amount=amount, damage_type=None, cause=source_character)
    result = lower_health(vitals.character_sheet, vitals, harm)
    return DamageTaken(dealt=result.damage_dealt, got_through=result.got_through)


def defeated_by_health(opponent: CombatOpponent, *, immune: bool) -> bool:
    """Check defeat after damage; the story layer still controls protection."""
    result = preview(
        definition(opponent, "health"),
        "defeat",
        opponent.health,
        facts={"maximum": opponent.max_health, "points": opponent.health, "immune": immune},
    )
    return meter_keys.DEFEAT in result.effects
