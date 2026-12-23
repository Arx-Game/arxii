"""Fuzz: what a region's climate makes a room feel, as a property (#1522).

From ``world.weather.services.climate_exposure_base``: "``temperature`` > 0 → HEAT, < 0 →
COLD; ``moisture`` > 0 → WET, < 0 → DRY", the season's shift is added to the temperature
first, and wind "is never climate-driven". From ``world.locations.services.felt_exposure``:
temperature is "felt in full" through any enclosure, a room's own fixtures are added before
the floor at 0, and the nearest area with a climate is the one that counts.
"""

from __future__ import annotations

from datetime import UTC, datetime

from hypothesis import example, given, strategies as st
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
from world.weather.constants import MONTH_TEMPERATURE_SHIFT
from world.weather.factories import ClimateFactory
from world.weather.services import month_temperature_shift

weights = st.integers(min_value=-100, max_value=100)


class ClimateExposureProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        region = AreaFactory(level=AreaLevel.BARONY)
        cls.region_id = region.pk
        cls.ward_id = AreaFactory(level=AreaLevel.WARD, parent=region).pk

    @given(
        climate_weights=st.tuples(weights, weights),
        month=st.none() | st.integers(min_value=1, max_value=12),
        fixture=weights,
        enclosure=st.sampled_from(RoomEnclosure.values),
        ward_has_its_own=st.booleans(),
    )
    @example((50, -50), None, 0, "walled", False)  # a desert is hot and dry
    @example((50, 0), None, -30, "walled", False)  # a fixture fights the heat before the floor
    @example((50, 0), None, -70, "sealed", False)  # and never cools past nothing
    @example((0, 0), 1, 0, "walled", False)  # a mild land is cold in the first month
    @example((60, 40), 1, 0, "walled", True)  # a hot land has no winter
    def test_the_climate_splits_onto_the_exposure_axes(
        self, climate_weights, month, fixture, enclosure, ward_has_its_own
    ) -> None:
        temperature, moisture = climate_weights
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
            shift = MONTH_TEMPERATURE_SHIFT[month]
        room = RoomProfileFactory(area=ward, enclosure=enclosure).objectdb
        LocationValueModifier.objects.create(
            parent_type=LocationParentType.AREA, area=ward, stat_key=StatKey.HEAT, value=fixture
        )

        warmth = temperature + shift
        feels = {key: felt_exposure(room, stat_key=key) for key in StatKey}
        heat = max(0, warmth)
        self.assertEqual(feels[StatKey.HEAT], max(heat + fixture, 0))
        self.assertEqual(feels[StatKey.COLD], -warmth if warmth < 0 else 0)
        self.assertEqual(feels[StatKey.DRY], -moisture if moisture < 0 else 0)
        rained_on = enclosure == RoomEnclosure.OPEN_AIR and moisture > 0
        self.assertEqual(feels[StatKey.WET], moisture if rained_on else 0)
        self.assertEqual(feels[StatKey.WIND], 0)
        axes = (StatKey.HEAT, StatKey.COLD, StatKey.WET, StatKey.DRY, StatKey.WIND)
        self.assertEqual(room_discomfort(room), sum(feels[key] for key in axes))
        self.assertEqual(comfort_points(room), -room_discomfort(room))

    @given(month=st.integers().filter(lambda month: not 1 <= month <= 12))
    def test_a_month_outside_the_year_shifts_nothing(self, month: int) -> None:
        self.assertEqual(month_temperature_shift(month), 0)
