"""The one Rally: one roll and one set of outcome rows, in a scene or a fight (#5353, #5354).

Rally used to be two things: a scene action that helped a friend against a condition, and a
combat maneuver that inspired an ally and surged her. The maintainer ruled them one action
(2026-11-30): "it should just be an action and whether it's used in a scene or in combat is
just contextual and determines how often it can be used." Steadying a compelled ally folds
into it too (``world.combat.services.reactions.steadiers_for``).

This module holds what both contexts share: which roll a Rally makes (``rally_check``), and
what its outcome row does to every hold on her (``apply_rally_to_holds``). The scene path rolls
at once (``actions.definitions.conditions.RallyAction``); the fight path declares the Rally as
the round's action and rolls it at resolution
(``world.combat.services.declarations.rally``), which also applies the outcome row's fight
columns (inspired, free dig deeps, summon morale) and the surge.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from evennia.objects.models import ObjectDB

    from world.checks.models import CheckType
    from world.conditions.models import ConditionInstance, RallyOutcomeAward
    from world.traits.models import CheckOutcome


@dataclass(frozen=True)
class RallyCheck:
    """The roll a Rally makes: its check type, difficulty, and the hold it is against.

    ``hold`` is None when she has no hold to rally her against (a fight only): the Rally
    then rolls the RALLIED surge tuning's check at the base rally difficulty. ``holds`` is
    every hold the Rally eases: one Rally reaches all of them (owner ruling 2026-11-30).
    """

    check_type: CheckType
    difficulty: int
    hold: ConditionInstance | None
    holds: tuple[ConditionInstance, ...] = ()


def rally_check(
    ally: ObjectDB,  # noqa: OBJECTDB_PARAM - any afflicted body
    *,
    aimed: ConditionInstance | None = None,
) -> RallyCheck | None:
    """The roll a Rally on *ally* makes, or None when there is nothing to roll.

    One roll for the whole Rally, against the worst hold on her (``rally_target_instances``,
    worst first): that hold's Break Free check at its Break Free difficulty, which climbs with
    its severity, and never below the hardest place she also carries. Against a place
    condition it is the place's resist check at the difficulty the place sets (#3771). With
    no hold it is the RALLIED surge tuning's check at Normal for the level of her scene
    (#5405), which only a fight uses. ``aimed`` is a hold the Rally names, which it reaches
    instead of the worst.
    """
    from world.checks.gm_words import gm_word_difficulty  # noqa: PLC0415
    from world.combat.constants import SurgeTriggerKind  # noqa: PLC0415
    from world.combat.surge_rolls import surge_tuning_for  # noqa: PLC0415
    from world.conditions.services import (  # noqa: PLC0415
        break_free_check_type,
        break_free_difficulty,
        is_place_condition,
        rally_target_instances,
    )
    from world.scenes.action_constants import DifficultyChoice  # noqa: PLC0415
    from world.scenes.level_services import level_for_character_scene  # noqa: PLC0415

    holds = tuple(rally_target_instances(ally))
    hold = aimed or (holds[0] if holds else None)
    if hold is not None and is_place_condition(hold.condition_id):
        place_check = _place_rally_check(ally, hold, holds or (hold,))
        if place_check is not None:
            return place_check
    if hold is not None:
        check_type = break_free_check_type(hold.condition)
        if check_type is not None:
            difficulty = max(break_free_difficulty(hold, check_type), _place_floor(ally, holds))
            return RallyCheck(check_type, difficulty, hold, holds or (hold,))
    tuning = surge_tuning_for(SurgeTriggerKind.RALLIED, warn=False)
    # An inactive check type counts as unset, the same rule Taunt follows.
    if tuning is not None and tuning.check_type.is_active:
        difficulty = gm_word_difficulty(DifficultyChoice.NORMAL, level_for_character_scene(ally))
        return RallyCheck(tuning.check_type, difficulty, None, holds)
    return None


def _place_floor(
    ally: ObjectDB,  # noqa: OBJECTDB_PARAM - any afflicted body
    holds: Sequence[ConditionInstance],
) -> int:
    """The least difficulty a Rally rolls when it also eases place conditions: the hardest
    place's (#3771), so a Rally that moves a place meets the place. 0 with no place hold."""
    from world.conditions.services import is_place_condition  # noqa: PLC0415
    from world.magic.services.place_conditions import place_difficulty_floor  # noqa: PLC0415

    return max(
        (
            place_difficulty_floor(ally, hold.condition_id) or 0
            for hold in holds
            if is_place_condition(hold.condition_id)
        ),
        default=0,
    )


def _place_rally_check(
    ally: ObjectDB,  # noqa: OBJECTDB_PARAM - a rally may reach any afflicted body
    hold: ConditionInstance,
    holds: tuple[ConditionInstance, ...],
) -> RallyCheck | None:
    """A Rally against a place condition rolls the place's resist check at its difficulty.

    ``holds`` is every hold the Rally eases, carried on the check it returns.
    """
    from world.magic.services.place_conditions import place_difficulty_floor  # noqa: PLC0415
    from world.magic.services.resonance_environment import (  # noqa: PLC0415
        get_resonance_environment_config,
    )

    difficulty = place_difficulty_floor(ally, hold.condition_id)
    check_type = get_resonance_environment_config().resist_check_type
    if difficulty is None or check_type is None:
        return None
    return RallyCheck(check_type, difficulty, hold, holds)


_MISSED_LINE = "Your words don't seem to reach them."
_LANDED_LINE = "Your Rally succeeds."
_BREAKS_NOW_LINE = "Your Rally is a {outcome}!"


def rally_outcome_name(outcome: CheckOutcome | None, level: int) -> str:
    """The name of the result a Rally's roll got: its outcome's, else the canonical name for
    its success level (a roll with no check chart has no outcome row)."""
    from world.traits.constants import CANONICAL_OUTCOME_LEVELS  # noqa: PLC0415

    if outcome is not None:
        return str(outcome.name)
    by_level = {value: name for name, value in CANONICAL_OUTCOME_LEVELS.items()}
    return by_level[min(max(level, min(by_level)), max(by_level))]


@dataclass(frozen=True)
class _Eased:
    """What a Rally did to one hold, in the words each reader gets.

    ``alone`` is the rallier's whole line when this is the only hold the Rally changed (the
    words a Rally always used); ``to_rallier`` is its sentence in a line that lists several
    holds; ``to_ally`` is what she is told of it (blank when she is told nothing).
    """

    alone: str
    to_rallier: str
    to_ally: str = ""


def _ease_place_hold(
    hold: ConditionInstance,
    row: RallyOutcomeAward,
    name: str,
) -> _Eased | None:
    """A landed Rally moves a place condition one level toward relief (#3771 rule 8: one
    level per event, whatever the row's ease or bonus says)."""
    from world.conditions.services import record_rally_landed  # noqa: PLC0415
    from world.magic.services.place_conditions import eased_lines, move_one_level  # noqa: PLC0415

    if not row.lands:
        return None
    target = hold.target
    # Read the template first: becoming Fortified deletes the instance.
    template = hold.condition
    record_rally_landed(hold)
    reached = move_one_level(target.character_sheet, template)
    if reached is None:
        return _Eased(
            f"You rally {name}, but they cannot get further clear here.",
            f"{template.name} cannot ease further here.",
        )
    to_rallier, to_ally = eased_lines(name, target, template, reached)
    return _Eased(f"{_LANDED_LINE} {to_rallier}", to_rallier, to_ally)


def _ease_hold(
    rallier: ObjectDB,  # noqa: OBJECTDB_PARAM - the rallier's body, for her bond
    hold: ConditionInstance,
    row: RallyOutcomeAward,
    name: str,
    outcome_name: str,
) -> _Eased | None:
    """What the outcome row does to one hold that is not a place's (None: nothing to say).

    ``outcome_name`` is the name of the result the roll got, for the helper's line when the
    row breaks her free at once."""
    from world.conditions.services import (  # noqa: PLC0415
        attempt_break_free,
        decay_condition_severity,
        record_rally_landed,
    )
    from world.magic.services.place_conditions import remember_shaken_off  # noqa: PLC0415

    condition = hold.condition.name
    shaken = _Eased(
        f"Your voice cuts through, and {name} shakes {condition} off!",
        f"{name} shakes {condition} off.",
    )
    if row.lands:
        # Kept for the instance's life: a talked-down self it holds may now change back
        # (#4887). The bonus below is consumed; this is not.
        record_rally_landed(hold)
    ease = row.severity_ease + _bond_ease(rallier, hold)
    if ease > 0:
        decay_condition_severity(hold, ease, event="rally")
        if hold.resolved_at is not None:
            remember_shaken_off(hold)
            return shaken
    if row.breaks_free_now:
        broke = attempt_break_free(hold, helper_bonus=row.break_free_bonus, in_combat_tick=True)
        # The break result speaks to the one held, so only she reads it (#3771).
        hold.target.msg(broke.message)
        alone = _BREAKS_NOW_LINE.format(outcome=outcome_name)
        if broke.broke_free:
            return _Eased(alone, shaken.to_rallier, shaken.to_ally)
        return _Eased(alone, f"{condition} still holds them.")
    if row.break_free_bonus > 0:
        hold.pending_rally_bonus = row.break_free_bonus
        hold.save(update_fields=["pending_rally_bonus"])
        return _Eased(
            f"You rally {name}. {name} is readier to break free.",
            f"{name} is readier to break free of {condition}.",
        )
    if ease > 0:
        return _Eased(
            f"You rally {name}. {condition} eases.",
            f"{condition} eases.",
        )
    return None


def apply_rally_to_holds(
    rallier: ObjectDB,  # noqa: OBJECTDB_PARAM - the rallier's body, for her bond and name
    holds: Sequence[ConditionInstance],
    row: RallyOutcomeAward,
    *,
    name: str,
    outcome_name: str,
) -> str:
    """Do what one Rally's outcome *row* does to every hold on her; the one line the
    rallier reads (owner ruling 2026-11-30: one Rally eases all of them).

    Each hold is eased by its own rule. A place condition moves one level when the Rally
    lands (``_ease_place_hold``). Any other hold takes the row's ease plus the bond's share
    (``MovementConfig.rally_ease_per_depth`` per point of the rallier's relationship depth
    with her, the one bond measure) off its severity, and at zero she is free; then she rolls
    Break Free at once with the row's bonus (which reads that condition's own struggle rows),
    or the bonus waits for her next Break Free. A landed rally is recorded on each hold.

    The rallier reads one line. When the Rally changed one hold it is the sentence a Rally
    always used for it; when it changed several it is "Your Rally succeeds." (or "You rally
    {name}." when it did not land) and then one sentence per hold. She is told once what
    eased among her place conditions. A Rally that changed nothing reads "You rally {name}."
    when it landed, else "Your words don't seem to reach them."
    """
    from world.conditions.services import is_place_condition  # noqa: PLC0415
    from world.magic.constants import PLACE_LINE_GOOD_TONE  # noqa: PLC0415
    from world.magic.services.place_conditions import tell_condition_change  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    eased = [
        _ease_place_hold(hold, row, name)
        if is_place_condition(hold.condition_id)
        else _ease_hold(rallier, hold, row, name, outcome_name)
        for hold in holds
    ]
    said = [entry for entry in eased if entry is not None]
    if not said:
        return f"You rally {name}." if row.lands else _MISSED_LINE
    to_ally = [entry.to_ally for entry in said if entry.to_ally]
    if to_ally and holds:
        rallier_sheet = rallier.character_sheet
        rallier_name = (
            rallier.key if rallier_sheet is None else active_persona_for_sheet(rallier_sheet).name
        )
        tell_condition_change(
            holds[0].target,
            " ".join((f"{rallier_name} rallies you.", *to_ally)),
            tone=PLACE_LINE_GOOD_TONE,
        )
    if len(said) == 1:
        return said[0].alone
    opener = _LANDED_LINE if row.lands else f"You rally {name}."
    return " ".join((opener, *(entry.to_rallier for entry in said)))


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
