"""How charged a room is in each resonance, and who senses it (#3771).

A room's charge in a resonance is the magnitude the locations cascade resolves
(``room_resonance_values``). It reads as a named band (``ResonanceChargeStep``) only to a
character who senses it, following the Primum perception rules (``primum_perception``): a
character senses a resonance she holds herself (a ``CharacterResonance`` row, or a resonance
on one of her live Gift threads) and any other resonance only through a sighting a Magesight
check wrote for this room. A character who senses nothing is told nothing, and no viewer ever
receives a raw magnitude.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db.models import Q

from evennia_extensions.models import RoomProfile
from world.character_sheets.models import CharacterSheet
from world.checks.constants import PrimumRevealScope
from world.covenants.perks.constants import Situation
from world.magic.constants import TargetKind
from world.magic.models import (
    CharacterResonance,
    KindlingSituation,
    PrimumSighting,
    ResonanceChargeStep,
)
from world.magic.services.acting_aura import acting_aura
from world.magic.services.resonance_environment import room_resonance_values
from world.magic.types.charge import ChargeSense

if TYPE_CHECKING:
    from collections.abc import Sequence

    from evennia.objects.models import ObjectDB

    from world.magic.models import Affinity, Resonance


def charge_steps() -> list[ResonanceChargeStep]:
    """Every authored charge step, lowest rank first, from the cached catalog.

    Reads the table once per process (``cached_all``, the identity-mapped small-catalog cache
    every staff-authored tuning table uses), so the card, the cast and the tick can each ask
    for the steps without a query.
    """
    return sorted(ResonanceChargeStep.objects.cached_all(), key=lambda step: step.rank)


def charge_step_in(steps: Sequence[ResonanceChargeStep], amount: int) -> ResonanceChargeStep | None:
    """The highest step ``amount`` reaches, or None with no steps or an amount below the first."""
    reached = [step for step in steps if step.starts_at <= amount]
    return max(reached, key=lambda step: step.rank) if reached else None


def _affinity_charges(
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - a room
    affinity: Affinity,
) -> dict[Resonance, int]:
    """The room's charge in each resonance of ``affinity`` that holds any there."""
    return {
        resonance: magnitude
        for resonance, magnitude in room_resonance_values(room).items()
        if resonance.affinity_id == affinity.pk
    }


def place_charge_step(
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - a room
    affinity: Affinity,
) -> ResonanceChargeStep | None:
    """The step ``room``'s charge in ``affinity`` reaches, or None.

    The charges of every resonance of the affinity are added together. None when the room holds
    none of them, or their sum is below the first step.
    """
    charges = _affinity_charges(room, affinity)
    if not charges:
        return None
    return charge_step_in(charge_steps(), sum(charges.values()))


def place_resonance(
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - a room
    affinity: Affinity,
) -> Resonance | None:
    """The resonance of ``affinity`` ``room`` is most charged with, or None (ties go to the
    first name)."""
    charges = {
        resonance: magnitude
        for resonance, magnitude in _affinity_charges(room, affinity).items()
        if magnitude > 0
    }
    return min(charges, key=lambda resonance: (-charges[resonance], resonance.name), default=None)


def place_added_share(sheet: CharacterSheet, affinity: Affinity) -> int | None:
    """The points the place ``sheet``'s character stands in adds to her share of ``affinity``.

    The ``added_share`` of the place's charge step (``place_charge_step``), while an active
    ``PLACE_CHARGED`` kindling row covers the affinity: a row for the whole affinity, or one
    naming a resonance of it. None where no such place holds her, which a caller can tell
    from a step that adds 0. A step with no kindled strength adds nothing, whatever its
    ``added_share`` says.
    """
    room = sheet.character.location
    if room is None:
        return None
    step = place_charge_step(room, affinity)
    if step is None or step.kindled_strength_id is None:
        return None
    covered = KindlingSituation.objects.filter(
        Q(for_affinity=affinity) | Q(resonance__affinity=affinity),
        situation=Situation.PLACE_CHARGED,
        is_active=True,
    ).exists()
    return step.added_share if covered else None


def place_share_percent(sheet: CharacterSheet, affinity: Affinity) -> int | None:
    """Her share of ``affinity`` where she stands: her acting aura's plus what the place adds.

    None where the place adds no share (``place_added_share`` is None). It may pass 100.
    """
    added = place_added_share(sheet, affinity)
    if added is None:
        return None
    aura = acting_aura(sheet)
    own = int(aura.percent_for(affinity)) if aura is not None else 0
    return own + added


def scale_place_part(unplaced: int, with_place: int, share_percent: int) -> int:
    """``unplaced`` plus ``share_percent`` of what the place adds to it, rounded down.

    ``unplaced`` is a kindled number without the place's own kind of source and
    ``with_place`` the same number with it; only the difference is scaled by the share.
    """
    return unplaced + (with_place - unplaced) * share_percent // 100


def _sheet_of(character: ObjectDB) -> CharacterSheet | None:  # noqa: OBJECTDB_PARAM - a character
    try:
        return character.sheet_data
    except CharacterSheet.DoesNotExist:
        return None


def held_resonance_ids(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    sheet: CharacterSheet,
) -> frozenset[int]:
    """The resonances ``sheet`` holds herself: her rows, and those on her live Gift threads.

    Her thread rows come from the cached ``character.threads`` handler.
    """
    held = set(
        CharacterResonance.objects.filter(character_sheet=sheet).values_list(
            "resonance_id", flat=True
        )
    )
    handler = character.threads
    for thread in handler.threads_of_kind(TargetKind.GIFT):
        held.update(resonance.pk for resonance in handler.resonances_of(thread))
    return frozenset(held)


def sighted_resonance_ids(sheet: CharacterSheet, room: ObjectDB) -> frozenset[int]:  # noqa: OBJECTDB_PARAM - a room
    """The resonances a Magesight check has named to ``sheet`` in ``room``."""
    try:
        profile = room.room_profile
    except RoomProfile.DoesNotExist:
        return frozenset()
    return frozenset(
        PrimumSighting.objects.filter(
            character_sheet=sheet, room_profile=profile, resonance__isnull=False
        ).values_list("resonance_id", flat=True)
    )


def _perception(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    room: ObjectDB | None,  # noqa: OBJECTDB_PARAM - a room
) -> tuple[frozenset[int], frozenset[int]]:
    """``(held, sighted)`` resonance ids for ``character`` in ``room``; empty without a sheet."""
    sheet = _sheet_of(character)
    if sheet is None:
        return frozenset(), frozenset()
    sighted = sighted_resonance_ids(sheet, room) if room is not None else frozenset()
    return held_resonance_ids(character, sheet), sighted


def perceived_resonance_ids(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    room: ObjectDB | None,  # noqa: OBJECTDB_PARAM - a room
) -> frozenset[int]:
    """The resonances ``character`` perceives in ``room``.

    The resonances she holds herself, plus her sightings for that room. A character with no
    sheet perceives nothing. ``charge_rows_for`` reads the same two sets.
    """
    held, sighted = _perception(character, room)
    return held | sighted


def charge_rows_for(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - a character
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - a room
) -> list[ChargeSense]:
    """What ``character`` senses of ``room``'s charge: each perceived resonance in a band.

    Keeps the room's resonances she perceives whose charge reaches the first band, strongest
    first and then by name. Empty when she perceives none of them, or when no bands are
    authored: her panel then shows no heading and ``look`` adds no sentence. Band words only,
    never a magnitude.
    """
    values = room_resonance_values(room)
    if not values:
        return []
    held, sighted = _perception(character, room)
    perceived = held | sighted
    steps = charge_steps()
    rows: list[tuple[int, Resonance, str]] = []
    for resonance, magnitude in values.items():
        if resonance.pk not in perceived:
            continue
        step = charge_step_in(steps, magnitude)
        if step is not None:
            rows.append((magnitude, resonance, step.name))
    rows.sort(key=lambda row: (-row[0], row[1].name))
    return [
        ChargeSense(
            resonance_id=resonance.pk,
            resonance_name=resonance.name,
            affinity_name=resonance.affinity.name if resonance.affinity_id else "",
            step_name=name,
            from_sighting=resonance.pk not in held,
        )
        for _magnitude, resonance, name in rows
    ]


def charge_line(senses: Sequence[ChargeSense]) -> str:
    """The sentence a ``look`` ends with: ``You sense Dread here: Heavy.`` per resonance.

    Joined with spaces in the order ``charge_rows_for`` gives (strongest first); empty when she
    senses nothing. The frame is written here; only the band word is staff-authored.
    """
    return " ".join(
        f"You sense {sense.resonance_name} here: {sense.step_name}." for sense in senses
    )


def reveal_charge(
    sheet: CharacterSheet,
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - a room
    scope: str,
) -> list[Resonance]:
    """Let ``sheet`` sense the charge in ``room``; returns the resonances now named.

    ``STRONGEST`` names the one the room holds most of (ties go to the first name);
    ``ALL`` names every one that reaches the first band. A resonance she already senses here
    stays named once. Nothing is named when no bands are authored.
    """
    try:
        profile = room.room_profile
    except RoomProfile.DoesNotExist:
        return []
    steps = charge_steps()
    first = min(steps, key=lambda step: step.rank, default=None)
    if first is None:
        return []
    charged = {
        resonance: magnitude
        for resonance, magnitude in room_resonance_values(room).items()
        if magnitude >= first.starts_at
    }
    if not charged:
        return []
    named = sorted(charged, key=lambda resonance: (-charged[resonance], resonance.name))
    if scope == PrimumRevealScope.STRONGEST:
        named = named[:1]
    known = sighted_resonance_ids(sheet, room)
    PrimumSighting.objects.bulk_create(
        [
            PrimumSighting(character_sheet=sheet, room_profile=profile, resonance=resonance)
            for resonance in named
            if resonance.pk not in known
        ],
        ignore_conflicts=True,
    )
    return named
