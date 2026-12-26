"""The tier seed leaves the tiers staff own alone (#5093)."""

from django.test import TestCase

from world.checks.modifier_models import LevelTier
from world.seeds.modifier_values import seed_level_tiers


class LevelTierSeedTests(TestCase):
    """U-keep: guards rows staff wrote, on a re-seed no journey runs."""

    def test_the_seed_leaves_tiers_staff_already_own(self) -> None:
        # Staff moved the level-11 tier to 12: a re-seed must not add a second jump at 11.
        moved = LevelTier.objects.get(start_level=11)
        moved.start_level = 12
        moved.bonus_points = 40
        moved.save()
        seed_level_tiers()
        self.assertEqual(
            list(LevelTier.objects.values_list("start_level", "bonus_points")),
            [(3, 0), (6, 24), (12, 40), (16, 24), (21, 24), (26, 24)],
        )
