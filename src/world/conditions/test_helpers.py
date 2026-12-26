"""Test-only helpers for the conditions system. Not a production code path."""

from __future__ import annotations

from world.character_sheets.models import CharacterSheet
from world.conditions.models import ConditionInstance, ConditionStage, ConditionTemplate
from world.mechanics.models import ModifierTarget


def forget_rolled_back_rows() -> None:
    """Drop the cached rows an earlier Hypothesis example wrote and its rollback took away.

    Hypothesis runs many examples inside one test, each in its own savepoint. The identity
    map outlives the savepoint, so a pk the database hands out again would answer with the
    earlier example's object.
    """
    for model in (ConditionInstance, ConditionStage, ConditionTemplate, CharacterSheet):
        model.flush_instance_cache(force=True)
    ModifierTarget.clear_trait_cache()
