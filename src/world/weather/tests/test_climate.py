"""A climate is found by its name, which is how exported content refers to it (#2448)."""

from django.test import TestCase

from world.weather.models import Climate


class ClimateNaturalKeyTests(TestCase):
    """Climate carries a name natural key (#2448), like WeatherType."""

    def test_get_by_natural_key(self) -> None:
        climate = Climate.objects.create(name="Temperate-Test")
        assert Climate.objects.get_by_natural_key("Temperate-Test").pk == climate.pk
