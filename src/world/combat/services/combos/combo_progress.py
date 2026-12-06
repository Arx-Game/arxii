"""A finisher combo's build-up across rounds (#5424).

A finisher (``ComboDefinition.is_finisher``) with a ``required_progress_condition`` is built
up over several rounds. Each player character carries the staged condition that tracks their
own build-up. A set-up that lands moves it forward one step of severity, and a set-up that
misses or botches changes nothing, so nothing is lost. A character whose condition has
reached ``required_progress_stage`` is locked in. The finisher is ready once any contributor
is locked in, and stays ready until it is used (the contributors' condition is removed) or
the fight ends (the condition is authored to last until the end of combat).

Botch immunity is not coded here. The condition's locked-in stage carries a botch-immunity
modifier that covers every check (``ModifierTarget.scope_all_checks``), which the roll already
reads, so a locked-in finisher cannot botch through the same seam as any other immunity.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.conditions.services import (
    advance_condition_severity,
    apply_condition,
    get_condition_instance,
    remove_condition,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from evennia.objects.models import ObjectDB

    from world.combat.models import ComboDefinition
    from world.combat.types import ComboSlotMatch
    from world.conditions.models import ConditionInstance

#: Severity one landed set-up adds to the build-up condition. A placeholder: the condition's
#: stages say how much severity each stage needs.
SET_UP_SEVERITY: int = 1


def progress_instance(character: ObjectDB, combo: ComboDefinition) -> ConditionInstance | None:
    """The build-up condition ``character`` carries for ``combo``, or None."""
    template = combo.required_progress_condition
    if template is None:
        return None
    return get_condition_instance(character, template)


def is_locked_in(character: ObjectDB, combo: ComboDefinition) -> bool:
    """Whether ``character``'s build-up has reached the stage the finisher needs."""
    instance = progress_instance(character, combo)
    if instance is None:
        return False
    required = combo.required_progress_stage
    if required is None:
        return True
    stage = instance.current_stage
    return stage is not None and stage.stage_order >= required


def advance_progress(character: ObjectDB, combo: ComboDefinition) -> None:
    """Move ``character``'s build-up for ``combo`` forward by one landed set-up."""
    template = combo.required_progress_condition
    if template is None:
        return
    instance = get_condition_instance(character, template)
    if instance is None:
        apply_condition(character, template, severity=SET_UP_SEVERITY, source_character=character)
        return
    advance_condition_severity(instance, SET_UP_SEVERITY)


def consume_progress(character: ObjectDB, combo: ComboDefinition) -> None:
    """Use up ``character``'s build-up for ``combo``: the finisher has fired."""
    template = combo.required_progress_condition
    if template is not None:
        remove_condition(character, template)


def finisher_is_ready(combo: ComboDefinition, matches: Iterable[ComboSlotMatch]) -> bool:
    """Whether a complete composition of ``combo``, filled by ``matches``, may fire.

    A combo with no build-up condition is always ready. One with a build-up is ready once any
    contributor is locked in.
    """
    if combo.required_progress_condition_id is None:
        return True
    return any(
        is_locked_in(match.participant.character_sheet.character, combo) for match in matches
    )
