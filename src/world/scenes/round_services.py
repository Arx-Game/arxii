"""Lifecycle services for non-combat scene rounds."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING

from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from evennia_extensions.models import RoomProfile
from server.reactor_timers import delay
from world.roster.services.activity import is_story_npc
from world.scenes.constants import (
    ACTIVE_SCENE_ROUND_STATUSES,
    RoundStatus,
    SceneRoundMode,
    SceneRoundParticipantStatus,
    SceneRoundStartReason,
)
from world.scenes.models import (
    PendingSuddenHarm,
    Scene,
    SceneActionDeclaration,
    SceneRound,
    SceneRoundParticipant,
)
from world.scenes.types import EmptySceneWait
from world.vitals.services import tick_round_for_targets

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.checks.types import CheckResult
    from world.mechanics.models import ChallengeApproach, ChallengeInstance
    from world.mechanics.types import AvailableAction, ChallengeResolutionResult

logger = logging.getLogger(__name__)


def _validate_reactive_declaration(
    participant: SceneRoundParticipant,
    ally: SceneRoundParticipant,
    *,
    label: str,
    self_target_message: str,
) -> None:
    """Shared guard chain for declare_succor_scene/declare_interpose_scene.

    Raises ``ValueError`` with an action-specific message on the first violated
    precondition: cross-round mismatch, self-targeting, an inactive caller, or an
    inactive ally — in that order. ``label`` (``"Succor"``/``"Interpose"``) names the
    maneuver in the target-related messages; ``self_target_message`` carries the
    "Cannot X yourself"/"Cannot X for yourself" wording, which differs between the
    two callers (kept as a caller-supplied string rather than derived from ``label``).
    """
    if participant.scene_round_id != ally.scene_round_id:
        msg = f"{label} target must be in the same scene round."
        raise ValueError(msg)
    if ally.pk == participant.pk:
        raise ValueError(self_target_message)
    if participant.status != SceneRoundParticipantStatus.ACTIVE:
        msg = f"Cannot {label.lower()}: you are not an active participant in this round."
        raise ValueError(msg)
    if ally.status != SceneRoundParticipantStatus.ACTIVE:
        msg = f"{label} target must be an active participant in this round."
        raise ValueError(msg)


def declare_succor_scene(
    participant: SceneRoundParticipant,
    ally: SceneRoundParticipant,
) -> SceneActionDeclaration:
    """Declare Succor for a scene round — the non-combat sibling of declare_succor (#1744).

    Always names a specific ally (see world.combat.services.declare_succor's
    docstring for why). Writable during an open STRICT declaration window only.
    """
    _validate_reactive_declaration(
        participant, ally, label="Succor", self_target_message="Cannot succor yourself."
    )

    scene_round = participant.scene_round
    declaration, _ = SceneActionDeclaration.objects.update_or_create(
        scene_round=scene_round,
        round_number=scene_round.round_number,
        participant=participant,
        is_immediate=False,
        defaults={
            "succor_target": ally,
            "succor_resolution": None,
            "is_pass": False,
            "challenge_instance": None,
            "challenge_approach": None,
        },
    )
    return declaration


def declare_interpose_scene(
    participant: SceneRoundParticipant,
    ally: SceneRoundParticipant,
) -> SceneActionDeclaration:
    """Declare Interpose for a scene round — the non-combat sibling of declare_interpose (#1316).

    Named-ally only (mirrors declare_succor_scene's #1744 narrowing — see that function's
    docstring rationale). Writable during an open STRICT declaration window only.
    """
    _validate_reactive_declaration(
        participant,
        ally,
        label="Interpose",
        self_target_message="Cannot interpose for yourself.",
    )

    scene_round = participant.scene_round
    declaration, _ = SceneActionDeclaration.objects.update_or_create(
        scene_round=scene_round,
        round_number=scene_round.round_number,
        participant=participant,
        is_immediate=False,
        defaults={
            "interpose_target": ally,
            "is_pass": False,
            "challenge_instance": None,
            "challenge_approach": None,
        },
    )
    return declaration


class RoundModeError(ValueError):
    """Raised when set_scene_round_mode cannot apply the requested change."""


def set_scene_round_mode(
    scene_round: SceneRound,
    *,
    mode: str | None = None,
    advance_quorum_pct: int | None = None,
    max_actions_per_round: int | None = None,
    per_target_repeat_lock: bool | None = None,
) -> SceneRound:
    """Apply mode and/or knob changes to *scene_round* in-place.

    **Out-of-STRICT guard** (raises :class:`RoundModeError`): switching *away* from
    STRICT while a pending non-immediate declaration exists would orphan those
    declarations; the caller must force-resolve first.

    Only the supplied (non-None) fields are written; ``save(update_fields=...)``
    touches nothing else.
    """
    from world.scenes.models import SceneActionDeclaration  # noqa: PLC0415

    # Guard — switching away from STRICT with pending deferred declarations. Only the
    # current round's count: a Succor or Interpose declaration from an earlier round
    # stays on the row by design (``_resolve_scene_declarations`` leaves them for the
    # end-of-round readers), and until #3657's journey asked, those leftovers kept the
    # guard raised after every force-resolve, so a round that had seen one such
    # declaration could never leave STRICT again.
    leaving_strict = (
        scene_round.mode == SceneRoundMode.STRICT
        and mode is not None
        and mode != SceneRoundMode.STRICT
    )
    if (
        leaving_strict
        and SceneActionDeclaration.objects.filter(
            scene_round=scene_round,
            round_number=scene_round.round_number,
            is_immediate=False,
        ).exists()
    ):
        msg = "Resolve the current declarations first (force-resolve), then change the mode."
        raise RoundModeError(msg)

    update_fields: list[str] = []
    if mode is not None:
        scene_round.mode = mode
        update_fields.append("mode")
    if advance_quorum_pct is not None:
        scene_round.advance_quorum_pct = advance_quorum_pct
        update_fields.append("advance_quorum_pct")
    if max_actions_per_round is not None:
        scene_round.max_actions_per_round = max_actions_per_round
        update_fields.append("max_actions_per_round")
    if per_target_repeat_lock is not None:
        scene_round.per_target_repeat_lock = per_target_repeat_lock
        update_fields.append("per_target_repeat_lock")

    if update_fields:
        scene_round.save(update_fields=update_fields)

    # A knob change can make an in-flight DECLARING STRICT round newly complete (e.g. a GM
    # lowering advance_quorum_pct below the count of current declarers). Re-check
    # completion so the change takes effect immediately rather than waiting for the next
    # declaration (#1480). Safe no-op otherwise: maybe_resolve_scene_round guards on
    # status==DECLARING and scene_round_is_complete. OPEN/POSE_ORDER rounds are unaffected
    # (they tick immediately via _tick_scene_round_if_active, not via completion).
    if scene_round.mode == SceneRoundMode.STRICT and scene_round.status == RoundStatus.DECLARING:
        maybe_resolve_scene_round(scene_round)

    return scene_round


def active_round_for_room(room: ObjectDB) -> SceneRound | None:
    """Return the active (non-completed) SceneRound for a room, or None.

    One active round per room (the ``one_active_scene_round_per_room`` constraint),
    so ``.first()`` is unambiguous.
    """
    # RoomProfile shares ObjectDB's pk (#2608) — look up by id, no profile fetch.
    return SceneRound.objects.filter(
        room_id=room.pk, status__in=ACTIVE_SCENE_ROUND_STATUSES
    ).first()


def actions_this_round(scene_round: SceneRound, participant: SceneRoundParticipant) -> int:
    """Return the number of action declarations for a participant in the current round.

    A Rally record (``is_rally``) is not one: a Rally takes its own social slot (#3771).
    """
    return scene_round.action_declarations.filter(
        round_number=scene_round.round_number, participant=participant, is_rally=False
    ).count()


def distinct_actors_this_round(scene_round: SceneRound) -> int:
    """Return the number of distinct participants with declarations in the current round.

    A Rally record (``is_rally``) does not count as having acted (#3771).
    """
    return (
        scene_round.action_declarations.filter(
            round_number=scene_round.round_number, is_rally=False
        )
        .values("participant_id")
        .distinct()
        .count()
    )


@transaction.atomic
def record_pose_order_action(
    scene_round: SceneRound,
    participant: SceneRoundParticipant,
    target_persona: object = None,
) -> None:
    """Record an immediate (POSE_ORDER) action for a participant in the current round."""
    from world.scenes.models import SceneActionDeclaration  # noqa: PLC0415

    SceneActionDeclaration.objects.create(
        scene_round=scene_round,
        round_number=scene_round.round_number,
        participant=participant,
        target_persona=target_persona,
        is_immediate=True,
        is_pass=False,
    )


@transaction.atomic
def advance_pose_order_round_if_quorum(scene_round: SceneRound) -> SceneRound:
    """Advance round_number if distinct actors >= quorum. Pose-order rounds stay DECLARING."""
    import math  # noqa: PLC0415

    rnd = SceneRound.objects.select_for_update().get(pk=scene_round.pk)
    active = rnd.participants.filter(status=SceneRoundParticipantStatus.ACTIVE).count()
    if active == 0:
        return scene_round
    needed = math.ceil(rnd.advance_quorum_pct / 100 * active)
    if distinct_actors_this_round(rnd) >= needed:
        rnd.round_number += 1
        rnd.round_started_at = timezone.now()
        rnd.save(update_fields=["round_number", "round_started_at"])
        scene_round.refresh_from_db()
    return scene_round


@transaction.atomic
def start_scene_round(scene_round: SceneRound) -> SceneRound:
    """Advance a BETWEEN_ROUNDS round into DECLARING (round_number += 1)."""
    rnd = SceneRound.objects.select_for_update().get(pk=scene_round.pk)
    if rnd.status != RoundStatus.BETWEEN_ROUNDS:
        msg = f"Cannot start scene round: status is {rnd.status}, expected between_rounds."
        raise ValueError(msg)
    rnd.round_number += 1
    rnd.status = RoundStatus.DECLARING
    rnd.round_started_at = timezone.now()
    rnd.save(update_fields=["round_number", "status", "round_started_at"])
    scene_round.refresh_from_db()
    return scene_round


def _acted_participant_ids(
    scene_round: SceneRound, acted_by: CharacterSheet | None = None
) -> set[int]:
    """Participant pks with a declaration of any kind this round, plus ``acted_by``'s."""
    acted = set(
        scene_round.action_declarations.filter(round_number=scene_round.round_number).values_list(
            "participant_id", flat=True
        )
    )
    if acted_by is not None:
        acted.update(
            scene_round.participants.filter(character_sheet=acted_by).values_list("pk", flat=True)
        )
    return acted


def idle_character_ids(
    scene_round: SceneRound, acted_by: CharacterSheet | None = None
) -> frozenset[int]:
    """Character ids of participants who could act and have taken no action this round.

    A fall that lands on one of them stops at 1 health (#5664). An OPEN round records no
    actions, so there everyone conscious but ``acted_by`` counts as having taken none.
    """
    from world.vitals.services import can_act  # noqa: PLC0415

    acted = _acted_participant_ids(scene_round, acted_by)
    return frozenset(
        p.character_sheet.character_id
        for p in scene_round.participants.filter(
            status=SceneRoundParticipantStatus.ACTIVE
        ).select_related("character_sheet")
        if p.pk not in acted and can_act(p.character_sheet)
    )


def _sort_open_tick_targets(
    rnd: SceneRound, acted: set[int], plummeting_ids: set[int]
) -> tuple[list[ObjectDB], list[ObjectDB], set[int]]:
    """Sort ACTIVE participants into tick targets, fall-only targets, and peril-held ids."""
    from world.vitals.peril_resolution import (  # noqa: PLC0415
        acute_peril_instances,
        hostile_drove_round,
    )

    targets = []
    held_plummet_targets = []
    peril_held = set()
    for p in rnd.participants.filter(status=SceneRoundParticipantStatus.ACTIVE).select_related(
        "character_sheet__character"
    ):
        sheet = p.character_sheet
        if p.pk not in acted:
            if not acute_peril_instances(sheet).exists():
                # A blow in this very tick must not be followed by a stage of bleeding out.
                peril_held.add(sheet.character_id)
            elif not hostile_drove_round(sheet, rnd, acted):
                if sheet.character_id in plummeting_ids:
                    held_plummet_targets.append(sheet.character)
                continue
        targets.append(sheet.character)
    return targets, held_plummet_targets, peril_held


@transaction.atomic
def advance_scene_round(
    scene_round: SceneRound, *, acted_by: CharacterSheet | None = None
) -> SceneRound:
    """Resolve the current round: fire the shared END tick for all ACTIVE
    participants, then return to BETWEEN_ROUNDS.

    Resolving declared actions into outcomes is deferred to the acute-tier plan;
    this foundation drives only the effect tick.

    ``acted_by`` is whose action drives this tick. Who acted is that character plus whoever
    has a declaration this round; in an OPEN round that records none, so a conscious faller
    who is not ``acted_by`` counts as having taken no action. Nobody dies because their
    player is away (#5664): a bleeding-out participant who did not act is left out of the
    whole tick, unless a hostile party drove the round, and everything about them waits
    (bleed-out, poison, and condition countdowns alike), because each further tick on a dying
    character is another death check. Nobody who did not act has a bleed-out advance.
    """
    rnd = SceneRound.objects.select_for_update().get(pk=scene_round.pk)
    if rnd.status != RoundStatus.DECLARING:
        msg = f"Cannot advance scene round: status is {rnd.status}, expected declaring."
        raise ValueError(msg)
    rnd.status = RoundStatus.RESOLVING
    rnd.save(update_fields=["status"])

    acted = _acted_participant_ids(rnd, acted_by)
    spared = idle_character_ids(rnd, acted_by)
    plummeting_ids = _plummeting_character_ids(rnd)
    targets, held_plummet_targets, peril_held = _sort_open_tick_targets(rnd, acted, plummeting_ids)
    tick_round_for_targets(targets, timing="end", spared=spared, peril_held=frozenset(peril_held))
    if held_plummet_targets:
        from world.areas.positioning.plummet import advance_plummet  # noqa: PLC0415

        advance_plummet(held_plummet_targets, spared=spared)

    rnd.status = RoundStatus.BETWEEN_ROUNDS
    rnd.save(update_fields=["status"])
    scene_round.refresh_from_db()
    return scene_round


@transaction.atomic
def end_scene_round(scene_round: SceneRound) -> SceneRound:
    """Mark a scene round COMPLETED."""
    rnd = SceneRound.objects.select_for_update().get(pk=scene_round.pk)
    rnd.status = RoundStatus.COMPLETED
    rnd.completed_at = timezone.now()
    rnd.save(update_fields=["status", "completed_at"])
    scene_round.refresh_from_db()
    return scene_round


@transaction.atomic
def advance_scene_round_for_action(
    scene_round: SceneRound, *, acted_by: CharacterSheet | None = None
) -> SceneRound:
    """Drive one tick of an OPEN/POSE_ORDER scene round in response to a participant's action.

    Cycles BETWEEN_ROUNDS -> DECLARING -> (tick) -> BETWEEN_ROUNDS, reusing the
    foundation lifecycle services. STRICT rounds (including danger rounds, which are
    always STRICT) never reach here — they resolve via the presence-gated
    ``maybe_resolve_scene_round`` path, which owns the danger auto-end.
    """
    rnd = SceneRound.objects.select_for_update().get(pk=scene_round.pk)
    if rnd.status == RoundStatus.BETWEEN_ROUNDS:
        start_scene_round(rnd)
        rnd.refresh_from_db()
    if rnd.status == RoundStatus.DECLARING:
        advance_scene_round(rnd, acted_by=acted_by)
        rnd.refresh_from_db()
    scene_round.refresh_from_db()
    return scene_round


def _danger_persists(scene_round: SceneRound) -> bool:
    """True while any ACTIVE participant still carries a danger-keeping condition.

    A DANGER round persists (keeps ticking) while a participant is Bleeding-Out or
    Plummeting (#1228) — the descent must keep advancing until the fall resolves
    (impact removes the Plummeting condition), then the round auto-ends.
    """
    return _anyone_in_danger(
        list(
            scene_round.participants.filter(status=SceneRoundParticipantStatus.ACTIVE).values_list(
                "character_sheet__character_id", flat=True
            )
        )
    )


def _anyone_in_danger(character_ids: list[int]) -> bool:
    """Whether one of these characters carries a danger-keeping condition."""
    from world.conditions.models import ConditionInstance  # noqa: PLC0415
    from world.conditions.services import acute_peril_hand_off_condition_ids  # noqa: PLC0415

    danger_ids = acute_peril_hand_off_condition_ids()
    if not danger_ids or not character_ids:
        return False
    return ConditionInstance.objects.filter(
        target_id__in=character_ids,
        condition_id__in=danger_ids,
        resolved_at__isnull=True,
    ).exists()


def peril_rides_on(seat: SceneRoundParticipant) -> bool:
    """Whether the character in ``seat`` is one whose danger keeps the round going
    (``round_holds_danger``, asked of one participant)."""
    return (
        _anyone_in_danger([seat.character_sheet_id])
        or PendingSuddenHarm.objects.filter(
            scene_round_id=seat.scene_round_id, target_sheet_id=seat.character_sheet_id
        ).exists()
    )


def seat_in_round(scene_round: SceneRound, sheet: CharacterSheet) -> SceneRoundParticipant:
    """Give ``sheet`` an active seat in the round: a new one, or the one they left."""
    seat, _ = SceneRoundParticipant.objects.update_or_create(
        scene_round=scene_round,
        character_sheet=sheet,
        defaults={"status": SceneRoundParticipantStatus.ACTIVE},
    )
    return seat


def round_holds_danger(scene_round: SceneRound) -> bool:
    """Whether someone's peril rides on this round, so it is not anybody's to cut short (#5034).

    However the round began: danger can join one that people had opened before, and a round
    that danger began is an ordinary one once the peril is over. A blow held for a friend to
    take (#1316) counts too: it lands when the round resolves, and only then.
    """
    in_round = scene_round.participants.filter(status=SceneRoundParticipantStatus.ACTIVE)
    return (
        _danger_persists(scene_round)
        or PendingSuddenHarm.objects.filter(
            scene_round=scene_round, target_sheet__in=in_round.values("character_sheet")
        ).exists()
    )


def _plummeting_character_ids(scene_round: SceneRound) -> set[int]:
    """Character ids of ACTIVE participants currently carrying the Plummeting condition.

    Used by ``resolve_scene_round`` to exempt fallers from the #1480 AFK own-peril
    skip: a fall is environmental and self-completing, so the descent advances on
    every END tick regardless of whether the faller declared an action this round.
    ``advance_scene_round`` reads it too.
    """
    from world.conditions.models import ConditionInstance  # noqa: PLC0415
    from world.vitals.peril_designations import plummeting_condition_id  # noqa: PLC0415

    plummeting_id = plummeting_condition_id()
    if plummeting_id is None:
        return set()
    char_ids = list(
        scene_round.participants.filter(status=SceneRoundParticipantStatus.ACTIVE).values_list(
            "character_sheet__character_id", flat=True
        )
    )
    if not char_ids:
        return set()
    return set(
        ConditionInstance.objects.filter(
            target_id__in=char_ids,
            condition_id=plummeting_id,
            resolved_at__isnull=True,
        ).values_list("target_id", flat=True)
    )


def _present_character_sheets(room: ObjectDB) -> list[CharacterSheet]:
    """CharacterSheets of characters currently in ``room`` (walks room.contents; no per-object query)."""  # noqa: E501
    present = []
    for obj in room.contents:
        try:
            sheet = obj.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            continue
        present.append(sheet)
    return present


@transaction.atomic
def ensure_round_for_acute_condition(
    character_sheet: CharacterSheet, *, danger_is_new: bool = True
) -> SceneRound | None:
    """Ensure an active scene round exists for the character's room and enrol all present
    characters. Returns the round, or None if the character has no room.

    When no round is active, creates a **STRICT** ``SceneRound(start_reason=DANGER)`` —
    danger is no longer a separate round type, just an acute condition any active round
    ticks. When a round of any mode is already active (one active round per room), the
    peril simply rides that round. Caller guarantees the character is NOT in active combat.

    Somebody who had left that round before the danger came is in it again. A caller that asks
    again while the same danger lasts passes ``danger_is_new=False``, so a round left since then
    stays left.
    """
    room = character_sheet.character.location
    if room is None:
        return None
    rnd = SceneRound.objects.filter(room_id=room.pk, status__in=ACTIVE_SCENE_ROUND_STATUSES).first()
    if rnd is None:
        room_profile = RoomProfile.objects.filter(objectdb=room).first()
        if room_profile is None:
            # No profile means it isn't a Room the round system can anchor to.
            return None
        rnd = SceneRound.objects.create(
            room=room_profile,
            start_reason=SceneRoundStartReason.DANGER,
            mode=SceneRoundMode.STRICT,
        )
        start_scene_round(rnd)
        rnd.refresh_from_db()
    for sheet in _present_character_sheets(room):
        SceneRoundParticipant.objects.get_or_create(scene_round=rnd, character_sheet=sheet)
    if danger_is_new:
        seat_in_round(rnd, character_sheet)
    return rnd


def scene_round_is_complete(scene_round: SceneRound) -> bool:
    """Quorum-gated completion: True when enough ACTIVE participants present in the room
    who *can act* have declared for the current round. The threshold is
    ``ceil(advance_quorum_pct / 100 × present_active_count)`` — the same field POSE_ORDER
    uses (``advance_pose_order_round_if_quorum``); at 100 it reduces to unanimity, so a
    GM/staff can still require everyone. Absent participants and present-but-``not
    can_act`` participants (e.g. an unconscious bleeding victim) are implicit passes
    (never block); an undeclared present ``can_act`` participant counts toward the
    denominator but not the declared count, so a quorum below 100 lets the round resolve
    without them — ending the AFK-stall deadlock (#1480). No timer — presence is the idle
    signal (AFK-safety); the AFK participant's own peril is skipped separately at
    resolution (see ``resolve_scene_round``)."""
    import math  # noqa: PLC0415

    from world.vitals.services import can_act  # noqa: PLC0415

    present_ids = {s.character_id for s in _present_character_sheets(scene_round.room.objectdb)}
    active = scene_round.participants.filter(
        status=SceneRoundParticipantStatus.ACTIVE
    ).select_related("character_sheet")
    declared_ids = set(
        scene_round.action_declarations.filter(
            round_number=scene_round.round_number, is_immediate=False
        ).values_list("participant_id", flat=True)
    )
    present_active = [
        p
        for p in active
        if p.character_sheet.character_id in present_ids and can_act(p.character_sheet)
    ]
    if not present_active:
        return False  # nobody present and able to drive resolution
    needed = math.ceil(scene_round.advance_quorum_pct / 100 * len(present_active))
    declared_present_active = sum(1 for p in present_active if p.pk in declared_ids)
    return declared_present_active >= needed


def _resolve_downed_victim_peril(
    scene_round: SceneRound,
    present_ids: set[int],
    declared_ids: set[int],
) -> tuple[set[int], set[int]]:
    """Classify each downed victim's acute peril for this round (#1479).

    A downed victim is a present ACTIVE participant who cannot act yet carries an
    active acute-peril condition (Bleeding Out / Plummeting). For each one this
    stamps or clears the abandonment marker as a side effect and returns
    ``(downed_victim_participant_ids, advancing_participant_ids)``:

    - ``downed_victim_participant_ids`` — every downed victim found.
    - ``advancing_participant_ids`` — the subset whose peril SHOULD advance on the
      END tick because a hostile party drove this round.

    Called BEFORE ``_resolve_scene_declarations`` deletes the declaration rows, so
    ``hostile_drove_round`` can read this round's declarations.
    """
    from world.vitals.peril_resolution import (  # noqa: PLC0415
        acute_peril_instances,
        clear_abandoned,
        hostile_drove_round,
        mark_abandoned,
    )
    from world.vitals.services import can_act  # noqa: PLC0415

    downed_ids: set[int] = set()
    advancing_ids: set[int] = set()
    for p in scene_round.participants.filter(
        status=SceneRoundParticipantStatus.ACTIVE
    ).select_related("character_sheet__character"):
        sheet = p.character_sheet
        if sheet.character_id not in present_ids or can_act(sheet):
            continue
        if not acute_peril_instances(sheet).exists():
            continue
        downed_ids.add(p.pk)
        if hostile_drove_round(sheet, scene_round, declared_ids):
            advancing_ids.add(p.pk)
            clear_abandoned(sheet)
        else:
            mark_abandoned(sheet, scene_round)
    return downed_ids, advancing_ids


def _resolve_abandonment_grace(scene_round: SceneRound, held_ids: set[int]) -> None:
    """Resolve held downed victims who have waited out the abandonment grace window (#1479 T8).

    For each held (abandoned, non-advancing) downed victim whose acute-peril
    ``abandoned_since_round`` is set and ``round_number - abandoned_since_round >=
    abandonment_grace_rounds``, resolve their fate via the source-appropriate
    abandonment pool. N (``abandonment_grace_rounds``) is staff-tunable on
    ``SceneRoundDefaultsConfig``. A rescue (the bleed-out cleared before the window
    elapses) leaves no acute-peril instance, so ``resolve_abandonment`` naturally
    no-ops — rescue beats the check.
    """
    if not held_ids:
        return
    from world.scenes.models import get_scene_round_defaults_config  # noqa: PLC0415
    from world.vitals.peril_resolution import acute_peril_instances  # noqa: PLC0415
    from world.vitals.services import resolve_abandonment  # noqa: PLC0415

    grace = get_scene_round_defaults_config().abandonment_grace_rounds
    for p in scene_round.participants.filter(pk__in=held_ids).select_related(
        "character_sheet__character"
    ):
        sheet = p.character_sheet
        inst = acute_peril_instances(sheet).filter(abandoned_since_round__isnull=False).first()
        if inst is None:
            continue
        if scene_round.round_number - inst.abandoned_since_round >= grace:
            resolve_abandonment(sheet)


def resolve_solo_abandoned_victims(
    room: ObjectDB,  # noqa: OBJECTDB_PARAM
    *,
    departing: ObjectDB | None = None,  # noqa: OBJECTDB_PARAM
) -> None:
    """Solo-case abandonment (#1479 Task 8): a departure leaves a downed victim alone.

    When ``departing`` leaves ``room`` and that removes the LAST potential rescuer,
    any still-downed victim there (present, ``not can_act``, carrying an acute-peril
    condition) has their fate resolved IMMEDIATELY via the source-appropriate
    abandonment pool — no frozen limbo waiting for a round that will never come.

    Called from ``Room.at_object_leave``, which fires BEFORE the mover leaves the
    room's ``contents``; ``departing`` is therefore excluded from the rescuer check.
    A single cheap room-bound query short-circuits ordinary rooms (no acute peril
    present → no work).
    """
    from world.conditions.models import ConditionInstance  # noqa: PLC0415
    from world.vitals.peril_resolution import (  # noqa: PLC0415
        acute_peril_condition_ids,
        potential_rescuer_present,
    )
    from world.vitals.services import can_act, resolve_abandonment  # noqa: PLC0415

    sheets = _present_character_sheets(room)
    char_ids = [s.character_id for s in sheets]
    if not char_ids:
        return
    peril_ids = set(
        ConditionInstance.objects.filter(
            target_id__in=char_ids,
            condition_id__in=acute_peril_condition_ids(),
            resolved_at__isnull=True,
        ).values_list("target_id", flat=True)
    )
    if not peril_ids:
        return

    departing_id = departing.id if departing is not None else None
    for sheet in sheets:
        if sheet.character_id not in peril_ids:
            continue
        if sheet.character_id == departing_id or can_act(sheet):
            continue
        if potential_rescuer_present(sheet, room, exclude_character_id=departing_id):
            continue
        resolve_abandonment(sheet)


#: How long a scene waits in an empty room for someone whose connection dropped.
EMPTY_SCENE_WAIT_SECONDS = 120


def _wait_of(
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - the room the hooks hold; its ndb is read
    scene: Scene,
) -> EmptySceneWait | None:
    """The mark on ``room``, unless it is about a scene before this one."""
    wait = room.ndb.empty_scene_wait
    return wait if wait is not None and wait.scene_id == scene.pk else None


def finish_empty_scene_after_wait(
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - the room the hooks hold; its ndb is read
    left: AccountDB | None,
) -> None:
    """Ask ``maybe_finish_empty_scene`` about ``room`` once the wait is over.

    A lost connection or a page loaded again must not end the scene at once. The wait is
    held in memory: the latest departure's mark is on the room, so an earlier departure's
    timer does nothing. The timer dies with the server, and the next start arms it again
    (``wait_on_scenes_left_running``). ``left`` is the player who left the game.
    """
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    scene = get_active_scene(room)
    if scene is not None:
        _start_wait(room, scene, left)


def _start_wait(
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - the room of the scene; its ndb is written
    scene: Scene,
    left: AccountDB | None = None,
    *,
    after_server_start: bool = False,
) -> None:
    before = _wait_of(room, scene)
    wait = EmptySceneWait(
        scene_id=scene.pk,
        left=(before.left if before is not None else frozenset())
        | ({left.pk} if left is not None else frozenset()),
        after_server_start=after_server_start or (before is not None and before.after_server_start),
    )
    room.ndb.empty_scene_wait = wait
    delay(EMPTY_SCENE_WAIT_SECONDS, _finish_scene_still_empty, room, wait)


def _event_goes_on(scene: Scene) -> bool:
    """Whether ``scene`` is the scene of a running event, which cannot be started again.

    A lost connection, a server start or a character nobody plays never ends such a scene. A
    player who walks out last does, as in any other scene.
    """
    from world.events.constants import EventStatus  # noqa: PLC0415

    return scene.event is not None and scene.event.status == EventStatus.ACTIVE


def _finish_scene_still_empty(
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - the room the wait was started for
    wait: EmptySceneWait,
) -> None:
    from world.player_submissions.services import run_safely  # noqa: PLC0415
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    scene = get_active_scene(room)
    if scene is None or _wait_of(room, scene) is not wait:
        return
    wait.running = False
    if not wait.walked_out and _event_goes_on(scene):
        return
    run_safely(
        "finish_empty_scene",
        lambda: maybe_finish_empty_scene(room, played_only=wait.after_server_start),
    )


def finish_scene_walked_out_of(
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - the room the hooks hold; its ndb is read
    leaving: ObjectDB,  # noqa: OBJECTDB_PARAM - whatever leaves a room
) -> None:
    """End ``room``'s scene at once when ``leaving`` was the last one there.

    While a wait runs, somebody else may be back in a moment, so the wait decides.
    """
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    scene = get_active_scene(room)
    if scene is None:
        return
    wait = _wait_of(room, scene)
    played = bool(leaving.sessions.all())
    if wait is not None and wait.running:
        wait.walked_out = wait.walked_out or played
        return
    if not played and _event_goes_on(scene):
        return
    maybe_finish_empty_scene(
        room, leaving=leaving, played_only=wait is not None and wait.after_server_start
    )


def end_scene_left_to_a_stranger(
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - the room the hooks hold; its ndb is read
    arriving: ObjectDB,  # noqa: OBJECTDB_PARAM - a character of any typeclass
) -> None:
    """End the private scene in ``room`` if ``arriving`` is alone there and no part of it.

    One pose makes its writer a participant, who may read the whole log. The people who left
    are not there to see who comes in, so a stranger gets a scene of their own. Part of it are
    its participants, whoever left the game here while it ran, a guest of its event, and
    whoever may read a line of it. A scene with no line kept holds nothing to read, and goes on.

    Asked when somebody plays ``arriving``: on walking in, and on entering the game. An NPC a
    GM puts here is nobody's eyes until somebody plays it.
    """
    from world.events.services import get_visible_events  # noqa: PLC0415
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
    from world.scenes.models import Interaction  # noqa: PLC0415

    account = arriving.active_account if arriving.sessions.all() else None
    if account is None:
        return
    scene = get_active_scene(room)
    if scene is None or scene.is_viewable_by(account):
        return
    wait = _wait_of(room, scene)
    if wait is not None and account.pk in wait.left:
        return
    if scene.event_id is not None:
        persona = arriving.sheet_data.primary_persona
        if get_visible_events(persona).filter(pk=scene.event_id).exists():
            return
    lines = Interaction.objects.filter(scene=scene)
    if lines.exists() and not lines.readable_by(account, in_scenes=[scene.pk]).exists():
        maybe_finish_empty_scene(room, leaving=arriving, played_only=True)


def wait_on_scenes_left_running() -> None:
    """At server start: give every running scene's room the wait, then end it if empty.

    A server that stops takes its timers with it, so without this a scene nobody comes back
    to would run for ever. Players who do come back are in the room when the wait ends.
    """
    for scene in Scene.objects.active_in_rooms():
        _start_wait(scene.room, scene, after_server_start=True)


def end_scene_of_deleted_room(
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - the room being deleted
) -> None:
    """End ``room``'s scene, whoever is still there: nobody can go on with it."""
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
    from world.scenes.scene_admin_services import finish_scene_full  # noqa: PLC0415

    scene = get_active_scene(room)
    if scene is not None and not _fight_goes_on(scene):
        finish_scene_full(scene)


def _fight_goes_on(scene: Scene) -> bool:
    return scene.combat_encounters.filter(completed_at__isnull=True).exists()


def maybe_finish_empty_scene(
    room: ObjectDB,  # noqa: OBJECTDB_PARAM
    *,
    leaving: ObjectDB | None = None,  # noqa: OBJECTDB_PARAM
    played_only: bool = False,
) -> None:
    """Finish ``room``'s active scene if no PC other than ``leaving`` remains there.

    An unplayed story NPC standing in the room does not count (#4418); one somebody
    is puppeting does. With ``played_only`` nobody without a session counts.

    Mirrors ``resolve_solo_abandoned_victims``'s early-return and
    exclude-the-departing-id pattern (#1361). Called through
    ``finish_scene_walked_out_of`` from ``Room.at_object_leave`` (movement — fires
    before the mover actually leaves ``room.contents``, hence ``leaving``), and from
    ``finish_empty_scene_after_wait`` (a character who left the game, or a server
    start), which has nobody to leave out.
    """
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
    from world.scenes.scene_admin_services import finish_scene_full  # noqa: PLC0415

    # The room's own RP scene, kept on the room once resolved (#5557). A battle's
    # backing scene is never the room's scene (``Scene.objects.active_for_room``),
    # and it ends with its battle, not with the room emptying, so no battle is asked
    # about here.
    scene = get_active_scene(room)
    if scene is None:
        return

    # #1361: a scene backing a live CombatEncounter/Battle has its own
    # lifecycle, resolved via combat/battle outcome rather than room emptiness
    # — auto-closing it here would be premature. These auxiliary scenes also
    # lack the account/participant setup a real RP scene has, so
    # finish_scene_full's broadcast step crashes on them (discovered via CI:
    # world.stories.tests.test_flee_services.FleeStoryCriticalNPCTests, whose
    # CombatEncounter fixture regressed against this function). The
    # combat/mission-disconnect-policy follow-up (#1899) decides what should
    # happen to a live encounter/battle on disconnect; this just leaves them
    # untouched for now.
    if _fight_goes_on(scene):
        return

    exclude_id = leaving.pk if leaving is not None else None
    for obj in room.contents:
        if obj.pk == exclude_id:
            continue
        try:
            sheet = obj.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            continue
        # A GM can place a story NPC in a room without playing it (#4418), so it keeps the
        # scene open only while someone is puppeting it; otherwise nobody is there to play.
        if not obj.sessions.all() and (played_only or is_story_npc(sheet)):
            continue
        return  # someone with a player behind them remains: the scene stays active

    finish_scene_full(scene)


def _sort_resolve_tick_targets(
    rnd: SceneRound,
    *,
    present_ids: set[int],
    declared_ids: set[int],
    held_downed_ids: set[int],
    plummeting_ids: set[int],
) -> tuple[list[ObjectDB], list[ObjectDB]]:
    """Sort ACTIVE participants into tick targets and fallers whose other peril is held."""
    from world.vitals.services import can_act  # noqa: PLC0415

    targets = []
    # Fallers left out of the main tick (to keep their other peril held) must still have
    # their plummet advanced this round.
    held_plummet_targets = []
    for p in rnd.participants.filter(status=SceneRoundParticipantStatus.ACTIVE).select_related(
        "character_sheet__character"
    ):
        sheet = p.character_sheet
        # #1480: a present, conscious, undeclared participant's OWN peril does not
        # advance from a round they didn't engage in (AFK own-peril skip). A faller's
        # descent still advances (#1479), on its own.
        if sheet.character_id in present_ids and can_act(sheet) and p.pk not in declared_ids:
            if sheet.character_id in plummeting_ids:
                held_plummet_targets.append(sheet.character)
            continue
        # #1479: a downed victim advances only when a hostile party drove the round.
        # Plummet exemption: gravity descends every round even when the bleed-out is
        # held — collect held+plummeting victims separately for a direct advance_plummet
        # call that does NOT also call advance_bleed_out (#1479 final-review).
        if p.pk in held_downed_ids:
            if sheet.character_id in plummeting_ids:
                held_plummet_targets.append(sheet.character)
            continue
        targets.append(sheet.character)
    return targets, held_plummet_targets


@transaction.atomic
def resolve_scene_round(scene_round: SceneRound) -> SceneRound:
    """Unconditionally resolve a DECLARING round: execute declared CHALLENGE actions in
    initiative order, fire the shared END tick (which advances acute conditions — DoTs,
    bleed-out, plummet), delete the round's bridge rows, then either advance to the next
    round or auto-end.

    Auto-end: a ``start_reason==DANGER`` round ends (COMPLETED) once no ACTIVE participant
    still carries an acute danger condition (``_danger_persists`` — the peril has cleared).
    Any other round advances to the next round (DECLARING).

    Callers gate WHEN to resolve: ``maybe_resolve_scene_round`` resolves only once the
    presence-gated completion rule is met; a GM force-resolve calls this directly to resolve
    an incomplete round (undeclared present participants are swept as implicit passes)."""
    rnd = SceneRound.objects.select_for_update().get(pk=scene_round.pk)
    if rnd.status != RoundStatus.DECLARING:
        msg = f"Cannot resolve scene round: status is {rnd.status}, expected declaring."
        raise ValueError(msg)
    rnd.status = RoundStatus.RESOLVING
    rnd.save(update_fields=["status"])

    # Snapshot who declared this round BEFORE _resolve_scene_declarations deletes the
    # declaration rows. A present ``can_act`` participant who did NOT declare (swept as an
    # implicit pass by quorum completion) is excluded from the END-tick target set below:
    # their OWN acute conditions must not advance from a round they didn't engage in
    # (ADR-0004 — an AFK character is not harmed while away). Declared participants, absent
    # participants, and present-``not can_act`` participants (e.g. an unconscious victim)
    # tick as before.
    declared_ids = set(
        rnd.action_declarations.filter(
            round_number=rnd.round_number, is_immediate=False
        ).values_list("participant_id", flat=True)
    )
    present_ids = {s.character_id for s in _present_character_sheets(rnd.room.objectdb)}

    # Acute-peril narrowing (#1479): decide each DOWNED victim's fate BEFORE
    # _resolve_scene_declarations deletes this round's declaration rows, since the
    # hostile-driver check reads this round's declarations. A downed victim is a
    # present participant who cannot act yet carries an acute-peril condition (e.g.
    # Bleeding Out). Their peril advances on the END tick ONLY when a hostile party
    # drove this round; otherwise it HOLDS and we mark them abandoned (when a rescuer
    # is present). If a hostile drives again, the marker is cleared.
    downed_victim_ids, advancing_downed_ids = _resolve_downed_victim_peril(
        rnd, present_ids, declared_ids
    )

    # #1479 (plummet): a falling character's descent is ENVIRONMENTAL and
    # self-completing — it must advance every round regardless of who drove the
    # round, so it is exempt from the #1480 AFK own-peril skip below (and, via
    # acute_peril_condition_ids excluding PLUMMETING, from the downed-victim
    # hold/abandonment). Gravity does not pause for an idle round.
    plummeting_ids = _plummeting_character_ids(rnd)
    # Who could act and took no action: a fall that lands on them stops at 1 (#5664).
    # Read before the declarations are deleted.
    spared = idle_character_ids(rnd)

    from world.scenes.succor_content import ensure_succor_challenges_for_round  # noqa: PLC0415

    ensure_succor_challenges_for_round(rnd)
    _resolve_scene_declarations(rnd)

    targets, held_plummet_targets = _sort_resolve_tick_targets(
        rnd,
        present_ids=present_ids,
        declared_ids=declared_ids,
        held_downed_ids=downed_victim_ids - advancing_downed_ids,
        plummeting_ids=plummeting_ids,
    )
    tick_round_for_targets(targets, timing="end", spared=spared)

    from world.scenes.sudden_harm import resolve_pending_interpose_harm  # noqa: PLC0415

    resolve_pending_interpose_harm(rnd)

    # Advance plummet for fallers left out of the main tick above (bleed-out held, or
    # no declaration): gravity does not pause for an abandoned round — their descent
    # must still advance
    # (#1479 final-review). advance_plummet is called directly (not tick_round_for_targets)
    # so advance_bleed_out is NOT triggered for these victims.
    if held_plummet_targets:
        from world.areas.positioning.plummet import advance_plummet  # noqa: PLC0415

        advance_plummet(held_plummet_targets, spared=spared)

    # #1479 Task 8: a held (abandoned, non-advancing) downed victim who has waited
    # out the abandonment grace window resolves via the source-appropriate
    # abandonment pool. Done before the auto-end check so a resolved peril lets a
    # DANGER round complete instead of freezing in limbo.
    _resolve_abandonment_grace(rnd, downed_victim_ids - advancing_downed_ids)

    rnd.status = RoundStatus.BETWEEN_ROUNDS
    rnd.save(update_fields=["status"])
    if rnd.start_reason == SceneRoundStartReason.DANGER and not _danger_persists(rnd):
        end_scene_round(rnd)  # peril cleared -> the danger round is done
    else:
        start_scene_round(rnd)  # -> DECLARING, round_number += 1
    scene_round.refresh_from_db()
    return scene_round


def maybe_resolve_scene_round(scene_round: SceneRound) -> SceneRound:
    """Resolve iff the presence-gated completion rule is met. No-op otherwise."""
    if scene_round.status == RoundStatus.DECLARING and scene_round_is_complete(scene_round):
        return resolve_scene_round(scene_round)
    return scene_round


@dataclass
class ChallengeResolutionRequest:
    """Pre-built resolution request for one declared challenge action.

    Callers construct these from their own declaration rows (ordered appropriately),
    then pass the list to :func:`resolve_challenge_declarations`.
    """

    character: ObjectDB
    challenge_instance: ChallengeInstance
    approach: ChallengeApproach
    actor_label: str


def _matching_available_action(
    req: ChallengeResolutionRequest, available_actions: list[AvailableAction]
) -> AvailableAction | None:
    """The available action that matches the declared challenge and approach, prerequisites met."""
    return next(
        (
            a
            for a in available_actions
            if (
                a.challenge_instance_id == req.challenge_instance.pk
                and a.approach_id == req.approach.pk
                and a.prerequisite_met
            )
        ),
        None,
    )


def resolve_challenge_declarations(
    requests: list[ChallengeResolutionRequest],
    *,
    broadcast: Callable[[str], None],
    after_each: Callable[[ChallengeResolutionRequest, ChallengeResolutionResult], None]
    | None = None,
    available: Callable[[ChallengeResolutionRequest], list[AvailableAction]] | None = None,
    on_skip: Callable[[ChallengeResolutionRequest], None] | None = None,
) -> list[ChallengeResolutionResult]:
    """Resolve a PRE-ORDERED list of declared challenge actions.

    For each request:

    1. Re-validate eligibility via ``available`` (default ``get_available_actions`` at the
       challenge's location): an action matching the declared challenge and approach whose
       prerequisites are met. No match is skipped and logged, and ``on_skip(request)`` is
       called when given, so the caller can tell the actor why. A fight passes its own
       availability (``fight_available_actions``), so reach is re-checked here too (#4154).
    2. Call ``resolve_challenge``; skip if outcome is None.
    3. Tell the room the OUTCOME narration when ``outcome.check_result`` is set.
    4. Call ``after_each(request, outcome)`` when given, before the next request is
       re-validated, so what one declaration changes (a spent object) is seen by the next.

    The narration is the text of the one outcome Interaction ``resolve_challenge`` writes
    for the roll (``outcome_text``), so the roll's check line and the narration are one
    feed row. The non-web sessions of everyone else in the room are sent it by
    ``resolve_challenge``; the roller's own non-web sessions are sent it here, since a
    deferred declaration has no action response to carry it. When ``resolve_challenge``
    wrote no Interaction, ``broadcast`` carries the narration instead.

    The caller is responsible for:
    - Ordering ``requests`` (initiative order, resolution_order, etc.).
    - Deleting bridge rows after this function returns.
    - Scoping the outer ``transaction.atomic`` block.

    Returns the list of non-None outcomes in resolution order.
    """
    from world.mechanics.challenge_resolution import resolve_challenge  # noqa: PLC0415
    from world.mechanics.reactions import tell_roller_non_web  # noqa: PLC0415
    from world.mechanics.services import get_available_actions  # noqa: PLC0415

    outcomes: list[ChallengeResolutionResult] = []
    for req in requests:
        available_actions = (
            get_available_actions(req.character, req.challenge_instance.location)
            if available is None
            else available(req)
        )
        matching = _matching_available_action(req, available_actions)
        if matching is None:
            logger.warning(
                "Skipping deferred challenge declaration for character %s "
                "(challenge_instance=%s, approach=%s): no matching AvailableAction.",
                req.character.pk,
                req.challenge_instance.pk,
                req.approach.pk,
            )
            if on_skip is not None:
                on_skip(req)
            continue
        written: list[str] = []
        outcome = resolve_challenge(
            req.character,
            req.challenge_instance,
            req.approach,
            matching.capability_source,
            outcome_text=_challenge_narrator(req, written),
        )
        if outcome is None:
            continue
        outcomes.append(outcome)
        if written:
            # The roller reads the roll's line, then the narration the row carries.
            tell_roller_non_web(req.character, outcome.roll_line)
            tell_roller_non_web(req.character, written[0])
        elif outcome.check_result is not None:
            broadcast(_challenge_narration(req, outcome.check_result))
        if after_each is not None:
            after_each(req, outcome)
    return outcomes


def _challenge_narration(req: ChallengeResolutionRequest, check_result: CheckResult) -> str:
    """The one-line narration of ``req``'s resolved challenge."""
    from world.scenes.interaction_services import (  # noqa: PLC0415
        render_challenge_outcome_narration,
    )

    return render_challenge_outcome_narration(
        actor_label=req.actor_label,
        challenge_name=req.challenge_instance.template.name,
        approach_name=req.approach.display_name,
        outcome_label=check_result.outcome_name,
        success_level=check_result.success_level,
    )


def _challenge_narrator(
    req: ChallengeResolutionRequest, written: list[str]
) -> Callable[[CheckResult], str]:
    """An ``outcome_text`` callback that narrates ``req`` and appends the text to ``written``."""

    def narrate(check_result: CheckResult) -> str:
        text = _challenge_narration(req, check_result)
        written.append(text)
        return text

    return narrate


def _resolve_scene_declarations(scene_round: SceneRound) -> None:
    """Resolve declared CHALLENGE actions for the round in initiative order, re-validating
    eligibility via get_available_actions (mirrors combat _resolve_declared_challenges),
    then delete the round's CHALLENGE bridge rows. Pass rows resolve to nothing.

    Succor declarations (``challenge_instance is None``; identified instead by
    ``succor_target``) and Interpose declarations (identified by ``interpose_target``,
    #1316) are excluded from both the generic challenge-resolution sweep and the delete
    below, for the same reason (#1744 bugfix, extended to Interpose): each is resolved
    reactively by a reader that runs AFTER this function — Succor by
    ``SceneRoundContext.get_cover_for`` (called from the END tick), which caches its
    graded outcome onto the declaration's ``succor_resolution`` field; Interpose by
    ``resolve_pending_interpose_harm``, which reads ``interpose_target`` fresh each time
    and caches nothing back onto the row (it resolves and deletes the bound
    ``PendingSuddenHarm`` instead). Deleting either declaration here would crash the
    generic sweep (which unconditionally dereferences ``challenge_instance.location``),
    and for Succor would additionally erase the cache before it can ever be read. They
    are naturally scoped by ``(scene_round, round_number, participant)`` — round_number
    advances every round, so a leftover row from a past round is simply never matched
    again by the current-round filter; no extra cleanup is needed.
    """
    from world.scenes.interaction_services import broadcast_scene_outcome  # noqa: PLC0415
    from world.scenes.services import persona_names_for_sheets  # noqa: PLC0415

    declarations = list(
        scene_round.action_declarations.filter(
            round_number=scene_round.round_number,
            is_pass=False,
            is_immediate=False,
            challenge_instance__isnull=False,
        )
        .select_related(
            "participant",
            "participant__character_sheet",
            "participant__character_sheet__character",
            "challenge_instance",
            "challenge_instance__location",
            "challenge_approach",
        )
        .order_by("participant__initiative_order", "declared_at", "pk")
    )
    # The label is the outcome row's text and the roller's telnet line, so it is the face each
    # character is wearing, never the character's own key.
    persona_names = persona_names_for_sheets(
        decl.participant.character_sheet_id for decl in declarations
    )
    requests = [
        ChallengeResolutionRequest(
            character=decl.participant.character_sheet.character,
            challenge_instance=decl.challenge_instance,
            approach=decl.challenge_approach,
            actor_label=persona_names.get(
                decl.participant.character_sheet_id,
                decl.participant.character_sheet.character.key,
            ),
        )
        for decl in declarations
    ]
    resolve_challenge_declarations(
        requests,
        broadcast=lambda narration: broadcast_scene_outcome(
            scene_round=scene_round, narration=narration
        ),
    )
    # A Rally record stays too: it holds the one-a-round limit until the round advances.
    scene_round.action_declarations.filter(round_number=scene_round.round_number).exclude(
        Q(succor_target__isnull=False) | Q(interpose_target__isnull=False) | Q(is_rally=True)
    ).delete()
