"""Fuzz: what a region's climate makes a room feel, as a property (#1522).

From ``world.weather.services.climate_exposure_base``: "``temperature`` > 0 → HEAT, < 0 →
COLD; ``moisture`` > 0 → WET, < 0 → DRY", the season's shift is added to the temperature
first, and wind "is never climate-driven". From ``world.locations.services.felt_exposure``:
temperature is "felt in full" through any enclosure, a room's own fixtures are added before
the floor at 0, and the nearest area with a climate is the one that counts.
"""

from __future__ import annotations

from datetime import UTC, datetime

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.constants import RoomEnclosure
from evennia_extensions.factories import RoomProfileFactory
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.areas.models import Area
from world.game_clock.factories import GameClockFactory
from world.locations.constants import LocationParentType, StatKey
from world.locations.models import LocationValueModifier
from world.locations.services import comfort_points, felt_exposure, room_discomfort
from world.weather.factories import ClimateFactory
from world.weather.services import month_temperature_shift

weights = st.integers(min_value=-100, max_value=100)

#: The axes a climate feeds, each of which a fixture of the ward may add to or take from.
FITTED = (StatKey.HEAT, StatKey.COLD, StatKey.WET, StatKey.DRY)

#: The season's shift for each month, typed from ``MONTH_TEMPERATURE_SHIFT``'s own table.
SHIFTS = {
    1: -50,
    2: -35,
    3: -15,
    4: 5,
    5: 20,
    6: 35,
    7: 45,
    8: 35,
    9: 15,
    10: 0,
    11: -15,
    12: -35,
}


class ClimateExposureProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        region = AreaFactory(level=AreaLevel.BARONY)
        cls.region_id = region.pk
        cls.ward_id = AreaFactory(level=AreaLevel.WARD, parent=region).pk

    @settings(max_examples=30)
    @given(
        climate_weights=st.tuples(weights, weights),
        month=st.none() | st.integers(min_value=1, max_value=12),
        fixture=st.tuples(st.sampled_from(FITTED), weights),
        enclosure=st.sampled_from(RoomEnclosure.values),
        ward_has_its_own=st.booleans(),
    )
    @example((50, -50), None, (StatKey.HEAT, 0), "walled", False)  # a desert is hot and dry
    # A fixture fights the heat before the floor, and never cools past nothing.
    @example((50, 0), None, (StatKey.HEAT, -30), "walled", False)
    @example((50, 0), None, (StatKey.HEAT, -70), "sealed", False)
    # What an axis lacks is nothing, and never a debt a fixture has to pay off first.
    @example((-50, 0), None, (StatKey.HEAT, 30), "walled", False)
    @example((50, 0), None, (StatKey.COLD, 30), "walled", False)
    @example((0, 50), None, (StatKey.DRY, 30), "walled", False)
    @example((0, -50), None, (StatKey.WET, 30), "open_air", False)
    @example((0, 0), 1, (StatKey.HEAT, 0), "walled", False)  # a mild land is cold in midwinter
    @example((60, 40), 1, (StatKey.HEAT, 0), "walled", True)  # a hot land has no winter
    @example((50, 40), None, (StatKey.HEAT, 0), "open_air", False)  # rain in the open; no wind
    @example((50, 0), None, (StatKey.HEAT, 0), "sealed", False)  # walls keep no heat out
    @example((-50, 0), None, (StatKey.HEAT, 0), "walled", False)  # cold with no season
    @example((0, 0), 7, (StatKey.HEAT, 0), "walled", False)  # a mild land is hot in midsummer
    def test_the_climate_splits_onto_the_exposure_axes(
        self, climate_weights, month, fixture, enclosure, ward_has_its_own
    ) -> None:
        temperature, moisture = climate_weights
        fitted, fixture_value = fixture
        region, ward = Area.objects.get(pk=self.region_id), Area.objects.get(pk=self.ward_id)
        climate = ClimateFactory(temperature=temperature, moisture=moisture)
        # The other climate is the region's, and the ward's own shadows it.
        region.climate = (
            ClimateFactory(temperature=-99, moisture=99) if ward_has_its_own else climate
        )
        ward.climate = climate if ward_has_its_own else None
        region.save()
        ward.save()
        shift = 0
        if month is not None:
            GameClockFactory(anchor_ic_time=datetime(1010, month, 15, 12, tzinfo=UTC), paused=True)
            shift = SHIFTS[month]
        room = RoomProfileFactory(area=ward, enclosure=enclosure).objectdb
        LocationValueModifier.objects.create(
            parent_type=LocationParentType.AREA, area=ward, stat_key=fitted, value=fixture_value
        )

        warmth = temperature + shift
        feels = {key: felt_exposure(room, stat_key=key) for key in StatKey}

        def with_the_fixture(key: StatKey, from_the_climate: int) -> int:
            own = fixture_value if key == fitted else 0
            return max(0, max(0, from_the_climate) + own)

        self.assertEqual(feels[StatKey.HEAT], with_the_fixture(StatKey.HEAT, warmth))
        self.assertEqual(feels[StatKey.COLD], with_the_fixture(StatKey.COLD, -warmth))
        self.assertEqual(feels[StatKey.DRY], with_the_fixture(StatKey.DRY, -moisture))
        # Under a roof the climate's rain reads as nothing; what the place adds still counts.
        rain = moisture if enclosure == RoomEnclosure.OPEN_AIR else 0
        self.assertEqual(feels[StatKey.WET], with_the_fixture(StatKey.WET, rain))
        self.assertEqual(feels[StatKey.WIND], 0)
        axes = (StatKey.HEAT, StatKey.COLD, StatKey.WET, StatKey.DRY, StatKey.WIND)
        self.assertEqual(room_discomfort(room), sum(feels[key] for key in axes))
        self.assertEqual(comfort_points(room), -room_discomfort(room))

    def test_each_month_shifts_by_its_own_amount(self) -> None:
        """Coldest in the first month, hottest in the seventh, warmer each month up to it and
        colder each month after."""
        shifts = [month_temperature_shift(month) for month in range(1, 13)]
        self.assertEqual(shifts, [SHIFTS[month] for month in range(1, 13)])
        self.assertEqual(shifts[:7], sorted(set(shifts[:7])))
        self.assertEqual(shifts[6:], sorted(set(shifts[6:]), reverse=True))
        self.assertTrue(shifts[0] < 0 < shifts[6])

    @given(month=st.integers().filter(lambda month: not 1 <= month <= 12))
    def test_a_month_outside_the_year_shifts_nothing(self, month: int) -> None:
        self.assertEqual(month_temperature_shift(month), 0)
