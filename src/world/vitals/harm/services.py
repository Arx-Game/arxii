"""``deal_harm``: the one way to land a harm that can injure a character (#5691)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.core.exceptions import ObjectDoesNotExist

from world.mechanics.meters import definition, preview
from world.vitals.constants import CharacterLifeState
from world.vitals.harm.injuries import roll_injuries
from world.vitals.harm.types import Harm, HarmResult, HarmTaken
from world.vitals.health import move_health

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.vitals.models import CharacterVitals


def deal_harm(sheet: CharacterSheet | None, harm: Harm) -> HarmResult:
    """Hurt a character: lower health, let rules absorb some, then roll the injuries.

    Every source of harm calls this, with an amount already cut by whatever protects against
    it. A harm of 0 lowers nothing and cannot kill, but still rolls a knockout for a character
    in the knockout band, as an attack that misses does. Nothing happens to a character with
    no sheet or no vitals.
    """
    try:
        vitals = sheet.vitals if sheet is not None else None
    except (AttributeError, ObjectDoesNotExist):
        vitals = None
    if sheet is None or vitals is None:
        return HarmResult(message="No vitals found")
    taken = _lower_health(sheet, vitals, harm)
    harm.landed(taken)
    result = roll_injuries(sheet, vitals, harm, taken)
    harm.settled(taken)
    return result


def _lower_health(sheet: CharacterSheet, vitals: CharacterVitals, harm: Harm) -> HarmTaken:
    """Move health by ``harm``, less what rules absorb of the part that would pass 0."""
    lost = past = absorbed = 0
    if harm.amount > 0:
        past = _past_zero(vitals, harm)
        absorbed = _absorb(sheet, harm, past)
        lost = -move_health(vitals, harm.meter_event, harm.amount - absorbed)
    dealt = harm.sized_by(lost + absorbed)
    got_through = past - absorbed
    knockout, death, wound = (
        _reaches(vitals, event, dealt) for event in ("knockout", "death", "wound")
    )
    # A hit whose lethal part was all absorbed leads to no death check (#5664).
    death = death and got_through > 0
    return HarmTaken(
        damage_dealt=dealt,
        got_through=got_through,
        health_after=vitals.health,
        max_health=vitals.max_health,
        knockout_eligible=knockout and not death,
        death_eligible=death,
        permanent_wound_eligible=wound,
    )


def _past_zero(vitals: CharacterVitals, harm: Harm) -> int:
    """How far below 0 ``harm`` would take health: the lethal part, 0 for one that is not."""
    if vitals.life_state == CharacterLifeState.DEAD:
        return 0
    health = vitals.health
    facts = {"maximum": vitals.max_health, "amount": harm.amount, "points": health}
    moved = preview(definition(vitals, "health"), harm.meter_event, health, facts=facts)
    return int(min(health, 0) - min(moved.value, 0))


def _absorb(sheet: CharacterSheet, harm: Harm, past: int) -> int:
    """How much of the ``past`` points that would take health below 0 a rule absorbs.

    The character's anima (#5664). Harm another player's character did takes no anima, since
    it cannot kill (ADR-0023).
    """
    from world.magic.services.anima_block import block_lethal_damage  # noqa: PLC0415
    from world.vitals.peril_resolution import (  # noqa: PLC0415
        harmed_by_another_players_character,
    )

    if past <= 0 or harmed_by_another_players_character(sheet, harm.cause):
        return 0
    return block_lethal_damage(sheet, past).blocked


def _reaches(vitals: CharacterVitals, event: str, dealt: int) -> bool:
    """True when health now, after ``dealt`` damage, calls for the ``event`` check."""
    facts = {"maximum": vitals.max_health, "points": vitals.health, "amount": dealt}
    return bool(preview(definition(vitals, "health"), event, vitals.health, facts=facts).effects)


def apply_clamped_chronic_damage(character_sheet: CharacterSheet, amount: int) -> int:
    """Wear health down by ``amount``, never into the knockout band; returns what was taken.

    The one way health is lost outside ``deal_harm``, for slow poison and the blood rituals.
    It never injures: it MUST NOT incapacitate or kill (#520 §5.3), so it stops above
    ``KNOCKOUT_HEALTH_THRESHOLD`` and rolls no wound, death check or knockout. A new way to hurt
    a character belongs in ``deal_harm``, not here.
    """
    if amount <= 0:
        return 0
    try:
        vitals = character_sheet.vitals
    except (AttributeError, ObjectDoesNotExist):
        return 0
    return -move_health(vitals, "chronic", amount)
