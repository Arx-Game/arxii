"""The one Rally: one roll and one set of outcome rows, in a scene or a fight (#5353, #5354).

Rally used to be two things: a scene action that helped a friend against a condition, and a
combat maneuver that inspired an ally and surged her. The maintainer ruled them one action
(2026-11-30): "it should just be an action and whether it's used in a scene or in combat is
just contextual and determines how often it can be used." Steadying a compelled ally folds
into it too (``world.combat.services.reactions.steadiers_for``).

This module holds what both contexts share: which roll a Rally makes (``rally_check``), and
what its outcome row does to the hold on her (``apply_rally_to_hold``). The scene path rolls
at once (``actions.definitions.conditions.RallyAction``); the fight path declares the Rally as
the round's action and rolls it at resolution
(``world.combat.services.declarations.rally``), which also applies the outcome row's fight
columns (inspired, free dig deeps, summon morale) and the surge.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

from django.utils import timezone

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.checks.models import CheckType
    from world.conditions.models import ConditionInstance, RallyOutcomeAward

#: A Rally outside a fight reaches one hold once a minute: the struggle cooldown.
_OUT_OF_FIGHT_SECONDS = 60


@dataclass(frozen=True)
class RallyCheck:
    """The roll a Rally makes: its check type, difficulty, and the hold it is against.

    ``hold`` is None when she has no hold to rally her against (a fight only): the Rally
    then rolls the RALLIED surge tuning's check at the base rally difficulty.
    """

    check_type: CheckType
    difficulty: int
    hold: ConditionInstance | None


def rally_check(ally: ObjectDB) -> RallyCheck | None:  # noqa: OBJECTDB_PARAM - any afflicted body
    """The roll a Rally on *ally* makes, or None when there is nothing to roll.

    Against the worst hold on her (``rally_target_instance``) it is that hold's Break Free
    check at its Break Free difficulty, which climbs with its severity. With no hold it is the
    RALLIED surge tuning's check at ``RALLY_BASE_DIFFICULTY``, which only a fight uses.
    """
    from world.combat.constants import RALLY_BASE_DIFFICULTY, SurgeTriggerKind  # noqa: PLC0415
    from world.combat.surge_rolls import surge_tuning_for  # noqa: PLC0415
    from world.conditions.services import (  # noqa: PLC0415
        break_free_check_type,
        break_free_difficulty,
        rally_target_instance,
    )

    hold = rally_target_instance(ally)
    if hold is not None:
        check_type = break_free_check_type(hold.condition)
        if check_type is not None:
            return RallyCheck(check_type, break_free_difficulty(hold, check_type), hold)
    tuning = surge_tuning_for(SurgeTriggerKind.RALLIED, warn=False)
    # An inactive check type counts as unset, the same rule Taunt follows.
    if tuning is not None and tuning.check_type.is_active:
        return RallyCheck(tuning.check_type, RALLY_BASE_DIFFICULTY, None)
    return None


def rallied_too_recently(hold: ConditionInstance) -> bool:
    """Whether a Rally outside a fight reached *hold* within the last minute."""
    last = hold.last_rallied_at
    return last is not None and timezone.now() - last < timedelta(seconds=_OUT_OF_FIGHT_SECONDS)


def stamp_rallied(hold: ConditionInstance) -> None:
    """Record that a Rally outside a fight reached *hold* now (the once-a-minute limit)."""
    hold.last_rallied_at = timezone.now()
    hold.save(update_fields=["last_rallied_at"])


def apply_rally_to_hold(
    rallier: ObjectDB,  # noqa: OBJECTDB_PARAM - the rallier's body, for her bond
    hold: ConditionInstance,
    row: RallyOutcomeAward,
    *,
    name: str,
) -> str:
    """Do what the outcome *row* does to the hold on her; the sentence the rallier reads.

    The row's ease, plus the bond's share (``MovementConfig.rally_ease_per_depth`` per point
    of the rallier's relationship depth with her, the one bond measure), comes off the hold's
    severity, and at zero she is free. A landed rally is recorded (``record_rally_landed``).
    Then she rolls Break Free at once with the row's bonus, or the bonus waits for her next
    Break Free. ``name`` is how the rallier sees her.
    """
    from world.conditions.services import (  # noqa: PLC0415
        attempt_break_free,
        decay_condition_severity,
        record_rally_landed,
    )

    if row.lands:
        # Kept for the instance's life: a talked-down self it holds may now change back
        # (#4887). The bonus below is consumed; this is not.
        record_rally_landed(hold)
    ease = row.severity_ease + _bond_ease(rallier, hold)
    if ease > 0:
        decay_condition_severity(hold, ease)
        if hold.resolved_at is not None:
            return f"Your voice cuts through, and {name} shakes {hold.condition.name} off!"
    if row.breaks_free_now:
        broke = attempt_break_free(hold, helper_bonus=row.break_free_bonus, in_combat_tick=True)
        return f"Your voice cuts through! {broke.message}"
    if row.break_free_bonus > 0:
        hold.pending_rally_bonus = row.break_free_bonus
        hold.save(update_fields=["pending_rally_bonus"])
        return (
            f"You rally {name}, granting them +{row.break_free_bonus}"
            " to their next attempt to break free."
        )
    if ease > 0:
        return f"You rally {name}, easing {hold.condition.name} to severity {hold.severity}."
    if row.lands:
        return f"You rally {name}."
    return "Your words don't seem to reach them."


def _bond_ease(rallier: ObjectDB, hold: ConditionInstance) -> int:  # noqa: OBJECTDB_PARAM
    """The severity the rallier's bond with her takes off the hold; 0 when staff set none."""
    from world.combat.models import MovementConfig  # noqa: PLC0415

    config = MovementConfig.objects.cached_singleton()
    per_depth = config.rally_ease_per_depth if config is not None else 0
    if per_depth <= 0:
        return 0
    from world.conditions.services import (  # noqa: PLC0415
        _resolve_character_sheet_for_target,
    )
    from world.relationships.services import bond_depth  # noqa: PLC0415

    rallier_sheet = _resolve_character_sheet_for_target(rallier)
    held_sheet = _resolve_character_sheet_for_target(hold.target)
    if rallier_sheet is None or held_sheet is None:
        return 0
    return per_depth * bond_depth(rallier_sheet, held_sheet)
