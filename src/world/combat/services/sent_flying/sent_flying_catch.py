"""Catching a sent-flying target."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db.models import Q

from world.combat.constants import CombatManeuver, ParticipantStatus
from world.combat.models import CombatParticipant, CombatRoundAction
from world.scenes.constants import RoundStatus

if TYPE_CHECKING:
    from typeclasses.characters import Character


def _try_catch_sent_flying(participant: CombatParticipant) -> Character | None:
    """Find and fire the first eligible armed INTERPOSE to catch a Sent Flying victim.

    Same query shape as :func:`_try_interpose` (an armed INTERPOSE this round
    whose ``focused_ally_target`` is *participant* or ``None``), restricted to
    ACTIVE participants who can act (``can_act``: one knocked unconscious since
    she declared catches no one) and excluding self-interpose. There is no cap
    (#4676): the catch counts as one more of the interposer's
    ``reactions_used`` this round. It deliberately never calls
    ``dispatch_interpose``/the mundane or technique challenge chain: that
    machinery grades HOW MUCH of a landing hit's *amount* a block reduces,
    which has no meaning for a mid-air catch (a binary rescue, not gradeable
    damage mitigation). "Fires" here means the SAME thing
    ``_dispatch_interpose_action``'s docstring documents for the mundane path:
    an attempt, independent of any roll. Only one guardian
    is ever queried (the first eligible), so
    ``combat.constants.ABSORPTION_CAP_PER_MOMENT`` — built for multiple
    interceptors answering ONE ``DamagePreApplyPayload`` — has no second
    attempt to cap here; not consulted (documented v1 scope, #2638).

    Returns the catching Character on fire, or None (no eligible/budget-
    exhausted guardian (who is told privately, #3574): the marker stays for
    explicit resolution).
    """
    from world.vitals.services import can_act  # noqa: PLC0415

    encounter = participant.encounter
    if encounter.status != RoundStatus.RESOLVING:
        return None

    # Q(...) | Q(...), not `focused_ally_target__in=[participant, None]`: the
    # latter silently drops the None entry (Django compiles field__in with a
    # None member to a bare `IN (x)`, never `x OR field IS NULL`) — see the
    # bug-fix note on _try_interpose's identical query, discovered while
    # writing this sibling (#2638).
    actions = (
        CombatRoundAction.objects.filter(
            Q(focused_ally_target=participant) | Q(focused_ally_target__isnull=True),
            participant__encounter=encounter,
            round_number=encounter.round_number,
            maneuver=CombatManeuver.INTERPOSE,
            participant__status=ParticipantStatus.ACTIVE,
        )
        .exclude(participant=participant)
        .select_related("participant__character_sheet__character")
        .order_by("pk")
    )
    action = next((a for a in actions if can_act(a.participant.character_sheet)), None)
    if action is None:
        return None

    interposer = action.participant
    # No cap (#4676): a catch is one more reaction this round.
    interposer.reactions_used += 1
    interposer.save(update_fields=["reactions_used"])
    return interposer.character_sheet.character
