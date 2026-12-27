"""Opening the declaration phase."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from world.combat.constants import EncounterType, OpponentStatus, PaceMode, ParticipantStatus
from world.combat.models import CombatEncounter, CombatOpponent, CombatParticipant
from world.combat.services.declarations.declaration_validation import (
    RoundStepRefusedError,
    fight_moment_sentence,
)
from world.combat.services.encounter.bonds import _dissolve_graduated_bonds
from world.combat.services.encounter.engagement import _ensure_combat_engagement
from world.combat.services.encounter.going_on import fight_goes_on_by_itself
from world.combat.services.encounter.pulls import expire_pulls_for_round
from world.combat.services.encounter.state_ping import notify_encounter_changed_on_commit
from world.scenes.constants import RoundStatus

if TYPE_CHECKING:
    from core.identity_map import CacheGuard

FIGHT_BEGINS = "The fight begins. Type 'combat' to see what you can do."
STRUCK_AS_IT_BEGINS = "The fight begins. Type 'combat join' to take part."


def begin_declaration_phase(
    encounter: CombatEncounter, *, opened_by_a_person: bool = False
) -> None:
    """Advance round_number by 1 and set status to DECLARING.

    Uses select_for_update to prevent concurrent calls.
    Raises RoundStepRefusedError (a ValueError) if the round cannot be opened.

    Every round of every fight opens here, so each has a number and a start time. The first
    round of a fight that goes on by itself (``fight_goes_on_by_itself``) puts it on Ready
    pace in place of the default, Timed; Manual, and any pace set after that, is kept. A
    person who pressed Begin Round (``opened_by_a_person``) runs the fight, so the pace they
    chose is kept, Timed as well.
    A round on Ready pace may open with nobody to wait for: everybody is busy with a longer
    technique, or fell as it opened. That is asked once the opening has committed.

    The round opening runs in one transaction. If it raises, the database rolls back and the
    guard puts back only the identity-mapped rows it was told to keep: the encounter, its
    participants, their sheets and engagements (intensity and control from the escalation
    tick and the emotional-condition feed); engagements and surge records the opening
    created are evicted (#4739). It does not restore the rows the other opening steps change
    (vitals and condition instances from the tick, the scene clock, dissolved bonds, expired
    pulls' max health), and a caller's outer atomic that rolls back after this returns is
    not covered.
    """
    from core.identity_map import CacheGuard  # noqa: PLC0415
    from world.combat.models import DramaticSurgeRecord  # noqa: PLC0415
    from world.mechanics.engagement import CharacterEngagement  # noqa: PLC0415

    guard = CacheGuard()
    guard.watch_created(CharacterEngagement, DramaticSurgeRecord)
    try:
        with transaction.atomic():
            _open_round(encounter, guard, opened_by_a_person=opened_by_a_person)
            notify_encounter_changed_on_commit(encounter)
            _tell_fighters_on_commit(encounter)
            _ask_when_open(encounter)
    except BaseException:
        guard.restore()
        raise


def _tell_fighters_on_commit(encounter: CombatEncounter) -> None:
    """Tell each fighter's telnet client that the round has opened. A browser shows it.

    A player whom a cast struck is in the fight as an opponent and has yet to join it.
    """
    from world.combat.services.encounter.participant import stands_for_a_player  # noqa: PLC0415
    from world.scenes.interaction_services import send_text_to_non_web  # noqa: PLC0415

    round_number = encounter.round_number

    def tell() -> None:
        # ``participants_cached`` lists the active alone. Somebody who left has a seat too.
        seats = CombatParticipant.objects.filter(encounter=encounter).select_related(
            "character_sheet__character"
        )
        lines = {
            seat.character_sheet.character: FIGHT_BEGINS
            for seat in seats
            if seat.status == ParticipantStatus.ACTIVE
        }
        had_a_seat = {seat.character_sheet_id for seat in seats}
        for body in encounter.opponents_cached:
            if (
                body.status == OpponentStatus.ACTIVE
                and body.objectdb_id not in had_a_seat
                and stands_for_a_player(body)
            ):
                lines[body.objectdb] = STRUCK_AS_IT_BEGINS
        for character, line in lines.items():
            send_text_to_non_web(
                character, line if round_number == 1 else f"Round {round_number} begins."
            )

    transaction.on_commit(tell)


def _ask_when_open(encounter: CombatEncounter) -> None:
    from world.combat.services.encounter.readiness import ask_on_commit  # noqa: PLC0415

    ask_on_commit(encounter)


def _refill_barrier_pools(targets: list) -> None:
    """A barrier's pool refills by its share each round (#5424)."""
    from world.magic.services.effect_handlers import refill_barrier_pools  # noqa: PLC0415

    refill_barrier_pools(targets)


def _open_round(  # noqa: PLR0915 - one ordered round opening
    encounter: CombatEncounter, guard: CacheGuard, *, opened_by_a_person: bool
) -> None:
    """The round opening itself; ``guard`` keeps each cached row before it changes."""
    from world.mechanics.engagement import CharacterEngagement  # noqa: PLC0415
    from world.standoffs.services.state import is_in_standoff  # noqa: PLC0415

    enc = CombatEncounter.objects.select_for_update().get(pk=encounter.pk)
    guard.keep(enc, encounter)
    if is_in_standoff(enc):
        msg = "The standoff has not broken yet."
        raise RoundStepRefusedError(msg)
    if enc.status != RoundStatus.BETWEEN_ROUNDS:
        msg = fight_moment_sentence(enc.status)
        raise RoundStepRefusedError(msg)

    has_opponents = CombatOpponent.objects.filter(
        encounter=enc,
        status=OpponentStatus.ACTIVE,
    ).exists()
    if not has_opponents:
        msg = "Cannot begin declaration phase: no active opponents in encounter."
        raise RoundStepRefusedError(msg)

    # Belt-and-suspenders: reject a lethal PvP duel before declaration advances.
    if enc.encounter_type == EncounterType.DUEL:
        from world.combat.duels import assert_duel_lethality_valid  # noqa: PLC0415

        assert_duel_lethality_valid(enc)

    if (
        enc.round_number == 0
        and enc.pace_mode == PaceMode.TIMED
        and not opened_by_a_person
        and fight_goes_on_by_itself(enc)
    ):
        enc.pace_mode = PaceMode.READY
    enc.round_number += 1
    enc.status = RoundStatus.DECLARING
    enc.round_started_at = timezone.now()
    enc.save(update_fields=["pace_mode", "round_number", "status", "round_started_at"])

    # #3567: a new round burns one tick of the running beat's scene clock. The
    # selector resolves the beat; a scene with no running beat or no open clock
    # is a no-op. The fill's completion is scheduled on_commit by the service.
    from world.scenes.clock_services import tick_scene_clock  # noqa: PLC0415

    tick_scene_clock(enc.scene)

    # Reaction economy (#2639): every participant's reaction budget refills
    # each round. A raw queryset .update() would bypass the SharedMemoryModel
    # identity map — any already-cached CombatParticipant instance (e.g. one
    # a caller is still holding) would keep reading its stale pre-reset value
    # forever, since refresh_from_db() on an idmapper model returns the SAME
    # cached instance rather than re-hydrating it from the row. Mutate the
    # identity-mapped instances directly, then persist with one bulk_update
    # query — correct in-memory state AND a single query, not a per-
    # participant save() loop.
    reset_participants = list(
        CombatParticipant.objects.filter(encounter=enc).select_related("character_sheet")
    )
    guard.keep(*reset_participants)
    # A sheet caches its engagement (a reverse one-to-one) once one is begun here, and the
    # escalation tick and the condition feed change these engagements in memory.
    guard.keep(*(participant.character_sheet for participant in reset_participants))
    guard.keep(
        *CharacterEngagement.objects.filter(
            character_id__in=[participant.character_sheet_id for participant in reset_participants]
        )
    )
    for reset_participant in reset_participants:
        reset_participant.reactions_used = 0
        reset_participant.dodges_used = 0
        reset_participant.hops_used = 0
        # The magic-in-defense switch is held across the fight (#5424): ``dodge_enabled`` is left
        # as she set it. Where she lands is per round (#4676): dodge again, in place, until set.
        reset_participant.dodge_landing = None
    if reset_participants:
        CombatParticipant.objects.bulk_update_with_reason(
            reset_participants,
            ["reactions_used", "dodges_used", "hops_used", "dodge_landing"],
            reason="issue #3817: intentional bulk write",
        )

    # --- Round-start per-participant upkeep: DoT tick + engagement ensure ---
    from world.vitals.services import (  # noqa: PLC0415
        count_wakes_of_the_opening,
        tick_round_for_targets,
    )

    active_participants_start = CombatParticipant.objects.filter(
        encounter=enc,
        status=ParticipantStatus.ACTIVE,
    ).select_related("character_sheet__character")
    active_opponents_start = CombatOpponent.objects.filter(
        encounter=enc,
        status=OpponentStatus.ACTIVE,
    ).select_related("objectdb")
    start_targets = [p.character_sheet.character for p in active_participants_start]
    start_targets += [opp.objectdb for opp in active_opponents_start if opp.objectdb is not None]
    tick_round_for_targets(start_targets, timing="start")
    count_wakes_of_the_opening(enc, start_targets)
    _refill_barrier_pools(start_targets)

    for p in active_participants_start:
        # Permanent idempotency safety net: any participant that reached this
        # point without a combat engagement (however they were created) gets
        # one ensured here so all downstream engagement-dependent paths are safe.
        _ensure_combat_engagement(p)

    # --- Escalation tick (#872): opted-in encounters build pressure each round ---
    from world.combat.escalation import (  # noqa: PLC0415
        apply_escalation_tick,
        install_escalation_room_triggers,
    )

    if enc.escalation_curve is not None:
        install_escalation_room_triggers(enc)
        apply_escalation_tick(enc)
        # Emotional conditions feed intensity (#4739): one surge per player character per
        # round, the sum of their conditions' current-stage intensity_per_round.
        from world.combat.condition_surges import (  # noqa: PLC0415
            apply_condition_intensity_surges,
        )

        apply_condition_intensity_surges(enc)

    # --- Mentor's Vow (#1165): persist graduated bond dissolution at round start ---
    # Bonds that have graduated (adjusted party leveled into band) are dissolved
    # here so future reads via effective_combat_level skip them cleanly.
    _dissolve_graduated_bonds(enc)

    # Spec A §3.8 + §7.4 lines 2031–2039: expire pulls for the previous
    # round *after* round_number has advanced so the < comparison catches
    # the old rows. recompute_max_health_with_threads runs per affected
    # participant inside expire_pulls_for_round (clamp-not-injure).
    _expire_pulls_and_ask(enc)
    # Refresh the caller's instance so it reflects the new state.
    encounter.refresh_from_db()


def _expire_pulls_and_ask(enc: CombatEncounter) -> None:
    """Expire last round's pulls, then ask each player in Soulfray whether her dodges keep
    casting into it (#5066 decision 13)."""
    from world.combat.services.dodge_check_in import (  # noqa: PLC0415
        announce_soulfray_check_ins,
    )

    expire_pulls_for_round(enc)
    announce_soulfray_check_ins(enc)
