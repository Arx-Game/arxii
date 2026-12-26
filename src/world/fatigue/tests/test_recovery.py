"""How fatigue comes back, where no journey or property reaches (#5381 step 6).

The regain, Sleep and Rest are walked in
``integration_tests/test_recovering_fatigue_journeys.py``, and their arithmetic is in
``integration_tests/fuzz/test_fatigue_capacity_and_collapse_properties.py``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import patch

from django.test import TestCase, override_settings

from actions.constants import ActionCategory
from actions.definitions.dreams import SleepAction
from world.character_sheets.factories import CharacterSheetFactory
from world.fatigue.models import FatiguePool
from world.game_clock.factories import GameClockFactory
from world.game_clock.models import GameClock
from world.mechanics.constants import FATIGUE_POOL_TARGET_NAMES
from world.vitals.seeds import ensure_foundational_capabilities, ensure_sleeping_condition

MORNING = datetime(1012, 3, 14, 6, 0, tzinfo=UTC)


class ThePoolNames(TestCase):
    def test_a_pools_lever_target_is_named_for_the_pool(self) -> None:
        """The names spelled in the mechanics constants are the fatigue pools' own."""
        assert set(FATIGUE_POOL_TARGET_NAMES) == {category.value for category in ActionCategory}


@override_settings(SEED_SAMPLE_CONTENT=True)
class SleepTheAction(TestCase):
    """``SleepAction`` through ``run``: only a character who is asleep is wiped."""

    def setUp(self) -> None:
        FatiguePool.flush_instance_cache()
        self.sheet = CharacterSheetFactory()
        ensure_foundational_capabilities()
        ensure_sleeping_condition()
        GameClock.flush_instance_cache()
        GameClock.objects.flush_singleton_cache()
        self.addCleanup(GameClock.objects.flush_singleton_cache)
        GameClockFactory(anchor_ic_time=MORNING, paused=True)

    def test_a_sleep_that_does_not_land_wipes_nothing(self) -> None:
        """Something keeps her awake: the Sleeping condition is prevented, so no wipe is
        given and the day's wipe is still hers."""
        pool = FatiguePool.objects.create(character_sheet=self.sheet, physical_current=40)

        with patch("world.conditions.services.apply_condition"):
            SleepAction().run(self.sheet.character)

        pool.refresh_from_db()
        assert pool.physical_current == 40
        assert pool.last_sleep_wipe_ic_date is None
