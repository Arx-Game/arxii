"""Toggling a participant's ready state and resolving on ready."""

from __future__ import annotations

from django.db import transaction

from world.combat.constants import OpponentStatus, PaceMode, ParticipantStatus
from world.combat.models import (
    CombatEncounter,
    CombatOpponent,
    CombatParticipant,
    CombatRoundAction,
    SustainedAction,
)
from world.combat.services.declarations.round_action import object_action_participant_ids
from world.combat.services.rounds.resolution import resolve_round
from world.combat.types import RoundResolutionResult
from world.scenes.constants import RoundStatus


def toggle_action_ready(action: CombatRoundAction) -> CombatRoundAction:
    """Flip the ready flag on a round action and persist it.

    Extracted from the inline toggle that lived in the web ``ready`` endpoint so
    both the telnet/web shared ``ReadyAction`` and any caller use one code path.
    """
    action.is_ready = not action.is_ready
    action.save(update_fields=["is_ready"])
    return action


def maybe_resolve_on_ready(encounter: CombatEncounter) -> RoundResolutionResult | None:
    """Resolve the round now when nobody is left to wait for (#2120, #5753).

    Only applies in ``PaceMode.READY`` — ``TIMED`` encounters keep resolving via
    the game-clock sweep (``check_and_resolve_timed_encounters``); ``MANUAL``
    encounters resolve only on an explicit GM/force-resolve call. Who is waited for is
    ``_nobody_left_to_wait_for``.

    The encounter is locked and read again first, so of two players who become ready
    together only one resolves the round. Returns the resolution result, or ``None`` when
    the round didn't resolve.
    """
    if encounter.pace_mode != PaceMode.READY or encounter.status != RoundStatus.DECLARING:
        return None
    with transaction.atomic():
        locked = (
            CombatEncounter.objects.select_for_update()
            .filter(pk=encounter.pk, status=RoundStatus.DECLARING, pace_mode=PaceMode.READY)
            .first()
        )
        if locked is None or not _nobody_left_to_wait_for(locked):
            return None
        return resolve_round(encounter)


def _nobody_left_to_wait_for(encounter: CombatEncounter) -> bool:
    """Whether every fighter who has a choice to make this round has made it.

    A fighter who is away has a choice to make and is waited for. These are not:

    - one who is ready: an ``is_ready=True`` ``CombatRoundAction``, or a declared action
      that has no row and is ready when declared (``object_action_participant_ids``);
    - one who cannot act (unconscious or dead);
    - one still busy with a technique or ritual declared in an earlier round, who may
      declare nothing until it is done.

    When no fighter at all can act the answer is False, so the round waits rather than
    resolving over and over. It is False too while a fighter decides an Audere Majora
    crossing, which ``resolve_round`` refuses to run through.
    """
    from world.magic.audere_majora import (  # noqa: PLC0415
        any_character_mid_audere_majora_crossing,
    )
    from world.vitals.services import can_act  # noqa: PLC0415

    seated = list(
        CombatParticipant.objects.filter(
            encounter=encounter, status=ParticipantStatus.ACTIVE
        ).select_related("character_sheet__character")
    )
    able_ids = [fighter.pk for fighter in seated if can_act(fighter.character_sheet)]
    if not able_ids:
        return False
    settled = set(
        CombatRoundAction.objects.filter(
            participant_id__in=able_ids, round_number=encounter.round_number, is_ready=True
        ).values_list("participant_id", flat=True)
    )
    settled |= object_action_participant_ids(able_ids, encounter.round_number)
    settled |= set(
        SustainedAction.objects.filter(
            participant_id__in=able_ids,
            declared_round__lt=encounter.round_number,
            resolves_round__gte=encounter.round_number,
        ).values_list("participant_id", flat=True)
    )
    if settled != set(able_ids) or _a_player_has_no_seat_yet(encounter):
        return False
    return not any_character_mid_audere_majora_crossing(
        fighter.character_sheet for fighter in seated
    )


def _a_player_has_no_seat_yet(encounter: CombatEncounter) -> bool:
    """Whether a player character who can act is attacked here without a seat of their own.

    A hostile cast makes its target an opponent and seats only the caster. The target has a
    choice to make as well, and makes it by joining the fight. One who had a seat and fled
    or was removed is out of the fight.
    """
    from world.roster.services.activity import is_player_character  # noqa: PLC0415
    from world.vitals.services import can_act  # noqa: PLC0415

    seated_sheet_ids = set(encounter.participants.values_list("character_sheet_id", flat=True))
    standing = CombatOpponent.objects.filter(
        encounter=encounter,
        status=OpponentStatus.ACTIVE,
        objectdb__isnull=False,
        objectdb_is_ephemeral=False,
        mirrors_participant__isnull=True,
    ).select_related("objectdb")
    for opponent in standing:
        sheet = opponent.objectdb.character_sheet
        if sheet is None or sheet.pk in seated_sheet_ids:
            continue
        if is_player_character(sheet) and can_act(sheet):
            return True
    return False
