"""Power when a technique's resonance matches the room's resonance (#3771).

The affinity-level line of the power ledger's ENVIRONMENT stage compares a cast's affinity with
the place's, so a Flame technique in a hall charged with Flame gets no more than any other
Primal technique. This adds a line for the resonance the cast is worked in, when the room is
charged with it: the power comes from the band the room's charge in that exact resonance reaches
(``ResonanceChargeStep.match_power``), scaled by her GIFT thread in that resonance, and the sum
is capped by ``ResonanceEnvironmentConfig.resonance_match_power_cap``.

A cast is worked in ONE resonance (ADR-5231), so the line reads only that resonance, through
``cast_working_resonances(character, technique, cast_resonance)``: a caster who holds two
resonances on one gift's thread, in a room charged with one of them, gets the line when the cast
is worked in that one and none when it is worked in the other. Only a caller that names no cast
resonance (a technique with no Gift, a sheetless caster) reads every resonance of the gift.

The cast card (``cast_surroundings_lines`` and the picker's ``place_match``) and the cast's
ledger (``_derive_power``) all read ``resonance_match_lines``, so what she is shown is what she
gets. The label names only the resonance the cast is worked in, never another one the room
holds, so it needs no sensing. It is independent of which affinity dominates the room, and never
a refusal: no band, no thread or no room reads as no line.
"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from world.magic.services.resonance_charge import charge_step_in, charge_steps
from world.magic.services.resonance_environment import (
    get_resonance_environment_config,
    room_resonance_values,
)
from world.magic.services.thread_rows import payer_level_read
from world.magic.services.threads import thread_level_multiplier, thread_rung
from world.magic.specialization.services import cast_working_resonances, gift_threads_for

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.magic.models import Gift, Resonance, ResonanceChargeStep, Technique

#: ``lines_cache`` slot a gift's match lines are kept in, beside the Primum lines
#: (``(gift pk, call-up amount)``, and an amount is never negative). The key is
#: ``(gift pk, MATCH_CACHE_SLOT, cast resonance pk)``: the lines follow the one resonance the
#: cast is worked in, so two resonances of one gift never share an entry (0 = names none).
MATCH_CACHE_SLOT = -1

#: ``lines_cache`` slot a room's resonance charge is kept in: ``(room pk, ROOM_CHARGE_SLOT)``,
#: so a card pricing many gifts in one room reads the room once.
ROOM_CHARGE_SLOT = -2


def room_charge(
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - a room
    cache: dict | None = None,
) -> dict[Resonance, int]:
    """The room's charge in each resonance it holds, empty for a room with no resonance rows.

    One fixed read (``room_resonance_values``: the room's resonance modifier rows, then their
    resolved magnitudes), kept in ``cache`` under ``(room pk, ROOM_CHARGE_SLOT)`` when a caller
    prices a whole list. An uncharged room is the common case, so a caller checks this first and
    stops before it resolves any resonance of hers.
    """
    key = (room.pk, ROOM_CHARGE_SLOT)
    if cache is not None and key in cache:
        return cache[key]
    charge = room_resonance_values(room)
    if cache is not None:
        cache[key] = charge
    return charge


def _thread_scale(character: ObjectDB, gift: Gift, resonance: Resonance) -> Decimal | None:  # noqa: OBJECTDB_PARAM - a caster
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
    return thread_level_multiplier(max(thread_rung(best), 1))


def _gift_match_lines(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a caster
    technique: Technique,
    cast_resonance: Resonance | None,
    charge: dict[Resonance, int],
    steps: list[ResonanceChargeStep],
) -> tuple[tuple[str, int], ...]:
    """The line for the resonance the cast is worked in, if the room is charged with it.

    ``charge`` is the room's non-empty charge by resonance (``room_charge``) and ``steps`` the
    authored charge steps, both read by the caller before it got here.
    """
    gift = technique.gift
    resonances = cast_working_resonances(character, technique, cast_resonance)
    scored: list[tuple[str, int]] = []
    for resonance in resonances:
        step = charge_step_in(steps, charge.get(resonance, 0))
        if step is None or step.match_power <= 0:
            continue
        scale = _thread_scale(character, gift, resonance)
        if scale is None:
            continue
        # Exact decimal arithmetic: a float product could land a hair either side of a half.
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
    cast_resonance: Resonance | None,
    *,
    cache: dict | None = None,
) -> list[tuple[str, int]]:
    """``(label, power)`` for the resonance the cast is worked in, if the room is charged with it.

    ``cast_resonance`` is the one resonance the cast is worked in (``cast_resonance_for``, or
    the option the picker offers); pass None only where no cast resonance exists, and every
    resonance of the gift is read instead (``cast_working_resonances``). Summed power is never
    above the configured cap. Empty without a character, a technique or a room, with no charge
    steps authored, or when that resonance is not charged to the first band or not held by her
    thread. ``cache`` is a dict a caller pricing a whole list keeps, so each gift and
    resonance is read once.
    """
    if character is None or technique is None or room is None or technique.gift_id is None:
        return []
    # Cheapest first: the cached steps, then the room's own rows. Only a charged room in a
    # system with steps goes on to resolve any resonance of hers.
    steps = charge_steps()
    if not steps:
        return []
    charge = room_charge(room, cache)
    if not charge:
        return []
    key = (technique.gift_id, MATCH_CACHE_SLOT, cast_resonance.pk if cast_resonance else 0)
    if cache is not None and key in cache:
        return list(cache[key])
    lines = _gift_match_lines(character, technique, cast_resonance, charge, steps)
    if cache is not None:
        cache[key] = lines
    return list(lines)
