"""Adding, removing, joining and leaving encounter participants."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction

from evennia_extensions.cached_property import fill_cold_lists
from world.combat.constants import (
    EncounterOutcome,
    EncounterType,
    OpponentStatus,
    ParticipantStatus,
)
from world.combat.models import CombatEncounter, CombatOpponent, CombatParticipant
from world.combat.services.declarations.declaration_validation import fight_moment_sentence
from world.combat.services.encounter.completion import complete_encounter
from world.combat.services.encounter.encounter_risk import acknowledge_encounter_risk
from world.combat.services.encounter.engagement import _ensure_combat_engagement
from world.conditions.constants import CompulsionForbidden
from world.magic.exceptions import CasterBeaten, DuelTakesNobodyElse
from world.scenes.constants import RoundStatus

if TYPE_CHECKING:
    from collections.abc import Iterable

    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.covenants.models import CovenantRole

ALREADY_PARTICIPATING_MESSAGE = "Already participating in this encounter."
REMOVED_BY_GM_MESSAGE = "A GM removed you from this fight."
BEATEN_MESSAGE = CasterBeaten.user_message
CLOSED_DUEL_MESSAGE = DuelTakesNobodyElse.user_message
LEAVE_RESISTED_MESSAGE = "You cannot break away."
ALREADY_LEFT_MESSAGE = "You have already left this fight."
NOT_A_LEAVABLE_FIGHT_MESSAGE = "You can only leave an open fight."
NOT_IN_A_FIGHT_TO_LEAVE_MESSAGE = "You are not in a fight that you can leave."
#: What ``look`` puts after the name of a beaten opponent.
FALLEN_MARK = " (fallen)"
_SIDES_OF_A_DUEL = 2


class SeatRefusedError(ValueError):
    """A fighter cannot take a seat. ``user_message`` says why, to a player or a GM."""

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message


def duel_is_closed_to(encounter: CombatEncounter, sheet: CharacterSheet) -> bool:
    """Whether this is a duel that already has both its fighters, and ``sheet`` is neither.

    The two are two seats, or one seat and the foe of a lethal duel (#5753).
    """
    if encounter.encounter_type != EncounterType.DUEL:
        return False
    seated = set(encounter.participants.values_list("character_sheet_id", flat=True))
    foes = set(
        encounter.opponents.filter(mirrors_participant__isnull=True).values_list(
            "objectdb_id", flat=True
        )
    )
    # A sheet has the pk of its character object.
    return sheet.pk not in seated | foes and len(seated) + len(foes) >= _SIDES_OF_A_DUEL


def fighting_seat(sheet: CharacterSheet) -> CombatParticipant | None:
    """The sheet's active seat in an uncompleted encounter, if they are in a fight."""
    return (
        CombatParticipant.objects.filter(
            character_sheet=sheet,
            status=ParticipantStatus.ACTIVE,
            encounter__completed_at__isnull=True,
        )
        .select_related("encounter")
        .order_by("pk")
        .first()
    )


def running_fight_of(sheet: CharacterSheet) -> CombatEncounter | None:
    """The fight the character is in and still up in: from a seat, or as an opponent.

    The newest one, should an older fight have been left open.
    """
    from world.combat.round_context import resolve_combat_round_context  # noqa: PLC0415

    seated = resolve_combat_round_context(sheet)
    if seated is not None:
        return seated.participant.encounter
    faced = (
        CombatOpponent.objects.filter(
            objectdb_id=sheet.pk,
            status=OpponentStatus.ACTIVE,
            encounter__completed_at__isnull=True,
        )
        .select_related("encounter")
        .order_by("-encounter_id")
        .first()
    )
    return faced.encounter if faced is not None else None


def is_beaten(encounter: CombatEncounter, sheet: CharacterSheet) -> bool:
    """Whether the body other players hit in this fight, the character's own row, is beaten.

    A player who fights another has one: a duel's mirror, or the row a hostile cast made. The
    cast makes it before the player has a seat.
    """
    return any(
        body.objectdb_id == sheet.pk and body.status == OpponentStatus.DEFEATED
        for body in encounter.opponents_cached
    )


def fallen_opponents(characters: Iterable[ObjectDB]) -> set[int]:  # noqa: OBJECTDB_PARAM
    """The pks of those among ``characters`` who are beaten opponents in a fight still going on.

    Any character may stand as an opponent, so this takes game objects. A player's own body
    is left out: how a player is doing shows on the character. Every look asks, so the rows
    are kept on the bodies, and those that have none yet are filled in one query.
    """
    bodies = list(characters)
    fill_cold_lists(
        bodies,
        "cached_opponent_rows",
        lambda pks: ((row.objectdb_id, row) for row in open_opponent_rows(pks)),
    )
    return {
        body.pk
        for body in bodies
        for row in body.cached_opponent_rows
        if row.status == OpponentStatus.DEFEATED
        and row.encounter.completed_at is None
        and not stands_for_a_player(row)
    }


def open_opponent_rows(object_ids: Iterable[int]) -> QuerySet[CombatOpponent]:
    """The rows of open fights in which these bodies stand as opponents."""
    return CombatOpponent.objects.filter(
        objectdb_id__in=object_ids, encounter__completed_at__isnull=True
    ).select_related("encounter")


def stands_for_a_player(opponent: CombatOpponent) -> bool:
    """Whether this opponent is a player's own body, which another player may strike."""
    from world.roster.services.activity import is_player_character  # noqa: PLC0415

    if opponent.objectdb is None or opponent.objectdb_is_ephemeral:
        return False
    sheet = opponent.objectdb.character_sheet
    return sheet is not None and is_player_character(sheet)


def take_the_beaten_out(encounter: CombatEncounter) -> None:
    """End the part of each player whose body was beaten this round (#5770).

    A duel ends by its own rules (``resolve_duel_end``).
    """
    if encounter.encounter_type == EncounterType.DUEL:
        return
    for participant in CombatParticipant.objects.filter(
        encounter=encounter, status=ParticipantStatus.ACTIVE
    ):
        if is_beaten(encounter, participant.character_sheet):
            remove_participant(participant)


def _create_participant(
    encounter: CombatEncounter,
    character_sheet: CharacterSheet,
    *,
    covenant_role: CovenantRole | None = None,
    status: str = ParticipantStatus.ACTIVE,
) -> CombatParticipant:
    """Seat a fighter: a CombatParticipant + its engagement, and the fighter recorded as a
    scene participant (combat participation implies SceneParticipation, #1236).

    One row per fighter per encounter. A fighter who fled or left keeps their row, so
    coming back reactivates it rather than inserting a second one (#4794); the row's
    once-per-fight ledgers (insight, vow effects fired) carry over, so leaving and
    rejoining resets nothing.
    """
    if covenant_role is None:
        from world.covenants.services import precedence_role_for_combat  # noqa: PLC0415

        covenant_role = precedence_role_for_combat(character_sheet)
    participant = CombatParticipant.objects.filter(
        encounter=encounter, character_sheet=character_sheet
    ).first()
    if participant is not None and participant.status == ParticipantStatus.ACTIVE:
        raise SeatRefusedError(ALREADY_PARTICIPATING_MESSAGE)
    if duel_is_closed_to(encounter, character_sheet):
        raise SeatRefusedError(CLOSED_DUEL_MESSAGE)
    if is_beaten(encounter, character_sheet):
        raise SeatRefusedError(BEATEN_MESSAGE)
    if participant is None:
        participant = CombatParticipant.objects.create(
            encounter=encounter,
            character_sheet=character_sheet,
            covenant_role=covenant_role,
            status=status,
        )
    else:
        participant.covenant_role = covenant_role
        participant.status = status
        participant.save(update_fields=["covenant_role", "status"])
        struck_body_follows_the_seat(participant)
    _ensure_combat_engagement(participant)

    from world.combat.escalation import check_hated_foe_surges_for_new_participant  # noqa: PLC0415

    check_hated_foe_surges_for_new_participant(participant)

    if encounter.scene_id:
        from world.scenes.interaction_services import ensure_scene_participation  # noqa: PLC0415

        ensure_scene_participation(encounter.scene, character_sheet.character)
    return participant


def add_participant(
    encounter: CombatEncounter,
    character_sheet: CharacterSheet,
    *,
    covenant_role: CovenantRole | None = None,
) -> CombatParticipant:
    """Create a CombatParticipant linking a PC to an encounter.

    When no role is supplied, default to the character's combat-precedence role
    (Battle wins over Durance — Slice E).
    """
    return _create_participant(encounter, character_sheet, covenant_role=covenant_role)


def struck_body_follows_the_seat(participant: CombatParticipant) -> None:
    """A hostile cast made its target an opponent. One who leaves their seat leaves as that
    too, and one who comes back can be struck again (#5753).

    A duelist's body (``mirrors_participant``) stays: ``resolve_duel_end`` reads the flight.
    """
    leaves = participant.status != ParticipantStatus.ACTIVE
    for body in CombatOpponent.objects.filter(
        encounter=participant.encounter,
        objectdb=participant.character_sheet.character,
        mirrors_participant__isnull=True,
        status=OpponentStatus.ACTIVE if leaves else OpponentStatus.FLED,
    ):
        body.status = OpponentStatus.FLED if leaves else OpponentStatus.ACTIVE
        body.save(update_fields=["status"])


def remove_participant(participant: CombatParticipant, *, by_gm: bool = False) -> None:
    """Remove a participant: status write + combat engagement teardown (#872).

    ``by_gm`` marks a GM's removal, which a self-join will not undo (#4794); a
    participant who leaves on their own may come back.
    """
    from world.mechanics.constants import EngagementType  # noqa: PLC0415
    from world.mechanics.services import end_engagement  # noqa: PLC0415

    participant.status = ParticipantStatus.REMOVED_BY_GM if by_gm else ParticipantStatus.REMOVED
    participant.save(update_fields=["status"])
    struck_body_follows_the_seat(participant)
    end_engagement(
        participant.character_sheet.character,
        EngagementType.COMBAT,
        source=participant.encounter,
    )
    from world.vitals.services import settle_wake_into_clock  # noqa: PLC0415

    settle_wake_into_clock(participant.character_sheet)
    from world.combat.services.encounter.pause import go_on_if_everyone_is_back  # noqa: PLC0415

    go_on_if_everyone_is_back(participant.encounter)
    # They may have been the last one the round waited for (#5753).
    from world.combat.services.encounter.readiness import ask_on_commit  # noqa: PLC0415

    ask_on_commit(participant.encounter)


def refuse_join(encounter: CombatEncounter, character_sheet: CharacterSheet) -> None:
    """Raise ``ValueError`` when ``join_encounter`` would refuse this PC, writing nothing."""
    allowed = {RoundStatus.DECLARING, RoundStatus.BETWEEN_ROUNDS}
    if encounter.status not in allowed:
        msg = "Can only join during declaration or between rounds."
        raise ValueError(msg)

    # Query instead of cache — write path needs fresh data to prevent races.
    # The unique constraint is the real safety net.
    status = (
        CombatParticipant.objects.filter(encounter=encounter, character_sheet=character_sheet)
        .values_list("status", flat=True)
        .first()
    )
    if status == ParticipantStatus.ACTIVE:
        raise ValueError(ALREADY_PARTICIPATING_MESSAGE)
    if status == ParticipantStatus.REMOVED_BY_GM:
        raise ValueError(REMOVED_BY_GM_MESSAGE)
    if duel_is_closed_to(encounter, character_sheet):
        raise ValueError(CLOSED_DUEL_MESSAGE)
    if is_beaten(encounter, character_sheet):
        raise ValueError(BEATEN_MESSAGE)


def may_join_after_attack(encounter: CombatEncounter, character_sheet: CharacterSheet) -> bool:
    """Whether a cast struck this PC in the fight, and they may still take a seat in it.

    The cast makes its target an opponent and seats only the caster. One who had a seat and
    left it is an opponent no longer (``struck_body_follows_the_seat``); a duelist's own body
    (``mirrors_participant``) is no sign of an attack.
    """
    if not any(
        body.objectdb_id == character_sheet.pk
        and body.mirrors_participant_id is None
        and body.status == OpponentStatus.ACTIVE
        for body in encounter.opponents_cached
    ):
        return False
    try:
        refuse_join(encounter, character_sheet)
    except ValueError:
        return False
    return True


def join_encounter(
    encounter: CombatEncounter,
    character_sheet: CharacterSheet,
    *,
    covenant_role: CovenantRole | None = None,
) -> CombatParticipant:
    """Allow a PC to join an active combat encounter.

    Can join during DECLARING or BETWEEN_ROUNDS status. A fighter who fled or left
    comes back on their existing row (#4794); one a GM removed does not.
    Raises ValueError if already participating, removed by a GM, or the encounter
    is not taking joiners.
    """
    refuse_join(encounter, character_sheet)
    participant = _create_participant(
        encounter, character_sheet, covenant_role=covenant_role, status=ParticipantStatus.ACTIVE
    )
    acknowledge_encounter_risk(encounter, character_sheet)
    return participant


def leave_encounter(participant: CombatParticipant) -> None:
    """Allow a participant to voluntarily leave an Open Encounter between rounds.

    Unlike flee (a check-gated exit), this needs no check of its own. A compelled player
    character rolls the compulsion's resist check first (#4802): leaving an encounter is
    combat by definition. A failed roll raises with the roll line and the character stays.
    The legality check before the roll and the locked re-check inside the leave are
    separate reads: a round that locks between them wastes the roll, and the locked
    check then refuses the leave with its own message.
    If the departing participant is the last active participant, the encounter completes
    as ABANDONED.

    Raises ValueError when:
    - the encounter is not in BETWEEN_ROUNDS status,
    - the encounter type is not OPEN_ENCOUNTER,
    - the participant is not ACTIVE, or
    - the participant is compelled and fails the resist roll, or already failed it this
      round (one try a round; the message says to try again next round).
    """
    from world.combat.compulsion import resist_compulsion_now  # noqa: PLC0415

    # The roll runs before (and outside) the leave transaction: a failed roll raises, and
    # the raise must not roll back the band's control change or the roll's own writes.
    # A leave that would be refused anyway rolls nothing.
    if _can_leave_now(participant):
        attempt = resist_compulsion_now(
            participant.character_sheet.character, CompulsionForbidden.LEAVE
        )
        if not attempt.allowed:
            msg = attempt.line if attempt.waiting else f"{attempt.line} {LEAVE_RESISTED_MESSAGE}"
            raise ValueError(msg)
    _leave_encounter(participant)


def _already_gone_sentence(status: str) -> str:
    """What someone whose seat is no longer active reads on leaving again (#5848)."""
    if status == ParticipantStatus.REMOVED_BY_GM:
        return REMOVED_BY_GM_MESSAGE
    return ALREADY_LEFT_MESSAGE


def leave_refusal(character_sheet: CharacterSheet) -> str:
    """Why this character has no seat to leave from right now (#5848).

    Reads the newest unfinished fight they are still in, then one here that they are out
    of. An active seat means the fight's kind or its moment is wrong; any other means they
    have gone already. A fight left in another room is not the one they are leaving.
    """
    seats = list(
        CombatParticipant.objects.filter(character_sheet=character_sheet)
        .exclude(encounter__status=RoundStatus.COMPLETED)
        .select_related("encounter")
        .order_by("-encounter__created_at")
    )
    for seat in seats:
        if seat.status == ParticipantStatus.ACTIVE:
            if seat.encounter.encounter_type != EncounterType.OPEN_ENCOUNTER:
                return NOT_A_LEAVABLE_FIGHT_MESSAGE
            return fight_moment_sentence(seat.encounter.status)
    here = character_sheet.character.location
    for seat in seats:
        if seat.encounter.room is None or seat.encounter.room == here:
            return _already_gone_sentence(seat.status)
    return NOT_IN_A_FIGHT_TO_LEAVE_MESSAGE


def _can_leave_now(participant: CombatParticipant) -> bool:
    """Whether the encounter and the participant allow a leave right now (a plain read)."""
    return (
        CombatEncounter.objects.filter(
            pk=participant.encounter_id,
            status=RoundStatus.BETWEEN_ROUNDS,
            encounter_type=EncounterType.OPEN_ENCOUNTER,
        ).exists()
        and CombatParticipant.objects.filter(
            pk=participant.pk, status=ParticipantStatus.ACTIVE
        ).exists()
    )


@transaction.atomic
def _leave_encounter(participant: CombatParticipant) -> None:
    """The validated leave itself: lock, check, remove, complete when nobody is left."""
    enc = CombatEncounter.objects.select_for_update().get(pk=participant.encounter_id)
    if enc.status != RoundStatus.BETWEEN_ROUNDS:
        msg = fight_moment_sentence(enc.status)
        raise ValueError(msg)
    if enc.encounter_type != EncounterType.OPEN_ENCOUNTER:
        raise ValueError(NOT_A_LEAVABLE_FIGHT_MESSAGE)
    # Re-read participant under the same transaction lock to avoid stale status reads.
    participant = CombatParticipant.objects.select_for_update().get(pk=participant.pk)
    if participant.status != ParticipantStatus.ACTIVE:
        raise ValueError(_already_gone_sentence(participant.status))

    remove_participant(participant)

    any_active = CombatParticipant.objects.filter(
        encounter=enc,
        status=ParticipantStatus.ACTIVE,
    ).exists()
    if not any_active:
        complete_encounter(enc, outcome=EncounterOutcome.ABANDONED)
