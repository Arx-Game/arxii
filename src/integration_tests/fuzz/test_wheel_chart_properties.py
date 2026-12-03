"""Fuzz: the wheel is the roll's chart (#5373).

The seeded check tables live once in ``setUpTestData`` (a Hypothesis test's own ``setUp``
runs outside any transaction, so it would leak rows between examples).
"""

from __future__ import annotations

from collections import Counter
from unittest.mock import patch

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import ModifierSourceKind
from world.checks.factories import CheckTypeFactory
from world.checks.services import perform_check_with_modifiers
from world.checks.theater import build_wheel_payload
from world.checks.types import CheckResult, ModifierContribution
from world.seeds.checks import seed_check_resolution_tables
from world.traits.models import ResultChart

#: Every kind a modifier can be, read off the enum.
KINDS = tuple(ModifierSourceKind)

#: The wheel's slices are thousandths of the whole wheel.
WHOLE_WHEEL = 1000
#: A d100 face holds this many of them.
SLICES_A_FACE = WHOLE_WHEEL // 100

difficulties = st.integers(min_value=0, max_value=600)
#: The modifiers the roller carries: a kind and a worth in points each.
carried = st.lists(
    st.tuples(st.sampled_from(KINDS), st.integers(min_value=-60, max_value=120)),
    max_size=6,
)
extra_points = st.integers(min_value=-60, max_value=120)


class TheWheelIsTheRollsChart(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        cls.character = CharacterFactory(db_key="<roller>")
        CharacterSheetFactory(character=cls.character)
        cls.check_type = CheckTypeFactory(name="<test check>")

    def _roll(self, difficulty: int, rows: list[tuple[str, int]], extra: int) -> CheckResult:
        return perform_check_with_modifiers(
            self.character,
            self.check_type,
            difficulty,
            extra,
            extra_contributions=[
                ModifierContribution(
                    source_kind=kind, source_label=f"<modifier {index}>", value=value
                )
                for index, (kind, value) in enumerate(rows)
            ],
        )

    @staticmethod
    def _wheel(result: CheckResult) -> dict[int, int]:
        """The wheel of ``result`` as ``{success level: weight}``."""
        payload = build_wheel_payload(
            title="<wheel>",
            check_result=result,
            rows=[],
            selected=None,
            landed_outcome=result.outcome,
            hidden_ids=frozenset(),
            roller=None,
        )
        return {level["success_level"]: level["weight"] for level in payload["levels"]}

    def _assert_the_wheel_is_the_chart(self, result: CheckResult) -> None:
        assert result.chart is not None
        assert result.standing is not None
        wheel = self._wheel(result)
        self.assertIn(result.success_level, wheel)
        if result.standing.share == 0:
            # The chart as authored: each face of an outcome's range is ten thousandths.
            expected: Counter[int] = Counter()
            for row in result.chart.outcomes.all():
                faces = row.max_roll - row.min_roll + 1
                expected[row.outcome.success_level] += faces * SLICES_A_FACE
            self.assertEqual(wheel, dict(expected))
            return
        # Between two charts: each slice is its band's odds, to the nearest thousandth.
        odds: Counter[int] = Counter()
        bands: Counter[int] = Counter()
        for band in result.standing.slid.bands:
            odds[band.outcome.success_level] += float(band.probability) * WHOLE_WHEEL
            bands[band.outcome.success_level] += 1
        self.assertEqual(set(wheel), {level for level, weight in odds.items() if weight >= 0.5})
        for level, weight in wheel.items():
            self.assertAlmostEqual(weight, odds[level], delta=0.5 * bands[level], msg=level)

    @given(difficulties, carried, extra_points)
    @example(0, [], 0)
    @example(18, [], 0)
    @example(600, [], 0)
    @example(40, [(kind, 7) for kind in KINDS], 0)
    @example(40, [(kind, -7) for kind in KINDS], 3)
    @settings(max_examples=100, deadline=None)
    def test_the_wheel_is_the_rolls_chart(
        self, difficulty: int, rows: list[tuple[str, int]], extra: int
    ) -> None:
        """The wheel is the roll's chart."""
        self._assert_the_wheel_is_the_chart(self._roll(difficulty, rows, extra))

    def test_the_wheel_is_the_rolls_chart_between_two_charts(self) -> None:
        """The wheel is the roll's chart: rolled at every thousandth, it lands in each slice
        as often as the slice is wide."""
        rows = [(kind, 1) for kind in KINDS]
        slid = None
        for difficulty in range(18, 120):
            result = self._roll(difficulty, rows, 0)
            assert result.standing is not None
            if result.standing.share > 0 and len(self._wheel(result)) > 2:
                slid = difficulty
                break
        assert slid is not None, "no difficulty put this roll between two charts"
        sample = self._roll(slid, rows, 0)
        self._assert_the_wheel_is_the_chart(sample)

        landed: Counter[int] = Counter()
        for face in range(1, 101):
            for tenth in range(SLICES_A_FACE):
                fraction = (tenth + 0.5) / SLICES_A_FACE
                with (
                    patch("world.checks.services.random.randint", return_value=face),
                    patch("world.checks.services.random.random", return_value=fraction),
                ):
                    landed[self._roll(slid, rows, 0).success_level] += 1

        wheel = self._wheel(sample)
        self.assertLessEqual(set(landed), set(wheel))
        for level, weight in wheel.items():
            self.assertAlmostEqual(landed[level], weight, delta=2, msg=level)
