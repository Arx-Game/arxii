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
    """One blow on a character: what it dealt and what took them below 0 health (#5664)."""

    dealt: int  # the whole blow, the part anima blocked included
    got_through: int  # what took health below 0: 0 = not lethal, or all of it blocked


def take_damage(
    vitals: CharacterVitals,
    amount: int,
    *,
    source_character: ObjectDB | None = None,  # noqa: OBJECTDB_PARAM - any attacker object
) -> DamageTaken:
    """Lower a character's health by a blow of ``amount``; every source of damage calls this.

    Damage that takes health below 0 is lethal, and the character's anima may block some of
    it (``block_lethal_damage``). Harm another player's character did takes no anima, so
    ``source_character`` is the same value the caller gives ``process_damage_consequences``.
    A caller passes ``spare_death=got_through <= 0`` there, and sizes injuries and knockout
    by ``dealt``.
    """
    from world.magic.services.anima_block import block_lethal_damage  # noqa: PLC0415
    from world.vitals.constants import CharacterLifeState  # noqa: PLC0415
    from world.vitals.peril_resolution import (  # noqa: PLC0415
        harmed_by_another_players_character,
    )

    past = amount - max(vitals.health, 0)
    if past <= 0 or amount <= 0 or vitals.life_state == CharacterLifeState.DEAD:
        return DamageTaken(dealt=-move_health(vitals, "damage", amount), got_through=0)
    sheet = vitals.character_sheet
    if harmed_by_another_players_character(sheet, source_character):
        return DamageTaken(dealt=-move_health(vitals, "damage", amount), got_through=past)
    blocked = block_lethal_damage(sheet, past).blocked
    lowered = -move_health(vitals, "damage", amount - blocked)
    return DamageTaken(dealt=lowered + blocked, got_through=past - blocked)


def defeated_by_health(opponent: CombatOpponent, *, immune: bool) -> bool:
    """Check defeat after damage; the story layer still controls protection."""
    result = preview(
        definition(opponent, "health"),
        "defeat",
        opponent.health,
        facts={"maximum": opponent.max_health, "points": opponent.health, "immune": immune},
    )
    return meter_keys.DEFEAT in result.effects
