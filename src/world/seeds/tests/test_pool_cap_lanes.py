"""The pool and cap lanes seed the numbers their old coefficients gave (#5093).

The anima pool is the exception: it takes the steep table of #5664.

Each moved rule was a coefficient times a level in code, and the seeded lane rows must
reproduce those numbers. The expected values are the old rules' outputs at levels 1, 11 and
26, written here as plain numbers. The data migrations that carried a staff-edited
coefficient into rows left the chain with generation 3 (#4881), and their tests went with them.
"""

from __future__ import annotations

from django.test import TestCase

from world.checks.constants import ModifierLane
from world.checks.modifier_models import ModifierLevelBaseline
from world.checks.modifier_values import level_baseline
from world.fatigue.models import FatigueConfig
from world.seeds.modifier_values import seed_pool_and_cap_lanes

# lane -> (level 1, level 11, level 26) under the old coefficient x level rule; the anima pool's
# are #5664's placeholder numbers (level 11 starts at 5,000, level 21 at 100,000, 20,000 a level)
_OLD_RULE_VALUES = {
    ModifierLane.ANIMA_POOL: (100, 5000, 200000),
    ModifierLane.SOUL_TETHER_SCENE_CAP: (2, 22, 52),
    ModifierLane.HOLLOW_MAX: (10, 110, 260),
    ModifierLane.OUTFIT_TRICKLE: (1, 11, 26),
    ModifierLane.TECHNIQUES_PER_GIFT: (3, 33, 78),
}


# lane -> (rung 1, rung 11, rung 26): each rung lane gains a fixed amount a rung. The rescue lane
# is 0.05 of the budget's multiplier a thread level (50 hundredths a rung of 10 levels), the
# moon lane 1 tuning a thread level, and the facet and vow effect lanes 10 tenths a rung.
_RUNG_LANE_VALUES = {
    ModifierLane.RESCUE_BUDGET_THREAD: (50, 550, 1300),
    ModifierLane.MOON_TUNING: (10, 110, 260),
    ModifierLane.FACET_EFFECT_BONUS: (10, 110, 260),
    ModifierLane.VOW_EFFECT_SEVERITY: (10, 110, 260),
    ModifierLane.VOW_EFFECT_DURATION: (10, 110, 260),
    ModifierLane.VOW_EFFECT_DAMAGE: (10, 110, 260),
}


class PoolCapLaneSeedTests(TestCase):
    """U-keep: seeded lane rows compared with the old rules, which no journey reads in isolation."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_pool_and_cap_lanes()

    def test_each_lane_reproduces_its_old_rule_at_levels_1_11_and_26(self) -> None:
        for lane, expected in _OLD_RULE_VALUES.items():
            actual = tuple(level_baseline(level, lane) for level in (1, 11, 26))
            self.assertEqual(actual, expected, lane)

    def test_each_rung_lane_gains_what_its_old_per_thread_level_number_gave_a_rung(self) -> None:
        for lane, expected in _RUNG_LANE_VALUES.items():
            actual = tuple(level_baseline(rung, lane) for rung in (1, 11, 26))
            self.assertEqual(actual, expected, lane)
            self.assertEqual(
                list(
                    ModifierLevelBaseline.objects.filter(lane=lane)
                    .order_by("level")
                    .values_list("level", flat=True)
                ),
                list(range(1, 31)),
                lane,
            )

    def test_the_fatigue_level_bonus_lane_has_no_rows(self) -> None:
        self.assertFalse(
            ModifierLevelBaseline.objects.filter(lane=ModifierLane.FATIGUE_LEVEL_BONUS).exists()
        )

    def test_every_lane_has_one_row_per_level_1_to_30(self) -> None:
        for lane in _OLD_RULE_VALUES:
            levels = list(
                ModifierLevelBaseline.objects.filter(lane=lane)
                .order_by("level")
                .values_list("level", flat=True)
            )
            self.assertEqual(levels, list(range(1, 31)), lane)

    def test_a_reseed_keeps_a_staff_retune(self) -> None:
        row = ModifierLevelBaseline.objects.get(lane=ModifierLane.ANIMA_POOL, level=5)
        row.baseline = 123
        row.save()
        seed_pool_and_cap_lanes()
        self.assertEqual(level_baseline(5, ModifierLane.ANIMA_POOL), 123)

    def test_the_fatigue_config_row_is_the_shipped_terms(self) -> None:
        config = FatigueConfig.objects.get(pk=1)
        self.assertEqual(
            (
                config.stat_multiplier,
                config.willpower_multiplier,
                config.regain_percent,
                config.rest_ap_cost,
            ),
            (10, 3, 30, 25),
        )
