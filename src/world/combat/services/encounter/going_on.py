"""Whether a fight goes on by itself, and opening its next round when it does (#5753)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction

from world.combat.constants import EncounterType, PaceMode
from world.combat.models import CombatEncounter
from world.scenes.constants import RoundStatus

if TYPE_CHECKING:
    from world.scenes.models import Scene

_PLAYERS_IN_A_PLAYER_DUEL = 2


def _has_gm(scene: Scene) -> bool:
    return any(participation.is_gm for participation in scene.participations_cached)


def fight_goes_on_by_itself(encounter: CombatEncounter) -> bool:
    """True when nobody has to open this fight's rounds.

    A duel between two players goes on by itself, and so does any fight in a scene that has
    no GM. Every other fight is the GM's to run.

    Such a fight is put on Ready pace when its first round opens (``begin_declaration_phase``),
    so no clock runs and a player who is away is waited for, never hurt (ADR-0004). Staff who
    run a fight in a scene with no GM press Begin Round and keep the pace they chose, or set
    another pace during the fight, and it is theirs.
    """
    if (
        encounter.encounter_type == EncounterType.DUEL
        and encounter.participants.count() >= _PLAYERS_IN_A_PLAYER_DUEL
    ):
        return True
    return not _has_gm(encounter.scene)


def open_next_round_on_commit(encounter: CombatEncounter) -> None:
    """Called by ``resolve_round`` for a fight it leaves between rounds.

    Opens the next round once the resolved one has committed, when the fight goes on by
    itself. Off Ready pace somebody has taken the pace in hand (a GM or staff set it), so
    that person opens the rounds. A failure to open is logged and never
    reaches the player whose choice resolved the round: that round has committed.
    """
    if encounter.pace_mode != PaceMode.READY or not fight_goes_on_by_itself(encounter):
        return
    encounter_id, resolved_round = encounter.pk, encounter.round_number
    transaction.on_commit(lambda: _open_next_round(encounter_id, resolved_round), robust=True)


def _open_next_round(encounter_id: int, resolved_round: int) -> None:
    """Open the round after ``resolved_round``, unless something else already has.

    A round that opens with every fighter who can act still busy with a longer technique has
    no choice to wait for, so it resolves at once (``begin_declaration_phase`` asks). That
    ends: each such round is one the technique was declared to last, and only a player's own
    choice starts another.
    """
    from world.standoffs.services.state import begin_round_or_break_standoff  # noqa: PLC0415

    with transaction.atomic():
        encounter = (
            CombatEncounter.objects.select_for_update()
            .filter(pk=encounter_id, status=RoundStatus.BETWEEN_ROUNDS, round_number=resolved_round)
            .first()
        )
        if encounter is None:
            return
        begin_round_or_break_standoff(encounter, initiated_by_pc_side=None)


def reopen_if_stranded(encounter: CombatEncounter) -> None:
    """Open the next round of a fight that goes on by itself and was left between rounds.

    The round opens after a commit, so an error or a restart at that moment would otherwise
    leave the fight's players with no way on.
    """
    if (
        encounter.status == RoundStatus.BETWEEN_ROUNDS
        and encounter.round_number > 0
        and encounter.pace_mode == PaceMode.READY
        and fight_goes_on_by_itself(encounter)
    ):
        _open_next_round(encounter.pk, encounter.round_number)
