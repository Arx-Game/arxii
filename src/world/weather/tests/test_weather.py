"""Clearing a region's sky by hand (#1522): nothing in the game calls it yet."""

from django.test import TestCase

from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.locations.constants import StatKey
from world.locations.models import LocationValueModifier
from world.weather.factories import (
    ClimateFactory,
    WeatherTypeExposureFactory,
    WeatherTypeFactory,
)
from world.weather.services import (
    clear_region_weather,
    get_effective_weather,
    roll_region_weather,
)


class ClearRegionWeatherTests(TestCase):
    def test_clear_region_weather_removes_state_and_modifiers(self) -> None:
        storm = WeatherTypeFactory()
        WeatherTypeExposureFactory(weather_type=storm, stat_key=StatKey.WET, value=40)
        region = AreaFactory(level=AreaLevel.BARONY, climate=ClimateFactory(temperature=50))
        roll_region_weather(region, weather_type=storm)

        clear_region_weather(region)
        assert get_effective_weather(region) is None
        assert not LocationValueModifier.objects.filter(source=f"weather:{region.pk}").exists()
