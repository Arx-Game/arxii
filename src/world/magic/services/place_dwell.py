"""Corruption from lingering in a place that corrupts the visitor (#3771).

A place whose affinity corrupts a visitor of another affinity (an interaction row of the
CORRUPT kind with the environment acting, in the seeded table a Primal visitor in an Abyssal
place) costs her corruption for each scene round she takes part in there. It is not time
passing: nothing runs on a wall clock, and a character who is away, idle, or unable to act is
never ticked. ADR-0004 (tempo is action-driven) and the owner's 2026-11-20 ruling.

``tick_place_dwell`` is called from the one end-of-round tick every scene round advance runs
(``round_services._tick_end_of_round``), with the characters who took part in that round.
Corruption accrues only through ``accrue_corruption``, so everything that already modulates it
applies (the Sinner's Hollow, a Sineater's resistance, stage conditions and the protagonism
lock) and nothing here lowers it: it comes down only through a Sineater. A tick refuses nothing.
"""

from __future__ import annotations

from decimal import Decimal
import math
from typing import TYPE_CHECKING

from django.db import transaction

from evennia_extensions.models import RoomProfile
from world.magic.constants import AffinityInteractionKind
from world.magic.models import AffinityInteraction, CharacterResonance
from world.magic.services.acting_aura import acting_aura
from world.magic.services.corruption import accrue_corruption
from world.magic.services.resonance_charge import charge_step_in, charge_steps
from world.magic.services.resonance_environment import (
    environment_acts_unopposed,
    evaluate_resonance_environment,
    magical_profile,
    room_resonance_values,
)
from world.magic.types.corruption import CorruptionSource

if TYPE_CHECKING:
    from collections.abc import Iterable

    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.magic.models import ResonanceChargeStep
    from world.magic.services.resonance_environment import ResonanceEnvironmentEffect


def place_may_corrupt(room: ObjectDB) -> bool:  # noqa: OBJECTDB_PARAM - a room
    """Whether ``room`` could cost any visitor corruption by lingering, read before any visitor.

    A cheap necessary condition the round services check once per round, before they ask who
    can act or evaluate the room for anyone: some charge step costs corruption, and the room is
    charged to at least the cheapest such step in a resonance of an affinity a place can
    corrupt from (an OPPOSED, CORRUPT pairing with the environment acting). It is a superset of
    where ``tick_place_dwell`` accrues anything (the tick still decides per character), so it
    never stops a tick that would have run, and an ordinary room returns on the first lines.
    """
    costly = [step.starts_at for step in charge_steps() if step.dwell_corruption > 0]
    if not costly:
        return False
    corrupting = AffinityInteraction.objects.corrupting_place_affinity_ids()
    if not corrupting:
        return False
    first = min(costly)
    return any(
        resonance.affinity_id in corrupting and charge >= first
        for resonance, charge in room_resonance_values(room).items()
    )


def _corrupting_effect(sheet: CharacterSheet) -> tuple[ResonanceEnvironmentEffect, ObjectDB] | None:
    """The effect and room, when the room she stands in corrupts her and she has not overpowered it.

    None without an aura, a location with a room profile, or a CORRUPT pairing where the place
    acts on her with a magnitude above zero.
    """
    if magical_profile(sheet) is None:
        return None
    character = sheet.character
    room = character.location
    if room is None:
        return None
    try:
        room.room_profile  # noqa: B018  # access for existence check
    except RoomProfile.DoesNotExist:
        return None
    effect = evaluate_resonance_environment(caster=character, room=room, technique=None)
    if (
        effect.interaction is None
        or effect.magnitude <= 0
        or effect.kind != AffinityInteractionKind.CORRUPT
        or not environment_acts_unopposed(effect)
        or effect.environment_affinity is None
        or effect.source_affinity is None
    ):
        return None
    return effect, room


def _tick_one(sheet: CharacterSheet, steps: list[ResonanceChargeStep]) -> None:
    """One character's lingering corruption for one round she took part in."""
    found = _corrupting_effect(sheet)
    if found is None:
        return
    aura = acting_aura(sheet)
    if aura is None:
        return
    effect, room = found
    share = aura.percent_for(effect.source_affinity) / Decimal(100)
    if share <= 0:
        return
    for resonance, charge in room_resonance_values(room).items():
        if resonance.affinity_id != effect.environment_affinity.pk:
            continue
        step = charge_step_in(steps, charge)
        if step is None or step.dwell_corruption <= 0:
            continue
        amount = math.ceil(
            Decimal(step.dwell_corruption) * share * effect.interaction.severity_multiplier
        )
        if amount > 0:
            held_before = CharacterResonance.objects.filter(
                character_sheet=sheet, resonance=resonance
            ).exists()
            accrue_corruption(
                character_sheet=sheet,
                resonance=resonance,
                amount=amount,
                source=CorruptionSource.PLACE,
            )
            if not held_before:
                # Corruption makes her a holder of the resonance (ADR-3771-A, the recorded
                # exception), so what she senses here changed: show her panel the new band.
                # After the commit, so the frame reads the corruption row this round wrote
                # (and is never sent for a round that rolled back).
                transaction.on_commit(sheet.character.send_room_state)


def tick_place_dwell(sheets: Iterable[CharacterSheet]) -> None:
    """Accrue lingering corruption for each of ``sheets``, who took part in a scene round.

    Per character: she needs an aura and a location with a room profile; the room, evaluated
    for her, must be of the CORRUPT kind with the place acting and not overpowered; then for
    each resonance of the place's affinity the room is charged with, the band's corruption
    per round, times her acting-aura share in her working affinity, times the pairing's
    severity, rounded up, accrues as ``CorruptionSource.PLACE``. A share of zero, a room below
    the first band, or no authored bands accrue nothing.

    The caller decides who took part (declared, present, able to act); this never decides
    that and never ticks anyone else. The aura gate in ``_corrupting_effect`` is also the NPC
    exclusion: only a character with a ``CharacterAura`` is ever ticked, so a non-player
    character in the room, or a sheet not yet finalized, accrues nothing. "Idle" means has not
    acted in the round, not "has no live session": there is no clock here, so a character who
    declared and then went away is ticked only when the round she declared in resolves.
    """
    steps = charge_steps()
    if not steps:
        return
    for sheet in sheets:
        _tick_one(sheet, steps)
