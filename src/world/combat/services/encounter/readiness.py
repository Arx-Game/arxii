"""Toggling a participant's ready state and resolving on ready."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING

from django.db import transaction

from core.outgoing import sent_on_commit
from evennia_extensions.cached_property import fill_cold_lists
from world.combat.constants import (
    CombatManeuver,
    OpponentStatus,
    PaceMode,
    ParticipantStatus,
    SustainedKind,
)
from world.combat.models import (
    CombatEncounter,
    CombatOpponent,
    CombatParticipant,
    CombatRoundAction,
    SustainedAction,
)
from world.combat.services.declarations.round_action import object_action_participant_ids
from world.combat.services.encounter.failed_try import (
    FightInMemory,
    declarations_of_the_round,
)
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
    resolution result, or ``None`` when the round didn't resolve. A round that failed is not
    tried again until a declaration or a seat changes.
    """
    from world.combat.services.rounds.resolution import end_fight_if_over  # noqa: PLC0415

    if (
        encounter.pace_mode != PaceMode.READY
        or encounter.status != RoundStatus.DECLARING
        or encounter.is_paused
    ):
        return None
    with transaction.atomic():
        locked = (
            CombatEncounter.objects.select_for_update()
            .filter(
                pk=encounter.pk,
                status=RoundStatus.DECLARING,
                pace_mode=PaceMode.READY,
                is_paused=False,
            )
            .first()
        )
        if locked is None or would_fail_again(encounter):
            return None
        able = _fighters_who_can_act(locked)
        if not able:
            _put_back_if_it_fails(encounter, end_fight_if_over)
            return None
        if not _nobody_left_to_wait_for(locked, able):
            return None
        return resolve_or_put_back(encounter)


def resolve_or_put_back(encounter: CombatEncounter) -> RoundResolutionResult:
    """Resolve the round. Whoever asks for it (the players, the timer, a GM) comes through here.

    A round that fails to resolve leaves nothing behind: the database rolls back, the rows in
    memory are put back (``FightInMemory``), and what it told the room is never sent. The error
    goes on to the caller.
    """
    return _put_back_if_it_fails(encounter, resolve_round)


def _put_back_if_it_fails[T](encounter: CombatEncounter, step: Callable[[CombatEncounter], T]) -> T:
    """Run ``step``. The encounter stays locked until memory is as it was, so nobody who
    waits for the lock meets what a failed try left."""
    with transaction.atomic():
        CombatEncounter.objects.select_for_update().get(pk=encounter.pk)
        before = FightInMemory(encounter)
        try:
            with transaction.atomic(), sent_on_commit():
                return step(encounter)
        except BaseException:
            before.put_back()
            encounter.declarations_that_failed = declarations_of_the_round(encounter)
            raise


def would_fail_again(encounter: CombatEncounter) -> bool:
    """Whether the round already failed with the declarations it has now."""
    if encounter.declarations_that_failed is None:
        return False
    if encounter.declarations_that_failed == declarations_of_the_round(encounter):
        return True
    encounter.declarations_that_failed = None
    return False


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
    round raises is logged (``robust``), its own transaction is rolled back, and the next
    changed declaration tries again. A round refuses in more ways than one: a technique with
    no check is an ``ActionDispatchError``, missing flee rules are a ``FleeConfig.DoesNotExist``.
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


def participants_who_have_chosen(
    encounter: CombatEncounter, participants: list[CombatParticipant]
) -> set[int]:
    """Which of these participants have made their choice for this round.

    A fight that waits for ready counts a ready declaration. Any other pace never asks for
    ready, so there a declaration of any kind counts. A declared object action and a
    commitment from an earlier round count in both. It reads lists the fight keeps, so asking
    again costs no query until somebody declares.
    """
    now = encounter.round_number
    must_be_ready = encounter.pace_mode == PaceMode.READY
    fill_cold_lists(participants, "cached_declared_actions", _declared_actions_of)
    chosen = {
        participant.pk
        for participant in participants
        if any(
            action.round_number == now and (action.is_ready or not must_be_ready)
            for action in participant.cached_declared_actions
        )
    }
    without_a_row = object_action_participant_ids(encounter, now) | {
        row.participant_id
        for row in encounter.cached_sustained_actions
        if row.declared_round < now <= row.resolves_round
    }
    if not must_be_ready:
        # A clash has no round row and no ready flag.
        without_a_row |= {
            row.participant_id
            for row in encounter.cached_clash_declarations
            if row.round_number == now
        }
    return chosen | (without_a_row & {participant.pk for participant in participants})


def _declared_actions_of(participant_ids: list[int]) -> Iterator[tuple[int, CombatRoundAction]]:
    """The rows of ``CombatParticipant.cached_declared_actions``, for several at once."""
    rows = CombatRoundAction.objects.filter(participant_id__in=participant_ids)
    for row in rows.select_related("focused_opponent_target"):
        yield row.participant_id, row


def _nobody_left_to_wait_for(encounter: CombatEncounter, able: list[CombatParticipant]) -> bool:
    """Whether every fighter who has a choice to make this round has made it.

    A fighter who is away has a choice to make and is waited for. These are not:

    - one who is ready: an ``is_ready=True`` ``CombatRoundAction``, or a declared action
      that has no row and is ready when declared (``object_action_participant_ids``);
    - one who cannot act (``able`` lists those who can);
    - one still busy with a technique or ritual declared in an earlier round, who may
      declare nothing until it is done.

    The player whom the opening cast struck is waited for as well, until they join
    (``opponent_yet_to_join``), but not when everybody else flees or holds a ritual together.
    Neither strikes anybody, no compulsion may pick them as a target, a flight is the only way
    out of a fight that they never join, and a ritual has to end before its performer can flee.

    The answer is False while a fighter decides an Audere Majora crossing, which
    ``resolve_round`` refuses to run through.
    """
    from world.magic.audere_majora import (  # noqa: PLC0415
        any_character_mid_audere_majora_crossing,
    )

    able_ids = [fighter.pk for fighter in able]
    settled = participants_who_have_chosen(encounter, able)
    if settled != set(able_ids):
        return False
    if opponent_yet_to_join(encounter) is not None and not _nobody_strikes(encounter, able_ids):
        return False
    seated = CombatParticipant.objects.filter(
        encounter=encounter, status=ParticipantStatus.ACTIVE
    ).select_related("character_sheet")
    return not any_character_mid_audere_majora_crossing(
        fighter.character_sheet for fighter in seated
    )


def _nobody_strikes(encounter: CombatEncounter, able_ids: list[int]) -> bool:
    """Whether every one of these fighters flees this round or holds a ritual together."""
    fleeing = CombatRoundAction.objects.filter(
        participant_id__in=able_ids,
        round_number=encounter.round_number,
        maneuver=CombatManeuver.FLEE,
    )
    in_a_ritual = SustainedAction.objects.filter(
        participant_id__in=able_ids,
        sustained_kind=SustainedKind.RITUAL,
        resolves_round__gte=encounter.round_number,
    )
    harmless = {row.participant_id for rows in (fleeing, in_a_ritual) for row in rows}
    return harmless == set(able_ids)


def opponent_yet_to_join(encounter: CombatEncounter) -> CombatOpponent | None:
    """The opponent for the player character whom the opening cast struck, while unjoined.

    A hostile cast makes its target an opponent and seats only the caster. The target has a
    choice to make as well, and makes it by joining the fight. One who had a seat and fled
    or was removed is out of the fight. Somebody struck by a cast in a fight that was already
    running is not waited for, or one cast would stop everybody else's fight.
    """
    from world.roster.services.activity import is_player_character  # noqa: PLC0415
    from world.vitals.services import can_act  # noqa: PLC0415

    if not encounter.initiated_by_pc_side:
        return None
    struck_first = encounter.opponents.select_related("objectdb").order_by("pk").first()
    if (
        struck_first is None
        or struck_first.status != OpponentStatus.ACTIVE
        or struck_first.objectdb is None
        or struck_first.objectdb_is_ephemeral
    ):
        return None
    sheet = struck_first.objectdb.character_sheet
    if (
        sheet is None
        or encounter.participants.filter(character_sheet=sheet).exists()
        or not is_player_character(sheet)
        or not can_act(sheet)
    ):
        return None
    return struck_first
