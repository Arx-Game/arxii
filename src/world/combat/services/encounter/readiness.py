"""Toggling a participant's ready state and resolving on ready."""

from __future__ import annotations

from typing import TYPE_CHECKING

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

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet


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
    together only one resolves the round. When no fighter can act any more, the fight ends if
    that ends it (``end_fight_if_over``), and the round waits otherwise. Returns the
    resolution result, or ``None`` when the round didn't resolve.
    """
    from core.identity_map import CacheGuard  # noqa: PLC0415
    from world.combat.services.rounds.resolution import end_fight_if_over  # noqa: PLC0415

    if encounter.pace_mode != PaceMode.READY or encounter.status != RoundStatus.DECLARING:
        return None
    guard = CacheGuard()
    guard.keep(encounter)
    try:
        with transaction.atomic():
            locked = (
                CombatEncounter.objects.select_for_update()
                .filter(pk=encounter.pk, status=RoundStatus.DECLARING, pace_mode=PaceMode.READY)
                .first()
            )
            if locked is None:
                return None
            able = _fighters_who_can_act(locked)
            if not able:
                end_fight_if_over(locked)
                return None
            if not _nobody_left_to_wait_for(locked, able):
                return None
            return resolve_round(encounter)
    except BaseException:
        # A round that failed to resolve is still open in the database; the cached row must
        # not go on saying that it is resolving, or no later try would be made.
        guard.restore()
        raise


def ask_on_commit(encounter: CombatEncounter) -> None:
    """Ask whether the round can resolve once the current transaction commits (#5753).

    For what changes who is waited for without being a fighter's own dispatched action: a
    round that opens, a fighter or an opponent a GM removes, a ritual performed on the web. A
    failure is logged; what was committed stands.
    """
    transaction.on_commit(lambda: maybe_resolve_on_ready(encounter), robust=True)


def ask_after_a_choice(sheet: CharacterSheet) -> None:
    """Take this character's fight on, if what they just did leaves nobody to wait for.

    Also opens the next round of a fight that goes on by itself, should its opening have
    failed or been cut off by a restart.

    It runs once the choice has committed, which outside a transaction is at once. The choice
    stands by then, so no fault of the round is reported as a failure of it: whatever the
    round raises is logged (``robust``), its own transaction is rolled back, and the fighters'
    next action tries again. A round refuses in more ways than one: a technique with no check
    is an ``ActionDispatchError``, missing flee rules are a ``FleeConfig.DoesNotExist``.
    """
    from world.combat.round_context import resolve_combat_round_context  # noqa: PLC0415

    fighting = resolve_combat_round_context(sheet)
    if fighting is None:
        return
    encounter = fighting.participant.encounter
    transaction.on_commit(lambda: _take_the_fight_on(encounter), robust=True)


def _take_the_fight_on(encounter: CombatEncounter) -> None:
    from world.combat.services.encounter.going_on import reopen_if_stranded  # noqa: PLC0415

    reopen_if_stranded(encounter)
    maybe_resolve_on_ready(encounter)


def _fighters_who_can_act(encounter: CombatEncounter) -> list[CombatParticipant]:
    """The seated fighters who are neither unconscious nor dead."""
    from world.vitals.services import can_act  # noqa: PLC0415

    seated = CombatParticipant.objects.filter(
        encounter=encounter, status=ParticipantStatus.ACTIVE
    ).select_related("character_sheet__character")
    return [fighter for fighter in seated if can_act(fighter.character_sheet)]


def _nobody_left_to_wait_for(encounter: CombatEncounter, able: list[CombatParticipant]) -> bool:
    """Whether every fighter who has a choice to make this round has made it.

    A fighter who is away has a choice to make and is waited for. These are not:

    - one who is ready: an ``is_ready=True`` ``CombatRoundAction``, or a declared action
      that has no row and is ready when declared (``object_action_participant_ids``);
    - one who cannot act (``able`` lists those who can);
    - one still busy with a technique or ritual declared in an earlier round, who may
      declare nothing until it is done.

    The answer is False while a fighter decides an Audere Majora crossing, which
    ``resolve_round`` refuses to run through.
    """
    from world.magic.audere_majora import (  # noqa: PLC0415
        any_character_mid_audere_majora_crossing,
    )

    able_ids = [fighter.pk for fighter in able]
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
    seated = CombatParticipant.objects.filter(
        encounter=encounter, status=ParticipantStatus.ACTIVE
    ).select_related("character_sheet")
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
