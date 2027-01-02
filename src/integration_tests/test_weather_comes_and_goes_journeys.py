"""Journeys: the weather turns, and Ysmay reads it where she stands (#1522, #2845).

The scheduler's weather tick rolls each region that has a climate when the in-game time of
day changes. Ysmay types ``time`` in the street and reads what the sky holds; the web page's
panel reads the same conditions. A warm region never rolls snow, the authored graph decides
what follows what, and a feast day overrides everything. A place has one weather, its own or
the one it inherits, and staff can hold an area in one season all year (#6056) or at one time
of day (#6267).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

from django.test import tag
from django.utils import timezone
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from evennia.utils.ansi import strip_ansi
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.constants import RoomEnclosure
from evennia_extensions.factories import RoomDescVariantFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.areas.models import Area
from world.conditions.factories import ensure_radiant_damage_type
from world.game_clock.constants import Season, TimePhase
from world.game_clock.factories import GameClockFactory
from world.game_clock.models import GameClock, ScheduledTaskRecord
from world.locations.constants import StatKey
from world.locations.models import LocationValueModifier
from world.locations.services import effective_stats_for_rooms, felt_exposure
from world.narrative.ambient_texture import select_ambient_emit
from world.narrative.factories import AmbientEmitFactory
from world.species.moon_pull import felt_moon_pull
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
from world.weather.services import roll_region_weather
from world.weather.tasks import WEATHER_TASK_KEY, roll_and_echo_weather

NO_WEATHER = "The weather here is unremarkable."


class _TheStreet(JourneyCase):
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


class TheWeatherWhereSheStands(_TheStreet):
    """What the sky brings her, when it turns, and what it does to the street."""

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


class OnePlaceOneWeather(_TheStreet):
    """Fog in Ysmay's ward, which has a climate of its own; snow in the cold region around it,
    where Hobb stands on a road."""

    def setUp(self) -> None:
        super().setUp()
        self.set_clock(month=1)
        self.region.climate = ClimateFactory(temperature=-10)
        self.region.save()
        self.ward.climate = ClimateFactory(temperature=100)
        self.ward.save()
        self.snow = WeatherTypeFactory(name="Snow", max_temperature=0)
        self.fog = WeatherTypeFactory(name="Fog", min_temperature=30)
        WeatherTypeExposureFactory(weather_type=self.snow, stat_key=StatKey.WIND, value=40)
        self.road = self.make_room("The Road")
        RoomProfileFactory(
            objectdb=self.road, area=self.region, enclosure=RoomEnclosure.OPEN_AIR, is_outdoor=True
        )
        self.hobb = self.make_player("Hobb", room=self.road)

    def tick(self) -> None:
        """One tick of the scheduler, with both of them in the game."""
        with patch("evennia.SESSION_HANDLER") as handler:
            handler.get_sessions.return_value = [
                MagicMock(puppet=self.ysmay),
                MagicMock(puppet=self.hobb),
            ]
            roll_and_echo_weather()

    @tag("regression")
    def test_the_regions_weather_stays_out_of_a_ward_with_its_own(self) -> None:
        """Regression for #6056. The ward felt its own weather and the region's on top."""
        self.tick()
        self.assertEqual(self.sky(), "Fog")
        self.assertEqual(self.feels(StatKey.WIND), 0)
        self.assertEqual(
            effective_stats_for_rooms([self.street, self.road], [StatKey.WIND]),
            {self.street.pk: {StatKey.WIND: 0}, self.road.pk: {StatKey.WIND: 40}},
        )
        self.assertEqual(felt_exposure(self.road, stat_key=StatKey.WIND), 40)

    @tag("regression")
    def test_each_of_them_is_told_of_one_weather(self) -> None:
        """Regression for #6056. A player in the ward was told of the region's weather too."""
        for weather, text in ((self.snow, "<Snow falls.>"), (self.fog, "<Fog rolls in.>")):
            WeatherEmitFactory(weather_type=weather, text=text, in_winter=True, at_day=True)
        for player in (self.ysmay, self.hobb):
            self.connect_telnet(player)
            self.watch(player)
        self.tick()
        told = [
            [self.said(player).count(text) for text in ("<Snow falls.>", "<Fog rolls in.>")]
            for player in (self.ysmay, self.hobb)
        ]
        self.assertEqual(told, [[0, 1], [1, 0]])

    @tag("regression")
    def test_a_ward_that_loses_its_climate_gets_the_regions_weather(self) -> None:
        """Regression for #6056. The last weather it rolled stayed over the ward for good."""
        self.tick()
        self.assertEqual(self.sky(), "Fog")
        self.ward.climate = None
        self.ward.save()
        self.tick()
        self.assertEqual(self.sky(), "Snow")
        self.assertEqual(self.feels(StatKey.WIND), 40)


class AnAreaHeldInOneSeason(_TheStreet):
    """January, snow on the region, and Ysmay's ward held in spring (#6056)."""

    def setUp(self) -> None:
        super().setUp()
        self.set_clock(month=1)
        self.region.climate = ClimateFactory(temperature=0)
        self.region.save()
        self.ward.season = Season.SPRING
        self.ward.save()
        # Spring is cool enough for snow by its number; no line is written for snow in spring.
        self.snow = WeatherTypeFactory(name="Snow", max_temperature=20, selection_weight=1_000_000)
        WeatherTypeExposureFactory(weather_type=self.snow, stat_key=StatKey.WIND, value=40)
        WeatherEmitFactory(weather_type=self.snow, text="Snow falls.", in_winter=True, at_day=True)
        self.breeze = WeatherTypeFactory(name="Breeze")
        for text, flag in (("Petals drift by.", "in_spring"), ("The wind bites.", "in_winter")):
            WeatherEmitFactory(weather_type=self.breeze, text=text, at_day=True, **{flag: True})
        self.road = self.make_room("The Road")
        RoomProfileFactory(
            objectdb=self.road, area=self.region, enclosure=RoomEnclosure.OPEN_AIR, is_outdoor=True
        )

    def test_it_is_spring_there_while_snow_lies_on_the_road_outside(self) -> None:
        roll_and_echo_weather()
        told = strip_ansi(self.telnet(self.ysmay, "time"))
        self.assertIn("Weather here: Breeze", told)
        self.assertIn("Petals drift by.", told)
        self.assertNotIn("The wind bites.", told)
        # The date is the calendar's everywhere.
        self.assertIn("It is Day in Winter", told)
        self.assertEqual((self.feels(StatKey.COLD), self.feels(StatKey.WIND)), (0, 0))

        self.ysmay.location = self.road
        self.ysmay.save()
        self.assertEqual(self.sky(), "Snow")
        self.assertIn("Snow falls.", self.telnet(self.ysmay, "time"))
        self.assertEqual(felt_exposure(self.road, stat_key=StatKey.COLD), 50)
        self.assertEqual(felt_exposure(self.road, stat_key=StatKey.WIND), 40)

    def test_the_regions_snow_is_not_shown_there_before_its_own_first_weather(self) -> None:
        roll_region_weather(self.region, weather_type=self.snow)
        self.assertNotIn("Weather here", strip_ansi(self.telnet(self.ysmay, "time")))
        self.assertEqual(self.feels(StatKey.WIND), 0)

    def test_a_house_inside_it_is_in_its_season_too(self) -> None:
        house = AreaFactory(level=AreaLevel.BUILDING, parent=self.ward)
        hall = self.make_room("The Hall")
        RoomProfileFactory(objectdb=hall, area=house, enclosure=RoomEnclosure.OPEN_AIR)
        roll_and_echo_weather()
        self.ysmay.location = hall
        self.ysmay.save()
        self.assertEqual(self.sky(), "Breeze")
        self.assertEqual(felt_exposure(hall, stat_key=StatKey.COLD), 0)

    def test_the_room_itself_speaks_of_that_season(self) -> None:
        for text, season in (("<Buds open.>", "in_spring"), ("<Icicles drip.>", "in_winter")):
            flags = dict.fromkeys(("in_spring", "in_summer", "in_autumn", "in_winter"), False)
            AmbientEmitFactory(text=text, **{**flags, season: True})
        for room, line in ((self.street, "<Buds open.>"), (self.road, "<Icicles drip.>")):
            self.assertEqual(select_ambient_emit(room).text, line)

    def staff_member(self) -> tuple[ObjectDB, AccountDB]:
        staff = self.make_player("Marrow", room=self.street)
        account = self.account_of(staff)
        account.is_staff = True
        account.save(update_fields=["is_staff"])
        return staff, account

    @tag("regression")
    def test_a_refused_edit_leaves_the_weather_alone(self) -> None:
        """Regression for #6056. The refused season stayed on the running server's area."""
        self.ward.season = ""
        self.ward.save()
        roll_region_weather(self.region, weather_type=self.snow)
        staff, _account = self.staff_member()
        told = self.web(
            staff, "edit_area", area_id=self.ward.pk, season="Spring", level=self.region.level
        )
        self.assertFalse(told.detail.success)
        self.assertEqual(self.sky(), "Snow")
        self.assertEqual(self.feels(StatKey.WIND), 40)

    def test_staff_set_the_season_in_the_atlas_and_give_it_back(self) -> None:
        staff, account = self.staff_member()
        shown = self.api(account).get(f"/api/world-builder/areas/{self.ward.pk}/manager/").json()
        self.assertEqual(shown["area"]["season"], "Spring")
        self.assertEqual(shown["catalogs"]["seasons"], ["Spring", "Summer", "Autumn", "Winter"])

        told = self.web(staff, "edit_area", area_id=self.ward.pk, season="Monsoon")
        self.assertFalse(told.detail.success)
        self.assertIn("Options: Spring, Summer, Autumn, Winter.", told.detail.message)
        for typed, kept in (("Winter", Season.WINTER), ("", "")):
            self.web(staff, "edit_area", area_id=self.ward.pk, season=typed)
            self.ward.refresh_from_db()
            self.assertEqual(self.ward.season, kept)
        # Back with the calendar and the region: the weather it held is gone at the next tick.
        roll_and_echo_weather()
        self.assertEqual(self.sky(), "Snow")


class AnAreaWhereItIsAlwaysNight(_TheStreet):
    """Noon in midsummer under a full moon, and Ysmay's region held at night (#6267)."""

    def setUp(self) -> None:
        super().setUp()
        self.set_clock(day=14)
        self.region.phase = TimePhase.NIGHT
        self.region.save()
        self.noon = WeatherTypeFactory(name="White Sun", selection_weight=1_000_000)
        WeatherEmitFactory(
            weather_type=self.noon, text="Roofs shimmer.", in_summer=True, at_day=True
        )
        stars = WeatherTypeFactory(name="Stars")
        for text, flag in (("The stars burn cold.", "at_night"), ("Pale sky.", "at_day")):
            WeatherEmitFactory(weather_type=stars, text=text, in_summer=True, **{flag: True})
        self.road = self.make_room("The Road")
        RoomProfileFactory(
            objectdb=self.road,
            area=AreaFactory(level=AreaLevel.BARONY),
            enclosure=RoomEnclosure.OPEN_AIR,
            is_outdoor=True,
        )

    def test_at_noon_she_has_the_moon_there_and_the_sun_on_the_road_outside(self) -> None:
        for room, sun, moon in ((self.street, False, True), (self.road, True, False)):
            self.assertEqual(felt_sun_exposure(self.ysmay, room).residual > 0, sun)
            self.assertEqual(felt_moon_pull(self.ysmay, room).pull > 0, moon)

    def test_she_reads_night_and_the_hour_still_passes(self) -> None:
        roll_and_echo_weather()
        told = strip_ansi(self.telnet(self.ysmay, "time"))
        self.assertIn("It is Night in Summer — 12:00", told)
        self.assertIn("The moon: Full Moon", told)
        # The heavier weather has lines for the day only, so it does not come.
        self.assertIn("Weather here: Stars", told)
        self.assertIn("The stars burn cold.", told)
        page = self.api(self.account_of(self.ysmay))
        read = page.get("/api/weather/conditions/", {"room_id": self.street.pk}).json()
        self.assertEqual((read["phase"], read["moon_phase"]), ("night", "full"))

        self.ysmay.location = self.road
        self.ysmay.save()
        self.assertIn("It is Day in Summer", strip_ansi(self.telnet(self.ysmay, "time")))

    def test_the_street_looks_and_speaks_as_it_does_at_night(self) -> None:
        for room in (self.street, self.road):
            for phase in (TimePhase.DAY, TimePhase.NIGHT):
                RoomDescVariantFactory(
                    room_profile=room.room_profile,
                    season=None,
                    phase=phase,
                    description=f"<The stones by {phase.value}.>",
                )
        for text, phase in (("<Shutters open.>", "at_day"), ("<Lamps gutter.>", "at_night")):
            flags = dict.fromkeys(("at_dawn", "at_day", "at_dusk", "at_night"), False)
            AmbientEmitFactory(text=text, **{**flags, phase: True})
        for room, look, line in (
            (self.street, "<The stones by night.>", "<Lamps gutter.>"),
            (self.road, "<The stones by day.>", "<Shutters open.>"),
        ):
            self.ysmay.location = room
            self.ysmay.save()
            self.assertIn(look, self.telnet(self.ysmay, "look"))
            # The tick passes the clock's own time of day, which the area's beats.
            self.assertEqual(select_ambient_emit(room, phase=TimePhase.DAY).text, line)

    def test_staff_set_the_time_of_day_in_the_atlas_and_give_it_back(self) -> None:
        staff = self.make_player("Marrow", room=self.street)
        account = self.account_of(staff)
        account.is_staff = True
        account.save(update_fields=["is_staff"])
        shown = self.api(account).get(f"/api/world-builder/areas/{self.region.pk}/manager/").json()
        self.assertEqual(shown["area"]["phase"], "Night")
        self.assertEqual(shown["catalogs"]["phases"], ["Dawn", "Day", "Dusk", "Night"])

        told = self.web(staff, "edit_area", area_id=self.region.pk, phase="Teatime")
        self.assertFalse(told.detail.success)
        self.assertIn("Options: Dawn, Day, Dusk, Night.", told.detail.message)
        for typed, kept in (("Dusk", TimePhase.DUSK), ("", "")):
            self.web(staff, "edit_area", area_id=self.region.pk, phase=typed)
            self.region.refresh_from_db()
            self.assertEqual(self.region.phase, kept)
        self.assertIn("It is Day in Summer", strip_ansi(self.telnet(self.ysmay, "time")))
