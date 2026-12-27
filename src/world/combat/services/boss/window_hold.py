"""A hold on a boss during its window (#5424, call 68).

A boss whose vulnerability window is open and that a player character holds is kept in the
window: the countdown skips it, and the boss plans no attack that round. A hold is one of two
things the game already has. A LOCK clash the party sustains against the boss, or a clash-lock
condition a player character put on it, is a hold the party keeps up. A charm, a turn or a
calm on the boss is an allegiance hold. The party's lock hold applies the existing calm
condition for one round, the condition the NPC planner already reads as "takes no action", so
no second skip path exists. An allegiance hold needs nothing added: it already stops the plan.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from world.combat.constants import ClashFlavor, ClashStatus, LockPcRole, OpponentStatus
from world.combat.models import Clash, CombatEncounter, CombatOpponent
from world.conditions.constants import Allegiance
from world.conditions.models import ConditionInstance, ConditionTemplate

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


@dataclass(frozen=True)
class WindowHold:
    """A boss in its window that something holds.

    ``holder`` is the character who keeps the party's lock up, or ``None`` when no player
    character is known to (an allegiance hold, or a lock with no source). ``party_lock``
    is True when the party's lock holds the boss, and False for an allegiance hold alone.
    ``allegiance_held`` is True when a charm, turn or calm already holds it, so the boss
    already plans nothing.
    """

    boss: CombatOpponent
    holder: ObjectDB | None
    party_lock: bool
    allegiance_held: bool


def windows_held_open(encounter: CombatEncounter) -> list[WindowHold]:
    """The bosses whose open window a hold keeps open this round, one row per boss."""
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.conditions.services import in_force_q  # noqa: PLC0415
    from world.npc_services.allegiance import allegiance_instances_for  # noqa: PLC0415

    in_window = list(
        CombatOpponent.objects.filter(
            encounter=encounter,
            status=OpponentStatus.ACTIVE,
            vulnerability_rounds_remaining__gt=0,
        ).select_related("objectdb")
    )
    if not in_window:
        return []

    lock_initiators: dict[int, int | None] = {
        clash.npc_opponent_id: clash.initiator_id
        for clash in Clash.objects.filter(
            encounter=encounter,
            npc_opponent__in=in_window,
            flavor=ClashFlavor.LOCK,
            lock_pc_role=LockPcRole.SUSTAINING,
            status=ClashStatus.ACTIVE,
        ).order_by("-pk")
    }
    objectdb_ids = [boss.objectdb_id for boss in in_window if boss.objectdb_id is not None]
    lock_sources: dict[int, ObjectDB | None] = {
        instance.target_id: instance.source_character
        for instance in ConditionInstance.objects.filter(
            in_force_q(),
            target_id__in=objectdb_ids,
            condition__is_clash_lock=True,
            source_character__isnull=False,
        )
        .select_related("source_character")
        .order_by("-pk")
    }
    allegiance = allegiance_instances_for(objectdb_ids)
    initiator_characters = {
        sheet.pk: sheet.character
        for sheet in CharacterSheet.objects.filter(
            pk__in={sheet_id for sheet_id in lock_initiators.values() if sheet_id is not None}
        ).select_related("character")
    }

    holds: list[WindowHold] = []
    for boss in in_window:
        party_lock = boss.pk in lock_initiators or boss.objectdb_id in lock_sources
        allegiance_held = bool(allegiance.get(boss.objectdb_id))
        if not party_lock and not allegiance_held:
            continue
        holder = lock_sources.get(boss.objectdb_id)
        if holder is None:
            holder = initiator_characters.get(lock_initiators.get(boss.pk))
        holds.append(WindowHold(boss, holder, party_lock, allegiance_held))
    return holds


def calm_bosses_held_by_the_party(holds: list[WindowHold]) -> None:
    """Calm every boss the party's lock holds, for one round.

    The calm is the condition the game already designates by field (it sets the NEUTRAL
    allegiance, as the parley path reads it), applied for one round with the holder as its
    source. A boss that an allegiance hold already holds is left alone, and a game with no
    such condition authored has nothing to apply.
    """
    from world.conditions.services import apply_condition  # noqa: PLC0415

    needing_calm = [hold for hold in holds if hold.party_lock and not hold.allegiance_held]
    if not needing_calm:
        return
    calm = (
        ConditionTemplate.objects.filter(sets_allegiance=Allegiance.NEUTRAL).order_by("pk").first()
    )
    if calm is None:
        return
    for hold in needing_calm:
        if hold.boss.objectdb is None:
            continue
        apply_condition(
            hold.boss.objectdb,
            calm,
            duration_rounds=1,
            source_character=hold.holder,
            source_description="Held in its window.",
        )
