"""Power when a technique's resonance matches the room's resonance (#3771).

The affinity-level line of the power ledger's ENVIRONMENT stage compares a cast's affinity with
the place's, so a Flame technique in a hall charged with Flame gets no more than any other
Primal technique. This adds one line per resonance the cast works in that the room is charged
with: the power comes from the band the room's charge in that exact resonance reaches
(``ResonanceChargeStep.match_power``), scaled by her GIFT thread in that resonance, and the sum is
capped by ``ResonanceEnvironmentConfig.resonance_match_power_cap``.

The cast card (``cast_surroundings_lines``) and the cast's ledger (``_derive_power``) both read
``resonance_match_lines``, so what she is shown is what she gets. The label names only her own
working resonance, never another one the room holds, so it needs no sensing. It is independent
of which affinity dominates the room, and never a refusal: no band, no thread or no room reads
as no line.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.locations.services import effective_values_for_rooms
from world.magic.services.resonance_charge import charge_step_in, charge_steps
from world.magic.services.resonance_environment import get_resonance_environment_config
from world.magic.services.thread_rows import payer_level_read
from world.magic.services.threads import thread_level_multiplier, thread_rung
from world.magic.specialization.services import (
    active_alt_self_resonance,
    gift_resonances_for,
    gift_threads_for,
)

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.magic.models import Gift, Resonance, Technique

#: ``lines_cache`` slot a gift's match lines are kept in, beside the Primum lines
#: (``(gift pk, call-up amount)``, and an amount is never negative).
MATCH_CACHE_SLOT = -1


def _working_resonances(character: ObjectDB, gift: Gift) -> list[Resonance]:  # noqa: OBJECTDB_PARAM - a caster
    """The resonances the cast works in: her gift thread's, or her worn alternate self's."""
    from world.magic.services.techniques import _get_character_sheet  # noqa: PLC0415

    sheet = _get_character_sheet(character)
    if sheet is not None:
        alternate = active_alt_self_resonance(sheet)
        if alternate is not None:
            return [alternate]
    return gift_resonances_for(character, gift)


def _thread_scale(character: ObjectDB, gift: Gift, resonance: Resonance) -> float | None:  # noqa: OBJECTDB_PARAM - a caster
    """Her GIFT thread's scaling for ``resonance``, or None when the thread holds none of it.

    0.1 at rung 1 to 1.0 at rung 10, as a gift's substance power is scaled (rung floored at 1).
    A resonance no covering thread holds an imbued amount of is no match.
    """
    best: int | None = None
    for thread in gift_threads_for(character, gift):
        if not character.threads.amount_of(thread, resonance):
            continue
        level = payer_level_read(thread, resonance)
        if level is not None and (best is None or level > best):
            best = level
    if best is None:
        return None
    return float(thread_level_multiplier(max(thread_rung(best), 1)))


def _gift_match_lines(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a caster
    gift: Gift,
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - a room
) -> tuple[tuple[str, int], ...]:
    """One line per working resonance the room is charged with, capped in total."""
    resonances = _working_resonances(character, gift)
    steps = charge_steps()
    if not resonances or not steps:
        return ()
    charge = effective_values_for_rooms([room], resonances=resonances)[room.pk]
    scored: list[tuple[str, int]] = []
    for resonance in resonances:
        step = charge_step_in(steps, charge.get(resonance, 0))
        if step is None or step.match_power <= 0:
            continue
        scale = _thread_scale(character, gift, resonance)
        if scale is None:
            continue
        power = round(step.match_power * scale)
        if power > 0:
            scored.append((resonance.name, power))
    scored.sort(key=lambda row: (-row[1], row[0]))
    remaining = get_resonance_environment_config().resonance_match_power_cap
    lines: list[tuple[str, int]] = []
    for name, power in scored:
        taken = min(power, remaining)
        if taken <= 0:
            break
        lines.append((f"Your {name} answers the place", taken))
        remaining -= taken
    return tuple(lines)


def resonance_match_lines(
    character: ObjectDB | None,  # noqa: OBJECTDB_PARAM - a caster
    technique: Technique | None,
    room: ObjectDB | None,  # noqa: OBJECTDB_PARAM - a room
    *,
    cache: dict | None = None,
) -> list[tuple[str, int]]:
    """``(label, power)`` per resonance the cast works in that the room is charged with.

    Strongest first, summed power never above the configured cap. Empty without a character,
    a technique or a room, with no charge steps authored, or when no resonance she works in is
    charged to the first band and held by her thread. ``cache`` is a dict a caller pricing a
    whole list keeps, so a gift's lines are read once.
    """
    if character is None or technique is None or room is None:
        return []
    gift = technique.gift
    key = (gift.pk, MATCH_CACHE_SLOT)
    if cache is not None and key in cache:
        return list(cache[key])
    lines = _gift_match_lines(character, gift, room)
    if cache is not None:
        cache[key] = lines
    return list(lines)
