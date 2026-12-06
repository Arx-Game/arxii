"""``set_stage_from_severity``: a first application reads its stage from its points (#5381).

Regression evidence for the owed fix of the crashout step. ``apply_condition`` starts a
new instance of a staged condition at its first stage whatever the points, while a later
gain and the daily fade pick the stage from each stage's ``severity_threshold``. A first
crashout adds 2 Dismay, and Dismay's levels start at 10, 30 and 90 points (the amendments
to rulings 65 and 67), so those 2 points must not read as the first level.

Each instance here is built the way ``apply_condition`` leaves a new one: at the
condition's first stage. Two shapes of content are covered: the three levels alone, and a
silent first level at 1 point before them.
"""

from django.test import TestCase, tag

from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from flows.constants import EventName
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance, ConditionStage, ConditionStageOnEntry
from world.conditions.services import (
    advance_condition_severity,
    decay_condition_severity,
    set_stage_from_severity,
)

ALAS, ALACK, WOE = 10, 30, 90


def _stages(condition, *thresholds: int | None) -> list[ConditionStage]:
    return [
        ConditionStageFactory(
            condition=condition,
            stage_order=order,
            name=f"Level {order}",
            severity_threshold=threshold,
            rounds_to_next=None if threshold is not None else 2,
        )
        for order, threshold in enumerate(thresholds, start=1)
    ]


def _character_in_a_room():
    room = ObjectDBFactory(db_key="Hall", db_typeclass_path="typeclasses.rooms.Room")
    character = CharacterFactory()
    character.location = room
    return character


@tag("regression")
class ThreeLevelsAlone(TestCase):
    """Thresholds 10, 30 and 90 and nothing below them."""

    def setUp(self) -> None:
        self.dismay = ConditionTemplateFactory(name="Dismay", has_progression=True)
        self.alas, self.alack, self.woe = _stages(self.dismay, ALAS, ALACK, WOE)

    def _first_application(self, points: int) -> ConditionInstance:
        return ConditionInstanceFactory(
            condition=self.dismay, current_stage=self.alas, severity=points
        )

    def test_points_below_the_first_threshold_are_at_no_level(self) -> None:
        """Regression for #5381. Two points are below Alas's 10: no level yet."""
        instance = self._first_application(2)

        assert set_stage_from_severity(instance) is None

        instance.refresh_from_db()
        assert (instance.severity, instance.current_stage) == (2, None)

    def test_the_level_is_the_highest_threshold_the_points_reach(self) -> None:
        """Regression for #5381. 10 is Alas, 29 is still Alas, 30 is Alack, 90 is Woe."""
        for points, level in ((10, self.alas), (29, self.alas), (30, self.alack), (90, self.woe)):
            with self.subTest(points=points):
                instance = self._first_application(points)

                assert set_stage_from_severity(instance) == level

                instance.refresh_from_db()
                assert instance.current_stage == level

    def test_it_agrees_with_a_later_gain_and_with_a_fade(self) -> None:
        """Regression for #5381. The level after a first application is the level the
        same points give after a gain from below and after a fade from above."""
        first = self._first_application(12)
        set_stage_from_severity(first)

        gained = ConditionInstanceFactory(condition=self.dismay, current_stage=None, severity=2)
        advance_condition_severity(gained, 10, apply_build_rate=False)
        faded = ConditionInstanceFactory(
            condition=self.dismay, current_stage=self.alack, severity=32
        )
        decay_condition_severity(faded, 20)

        assert first.current_stage == gained.current_stage == faded.current_stage == self.alas

    def test_the_points_do_not_change(self) -> None:
        """Regression for #5381. Only the level moves."""
        instance = self._first_application(35)

        set_stage_from_severity(instance)

        instance.refresh_from_db()
        assert instance.severity == 35

    def test_reaching_a_higher_level_fires_what_entering_it_fires(self) -> None:
        """Regression for #5381. A first application that lands past the first level enters
        the level it reached: that level's on-entry condition is applied, as on a gain."""
        aftermath = ConditionTemplateFactory(name="Shaken")
        ConditionStageOnEntry.objects.create(stage=self.alack, condition=aftermath, severity=1)
        character = _character_in_a_room()
        instance = ConditionInstanceFactory(
            target=character, condition=self.dismay, current_stage=self.alas, severity=35
        )

        assert set_stage_from_severity(instance) == self.alack

        assert ConditionInstance.objects.filter(target=character, condition=aftermath).exists()

    def test_leaving_the_first_level_tells_the_room_the_level_changed(self) -> None:
        """Regression for #5381. Listeners hear the move to no level, as they do on a fade."""
        from unittest.mock import patch

        character = _character_in_a_room()
        instance = ConditionInstanceFactory(
            target=character, condition=self.dismay, current_stage=self.alas, severity=2
        )

        with patch("world.conditions.services.emit_event") as emit:
            set_stage_from_severity(instance)

        (call,) = emit.call_args_list
        assert call.args[0] == EventName.CONDITION_STAGE_CHANGED
        assert (call.args[1].old_stage, call.args[1].new_stage) == (self.alas, None)

    def test_an_instance_already_at_its_level_is_left_alone(self) -> None:
        """Regression for #5381. Nothing is written and nothing fires a second time."""
        from unittest.mock import patch

        instance = self._first_application(12)

        with patch("world.conditions.services.emit_event") as emit:
            assert set_stage_from_severity(instance) == self.alas

        emit.assert_not_called()


@tag("regression")
class ASilentFirstLevel(TestCase):
    """A first level at 1 point with no effects, before the three named levels."""

    def setUp(self) -> None:
        self.dismay = ConditionTemplateFactory(name="Dismay", has_progression=True)
        self.silent, self.alas, self.alack, self.woe = _stages(self.dismay, 1, ALAS, ALACK, WOE)

    def test_a_first_crashouts_points_are_at_the_silent_level(self) -> None:
        """Regression for #5381. Two points reach the silent level and not Alas."""
        instance = ConditionInstanceFactory(
            condition=self.dismay, current_stage=self.silent, severity=2
        )

        assert set_stage_from_severity(instance) == self.silent

    def test_points_past_a_named_level_are_at_that_level(self) -> None:
        """Regression for #5381. 12 points, a first failed goal check with Hubris: Alas."""
        instance = ConditionInstanceFactory(
            condition=self.dismay, current_stage=self.silent, severity=12
        )

        assert set_stage_from_severity(instance) == self.alas

        instance.refresh_from_db()
        assert instance.current_stage == self.alas


@tag("regression")
class AConditionThatMovesByTime(TestCase):
    """Stages with no severity threshold advance by rounds and are never touched."""

    def test_its_stage_is_left_as_it_is(self) -> None:
        """Regression for #5381. No threshold exists to read, so the first stage stays."""
        poison = ConditionTemplateFactory(name="Slow poison", has_progression=True)
        onset, _crisis = _stages(poison, None, None)
        instance = ConditionInstanceFactory(
            condition=poison, current_stage=onset, severity=50, stage_rounds_remaining=2
        )

        assert set_stage_from_severity(instance) == onset

        instance.refresh_from_db()
        assert (instance.current_stage, instance.stage_rounds_remaining) == (onset, 2)
