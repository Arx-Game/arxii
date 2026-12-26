"""Fuzz: the stage a level falls in, and what setting a class level does (#5697).

The rules come from ``docs/systems/classes.md`` and the docstrings of
``world.classes.services`` and ``world.vitals.services.derive_base_max_health``:

    "breakpoints L1/3/6/11/16/21", and a level below 1 is Prospect.
    ``set_primary_class_level`` "Upserts a CharacterClassLevel row (keyed on character +
        character_class) with is_primary=True and the given level", then recomputes the
        character's health.
    Health from levels: the "sum of ClassStageHealthRate.health_per_level for each level
        1..effective_level", each level paying the rate of the stage it falls in.

The stage numbers are written out as plain numbers here, because they are stored in rows:
a renumbered ``PathStage`` would silently move every authored Path and health rate.
"""

from __future__ import annotations

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.classes.factories import CharacterClassFactory, ClassStageHealthRateFactory
from world.classes.models import CharacterClassLevel, ClassStageHealthRate
from world.classes.services import set_primary_class_level, stage_for_level
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.models import CharacterVitals

#: (stage number, the levels in it): Prospect 1 to Transcendent 6.
BANDS = {
    1: range(-5, 3),
    2: range(3, 6),
    3: range(6, 11),
    4: range(11, 16),
    5: range(16, 21),
    6: range(21, 100),
}


def _stage(level: int) -> int:
    return next(stage for stage, levels in BANDS.items() if level in levels)


class TheStageOfALevel(HypothesisTestCase):
    @settings(max_examples=30)
    @given(level=st.integers(-5, 60))
    @example(level=0)
    @example(level=2)
    @example(level=3)
    @example(level=5)
    @example(level=6)
    @example(level=10)
    @example(level=11)
    @example(level=15)
    @example(level=16)
    @example(level=20)
    @example(level=21)
    def test_it_is_the_band_the_level_falls_in(self, level: int) -> None:
        assert stage_for_level(level) == _stage(level)


class SettingAClassLevel(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        steps=st.lists(st.tuples(st.integers(0, 1), st.integers(1, 30)), min_size=1, max_size=4),
        rates=st.lists(st.integers(1, 30), min_size=6, max_size=6),
    )
    # One class raised, then the other taken up, then the first again at a lower level.
    @example(steps=[(0, 3), (0, 6), (1, 5), (0, 2)], rates=[10, 20, 30, 1, 1, 1])
    def test_the_last_class_set_is_the_one_primary_and_health_follows_its_levels(
        self, steps: list[tuple[int, int]], rates: list[int]
    ) -> None:
        for model in (CharacterClassLevel, ClassStageHealthRate, CharacterVitals):
            model.flush_instance_cache(force=True)
        sheet = CharacterSheetFactory()
        # No health of its own: every point comes from the levels.
        CharacterVitalsFactory(character_sheet=sheet, base_max_health=None, max_health=0, health=0)
        classes = [CharacterClassFactory(), CharacterClassFactory()]
        # The second class pays double, so reading the wrong class's rates shows.
        for index, character_class in enumerate(classes):
            for stage, rate in enumerate(rates, start=1):
                ClassStageHealthRateFactory(
                    character_class=character_class,
                    stage=stage,
                    health_per_level=rate * (index + 1),
                )

        expected: dict[int, int] = {}
        for index, level in steps:
            set_primary_class_level(sheet.character, classes[index], level)
            expected[classes[index].pk] = level

            rows = CharacterClassLevel.objects.filter(character=sheet)
            assert dict(rows.values_list("character_class_id", "level")) == expected
            assert list(
                rows.filter(is_primary=True).values_list("character_class_id", flat=True)
            ) == [classes[index].pk]
            health = CharacterVitals.objects.filter(character_sheet=sheet)
            assert health.values_list("max_health", flat=True).get() == sum(
                rates[_stage(each) - 1] * (index + 1) for each in range(1, level + 1)
            )
