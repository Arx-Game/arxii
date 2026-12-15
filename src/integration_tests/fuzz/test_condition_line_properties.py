"""Fuzz: the lines a condition tells its bearer, as properties (#5560).

The owner's ruling of 2026-12-15, from the issue:

    "First time, then each stage": the condition's player description is told when the
    condition first lands, and each stage's own description is told when the character
    reaches that stage.

and the issue's rules for who is told nothing: a bearer who is not aware of the
condition, a condition held for the bearer's answer, and a condition a place laid, which
tells its own line.

The oracle below is a count of points against the stages' thresholds, written from those
sentences and never read back from the code. Points are gained the way a crashout and a
dose of drink gain them: a first application read into its stage, then gains and fades.
"""

from __future__ import annotations

from typing import Any

from hypothesis import example, given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.constants import DurationType
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance, ConditionStage, ConditionTemplate
from world.conditions.services import (
    advance_condition_severity,
    apply_condition,
    decay_condition_severity,
    get_condition_instance,
    set_stage_from_severity,
)

LANDS = "<the condition lands>"
#: Each stage's threshold in points, with the line its description holds.
STAGES = ((10, "<the first stage is reached>"), (30, "<the second>"), (90, "<the third>"))

#: A gain is a positive number of points and a fade a negative one.
changes = st.lists(st.integers(-60, 60).filter(lambda points: points != 0), min_size=1, max_size=8)


def _stage_reached(points: int) -> int:
    """How many stage thresholds ``points`` has reached: 0 is below the first stage."""
    return sum(1 for threshold, _line in STAGES if points >= threshold)


def _forget_rolled_back_rows() -> None:
    """Drop the cached rows an earlier example wrote and its rollback took away."""
    for model in (ConditionInstance, ConditionStage, ConditionTemplate):
        model.flush_instance_cache(force=True)


def _staged_condition() -> ConditionTemplate:
    condition = ConditionTemplateFactory(
        default_duration_type=DurationType.PERMANENT,
        description="<all about the condition>",
        player_description=LANDS,
    )
    for order, (threshold, line) in enumerate(STAGES, start=1):
        ConditionStageFactory(
            condition=condition,
            stage_order=order,
            severity_threshold=threshold,
            rounds_to_next=None,
            description=line,
        )
    return condition


def _listen(character: Any) -> list[str]:
    """Record the text of every message ``character`` is sent from now on."""
    heard: list[str] = []

    def record(text: Any = None, **_kwargs: Any) -> None:
        heard.append(text[0] if isinstance(text, tuple) else str(text))

    character.msg = record
    return heard


def _gain(character: Any, condition: ConditionTemplate, points: int) -> None:
    """Add ``points``: applied at that many for a first gain, advanced by it after."""
    existing = get_condition_instance(character, condition)
    if existing is not None:
        advance_condition_severity(existing, points)
        return
    applied = apply_condition(character, condition, severity=points).instance
    assert applied is not None
    set_stage_from_severity(applied)


class WhatAConditionTellsItsBearer(HypothesisTestCase):
    """The ruling over any run of gains and fades."""

    @given(changes=changes)
    @example(changes=[2])
    @example(changes=[2, 8])
    @example(changes=[12])
    @example(changes=[35])
    @example(changes=[12, -5, 5])
    @example(changes=[12, -12, 3])
    def test_the_landing_line_once_per_landing_and_a_stage_line_per_stage_risen_into(
        self, changes: list[int]
    ) -> None:
        _forget_rolled_back_rows()
        character = CharacterSheetFactory().character
        condition = _staged_condition()
        heard = _listen(character)
        points = 0

        for change in changes:
            before = points
            del heard[:]
            with self.captureOnCommitCallbacks(execute=True):
                if change > 0:
                    _gain(character, condition, change)
                    points += change
                else:
                    instance = get_condition_instance(character, condition)
                    if instance is not None:
                        decay_condition_severity(instance, -change)
                    points = max(0, points + change)

            expected: list[str] = []
            if change > 0 and before == 0:
                # It was not on her: this gain is the condition landing.
                expected.append(LANDS)
            if _stage_reached(points) > _stage_reached(before):
                # She rose into a stage; a stage she passed in the same gain is not told.
                expected.append(STAGES[_stage_reached(points) - 1][1])
            assert heard == expected, (changes, change, heard, expected)

    @given(points=st.integers(1, 120), mark=st.sampled_from(("unaware", "held", "place")))
    def test_a_bearer_who_is_unaware_or_has_not_answered_or_stands_in_a_place_is_told_nothing(
        self, points: int, mark: str
    ) -> None:
        _forget_rolled_back_rows()
        character = CharacterSheetFactory().character
        condition = _staged_condition()
        heard = _listen(character)

        with self.captureOnCommitCallbacks(execute=True):
            _gain(character, condition, points)
            instance = get_condition_instance(character, condition)
            assert instance is not None
            if mark == "unaware":
                instance.is_aware = False
            elif mark == "held":
                instance.awaiting_consent = True
            else:
                instance.place_room = RoomProfileFactory()
            instance.save()

        assert heard == []

    @given(gains=st.lists(st.integers(1, 12), min_size=1, max_size=5))
    def test_the_stages_of_a_clash_lock_tell_nothing(self, gains: list[int]) -> None:
        """A clash lock's stages are the positions of a meter that moves every round."""
        _forget_rolled_back_rows()
        character = CharacterSheetFactory().character
        lock = ConditionTemplateFactory(is_clash_lock=True, clash_lock_strength=12)
        held = ConditionStageFactory(
            condition=lock,
            stage_order=1,
            severity_threshold=0,
            rounds_to_next=None,
            description="<held>",
        )
        ConditionStageFactory(
            condition=lock,
            stage_order=2,
            severity_threshold=6,
            rounds_to_next=None,
            description="<held hard>",
        )
        grip = ConditionInstanceFactory(
            condition=lock, target=character, current_stage=held, severity=1
        )
        heard = _listen(character)

        with self.captureOnCommitCallbacks(execute=True):
            for gain in gains:
                advance_condition_severity(grip, gain, apply_build_rate=False)

        assert "<held>" not in heard
        assert "<held hard>" not in heard
        if sum(gains) >= 5:
            # The meter did move into its second position, and still told nothing.
            assert grip.current_stage.stage_order == 2
