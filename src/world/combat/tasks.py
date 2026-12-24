"""Combat timer task for auto-resolving timed rounds."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
import logging

from django.db import transaction
from django.utils import timezone

from world.combat.constants import PaceMode
from world.combat.models import CombatEncounter
from world.combat.services.encounter.readiness import resolve_or_put_back, would_fail_again
from world.scenes.constants import RoundStatus

logger = logging.getLogger(__name__)


@contextmanager
def _logged_and_left(message: str, encounter_id: int) -> Iterator[None]:
    """An error in one fight is logged and never stops the timer for the others.

    A configuration error (a technique with no action_template) would recur every tick, so a
    round that failed waits until its declarations change (``would_fail_again``).
    """
    try:
        yield
    except Exception:
        logger.exception(message, encounter_id)


def check_and_resolve_timed_encounters() -> list[int]:
    """Find expired timed encounters and auto-resolve them.

    Called periodically by the game clock scheduler. Queries for
    DECLARING encounters in TIMED mode past their deadline, then
    resolves each one individually. Each encounter is locked and
    resolved in its own transaction to prevent one failure from
    blocking others.

    First asks each fight that waits for a lost connection whether it still has to (#5770).

    Returns list of resolved encounter IDs.
    """
    from world.combat.services.encounter.pause import go_on_if_everyone_is_back  # noqa: PLC0415

    for waiting in CombatEncounter.objects.filter(
        is_paused=True, paused_for_absence=True, completed_at__isnull=True
    ):
        with _logged_and_left("Failed to ask whether encounter %d still waits", waiting.pk):
            go_on_if_everyone_is_back(waiting)

    now = timezone.now()

    # Find candidates without locking
    candidate_ids = list(
        CombatEncounter.objects.filter(
            status=RoundStatus.DECLARING,
            pace_mode=PaceMode.TIMED,
            is_paused=False,
            round_started_at__isnull=False,
        ).values_list("pk", flat=True)
    )

    resolved_ids: list[int] = []
    for enc_id in candidate_ids:
        with _logged_and_left("Failed to auto-resolve encounter %d", enc_id):
            try:
                with transaction.atomic():
                    enc = CombatEncounter.objects.select_for_update().get(
                        pk=enc_id,
                        status=RoundStatus.DECLARING,  # Re-check under lock
                        is_paused=False,
                    )
                    counts_from = max(
                        enc.round_started_at, enc.timer_restarted_at or enc.round_started_at
                    )
                    deadline = counts_from + timedelta(minutes=enc.pace_timer_minutes)
                    if now >= deadline and not would_fail_again(enc):
                        resolve_or_put_back(enc)
                        resolved_ids.append(enc_id)
                        logger.info(
                            "Auto-resolved timed encounter %d (round %d)",
                            enc.pk,
                            enc.round_number,
                        )
            except CombatEncounter.DoesNotExist:
                pass  # Already resolved by GM or status changed

    return resolved_ids
