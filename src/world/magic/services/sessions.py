"""Multi-participant ritual session lifecycle services.

See `docs/superpowers/specs/2026-05-10-covenants-slice-b-design.md` §4.5.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from datetime import datetime
import importlib
from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from world.character_sheets.models import CharacterSheet
from world.covenants.exceptions import CovenantError
from world.magic.constants import (
    ParticipantState,
    ParticipationRule,
)
from world.magic.exceptions import (
    ParticipantCountError,
    RitualFizzledError,
    RitualSessionError,
    SessionExpiredError,
    SessionInviteClosedError,
    SessionNotInPendingError,
    SoulTetherError,
    ThresholdNotMetError,
)
from world.magic.models.rituals import Ritual
from world.magic.models.sessions import (
    RitualSession,
    RitualSessionParticipant,
    RitualSessionReference,
)
from world.magic.types.sessions import RitualSessionReferenceSpec
from world.progression.exceptions import ClassLevelAdvancementError
from world.societies.exceptions import OrganizationMembershipError

if TYPE_CHECKING:
    from world.scenes.models import Persona, Scene

SESSION_REFUSALS = (
    RitualSessionError,
    SoulTetherError,
    CovenantError,
    OrganizationMembershipError,
    ClassLevelAdvancementError,
)
"""What drafting or firing a session refuses with, each with a ``user_message``: the session's
own errors and those of every service a session ritual dispatches to (#5765)."""

_FORMATION_MIN_PARTICIPANTS = 2
"""Every group ritual needs at least this many participants even without explicit bounds."""


def _refuse_closed_invitations(
    initiator: CharacterSheet, faces: Collection[Persona], scene: Scene | None, *, flag: bool
) -> None:
    """A block or mute with anybody invited refuses the whole draft, before any row (#5846)."""
    from world.scenes.action_services import NOT_RECEPTIVE_REFUSAL  # noqa: PLC0415
    from world.scenes.block_services import closed_request_faces  # noqa: PLC0415

    closed = closed_request_faces(sender_sheet=initiator, faces=faces, flag=flag, scene=scene)
    if closed:
        raise SessionInviteClosedError(NOT_RECEPTIVE_REFUSAL.format(target=closed[0].name))


def draft_session(  # noqa: PLR0913
    *,
    ritual: Ritual,
    initiator: CharacterSheet,
    proposed_terms: str,
    session_kwargs: dict,
    invitee_sheets: Sequence[CharacterSheet],
    session_references: Sequence[RitualSessionReferenceSpec],
    initiator_participant_kwargs: dict,
    initiator_references: Sequence[RitualSessionReferenceSpec],
    expires_at: datetime,
    invitee_faces: Sequence[Persona] = (),
    initiator_asked: bool = True,
) -> RitualSession:
    """Create a session, all participant rows, and any pre-existing references.

    Initiator is auto-created as ACCEPTED with their participant_kwargs +
    references. Invitees start as INVITED.

    An invitation is for a face (#5403): each face in ``invitee_faces`` gets its own row, two
    faces of one character included, and a sheet in ``invitee_sheets`` that no face names is
    invited as the face it wears. The initiator's row is the face they wear.

    ``scene`` is server-derived from the initiator's active scene (if any) via
    ``get_active_scene`` — never client-supplied.

    ``initiator_asked`` is False when a training site drafts in its trainer's name. The trainer
    contacted nobody, so no staff flag is written about them (#5846).

    Raises ParticipantCountError if the total participant count (initiator + invitees)
    breaks the ritual's min/max_participants bounds or what its participation rule needs.
    """
    # NOTE (#3001): deliberately NO hedge-visibility gate here — session rituals
    # (Durance, covenant formation, org induction, Soul Tether) gate inside
    # their own service functions by design; an aura requirement at draft time
    # would wrongly bar quiescent participants from social rites. The
    # ritual_visible_to predicate binds the browse list and the solo perform.
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    # One row per face, none for the initiator (drafting services shouldn't double-count
    # the initiator if a caller passes them in).
    faces = {face.pk: face for face in invitee_faces if face.character_sheet_id != initiator.pk}
    named = {face.character_sheet_id for face in faces.values()}
    for sheet in invitee_sheets:
        if sheet != initiator and sheet.pk not in named:
            face = active_persona_for_sheet(sheet)
            faces[face.pk] = face
    total_participants = 1 + len(faces)
    if ritual.min_participants is not None and total_participants < ritual.min_participants:
        raise ParticipantCountError
    if ritual.max_participants is not None and total_participants > ritual.max_participants:
        raise ParticipantCountError
    # What the rule itself needs to be met, enforced even without bounds set: a session with
    # fewer, or a ritual for two with more, could never be fired.
    if total_participants < _FORMATION_MIN_PARTICIPANTS or (
        ritual.participation_rule == ParticipationRule.BILATERAL
        and total_participants != _FORMATION_MIN_PARTICIPANTS
    ):
        raise ParticipantCountError

    scene = get_active_scene(initiator.character.location)
    _refuse_closed_invitations(initiator, faces.values(), scene, flag=initiator_asked)

    with transaction.atomic():
        session = RitualSession.objects.create(
            ritual=ritual,
            initiator=initiator,
            scene=scene,
            proposed_terms=proposed_terms,
            session_kwargs=session_kwargs,
            expires_at=expires_at,
        )
        # Initiator participant — auto-accepted.
        initiator_p = RitualSessionParticipant.objects.create(
            session=session,
            character_sheet=initiator,
            persona=active_persona_for_sheet(initiator),
            state=ParticipantState.ACCEPTED,
            participant_kwargs=initiator_participant_kwargs,
        )
        for face in faces.values():
            RitualSessionParticipant.objects.create(
                session=session,
                character_sheet=face.character_sheet,
                persona=face,
                state=ParticipantState.INVITED,
            )
        # Session-level references.
        for spec in session_references:
            _create_reference_from_spec(session=session, participant=None, spec=spec)
        # Initiator's references (e.g., chosen covenant role).
        for spec in initiator_references:
            _create_reference_from_spec(
                session=session,
                participant=initiator_p,
                spec=spec,
            )
        if ritual.draft_validator_path:
            module_path, _, attr = ritual.draft_validator_path.rpartition(".")
            # Suppression justified: dynamic importlib resolution from DB config; no default, loud.
            validator = getattr(importlib.import_module(module_path), attr)  # noqa: GETATTR_LITERAL
            validator(session=session)
    # A training site's trainer contacted nobody, and the trainee is the one who began (#5846).
    _tell(
        [face.character_sheet for face in faces.values() if initiator_asked],
        f"{initiator_p.name_shown()} invites you to a ritual: {ritual.player_name}. Answer "
        f"it in your Inbox, or type ritual join {session.pk}.",
    )
    return session


def _tell(sheets: Collection[CharacterSheet], line: str) -> None:
    """One private line to each of these characters, once, when the transaction commits."""
    from world.magic.services.soul_tether import send_stored_notice  # noqa: PLC0415

    for sheet in {sheet.pk: sheet for sheet in sheets}.values():
        send_stored_notice(sheet, line, ooc_note="")


def sessions_closed_to(sheet_ids: Collection[int]) -> set[int]:
    """Sessions whose waiting invitation a block or mute keeps out of these lists (#5846).

    Only an invitation these characters have not answered. The rows stay, and the initiator's
    own list is not filtered.
    """
    from world.scenes.block_services import closed_waiting_ids  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    joined = RitualSessionParticipant.objects.filter(
        character_sheet_id__in=sheet_ids, state=ParticipantState.ACCEPTED
    ).values("session_id")
    rows = list(
        RitualSessionParticipant.objects.filter(
            character_sheet_id__in=sheet_ids, state=ParticipantState.INVITED
        )
        .exclude(session__initiator_id__in=sheet_ids)
        .exclude(session_id__in=joined)
        .select_related("persona", "character_sheet", "session__initiator")
    )
    if not rows:
        return set()
    leaders = {
        row.session_id: row.persona
        for row in RitualSessionParticipant.objects.filter(
            session_id__in=[row.session_id for row in rows],
            character_sheet_id=F("session__initiator_id"),
        ).select_related("persona")
    }
    # A face since removed, or no row for the initiator: the face worn now stands in.
    return closed_waiting_ids(
        (
            row.session_id,
            leaders.get(row.session_id) or active_persona_for_sheet(row.session.initiator),
            row.persona or active_persona_for_sheet(row.character_sheet),
        )
        for row in rows
    )


def invitation_to_answer(
    session_id: int, sheet_ids: Collection[int]
) -> RitualSessionParticipant | None:
    """The row these characters answer on this session, or None if they have none.

    A character invited under two faces holds two rows (#5403). The one for the face they
    wear is answered, else the first one still waiting. Once they have joined, only the row
    they joined on is returned, so the other stays unanswered.
    """
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    rows = list(
        RitualSessionParticipant.objects.filter(
            session_id=session_id, character_sheet_id__in=sheet_ids
        )
        .select_related("session__ritual", "character_sheet")
        .order_by("pk")
    )
    joined = {row.character_sheet_id for row in rows if row.state == ParticipantState.ACCEPTED}
    waiting = [
        row
        for row in rows
        if row.state == ParticipantState.INVITED and row.character_sheet_id not in joined
    ]
    if waiting:
        return next(
            (
                row
                for row in waiting
                if row.persona_id == active_persona_for_sheet(row.character_sheet).pk
            ),
            waiting[0],
        )
    return next(
        (row for row in rows if row.state != ParticipantState.INVITED), next(iter(rows), None)
    )


def _lock_unanswered(participant: RitualSessionParticipant) -> RitualSessionParticipant:
    """Lock this character's rows on the session and return ``participant``'s, fresh.

    Raises SessionNotInPendingError if the row is answered, or if the character has already
    joined on another one (#5403). Call inside a transaction.
    """
    states = RitualSessionParticipant.objects.select_for_update().filter(
        session_id=participant.session_id, character_sheet_id=participant.character_sheet_id
    )
    if ParticipantState.ACCEPTED in states.values_list("state", flat=True):
        raise SessionNotInPendingError
    # refresh_from_db ensures the SharedMemoryModel-cached instance reflects the
    # just-locked row's state.
    locked = RitualSessionParticipant.objects.get(pk=participant.pk)
    locked.refresh_from_db()
    if locked.state != ParticipantState.INVITED:
        raise SessionNotInPendingError
    return locked


def _refuse_expired(session: RitualSession) -> None:
    """Raise SessionExpiredError once the session's time is up."""
    if session.expires_at <= timezone.now():
        raise SessionExpiredError


def accept_session(
    *,
    participant: RitualSessionParticipant,
    participant_kwargs: dict,
    references: Sequence[RitualSessionReferenceSpec],
) -> None:
    """Transition participant INVITED→ACCEPTED, creating their references.

    Race prevented: two concurrent accepts by the same character.
    select_for_update locks their rows; the second accept sees ACCEPTED
    state and raises SessionNotInPendingError.
    """
    with transaction.atomic():
        _refuse_expired(participant.session)
        locked = _lock_unanswered(participant)
        locked.state = ParticipantState.ACCEPTED
        locked.participant_kwargs = participant_kwargs
        locked.responded_at = timezone.now()
        locked.save()
        for spec in references:
            _create_reference_from_spec(
                session=locked.session,
                participant=locked,
                spec=spec,
            )


def join_session(
    *,
    participant: RitualSessionParticipant,
    participant_kwargs: dict,
    references: Sequence[RitualSessionReferenceSpec],
) -> bool:
    """Accept the invitation, and perform the rite at once where its officiant is an NPC.

    True when the rite was performed. A rite that is refused takes the acceptance back with
    it, because nobody could perform that session later.
    """
    from commands.ritual_adapters import get_adapter  # noqa: PLC0415

    session = participant.session
    try:
        with transaction.atomic():
            accept_session(
                participant=participant,
                participant_kwargs=participant_kwargs,
                references=references,
            )
            if not get_adapter(session.ritual).should_auto_fire(session=session):
                return False
            try:
                fire_session(session=session)
            except ThresholdNotMetError:
                return False
            return True
    except SESSION_REFUSALS:
        # The shared row still holds what was rolled back, and a refresh reads the same row.
        # The session keeps that row too, in the list the web view filled.
        participant.flush_from_cache(force=True)
        session.__dict__.pop("participants_cached", None)
        raise


def decline_session(*, participant: RitualSessionParticipant) -> None:
    """Transition participant INVITED→DECLINED.

    If the decline drops accepts below the ritual's threshold, the entire
    session is deleted in the same transaction (CASCADE wipes participants
    and references).

    Race prevented: two concurrent declines on the same participant.
    select_for_update on the character's rows serializes; second decline sees
    DECLINED state and raises SessionNotInPendingError.
    """
    with transaction.atomic():
        locked = _lock_unanswered(participant)
        locked.state = ParticipantState.DECLINED
        locked.responded_at = timezone.now()
        locked.save()
        if not _threshold_can_still_be_met(locked.session):
            locked.session.delete()


def _threshold_can_still_be_met(session: RitualSession) -> bool:
    """Determine whether the session has any path to a successful fire.

    Called inside the decline_session transaction after a state change. The
    .values_list call is on the participants related manager but it's
    intentional in-mutator iteration — we need fresh DB state, not cached
    handler reads (per spec §3.9 carve-out for in-transaction iteration).
    """
    rule = session.ritual.participation_rule
    states = list(session.participants.values_list("state", flat=True))
    accepts = sum(1 for s in states if s == ParticipantState.ACCEPTED)
    declines = sum(1 for s in states if s == ParticipantState.DECLINED)
    invited = sum(1 for s in states if s == ParticipantState.INVITED)
    if rule == ParticipationRule.FORMATION:
        # All must accept; any decline kills it; ≥2 accepts required:
        if declines > 0:
            return False
        return accepts + invited >= _FORMATION_MIN_PARTICIPANTS
    if rule == ParticipationRule.INDUCTION:
        # Majority of respondents, ≥2 accepts. Best-case = current accepts +
        # all remaining INVITED accept:
        best_accepts = accepts + invited
        return best_accepts >= _FORMATION_MIN_PARTICIPANTS and best_accepts > declines
    if rule == ParticipationRule.BILATERAL:
        # Exactly 2; any decline kills it.
        if declines > 0:
            return False
        return accepts + invited == _FORMATION_MIN_PARTICIPANTS
    return True  # SINGLE_ACTOR sessions shouldn't exist; permissive default


def fire_session(*, session: RitualSession) -> object:
    """Dispatch the ritual's service_function_path and delete the session.

    Race prevented: two concurrent fires creating duplicate domain rows.
    select_for_update on the session row serializes; loser sees DoesNotExist
    when it tries to acquire the lock on a row that's been deleted.
    """
    from world.magic.services.ritual_pool import pool_total, resolve_pool_gate  # noqa: PLC0415

    with transaction.atomic():
        locked = RitualSession.objects.select_for_update().get(pk=session.pk)
        locked.refresh_from_db()
        _refuse_expired(locked)
        # Threshold check using the locked row's current participant states:
        if not _threshold_currently_met(locked):
            raise ThresholdNotMetError
        # #3001 pool gate: an underfilled pool rolls the deficit check; a fizzle
        # consumes the session AND the pool (the rite happened, and it died) —
        # deleting inside this transaction, raising after it commits.
        gate = resolve_pool_gate(
            ritual=locked.ritual,
            performer_sheet=locked.initiator,
            pool=pool_total(locked),
        )
        if not gate.proceeded:
            locked.delete()
        else:
            if locked.ritual.anima_requirement > 0:
                # Stash the gate outcome where service functions already read
                # session metadata, so a spectacular fill is visible to the rite.
                # Folk rites (requirement 0) keep their kwargs untouched.
                locked.session_kwargs = {
                    **locked.session_kwargs,
                    "anima_pool": {"spectacular": gate.spectacular, "deficit": gate.deficit},
                }
                locked.save(update_fields=["session_kwargs"])
            # Resolve the dispatched service via importlib:
            module_path, _, fn_name = locked.ritual.service_function_path.rpartition(".")
            module = importlib.import_module(module_path)
            fn = getattr(module, fn_name)  # noqa: GETATTR_LITERAL — dynamic importlib resolution; loud
            # Call the dispatched service. If it raises, transaction rolls back
            # and the session stays alive for the initiator to retry or cancel.
            result = fn(session=locked)
            others = locked.participants.filter(state=ParticipantState.ACCEPTED).exclude(
                character_sheet=locked.initiator
            )
            _tell(
                [row.character_sheet for row in others.select_related("character_sheet")],
                f"The ritual you joined is performed: {locked.ritual.player_name}.",
            )
            # Delete the session in the same transaction (CASCADE wipes participants
            # and references):
            locked.delete()
            return result
    raise RitualFizzledError


def _threshold_currently_met(session: RitualSession) -> bool:
    """The companion to _threshold_can_still_be_met — checks current state.

    .values_list() is intentional in-mutator iteration per spec §3.9 carve-out.
    """
    rule = session.ritual.participation_rule
    states = list(session.participants.values_list("state", flat=True))
    accepts = sum(1 for s in states if s == ParticipantState.ACCEPTED)
    declines = sum(1 for s in states if s == ParticipantState.DECLINED)
    invited = sum(1 for s in states if s == ParticipantState.INVITED)
    if rule == ParticipationRule.FORMATION:
        return invited == 0 and declines == 0 and accepts >= _FORMATION_MIN_PARTICIPANTS
    if rule == ParticipationRule.INDUCTION:
        return accepts > declines and accepts >= _FORMATION_MIN_PARTICIPANTS
    if rule == ParticipationRule.BILATERAL:
        return invited == 0 and declines == 0 and accepts == _FORMATION_MIN_PARTICIPANTS
    return False  # SINGLE_ACTOR shouldn't reach here


def cancel_session(*, session: RitualSession) -> None:
    """Initiator-only — delete the session.

    Race prevented: cancel + fire racing each other; cancel + cancel double-click.
    select_for_update locks the session row so the second caller sees
    DoesNotExist (which the API layer translates to 404).
    """
    with transaction.atomic():
        locked = RitualSession.objects.select_for_update().get(pk=session.pk)
        locked.delete()


def _create_reference_from_spec(
    *,
    session: RitualSession,
    participant: RitualSessionParticipant | None,
    spec: RitualSessionReferenceSpec,
) -> RitualSessionReference:
    return RitualSessionReference.objects.create(
        session=session,
        participant=participant,
        kind=spec.kind,
        ref_covenant=spec.ref_covenant,
        ref_covenant_role=spec.ref_covenant_role,
        ref_organization=spec.ref_organization,
    )
