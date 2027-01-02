"""The one write every round declaration makes to a participant's round row (#4154)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django.db.models import Q

from world.combat.constants import CombatManeuver, ParticipantStatus, SustainedKind
from world.combat.models import (
    ClashContributionDeclaration,
    CombatEncounter,
    CombatParticipant,
    CombatRoundAction,
    RoundChallengeDeclaration,
    SustainedAction,
)
from world.combat.services.declarations.declaration_validation import (
    _validate_no_pending_sustained,
    refuse_own_body,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from django.db.models import QuerySet


def upsert_round_action(
    participant: CombatParticipant, round_number: int, *, defaults: dict[str, Any]
) -> tuple[CombatRoundAction, bool]:
    """Create or replace *participant*'s round row with a new declaration.

    A declaration replaces the whole action, so the volatile object an earlier cast was
    aimed at is cleared unless ``defaults`` names one. Without this every writer would have
    to remember it, and a Charge declared after a cast at lamp oil would set the oil off.
    An object action declared earlier this round (a ``RoundChallengeDeclaration``, such as
    a set-off) is the action being replaced, so it is deleted: a character never has two
    actions in one round (#4574). So is the wind-up of a technique declared this round
    (#2705): left in place it would hold the fighter busy, and the new action would never
    happen. A ritual's row stays, because its components are already spent. A rider that
    keeps the main action (a Rally) does not come through here.

    While a technique or ritual of an earlier round is still held together, every
    declaration is refused (``_validate_no_pending_sustained``, a ``ValueError``). So is one
    whose opponent is the fighter's own body (``refuse_own_body``).

    The check context the replaced action carried (#5381: the goal, like or struggle its
    roll was about, and a reverie to spend on it) is dropped for the same reason: the
    player gave it to the action being replaced. Nothing was drawn or taken for it. A
    caller whose new declaration carries one stores it after this returns
    (``CombatRoundContext``).

    The opponents the replaced action had picked as its group (``extra_targets``, the
    ``CombatRoundActionTarget`` rows) are dropped for the same reason. A cast that names a
    group writes its rows after this returns, and a passive added to a focused cast writes
    that cast's group back (``CombatRoundContext``).
    """
    _validate_no_pending_sustained(participant, participant.encounter)
    refuse_own_body(participant, defaults.get("focused_opponent_target"))
    RoundChallengeDeclaration.objects.filter(
        participant=participant, round_number=round_number
    ).delete()
    SustainedAction.objects.filter(
        participant=participant,
        declared_round=round_number,
        sustained_kind=SustainedKind.TECHNIQUE,
    ).delete()
    action, created = CombatRoundAction.objects.update_or_create(
        participant=participant,
        round_number=round_number,
        defaults={"volatile_object_target": None, **defaults},
    )
    if not created:
        from world.quirks.check_context import store_check_context  # noqa: PLC0415

        store_check_context(None, combat_round_action=action)
        action.extra_targets.all().delete()
    return action, created


def declared_maneuvers(encounter: CombatEncounter, maneuver: str) -> QuerySet[CombatRoundAction]:
    """This round's declarations of ``maneuver`` by ACTIVE participants, oldest first."""
    return (
        CombatRoundAction.objects.filter(
            participant__encounter=encounter,
            participant__status=ParticipantStatus.ACTIVE,
            round_number=encounter.round_number,
            maneuver=maneuver,
        )
        .select_related("participant__character_sheet__character")
        .order_by("pk")
    )


def interposes_guarding(ward: CombatParticipant) -> QuerySet[CombatRoundAction]:
    """This round's Interpose declarations that cover ``ward``: those naming her, and those
    guarding anyone. Her own covers nobody here.

    ``Q | Q``, not ``focused_ally_target__in=[ward, None]``: Django drops the ``None`` from an
    ``__in`` list, so a guard-anyone declaration would never match (#2638).
    """
    return (
        declared_maneuvers(ward.encounter, CombatManeuver.INTERPOSE)
        .filter(Q(focused_ally_target=ward) | Q(focused_ally_target__isnull=True))
        .exclude(participant=ward)
    )


def first_able(actions: Iterable[CombatRoundAction]) -> CombatRoundAction | None:
    """The first of ``actions`` whose maker can still act.

    Someone knocked unconscious since declaring is still ACTIVE, and helps nobody (#6236).
    """
    from world.vitals.services import can_act  # noqa: PLC0415

    return next((a for a in actions if can_act(a.participant.character_sheet)), None)


def object_action_participant_ids(encounter: CombatEncounter, round_number: int) -> set[int]:
    """Which participants declared an action this round that has no ``CombatRoundAction``
    and is ready when declared (#4154).

    An object action (a set-off, or any action on an object) is a ``RoundChallengeDeclaration``;
    a ritual that takes several rounds is a ``SustainedAction`` (#5753). Either is the
    participant's declared action for the round, and it counts as ready: the row has no ready
    flag of its own, and declaring it is the commitment. Every reader that asks "has this
    participant declared" or "are they ready" adds these ids to the round actions it reads
    (held back, readiness, Ready, compulsions).
    """
    object_actions = {
        row.participant_id
        for row in encounter.cached_challenge_declarations
        if row.round_number == round_number
    }
    rituals = {
        row.participant_id
        for row in encounter.cached_sustained_actions
        if row.declared_round == round_number and row.sustained_kind == SustainedKind.RITUAL
    }
    return object_actions | rituals


def has_joined_a_clash(participant: CombatParticipant, round_number: int) -> bool:
    """Whether *participant* put their action into a clash this round (#5753).

    A ``ClashContributionDeclaration`` has no ready flag, and a player may add to more than
    one clash, so it is declared but not yet ready.
    """
    return ClashContributionDeclaration.objects.filter(
        participant=participant, round_number=round_number
    ).exists()


def has_declared_this_round(participant: CombatParticipant, round_number: int) -> bool:
    """Whether *participant* declared anything this round: a round action, an action with no
    row of its own, or a part in a clash.

    The single-participant form of the round-action and :func:`object_action_participant_ids`
    question every "did they declare" reader asks (#4154).
    """
    return (
        CombatRoundAction.objects.filter(
            participant=participant, round_number=round_number
        ).exists()
        or participant.pk in object_action_participant_ids(participant.encounter, round_number)
        or has_joined_a_clash(participant, round_number)
    )
