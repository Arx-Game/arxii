"""How a character defends: their combat style (#4759, #4975, #5424).

``defense_style_for`` is the one resolver. A character's ``CombatStyle``
(``CharacterSheet.combat_style``) sets the defense style and how much of their armor
counts; with no style there is no defense style and all armor counts, which is the
behavior before #4759.

The three defense styles change how an NPC's blow lands on a PC
(``world.combat.services.npc.npc_attack.resolve_npc_attack``):

- **Evasion** defends through the dodge path, and usually counts less armor. A defense roll
  of Success or better avoids the hit; each dodge after the first in a round costs more.
- **Barrier**: a pool absorbs the blow (``world.magic.services.effect_handlers
  .resolve_barrier_hit``). Its defense roll does not avoid the hit: a critical result deflects
  it free, and any other result sets what share of the absorbed amount leaks through.
- **Mitigation** (stored ``gear_soak``): the toughness the armor and vow give mitigates the
  blow, and the hit still lands. It takes more conditions than evasion because a defense
  roll that avoids is the only thing that stops them.

The damage pipeline that runs the pool takes no defense arguments, so the attack hands the
barrier its answer through ``barrier_answered`` (a context variable), the way
``dodge_roll_active`` tells the Phase Step ward the roll already answered the hit, and a
technique profile that ``bypasses_wards`` hands its skip down through ``wards_bypassed``.
"""

from __future__ import annotations

from collections.abc import Iterator
import contextlib
import contextvars
from typing import NamedTuple

#: All armor counts: the share with no style (legacy behavior).
FULL_ARMOR_SHARE_TENTHS = 10


class DefenseResolution(NamedTuple):
    """A character's defense style and armor share.

    ``style`` is a ``DefenseStyle`` value, or None when the character has no combat
    style. The share scales all worn armor.
    """

    style: str | None
    armor_share_tenths: int


def defense_style_for(character: object) -> DefenseResolution:
    """How this character defends: their combat style, else the legacy no-style default."""
    sheet = character.character_sheet if hasattr(character, "character_sheet") else None
    style = sheet.combat_style if sheet is not None else None
    if style is not None:
        return DefenseResolution(style.defense_style, style.armor_share_tenths)
    return DefenseResolution(None, FULL_ARMOR_SHARE_TENTHS)


#: True while a blow's barrier is answered by the attack itself (a barrier defender's pool took the
#: blow before its damage was applied), so the pool's own interceptor leaves the hit alone.
BARRIER_ANSWERED: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "barrier_answered", default=False
)

#: True while a technique profile that ``bypasses_wards`` deals its damage: the pool skips it.
WARDS_BYPASSED: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "wards_bypassed", default=False
)


@contextlib.contextmanager
def barrier_answered() -> Iterator[None]:
    """Mark the enclosed damage as already answered by the defender's barrier."""
    token = BARRIER_ANSWERED.set(True)
    try:
        yield
    finally:
        BARRIER_ANSWERED.reset(token)


@contextlib.contextmanager
def wards_bypassed(bypass: bool = True) -> Iterator[None]:
    """Mark the enclosed damage as skipping every barrier pool (``bypass=False``: a no-op)."""
    if not bypass:
        yield
        return
    token = WARDS_BYPASSED.set(True)
    try:
        yield
    finally:
        WARDS_BYPASSED.reset(token)
