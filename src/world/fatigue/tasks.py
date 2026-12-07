"""Periodic tasks for the fatigue system."""

from __future__ import annotations

import logging

from django.db.models import Q

from world.fatigue.models import FatiguePool
from world.fatigue.services import regain_fatigue, regain_targets

logger = logging.getLogger("world.fatigue.tasks")


def fatigue_regain_task() -> None:
    """Every 8 in-character hours: each character regains a share of capacity (#5381).

    Ruling 56. Runs for every character whose fatigue row holds any fatigue, in a scene or
    out of one, in a fight or out of one, played or not: the population is every
    ``FatiguePool`` row, as the wipe it replaces had, less the rows with nothing to regain.
    Each gets one regain (``regain_fatigue``) however much in-character time passed since
    the last run: the scheduler runs a due task once, so a clock jumped forward by a month
    gives one regain and not ninety.
    """
    pools = FatiguePool.objects.filter(
        Q(physical_current__gt=0) | Q(social_current__gt=0) | Q(mental_current__gt=0)
    ).select_related("character_sheet")
    targets = regain_targets()
    regained = 0
    for pool in pools:
        if regain_fatigue(pool.character_sheet, targets=targets):
            regained += 1
    logger.info("Fatigue regain: %d characters regained fatigue", regained)
