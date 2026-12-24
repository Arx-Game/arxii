"""Tell the open pages of a mission's party that the mission changed (#5686).

The web client keeps its journal for minutes, and most of what changes a mission is not
the player's own click in a mission panel: a ritual learned, a thread woven, another
member's vote, a fight that ends, a mission accepted from an NPC. A slim
``mission_changed`` message goes out once the change is saved and the client fetches the
journal and the open step again, as combat does (``combat_encounter_state``, ADR-0095).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction

if TYPE_CHECKING:
    from world.missions.models import MissionInstance


def notify_mission_changed_on_commit(instance: MissionInstance) -> None:
    """Ping everyone on ``instance`` once the current transaction commits.

    ``robust``: a ping that fails is logged, and never undoes the step or stops the
    other work waiting for the same commit.
    """
    transaction.on_commit(lambda: _notify_mission_changed(instance), robust=True)


def _notify_mission_changed(instance: MissionInstance) -> None:
    """``msg`` reaches only the sessions playing a character. A page whose connection was down
    fetches its missions again when it is back (``markConnectionReady``, useGameSocket.ts)."""
    for participant in instance.participants.select_related("character__character"):
        participant.character.character.msg(mission_changed=((), {}))
