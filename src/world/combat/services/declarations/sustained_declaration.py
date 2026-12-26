"""Declaring sustained rituals and technique sustains."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from world.combat.constants import ParticipantStatus, SustainedKind
from world.combat.models import CombatParticipant, CombatRoundAction, SustainedAction
from world.combat.services.encounter.sustained_absorption import roll_sustained_absorption_budget
from world.combat.services.npc.sustained_narration import _broadcast_sustained_telegraph
from world.scenes.constants import RoundStatus

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.magic.models import Ritual, Technique


def _sync_sustained_technique_declaration(
    participant: CombatParticipant,
    action: CombatRoundAction,
    technique: Technique | None,
) -> SustainedAction | None:
    """Create this round's SustainedAction commitment for *technique* if it winds up (#2705).

    ``declare_action`` calls it for every declaration, after ``upsert_round_action`` has
    deleted the wind-up of an earlier declaration of the round, so a second row never
    stacks. A row is created only when ``technique`` is set and
    ``technique.windup_rounds > 0``, and Concentration is rolled
    (``roll_sustained_absorption_budget``) each time one is.
    """
    if technique is None or technique.windup_rounds <= 0:
        return None
    encounter = participant.encounter

    budget, outcome = roll_sustained_absorption_budget(participant, level=technique.level)
    sustained = SustainedAction.objects.create(
        encounter=encounter,
        participant=participant,
        sustained_kind=SustainedKind.TECHNIQUE,
        technique=technique,
        declared_action=action,
        declared_round=encounter.round_number,
        resolves_round=encounter.round_number + technique.windup_rounds,
        absorption_budget=budget,
        outcome_snapshot=outcome,
    )
    _broadcast_sustained_telegraph(sustained)
    return sustained


def _drop_declared_rally(participant: CombatParticipant, round_number: int) -> None:
    """Clear this round's declared Rally: a sustained ritual holds the whole turn (#3771)."""
    action = CombatRoundAction.objects.filter(
        participant=participant, round_number=round_number, rally_target__isnull=False
    ).first()
    if action is None:
        return
    action.rally_target = None
    action.rally_resonance = None
    action.save(update_fields=["rally_target", "rally_resonance"])


def try_declare_sustained_ritual(
    *,
    sheet: CharacterSheet,
    ritual: Ritual,
    kwargs: dict[str, Any],
) -> SustainedAction | None:
    """Defer a combat-cast ritual across rounds instead of dispatching now (#2705, Task 5).

    Called by ``PerformRitualAction.execute()`` after components are validated
    and consumed (so a broken commitment is genuinely spent — components are
    never refunded, mirroring ``_mature_one_sustained_action``'s TECHNIQUE
    ruling) and before dispatch. Returns ``None`` — "not sustained, dispatch
    immediately as today" — unless ALL of the following hold:

    - the performer resolves to an ACTIVE ``CombatParticipant`` whose
      encounter is currently DECLARING;
    - ``ritual.check_config_or_none`` is not ``None`` and its
      ``sustained_rounds > 0``;
    - ``kwargs`` is empty (see below);
    - the participant is not already holding an earlier-round commitment —
      mirrors ``_validate_no_pending_sustained``'s D2 guard
      (``declared_round < round_number``, ``resolves_round >= round_number``).
      Unlike that function this does not raise: a ritual invocation is not
      the round-declaration seam, so blocking it outright would strand the
      components already consumed inside the same atomic transaction. Instead
      it falls through to immediate dispatch, same as any other inert case —
      a player cannot stack two parallel sustained commitments, but a ritual
      cast while one is already pending simply isn't deferred.

    **The ADR-0007 kwargs guard.** A ``SustainedAction`` is a DB row with
    fixed columns; persisting an arbitrary per-cast kwargs dict to replay at
    maturation would need a JSON field, which ADR-0007 forbids. A ritual
    invoked with non-empty kwargs (e.g. a ``thread`` target) therefore cannot
    be deferred — it dispatches immediately, exactly as it would outside
    combat. Rituals authored with ``sustained_rounds > 0`` are expected to be
    no-kwargs SERVICE/FLOW calls for this reason.

    When it fires: rolls the absorption budget once
    (``roll_sustained_absorption_budget``, the same helper the TECHNIQUE
    declaration path uses), creates the ``SustainedAction`` (kind RITUAL,
    ``declared_action=None`` — a ritual is declared through
    ``PerformRitualAction``, not the combat round-declaration seam),
    broadcasts the telegraph, and returns the row. As ``upsert_round_action``
    does for a technique's row, any
    existing ``SustainedAction`` for ``(participant, declared_round=this
    round)`` is replaced, never stacked, so re-performing the ritual the same
    round does not accumulate duplicate commitments.
    """
    if kwargs:
        return None

    check_config = ritual.check_config_or_none
    if check_config is None or check_config.sustained_rounds <= 0:
        return None

    participant = (
        CombatParticipant.objects.filter(
            character_sheet=sheet,
            status=ParticipantStatus.ACTIVE,
        )
        .select_related("encounter")
        .first()
    )
    if participant is None:
        return None

    encounter = participant.encounter
    if encounter.status != RoundStatus.DECLARING:
        return None

    # ``resolves_round__gte``, not ``__gt``: a commitment maturing THIS round is
    # still being held during DECLARING — ``resolve_round`` has not run yet, so
    # it has not matured. With ``__gt`` a player could stack a second live
    # commitment on their own maturation round, which the "cannot stack two
    # parallel commitments" invariant below forbids. Same off-by-one that made
    # ``_validate_no_pending_sustained`` crash ``resolve_round``.
    already_holding = SustainedAction.objects.filter(
        participant=participant,
        declared_round__lt=encounter.round_number,
        resolves_round__gte=encounter.round_number,
    ).exists()
    if already_holding:
        return None

    SustainedAction.objects.filter(
        participant=participant, declared_round=encounter.round_number
    ).delete()
    _drop_declared_rally(participant, encounter.round_number)

    budget, outcome = roll_sustained_absorption_budget(participant)
    sustained = SustainedAction.objects.create(
        encounter=encounter,
        participant=participant,
        sustained_kind=SustainedKind.RITUAL,
        ritual=ritual,
        declared_action=None,
        declared_round=encounter.round_number,
        resolves_round=encounter.round_number + check_config.sustained_rounds,
        absorption_budget=budget,
        outcome_snapshot=outcome,
    )
    _broadcast_sustained_telegraph(sustained)
    # Declaring the ritual makes its performer ready, and the web performs it without the
    # dispatcher, which would ask (#5753).
    from world.combat.services.encounter.readiness import ask_on_commit  # noqa: PLC0415

    ask_on_commit(encounter)
    return sustained
