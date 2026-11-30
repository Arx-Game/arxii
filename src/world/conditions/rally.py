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
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.checks.models import CheckType
    from world.conditions.models import ConditionInstance, RallyOutcomeAward


@dataclass(frozen=True)
class RallyCheck:
    """The roll a Rally makes: its check type, difficulty, and the hold it is against.

    ``hold`` is None when she has no hold to rally her against (a fight only): the Rally
    then rolls the RALLIED surge tuning's check at the base rally difficulty.
    """

    check_type: CheckType
    difficulty: int
    hold: ConditionInstance | None


def rally_check(
    ally: ObjectDB,  # noqa: OBJECTDB_PARAM - any afflicted body
    *,
    aimed: ConditionInstance | None = None,
) -> RallyCheck | None:
    """The roll a Rally on *ally* makes, or None when there is nothing to roll.

    Against the worst hold on her (``rally_target_instance``) it is that hold's Break Free
    check at its Break Free difficulty, which climbs with its severity. Against a place
    condition it is the place's resist check at the difficulty the place sets (#3771). With
    no hold it is the RALLIED surge tuning's check at ``RALLY_BASE_DIFFICULTY``, which only a
    fight uses. ``aimed`` is a hold the Rally names, which it reaches instead of the worst.
    """
    from world.combat.constants import RALLY_BASE_DIFFICULTY, SurgeTriggerKind  # noqa: PLC0415
    from world.combat.surge_rolls import surge_tuning_for  # noqa: PLC0415
    from world.conditions.services import (  # noqa: PLC0415
        break_free_check_type,
        break_free_difficulty,
        is_place_condition,
        rally_target_instance,
    )

    hold = aimed or rally_target_instance(ally)
    if hold is not None and is_place_condition(hold.condition_id):
        place_check = _place_rally_check(ally, hold)
        if place_check is not None:
            return place_check
    if hold is not None:
        check_type = break_free_check_type(hold.condition)
        if check_type is not None:
            return RallyCheck(check_type, break_free_difficulty(hold, check_type), hold)
    tuning = surge_tuning_for(SurgeTriggerKind.RALLIED, warn=False)
    # An inactive check type counts as unset, the same rule Taunt follows.
    if tuning is not None and tuning.check_type.is_active:
        return RallyCheck(tuning.check_type, RALLY_BASE_DIFFICULTY, None)
    return None


def _place_rally_check(
    ally: ObjectDB,  # noqa: OBJECTDB_PARAM - a rally may reach any afflicted body
    hold: ConditionInstance,
) -> RallyCheck | None:
    """A Rally against a place condition rolls the place's resist check at its difficulty."""
    from world.magic.services.place_conditions import place_difficulty_floor  # noqa: PLC0415
    from world.magic.services.resonance_environment import (  # noqa: PLC0415
        get_resonance_environment_config,
    )

    difficulty = place_difficulty_floor(ally, hold.condition_id)
    check_type = get_resonance_environment_config().resist_check_type
    if difficulty is None or check_type is None:
        return None
    return RallyCheck(check_type, difficulty, hold)


def _rally_place_hold(
    rallier: ObjectDB,  # noqa: OBJECTDB_PARAM - the rallier's body, for her name
    hold: ConditionInstance,
    row: RallyOutcomeAward,
    *,
    name: str,
) -> str:
    """A Rally that lands moves a place condition one level toward relief and tells her.

    Rule 8 of #3771: a place condition moves only on a Critical Success or through a Rally,
    one level per event, whatever the row's ease or bonus says.
    """
    from world.conditions.services import record_rally_landed  # noqa: PLC0415
    from world.magic.constants import PLACE_LINE_GOOD_TONE  # noqa: PLC0415
    from world.magic.services.place_conditions import (  # noqa: PLC0415
        move_one_level,
        rally_eased_lines,
        tell_condition_change,
    )
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    if not row.lands:
        return _MISSED_LINE
    target = hold.target
    # Read the template first: becoming Fortified deletes the instance.
    template = hold.condition
    record_rally_landed(hold)
    reached = move_one_level(target.character_sheet, template)
    if reached is None:
        return f"You rally {name}, but they cannot get further clear here."
    rallier_sheet = rallier.character_sheet
    rallier_name = (
        rallier.key if rallier_sheet is None else active_persona_for_sheet(rallier_sheet).name
    )
    rallier_line, ally_line = rally_eased_lines(rallier_name, name, target, template, reached)
    tell_condition_change(target, ally_line, tone=PLACE_LINE_GOOD_TONE)
    return f"Your Rally succeeds. {rallier_line}"


_MISSED_LINE = "Your words don't seem to reach them."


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
    Break Free. ``name`` is how the rallier sees her. A place condition is moved one level
    instead (``_rally_place_hold``), so a Rally in a scene and in a fight treat it alike.
    """
    from world.conditions.services import (  # noqa: PLC0415
        attempt_break_free,
        decay_condition_severity,
        is_place_condition,
        record_rally_landed,
    )
    from world.magic.services.place_conditions import remember_shaken_off  # noqa: PLC0415

    if is_place_condition(hold.condition_id):
        return _rally_place_hold(rallier, hold, row, name=name)
    if row.lands:
        # Kept for the instance's life: a talked-down self it holds may now change back
        # (#4887). The bonus below is consumed; this is not.
        record_rally_landed(hold)
    ease = row.severity_ease + _bond_ease(rallier, hold)
    if ease > 0:
        decay_condition_severity(hold, ease)
        if hold.resolved_at is not None:
            remember_shaken_off(hold)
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
    return _MISSED_LINE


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
