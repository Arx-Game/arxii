"""Collection difficulty from local order/crime (#696 item 1)."""

from django.test import TestCase

from world.areas.factories import AreaFactory
from world.checks.gm_words import gm_word_difficulty
from world.currency.models import OrgIncomeStream
from world.currency.services import (
    _collection_target_difficulty,
)
from world.locations.constants import KeyType, LocationParentType, StatKey
from world.locations.models import LocationValueModifier
from world.scenes.action_constants import DifficultyChoice
from world.traits.factories import ensure_level_ladder


def _write_stat_modifier(area, stat_key: str, value: int) -> None:
    """Author an area-level cascade row the way turf_services._sync_crime_modifier does."""
    LocationValueModifier.objects.create(
        parent_type=LocationParentType.AREA,
        area=area,
        room_profile=None,
        key_type=KeyType.STAT,
        stat_key=stat_key,
        value=value,
        change_per_day=0,
    )


class CollectionTargetDifficultyTests(TestCase):
    """The difficulty is read at the level the collector plays at, here 5."""

    LEVEL = 5

    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()

    def _word(self, word: str) -> int:
        return gm_word_difficulty(word, self.LEVEL)

    def test_crime_raises_difficulty_worst_stop_wins(self) -> None:
        area_a = AreaFactory()
        area_b = AreaFactory()
        _write_stat_modifier(area_a, StatKey.CRIME, 10)
        _write_stat_modifier(area_b, StatKey.CRIME, 5)
        streams = [OrgIncomeStream(area=area_a), OrgIncomeStream(area=area_b)]
        difficulty = _collection_target_difficulty(streams, self.LEVEL)
        # Ten points of crime are ten tenths: one whole level's width (8) above Normal.
        self.assertEqual(difficulty, self._word(DifficultyChoice.NORMAL) + 8)
