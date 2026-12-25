"""Journeys: the weather turns, and Ysmay reads it where she stands (#1522, #2845).

The scheduler's weather tick rolls each region that has a climate when the in-game time of
day changes. Ysmay types ``time`` in the street and reads what the sky holds; the web page's
panel reads the same conditions. A warm region never rolls snow, the authored graph decides
what follows what, and a feast day overrides everything.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.ansi import strip_ansi
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.constants import RoomEnclosure
from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.areas.models import Area
from world.conditions.factories import ensure_radiant_damage_type
from world.game_clock.factories import GameClockFactory
from world.game_clock.models import GameClock, ScheduledTaskRecord
from world.locations.constants import StatKey
from world.locations.models import LocationValueModifier
from world.locations.services import felt_exposure
from world.species.sun_exposure import felt_sun_exposure
from world.weather.factories import (
    ClimateFactory,
    FeastDayFactory,
    WeatherEmitFactory,
    WeatherTransitionFactory,
    WeatherTypeExposureFactory,
    WeatherTypeFactory,
    WeatherTypeShelterFactory,
)
from world.weather.models import WeatherType
from world.weather.tasks import WEATHER_TASK_KEY, roll_and_echo_weather

NO_WEATHER = "The weather here is unremarkable."


class TheWeatherWhereSheStands(JourneyCase):
    """A warm region at noon in midsummer, an open street in it, and Ysmay in the street."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        region = AreaFactory(level=AreaLevel.BARONY, climate=ClimateFactory(temperature=50))
        ward = AreaFactory(level=AreaLevel.WARD, parent=region)
        street = cls.make_room("The Street")
        RoomProfileFactory(
            objectdb=street, area=ward, enclosure=RoomEnclosure.OPEN_AIR, is_outdoor=True
        )
        cls.region_id, cls.ward_id, cls.street_id = region.pk, ward.pk, street.pk
        cls.ysmay_id = cls.make_player("Ysmay", room=street).pk
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.region, self.ward = (Area.objects.get(pk=pk) for pk in (self.region_id, self.ward_id))
        self.street, self.ysmay = (
            ObjectDB.objects.get(pk=pk) for pk in (self.street_id, self.ysmay_id)
        )

    # -- the world's hands ----------------------------------------------------

    @staticmethod
    def set_clock(month: int = 7, day: int = 15, hour: int = 12, minute: int = 0) -> None:
        """Stop the clock at this moment of the year 1010."""
        moment = datetime(1010, month, day, hour, minute, tzinfo=UTC)
        clock = GameClock.objects.first()
        if clock is None:
            GameClockFactory(anchor_ic_time=moment, paused=True)
            return
        clock.anchor_ic_time = moment
        clock.save()

    @staticmethod
    def stamp_tick(**fields: datetime) -> None:
        """What the scheduler writes after a tick has run."""
        record, _ = ScheduledTaskRecord.objects.get_or_create(task_key=WEATHER_TASK_KEY)
        for name, value in fields.items():
            setattr(record, name, value)
        record.save()

    @staticmethod
    def retire(*weather_types: WeatherType) -> None:
        for weather_type in weather_types:
            weather_type.is_active = False
            weather_type.save()

    def sky(self) -> str:
        """The weather Ysmay reads on ``time``."""
        told = strip_ansi(self.telnet(self.ysmay, "time"))
        _, _, after = told.partition("Weather here: ")
        return after.partition("\n")[0] if after else NO_WEATHER * (NO_WEATHER in told)

    def feels(self, stat_key: StatKey) -> int:
        return felt_exposure(self.street, stat_key=stat_key)

    # -- what she reads -------------------------------------------------------

    def test_the_tick_brings_weather_that_suits_the_climate(self) -> None:
        self.set_clock(minute=5)
        WeatherTypeFactory(name="Snow", max_temperature=20)
        # So heavy that a roll which took it into account would all but always land on it.
        WeatherTypeFactory(name="Eclipse", is_automated=False, selection_weight=1_000_000)
        sun = WeatherTypeFactory(name="White Sun", min_temperature=30)
        WeatherEmitFactory(weather_type=sun, text="The roofs shimmer.", in_summer=True, at_day=True)
        WeatherEmitFactory(weather_type=sun, text="Frost glitters.", in_winter=True, at_night=True)
        north = AreaFactory(level=AreaLevel.BARONY, climate=ClimateFactory(temperature=-40))
        no_climate = AreaFactory(level=AreaLevel.BARONY)
        self.assertEqual(self.sky(), NO_WEATHER)

        roll_and_echo_weather()

        told = strip_ansi(self.telnet(self.ysmay, "time"))
        self.assertIn(
            "It is Day in Summer — 12:05, the 15th of the Month of Enduring, Year 1010.", told
        )
        self.assertRegex(told, r"Server time: \d\d:\d\d E[SD]T")
        self.assertIn("Weather here: White Sun", told)
        self.assertIn("The roofs shimmer.", told)
        self.assertNotIn("Frost glitters.", told)
        self.assertNotIn("The moon:", told)

        for area, weather in ((north, "Snow"), (no_climate, NO_WEATHER)):
            field = self.make_room("A Field")
            RoomProfileFactory(objectdb=field, area=area)
            self.ysmay.location = field
            self.ysmay.save()
            self.assertEqual(self.sky(), weather)
        # With no climate the season reaches nobody, midsummer or not.
        self.assertEqual(felt_exposure(field, stat_key=StatKey.HEAT), 0)

    def test_the_line_she_reads_fits_the_season_and_the_time_of_day(self) -> None:
        self.set_clock()
        storm = WeatherTypeFactory(name="Storm")
        roll_and_echo_weather()
        lines = {
            "The heat breaks at last.": (7, 12, {"in_summer": True, "at_day": True}),
            "Sleet in the dark.": (1, 23, {"in_winter": True, "at_night": True}),
            "Leaves race the evening.": (10, 18, {"in_autumn": True, "at_dusk": True}),
        }
        for text, (_month, _hour, flags) in lines.items():
            WeatherEmitFactory(weather_type=storm, text=text, **flags)
        for text, (month, hour, _flags) in lines.items():
            self.set_clock(month=month, hour=hour)
            told = self.telnet(self.ysmay, "time")
            self.assertEqual([line for line in lines if line in told], [text])
        # Nothing is written for a spring day, nor for a summer night.
        for month, hour in ((4, 12), (7, 23)):
            self.set_clock(month=month, hour=hour)
            told = self.telnet(self.ysmay, "time")
            self.assertIn("Storm", told)
            self.assertFalse([line for line in lines if line in told])

    def test_the_web_panel_reads_the_same_conditions(self) -> None:
        page = self.api(self.account_of(self.ysmay))
        bare = page.get("/api/weather/conditions/", {"room_id": self.street.pk}).json()
        self.assertIsNone(bare["weather_type"])
        self.assertIsNone(bare["emit_text"])

        self.set_clock()
        storm = WeatherTypeFactory(name="Storm")
        WeatherEmitFactory(
            weather_type=storm, text="Rain lashes down.", in_summer=True, at_day=True
        )
        roll_and_echo_weather()
        read = page.get("/api/weather/conditions/", {"room_id": self.street.pk}).json()
        self.assertEqual(
            [read[key] for key in ("season", "phase", "weather_type", "emit_text")],
            ["summer", "day", "Storm", "Rain lashes down."],
        )

    def test_the_moon_is_read_at_night_and_no_clock_is_said(self) -> None:
        self.assertIn("The world's clock isn't running yet.", self.telnet(self.ysmay, "time"))
        self.set_clock(hour=23)
        told = strip_ansi(self.telnet(self.ysmay, "time"))
        self.assertIn("It is Night in Summer", told)
        # New at the start of the year 2000 and every thirty days from there, so on these
        # two nights it is half a cycle and a whole one along.
        for day, moon in ((14, "Full Moon"), (29, "New Moon")):
            self.set_clock(day=day, hour=23)
            told = strip_ansi(self.telnet(self.ysmay, "time"))
            self.assertIn(f"The moon: {moon}", told)

    def test_a_ward_with_weather_of_its_own_reads_its_own(self) -> None:
        self.set_clock()
        fog, sun = (
            WeatherTypeFactory(name="Fog", max_temperature=20),
            WeatherTypeFactory(name="Sun"),
        )
        self.retire(fog)
        roll_and_echo_weather()
        self.assertEqual(self.sky(), "Sun")
        fog.is_active = True
        fog.save()
        self.retire(sun)
        self.ward.climate = ClimateFactory(temperature=-40)
        self.ward.save()
        roll_and_echo_weather()
        self.assertEqual(self.sky(), "Fog")

    def test_a_region_nothing_suits_keeps_its_sky(self) -> None:
        self.set_clock()
        roll_and_echo_weather()  # nothing at all to roll, in a region with no sky yet
        self.assertEqual(self.sky(), NO_WEATHER)
        sun = WeatherTypeFactory(name="Sun")
        roll_and_echo_weather()
        self.retire(sun)
        WeatherTypeFactory(name="Blizzard", max_temperature=0)
        WeatherTypeFactory(name="Firestorm", min_temperature=200)
        roll_and_echo_weather()
        self.assertEqual(self.sky(), "Sun")

    # -- when it turns --------------------------------------------------------

    def test_the_sky_turns_when_the_time_of_day_does(self) -> None:
        self.set_clock(hour=12)
        sun = WeatherTypeFactory(name="Sun")
        roll_and_echo_weather()  # the first tick ever does not wait for a boundary
        self.assertEqual(self.sky(), "Sun")
        self.stamp_tick(last_ic_run_at=datetime(1010, 7, 15, 12, 0, tzinfo=UTC))
        self.retire(sun)
        WeatherTypeFactory(name="Rain")

        self.set_clock(hour=13)
        roll_and_echo_weather()
        self.assertEqual(self.sky(), "Sun")
        self.set_clock(hour=23)
        roll_and_echo_weather()
        self.assertEqual(self.sky(), "Rain")

    def test_with_no_clock_the_sky_turns_every_two_hours(self) -> None:
        # Without a clock no day is a feast day, so the feast's sky never comes.
        madness = WeatherTypeFactory(name="Moon Madness", is_automated=False)
        FeastDayFactory(ic_month=10, ic_day=31, weather_type=madness)
        sun = WeatherTypeFactory(name="Sun")
        roll_and_echo_weather()
        self.assertEqual(self.sky(), "Sun")
        self.retire(sun)
        WeatherTypeFactory(name="Rain")
        self.stamp_tick(last_run_at=timezone.now() - timedelta(minutes=30))
        roll_and_echo_weather()
        self.assertEqual(self.sky(), "Sun")
        self.stamp_tick(last_run_at=timezone.now() - timedelta(hours=3))
        roll_and_echo_weather()
        self.assertEqual(self.sky(), "Rain")

    def test_a_feast_day_has_its_own_sky(self) -> None:
        madness = WeatherTypeFactory(name="Moon Madness", is_automated=False)
        WeatherTypeFactory(name="Clear")
        feast = FeastDayFactory(ic_month=10, ic_day=31, weather_type=madness)
        self.set_clock(month=10, day=31)
        roll_and_echo_weather()
        self.assertEqual(self.sky(), "Moon Madness")
        self.set_clock(month=11, day=1)
        roll_and_echo_weather()
        self.assertEqual(self.sky(), "Clear")
        feast.is_active = False
        feast.save()
        self.set_clock(month=10, day=31)
        roll_and_echo_weather()
        self.assertEqual(self.sky(), "Clear")

    def test_what_follows_is_what_the_graph_allows(self) -> None:
        """Weather walks its authored edges; where none lead anywhere that suits the climate,
        it rolls from everything that does (ADR-0181)."""
        self.set_clock()
        clear = WeatherTypeFactory(name="Clear")
        roll_and_echo_weather()
        overcast = WeatherTypeFactory(name="Overcast")
        storm = WeatherTypeFactory(name="Storm", selection_weight=1_000_000)
        WeatherTransitionFactory(from_type=clear, to_type=overcast)
        roll_and_echo_weather()
        self.assertEqual(self.sky(), "Overcast")

        # Overcast leads nowhere, so everything that suits may come, by its weight.
        self.retire(overcast)
        roll_and_echo_weather()
        self.assertEqual(self.sky(), "Storm")

        # A storm leads only to snow, which this region is too warm for.
        snow = WeatherTypeFactory(name="Snow", max_temperature=20)
        WeatherTransitionFactory(from_type=storm, to_type=snow, weight=5)
        self.retire(storm, clear)
        WeatherTypeFactory(name="Fog")
        roll_and_echo_weather()
        self.assertEqual(self.sky(), "Fog")

    # -- what it does to the street --------------------------------------------

    def test_a_storm_soaks_the_street_until_it_fades_or_passes(self) -> None:
        self.set_clock()
        storm = WeatherTypeFactory(name="Storm")
        WeatherTypeExposureFactory(weather_type=storm, stat_key=StatKey.WET, value=40)
        WeatherTypeExposureFactory(weather_type=storm, stat_key=StatKey.WIND, value=30)
        roll_and_echo_weather()
        self.assertEqual((self.feels(StatKey.WET), self.feels(StatKey.WIND)), (40, 30))
        self.assertIn("wet", self.telnet(self.ysmay, "comfort").lower())
        # A roll that comes again replaces the rows it wrote and adds nothing to them.
        roll_and_echo_weather()
        self.assertEqual(self.feels(StatKey.WET), 40)

        # One day with no further roll and it has faded away.
        rows = LocationValueModifier.objects.filter(area=self.region)
        for row in rows:
            row.applied_at = timezone.now() - timedelta(days=1)
            row.save()
        self.assertEqual((self.feels(StatKey.WET), self.feels(StatKey.WIND)), (0, 0))

        roll_and_echo_weather()
        self.assertEqual(self.feels(StatKey.WET), 40)
        self.retire(storm)
        WeatherTypeFactory(name="Clear")
        roll_and_echo_weather()
        self.assertEqual((self.feels(StatKey.WET), self.feels(StatKey.WIND)), (0, 0))
        self.assertNotIn("wet", self.telnet(self.ysmay, "comfort").lower())

    def test_an_overcast_sky_shades_her_from_the_sun(self) -> None:
        """Cloud cover is area-wide shelter (ADR-0180)."""
        self.set_clock()
        overcast = WeatherTypeFactory(name="Overcast")
        WeatherTypeShelterFactory(
            weather_type=overcast, damage_type=ensure_radiant_damage_type(), value=6
        )
        bare = felt_sun_exposure(self.ysmay, self.street)
        roll_and_echo_weather()
        shaded = felt_sun_exposure(self.ysmay, self.street)
        self.assertEqual((bare.shade, shaded.shade), (0, 6))
        self.assertEqual(shaded.residual, bare.residual - 6)
        # Like the rain, the shade fades in a day if no roll comes again.
        for row in LocationValueModifier.objects.filter(area=self.region):
            row.applied_at = timezone.now() - timedelta(days=1)
            row.save()
        self.assertEqual(felt_sun_exposure(self.ysmay, self.street).shade, 0)
        # A new sky takes away the shade the last one brought, before it has faded.
        roll_and_echo_weather()
        self.assertEqual(felt_sun_exposure(self.ysmay, self.street).shade, 6)
        self.retire(overcast)
        WeatherTypeFactory(name="Clear")
        roll_and_echo_weather()
        self.assertEqual(felt_sun_exposure(self.ysmay, self.street).shade, 0)
