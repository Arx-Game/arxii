"""How much harder an NPC hits as a fight goes on (#5424).

An NPC's offense climbs every round and its defense never does (spec decision 42). The climb
is a number of levels that the NPC's damage level adds as one more term, so a long fight
raises the pressure on the party without a second damage path. This module is a leaf (it
reads only the level seam) so the damage-level gatherer can import it without a cycle with
``npc_action``.
"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from world.checks.constants import ModifierSize
from world.checks.levels import level_share

if TYPE_CHECKING:
    from world.combat.models import CombatOpponent

#: The size an NPC's attack steps up by each round past the first. A placeholder number.
OFFENSE_CLIMB_SIZE: int = ModifierSize.SLIGHT


def offense_climb_levels(opponent: CombatOpponent, round_number: int) -> Decimal:
    """Levels an NPC's damage level has climbed by ``round_number``.

    Nothing in round 1, then the share of a level that ``OFFENSE_CLIMB_SIZE`` is worth to
    the opponent, once for each round past the first. The share is read at the opponent's
    own level, so the climb is the size's fraction.
    """
    rounds_climbed = max(round_number - 1, 0)
    if rounds_climbed == 0:
        return Decimal(0)
    share = level_share(
        OFFENSE_CLIMB_SIZE, modifier_level=opponent.level, holder_level=opponent.level
    )
    return share * rounds_climbed
