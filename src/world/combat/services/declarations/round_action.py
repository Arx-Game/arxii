"""The one write every round declaration makes to a participant's round row (#4154)."""

from __future__ import annotations

from typing import Any

from world.combat.models import CombatParticipant, CombatRoundAction, RoundChallengeDeclaration


def upsert_round_action(
    participant: CombatParticipant, round_number: int, *, defaults: dict[str, Any]
) -> tuple[CombatRoundAction, bool]:
    """Create or replace *participant*'s round row with a new declaration.

    A declaration replaces the whole action, so the volatile object an earlier cast was
    aimed at is cleared unless ``defaults`` names one. Without this every writer would have
    to remember it, and a Charge declared after a cast at lamp oil would set the oil off.
    An object action declared earlier this round (a ``RoundChallengeDeclaration``, such as
    a set-off) is the action being replaced, so it is deleted: a character never has two
    actions in one round (#4574). A rider that keeps the main action (a Rally) does not
    come through here.

    The check context the replaced action carried (#5381: the goal, like or struggle its
    roll was about, and a reverie to spend on it) is dropped for the same reason: the
    player gave it to the action being replaced. Nothing was drawn or taken for it. A
    caller whose new declaration carries one stores it after this returns
    (``CombatRoundContext``).
    """
    RoundChallengeDeclaration.objects.filter(
        participant=participant, round_number=round_number
    ).delete()
    action, created = CombatRoundAction.objects.update_or_create(
        participant=participant,
        round_number=round_number,
        defaults={"volatile_object_target": None, **defaults},
    )
    if not created:
        from world.quirks.check_context import store_check_context  # noqa: PLC0415

        store_check_context(None, combat_round_action=action)
    return action, created


def object_action_participant_ids(participant_ids: list[int], round_number: int) -> set[int]:
    """Which of *participant_ids* declared an object action this round, in one query (#4154).

    An object action (a set-off, or any action on an object) is a ``RoundChallengeDeclaration``
    with no ``CombatRoundAction`` to carry it. It is the participant's declared action for the
    round, and it counts as ready: the row has no ready flag of its own, and declaring it is
    the commitment. Every reader that asks "has this participant declared" or "are they ready"
    adds these ids to the round actions it reads (held back, readiness, Ready, compulsions).
    """
    return set(
        RoundChallengeDeclaration.objects.filter(
            participant_id__in=participant_ids, round_number=round_number
        ).values_list("participant_id", flat=True)
    )


def has_declared_this_round(participant: CombatParticipant, round_number: int) -> bool:
    """Whether *participant* declared anything this round: a round action or an object action.

    The single-participant form of the round-action and :func:`object_action_participant_ids`
    question every "did they declare" reader asks (#4154).
    """
    return (
        CombatRoundAction.objects.filter(
            participant=participant, round_number=round_number
        ).exists()
        or RoundChallengeDeclaration.objects.filter(
            participant=participant, round_number=round_number
        ).exists()
    )
