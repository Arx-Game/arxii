"""How a room's lighting moves a capability, by degrees (#5350).

A room's felt lighting (``felt_exposure(room, stat_key=StatKey.LIGHTING)``, which already
shelters lighting behind walls) is looked up in the ``LightingCapabilityEffect`` rows staff
author. Dim light takes half a level off sight and pitch dark all of it, because those are the
rows; a capability or a lighting with no row is not moved.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from world.locations.constants import StatKey
from world.locations.models import LightingCapabilityEffect
from world.locations.services import felt_exposure

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB
    from evennia.objects.objects import DefaultObject

    from world.conditions.models import CapabilityType


def lighting_level_tenths(room: ObjectDB | None, capability: CapabilityType) -> int:
    """The tenths of a level the room's felt lighting moves ``capability``, 0 when no row.

    Negative lowers it (-5 is half a level), positive raises it. A character with no room
    (in limbo, mid-move) is lit by nothing, so nothing moves.
    """
    if room is None:
        return 0
    rows = [
        row
        for row in LightingCapabilityEffect.objects.cached_all()
        if row.capability_id == capability.pk
    ]
    if not rows:
        return 0
    # A location is always a typeclassed room at run time; its annotation is the db model.
    lighting = felt_exposure(cast("DefaultObject", room), stat_key=StatKey.LIGHTING)
    return sum(row.level_tenths for row in rows if row.lighting == lighting)
