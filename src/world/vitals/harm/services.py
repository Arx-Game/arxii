"""``deal_harm``: the one way to land a harm that can injure a character (#5691)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.core.exceptions import ObjectDoesNotExist

from world.mechanics.meters import definition, preview
from world.vitals.constants import CharacterLifeState
from world.vitals.harm.injuries import roll_injuries
from world.vitals.harm.types import Harm, HarmResult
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
    result = _lower_health(sheet, vitals, harm)
    harm.landed(result)
    roll_injuries(sheet, vitals, harm, result)
    harm.settled(result)
    return result


def _lower_health(sheet: CharacterSheet, vitals: CharacterVitals, harm: Harm) -> HarmResult:
    """Move health by ``harm``, less what rules absorb of the part that would pass 0.

    In a story its GM marked as non-lethal, a blow that would pass 0 stops at 1 health
    instead (#6146), and its injuries are judged by the whole blow, as ``SparingHarm``'s are.
    Whatever judges the injury, ``health_lost`` is what health moved by, and a wound is that size.
    """
    from world.stories.services.lethality import is_in_non_lethal_story  # noqa: PLC0415

    lost = past = absorbed = 0
    spared = False
    if harm.amount > 0:
        if harm.can_kill and vitals.life_state != CharacterLifeState.DEAD:
            past = max(0, harm.amount - max(vitals.health, 0))
            spared = past > 0 and is_in_non_lethal_story(sheet)
            past = 0 if spared else past
        absorbed = _absorb(sheet, harm, past)
        event = "damage" if harm.can_kill and not spared else "nonlethal"
        lost = -move_health(vitals, event, harm.amount - absorbed)
    dealt = harm.amount if spared else harm.sized_by(lost + absorbed)
    got_through = past - absorbed
    facts = {
        "maximum": vitals.max_health,
        "points": vitals.health,
        "amount": dealt,
        "dead": vitals.life_state == CharacterLifeState.DEAD,
        "spared": got_through <= 0,
    }

    def reaches(event: str) -> bool:
        spec = definition(vitals, "health")
        return bool(preview(spec, event, vitals.health, facts=facts).effects)

    # A hit whose lethal part was all absorbed leads to no death check (#5664).
    death = got_through > 0 and reaches("death")
    return HarmResult(
        damage_dealt=dealt,
        health_lost=lost,
        got_through=got_through,
        health_after=vitals.health,
        max_health=vitals.max_health,
        knockout_eligible=not death and reaches("knockout"),
        death_eligible=death,
        permanent_wound_eligible=reaches("wound"),
    )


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
