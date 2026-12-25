"""Technique learning progress meter services (#2711).

contribute_to_technique_progress: the per-session training function. Spends
AP, adds meter-progress points, enforces the weekly cap, and mints the
CharacterTechnique when the meter fills.

is_cross_path_learning: the style-comparison helper used at meter creation
to determine whether the cross-path multiplier applies.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from django.db import transaction

from world.magic.exceptions import WeeklyTrainingCapExceeded
from world.magic.models import TechniqueProgress, TechniqueProgressWeekly
from world.magic.services.gift_acquisition import (
    get_gift_acquisition_config,
    magic_learning_ap_cost_surcharge_percent,
)

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.game_clock.models import GameWeek
    from world.roster.models import RosterTenure


def is_cross_path_learning(
    teacher_tenure: RosterTenure | None,
    learner_sheet: CharacterSheet,
) -> bool:
    """Whether the teacher's Path.style differs from the learner's (#2711).

    Returns True only when both teacher and learner have a non-null
    ``Path.style`` and they differ. Fail-open: null style on either side,
    or no teacher, → False. Mirrors ADR-0164's philosophy and the existing
    ``magic_learning_ap_cost_surcharge_percent`` defensive-tolerance convention.
    """
    if teacher_tenure is None:
        return False

    from world.progression.selectors import current_path_for_character  # noqa: PLC0415

    teacher_path = current_path_for_character(teacher_tenure.character)
    learner_path = current_path_for_character(learner_sheet.character)

    if teacher_path is None or learner_path is None:
        return False

    if teacher_path.style_id is None or learner_path.style_id is None:
        return False

    return teacher_path.style_id != learner_path.style_id


@transaction.atomic
def contribute_to_technique_progress(
    sheet: CharacterSheet,
    progress: TechniqueProgress,
    dev_points: int,
    *,
    ap_to_spend: int | None = None,
    game_week: GameWeek | None = None,
):
    """Invest AP toward an in-progress technique meter (#2711, #2727).

    Spends AP (with the Unbound surcharge applied), adds meter-progress
    points, enforces the weekly cap, and mints the CharacterTechnique when
    the meter fills.

    Args:
        sheet: The learner's CharacterSheet.
        progress: The TechniqueProgress meter to contribute toward.
        dev_points: Meter-progress points (dev points) to contribute.
        ap_to_spend: AP to charge (with surcharge). When None (default),
            derived from dev_points (original #2711 behavior). When set,
            decouples AP cost from dev-point yield — the check-based training
            wrapper (#2727) uses this so a botch spends full AP but credits
            0 dev points.
        game_week: Optional GameWeek; resolved from the current game week
            if not provided.

    Returns:
        The minted CharacterTechnique if the meter filled, None otherwise.

    Every refusal comes before the spend (#5765): a rollback does not put the cached action
    points back (ADR-0008).

    Raises:
        WeeklyTrainingCapExceeded: If the weekly cap is already reached.
        MagicError, ValueError: The session would finish the meter and the technique cannot be
            learned (``enforce_can_learn``), or the learner is short of action points.
        TechniqueProgress.DoesNotExist: Another session finished the meter first.
    """
    from world.action_points.models import ActionPointPool  # noqa: PLC0415
    from world.game_clock.week_services import get_current_game_week  # noqa: PLC0415
    from world.magic.exceptions import MagicError  # noqa: PLC0415

    if game_week is None:
        game_week = get_current_game_week()

    config = get_gift_acquisition_config()

    # Held to the end of the session, so two sessions on one meter take turns.
    progress = TechniqueProgress.objects.select_for_update().get(pk=progress.pk)

    # 1. Compute effective weekly cap.
    if progress.is_cross_path and config.cross_path_cap_divisor > 1:
        effective_cap = config.weekly_training_cap // config.cross_path_cap_divisor
    else:
        effective_cap = config.weekly_training_cap

    # 2. Get-or-create the weekly tracker.
    weekly, _created = TechniqueProgressWeekly.objects.select_for_update().get_or_create(
        character_sheet=sheet,
        technique=progress.technique,
        game_week=game_week,
        defaults={"points_contributed": 0},
    )

    # 3. Check weekly cap.
    if weekly.points_contributed >= effective_cap:
        msg = f"You've trained as much as you can this week ({effective_cap} points)."
        raise WeeklyTrainingCapExceeded(msg)

    # 4. Clamp the dev-point contribution to remaining weekly allowance.
    clamped = min(dev_points, effective_cap - weekly.points_contributed)

    # 4b. A session that would finish the meter asks first whether the technique can be learned.
    _enforce_can_finish(progress, clamped)

    # 5. Compute AP to spend (with Unbound surcharge).
    if ap_to_spend is None:
        ap_base = clamped
    else:
        ap_base = ap_to_spend
    surcharge_percent = magic_learning_ap_cost_surcharge_percent(sheet)
    ap_to_spend_actual = math.ceil(ap_base * (100 + surcharge_percent) / 100)

    # 6. Spend AP.
    pool = ActionPointPool.get_or_create_for_character(sheet.character)
    if not pool.can_afford(ap_to_spend_actual):
        msg = f"Insufficient action points (need {ap_to_spend_actual}, have {pool.current})."
        raise MagicError(msg)
    if not pool.spend(ap_to_spend_actual):
        msg = f"Insufficient action points (need {ap_to_spend_actual})."
        raise MagicError(msg)

    # 7. Update weekly tracker.
    weekly.points_contributed += clamped
    weekly.save(update_fields=["points_contributed"])

    # 8. Add to meter (atomic) and mint on full.
    return credit_technique_progress(progress, clamped)


def _scaled_points(progress: TechniqueProgress, points: int) -> int:
    """What ``points`` add to the meter, at the learn rate of the learner's main affinity."""
    from world.magic.services.drift import learn_rate_percent  # noqa: PLC0415

    scaled = points * learn_rate_percent(progress.character_sheet) // 100
    # A positive award is never scaled down to nothing: a slow learner still learns something.
    return max(scaled, 1) if points > 0 else scaled


def _enforce_can_finish(progress: TechniqueProgress, points: int) -> None:
    """If ``points`` would fill the meter, raise the reason the technique cannot be learned."""
    from world.magic.services.technique_acquisition import enforce_can_learn  # noqa: PLC0415

    if progress.points_accumulated + _scaled_points(progress, points) < progress.total_required:
        return
    enforce_can_learn(
        progress.character_sheet, progress.technique, starting=False, check_prerequisites=False
    )


def _mint_if_full(sheet: CharacterSheet, progress: TechniqueProgress):
    """Mint the technique and consume the meter once it is full; else None.

    completing_progress=True (#4097 fix round 2): the prerequisite check already ran when
    this meter was created (charge_and_learn, or learn_technique's own ap_cost>0 branch),
    so don't re-gate a meter the character has already paid into.
    """
    from world.magic.services.technique_acquisition import learn_technique  # noqa: PLC0415

    if progress.points_accumulated < progress.total_required:
        return None
    ct = learn_technique(
        sheet,
        progress.technique,
        source=progress.source,
        ap_cost=0,
        completing_progress=True,
    )
    progress.delete()
    return ct


@transaction.atomic
def credit_technique_progress(progress: TechniqueProgress, points: int):
    """Add ``points`` to a training meter, minting the technique if it fills (#4501).

    The add-points and mint-on-full steps of ``contribute_to_technique_progress``, on their
    own: it charges no action points and writes no weekly tracker, because the caller (a
    trial's own cost) paid for the points. Whether trial points count toward the weekly
    training cap is Apostate's call (#4343, "For Apostate" item 2); today they do not.

    ``points`` are scaled once here by the learn rate of the learner's main affinity (#5181),
    the single place any training progress is written, to at least 1 for a positive award; the
    weekly cap and action point cost above ``contribute_to_technique_progress`` keep counting the
    unscaled points.

    Returns the minted ``CharacterTechnique`` if the meter filled, else None.
    """
    progress = TechniqueProgress.objects.select_for_update().get(pk=progress.pk)
    # Before the meter moves, so a refusal leaves the cached meter as it was (#5765).
    _enforce_can_finish(progress, points)
    progress.points_accumulated += _scaled_points(progress, points)
    progress.save(update_fields=["points_accumulated", "updated_at"])
    return _mint_if_full(progress.character_sheet, progress)
