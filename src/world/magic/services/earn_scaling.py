"""How fast a resonance grows: the affinity's earn rate, then how crowded her aura is (#5347).

``grant_resonance``, the marking preview and the Redemption ceremony all scale a gain through
this module, so a mark's shrunk-gain line, a grant and a conversion agree. Nothing here removes
resonance: a crowded aura only slows what comes in (rule 32a).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.core.exceptions import ObjectDoesNotExist

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.magic.models import Affinity, Resonance

FULL_SPEED_PERCENT = 100


def crowded_aura_percent(sheet: CharacterSheet, affinity: Affinity) -> int:
    """How much of normal speed a gain in ``affinity`` keeps for this character.

    It is the larger of her aura's share in that affinity and the affinity's
    ``other_affinity_gain_floor_percent``. An affinity whose floor is 100 never slows, and a
    sheet with no aura reads full speed.
    """
    floor = affinity.other_affinity_gain_floor_percent
    if floor >= FULL_SPEED_PERCENT:
        return FULL_SPEED_PERCENT
    try:
        aura = sheet.aura
    except ObjectDoesNotExist:
        return FULL_SPEED_PERCENT
    return max(int(aura.percent_for(affinity)), floor)


def scale_earned_gain(sheet: CharacterSheet, resonance: Resonance, amount: int) -> int:
    """A gain after the affinity's earn rate, then after her aura's crowding in that affinity.

    A gain of at least 1 is never scaled down to nothing, so its ledger row always exists.
    """
    affinity = resonance.affinity
    scaled = max(amount * affinity.earn_rate_percent // 100, 1)
    crowded = scaled * crowded_aura_percent(sheet, affinity) // FULL_SPEED_PERCENT
    return max(crowded, 1) if amount > 0 else crowded
