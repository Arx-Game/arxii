"""The one write every round declaration makes to a participant's round row (#4154)."""

from __future__ import annotations

from typing import Any

from world.combat.models import CombatParticipant, CombatRoundAction


def upsert_round_action(
    participant: CombatParticipant, round_number: int, *, defaults: dict[str, Any]
) -> tuple[CombatRoundAction, bool]:
    """Create or replace *participant*'s round row with a new declaration.

    A declaration replaces the whole action, so the volatile object an earlier cast was
    aimed at is cleared unless ``defaults`` names one. Without this every writer would have
    to remember it, and a Charge declared after a cast at lamp oil would set the oil off.
    A rider that keeps the main action (a Rally) does not come through here.
    """
    return CombatRoundAction.objects.update_or_create(
        participant=participant,
        round_number=round_number,
        defaults={"volatile_object_target": None, **defaults},
    )
