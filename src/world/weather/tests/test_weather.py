"""Two weather services nothing in the game calls this way yet (#1522)."""

from django.test import TestCase

from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.game_clock.constants import Season, TimePhase
from world.locations.constants import StatKey
from world.locations.models import LocationValueModifier
from world.weather.factories import (
    ClimateFactory,
    RegionWeatherStateFactory,
    WeatherEmitFactory,
    WeatherTypeExposureFactory,
    WeatherTypeFactory,
)
from world.weather.services import (
    clear_region_weather,
    get_effective_weather,
    roll_region_weather,
    select_weather_emit,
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


class WeatherEmitTests(TestCase):
    def test_explicit_season_phase_override(self) -> None:
        storm = WeatherTypeFactory()
        WeatherEmitFactory(weather_type=storm, text="dusk autumn", in_autumn=True, at_dusk=True)
        region = AreaFactory(level=AreaLevel.BARONY)
        RegionWeatherStateFactory(area=region, weather_type=storm)
        emit = select_weather_emit(region, season=Season.AUTUMN, phase=TimePhase.DUSK)
        assert emit is not None
        assert emit.text == "dusk autumn"
