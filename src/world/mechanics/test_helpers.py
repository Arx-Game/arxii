"""Test helpers for the modifier system."""

from __future__ import annotations

from world.character_sheets.models import CharacterSheet
from world.conditions.models import ConditionTemplate
from world.distinctions.factories import (
    CharacterDistinctionFactory,
    DistinctionEffectFactory,
    DistinctionFactory,
)
from world.mechanics.factories import (
    CharacterModifierFactory,
    DistinctionModifierSourceFactory,
    ModifierCategoryFactory,
    ModifierTargetFactory,
)
from world.mechanics.models import CharacterModifier, ModifierTarget


def lever_target(category_name: str, target_name: str) -> ModifierTarget:
    """The authored lever target, created if the test database lacks it (#4394)."""
    return ModifierTargetFactory(
        category=ModifierCategoryFactory(name=category_name), name=target_name
    )


def grant_lever(
    sheet: CharacterSheet, category_name: str, target_name: str, value: int
) -> CharacterModifier:
    """Give ``sheet`` a distinction-backed modifier of ``value`` on a lever target (#4394).

    Bare ``ModifierSource`` rows contribute nothing to a total (#909), so the grant rides a
    distinction effect the way an authored distinction's would.
    """
    return _grant_on_target(sheet, lever_target(category_name, target_name), value)


def _grant_on_target(
    sheet: CharacterSheet, target: ModifierTarget, value: int
) -> CharacterModifier:
    """A distinction-backed modifier of ``value`` on ``target`` for ``sheet``."""
    distinction = DistinctionFactory()
    effect = DistinctionEffectFactory(distinction=distinction, target=target, value_per_rank=value)
    source = DistinctionModifierSourceFactory(
        distinction_effect=effect,
        character_distinction=CharacterDistinctionFactory(character=sheet, distinction=distinction),
    )
    return CharacterModifierFactory(character=sheet, value=value, source=source, target=target)


def condition_percent_target(category_name: str, condition: ConditionTemplate) -> ModifierTarget:
    """The target in a condition percent category that names ``condition`` (#5381).

    Its name is deliberately not the condition's, so a test that passes proves the link
    is read and never the name.
    """
    target = ModifierTargetFactory(
        category=ModifierCategoryFactory(name=category_name),
        name=f"percent lever {condition.pk}",
    )
    if target.target_condition_id != condition.pk:
        # The factory finds an existing row by (category, name) and drops other kwargs.
        target.target_condition = condition
        target.save()
    return target


def grant_condition_percent(
    sheet: CharacterSheet, category_name: str, condition: ConditionTemplate, value: int
) -> CharacterModifier:
    """Give ``sheet`` a card worth ``value`` percent on ``condition`` in one of the four
    condition percent categories (#5381, #5579): build rate, control, fade or penalty."""
    return _grant_on_target(sheet, condition_percent_target(category_name, condition), value)
