"""Fuzz: how comfortable a room is, how a person standing in it feels, and how busy it is.

The rules, in the words of the code that states them (#1514, #1522, #5018, #745):

- "A roof stops rain/snow; walls also stop wind", and sheltering "drops only what comes from
  outside": the weather's own rows. "A room's own rows still count indoors." Temperature "seeps
  regardless". An open window lowers the enclosure "by one step", and a sealed room has none.
- A counter "zeroes its own axis but never goes negative or touches another", for the room's
  fixtures as for a person's clothes and wards.
- The room's comfort is "amenities - felt discomfort". A person's discomfort is what is left on
  each axis "minus what their worn clothing (and resonance-imbued garments) mitigate", plus an
  injury penalty scaled by health. "A fur coat doesn't warm the room, it warms you."
- A total "resolves to the highest band it meets", and the reasons come worst first with the
  injury last.
- Each comfort level and each activity band is the highest whose floor the number meets.

The floors themselves are authored numbers, read here from the tables that hold them.
"""

from __future__ import annotations

from django.test import SimpleTestCase
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.constants import ExitKind, RoomEnclosure
from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from evennia_extensions.models import ExitProfile, RoomProfile
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.areas.models import Area
from world.character_sheets.factories import CharacterSheetFactory
from world.game_clock.constants import TimePhase
from world.items.constants import BodyRegion
from world.items.factories import (
    EquippedItemFactory,
    GarmentMitigationFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
)
from world.locations.activity_services import (
    ACTIVITY_BANDS,
    band_for_traffic,
    room_activity_band,
)
from world.locations.character_comfort import character_comfort_summary
from world.locations.constants import (
    COMFORT_BAND_FLOORS,
    COMFORT_LEVEL_FLOORS,
    INJURY_DISCOMFORT_MAX,
    LocationParentType,
    StatKey,
)
from world.locations.models import LocationValueModifier
from world.locations.services import (
    ap_regen_multiplier_pct,
    comfort_level,
    comfort_level_for_points,
    comfort_summary,
    felt_exposure,
    room_enclosure,
)
from world.magic.factories import ResonanceFactory
from world.mechanics.factories import (
    CharacterModifierFactory,
    DistinctionModifierSourceFactory,
    ModifierCategoryFactory,
    ModifierTargetFactory,
)
from world.vitals.factories import CharacterVitalsFactory
from world.weather.constants import WEATHER_SOURCE_PREFIX

#: Every axis that can bite, with the word a player reads for it.
WORDS = {
    StatKey.COLD: "cold",
    StatKey.HEAT: "heat",
    StatKey.WET: "wet",
    StatKey.WIND: "wind",
    StatKey.DRY: "dryness",
}
axes = st.sampled_from(list(WORDS))
#: From the most open to the closest; an open window moves a room one step to the left.
OPEN_AIR, ROOFED, WALLED, SEALED = (
    RoomEnclosure.OPEN_AIR,
    RoomEnclosure.ROOFED,
    RoomEnclosure.WALLED,
    RoomEnclosure.SEALED,
)


def keeps_out(enclosure: str, window: str) -> set[StatKey]:
    """What weather a room keeps out, from the words of the rule."""
    walls = enclosure in {WALLED, SEALED}
    roof = walls or enclosure == ROOFED
    if window == "open" and enclosure == WALLED:
        walls = False
    elif window == "open" and enclosure == ROOFED:
        roof = False
    return ({StatKey.WET} if roof else set()) | ({StatKey.WIND} if walls else set())


class ARoomAndThePersonInIt(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        ward = AreaFactory(level=AreaLevel.WARD)
        profile = RoomProfileFactory(area=ward)
        sheet = CharacterSheetFactory()
        sheet.character.location = profile.objectdb
        category = ModifierCategoryFactory(name="comfort_mitigation")
        cls.sources = {}
        for axis in WORDS:
            target = ModifierTargetFactory(name=f"{axis.value}_mitigation", category=category)
            source = DistinctionModifierSourceFactory(distinction_effect__target=target)
            cls.sources[axis.value] = (source.pk, target.pk)
        cls.ward_pk, cls.room_pk, cls.character_pk = ward.pk, profile.pk, sheet.character.pk
        flush_cache()

    def setup_example(self) -> None:
        super().setup_example()
        flush_cache()

    @settings(max_examples=40, deadline=None)
    @given(
        enclosure=st.sampled_from([OPEN_AIR, ROOFED, WALLED, SEALED]),
        window=st.sampled_from(["none", "shut", "open"]),
        weather=st.dictionaries(axes, st.integers(0, 90), max_size=3),
        fixtures=st.lists(st.tuples(axes, st.integers(-60, 60)), max_size=3),
        amenity=st.integers(0, 3_000),
        clothes=st.lists(
            st.tuples(axes, st.integers(0, 200), st.booleans()),
            max_size=3,
        ),
        wards=st.dictionaries(axes, st.integers(1, 60), max_size=2),
        health=st.sampled_from([100, 75, 50, 0]),
        offset=st.integers(-3_000, 3_000),
    )
    # Rain and wind in a roofed yard: the wind still reaches it.
    @example(
        enclosure=ROOFED,
        window="none",
        weather={StatKey.WET: 8, StatKey.WIND: 5, StatKey.COLD: 7},
        fixtures=[],
        amenity=0,
        clothes=[],
        wards={},
        health=100,
        offset=0,
    )
    # An open window lets the wind into a walled room and not the rain; a sealed one has none.
    @example(
        enclosure=WALLED,
        window="open",
        weather={StatKey.WET: 8, StatKey.WIND: 5},
        fixtures=[(StatKey.WET, 30)],
        amenity=0,
        clothes=[],
        wards={},
        health=100,
        offset=0,
    )
    # A hearth too big for the cold makes nothing hot, and a coat with a ward leaves none of it.
    @example(
        enclosure=SEALED,
        window="none",
        weather={StatKey.COLD: 50, StatKey.HEAT: 5},
        fixtures=[(StatKey.COLD, -60)],
        amenity=200,
        clothes=[],
        wards={},
        health=0,
        offset=0,
    )
    @example(
        enclosure=OPEN_AIR,
        window="none",
        weather={StatKey.COLD: 50, StatKey.HEAT: 60},
        fixtures=[],
        amenity=0,
        clothes=[(StatKey.COLD, 20, False), (StatKey.HEAT, 5, True)],
        wards={StatKey.COLD: 30},
        health=50,
        offset=0,
    )
    def test_the_room_is_what_reaches_it_and_the_person_is_what_is_left(  # noqa: PLR0913 - one drawn value each
        self,
        enclosure: str,
        window: str,
        weather: dict[StatKey, int],
        fixtures: list[tuple[StatKey, int]],
        amenity: int,
        clothes: list[tuple[StatKey, int, bool]],
        wards: dict[StatKey, int],
        health: int,
        offset: int,
    ) -> None:
        room = ObjectDB.objects.get(pk=self.room_pk)
        character = ObjectDB.objects.get(pk=self.character_pk)
        self.furnish(room, enclosure, window, weather, fixtures, amenity)
        self.dress(character, clothes, wards, health)

        self.assertEqual(room_enclosure(room), enclosure)
        sheltered = keeps_out(enclosure, window)
        felt = {}
        for axis in WORDS:
            outside = 0 if axis in sheltered else weather.get(axis, 0)
            own = sum(amount for fixture_axis, amount in fixtures if fixture_axis == axis)
            felt[axis] = max(0, outside + own)
        self.assertEqual({axis: felt_exposure(room, stat_key=axis) for axis in WORDS}, felt)

        readout = comfort_summary(room)
        points = amenity - sum(felt.values())
        self.assertEqual((readout.points, readout.amenity), (points, amenity))
        self.assertEqual(readout.felt_exposures, {axis: n for axis, n in felt.items() if n})
        self.assertEqual(readout.level, comfort_level_for_points(points))
        # What an occupant's own condition adds goes into the same pool (``comfort_level``).
        self.assertEqual(
            comfort_level(room, comfort_offset=offset), comfort_level_for_points(points + offset)
        )

        left = {
            axis: max(
                0,
                amount
                - wards.get(axis, 0)
                - sum(value for worn_axis, value, _imbued in clothes if worn_axis == axis),
            )
            for axis, amount in felt.items()
        }
        left = {axis: amount for axis, amount in left.items() if amount}
        injury = INJURY_DISCOMFORT_MAX * (100 - health) // 100
        discomfort = sum(left.values()) + injury
        me = character_comfort_summary(character)
        self.assertEqual((me.felt, me.injury, me.discomfort), (left, injury, discomfort))
        met = [label for floor, label in COMFORT_BAND_FLOORS if discomfort >= floor]
        self.assertEqual((me.band, me.band_index), (met[-1], len(met) - 1))

        bites = me.reasons[:-1] if injury else me.reasons
        self.assertEqual("injured" in me.reasons, bool(injury))
        self.assertCountEqual(bites, [WORDS[axis] for axis in left])
        strength = {WORDS[axis]: amount for axis, amount in left.items()}
        self.assertEqual(
            [strength[word] for word in bites], sorted(strength.values(), reverse=True)
        )

    def furnish(  # noqa: PLR0913 - one drawn value each
        self,
        room: ObjectDB,
        enclosure: str,
        window: str,
        weather: dict[StatKey, int],
        fixtures: list[tuple[StatKey, int]],
        amenity: int,
    ) -> None:
        """The weather over the ward, the room's walls, its window and what stands in it."""
        profile = RoomProfile.objects.get(pk=self.room_pk)
        # "Default WALLED = a normal indoor room": a walled room is one nobody set.
        if enclosure != WALLED:
            profile.enclosure = enclosure
            profile.save(update_fields=["enclosure"])
        if window != "none":
            opening = ObjectDBFactory(
                db_key="window", db_typeclass_path="typeclasses.exits.Exit", location=room
            )
            opening_profile = ExitProfile.get_or_create_for_exit(opening)
            opening_profile.exit_kind = ExitKind.WINDOW
            opening_profile.is_open = window == "open"
            opening_profile.save()
        for axis, value in weather.items():
            LocationValueModifier.objects.create(
                parent_type=LocationParentType.AREA,
                area=Area.objects.get(pk=self.ward_pk),
                stat_key=axis,
                value=value,
                source=f"{WEATHER_SOURCE_PREFIX}{self.ward_pk}",
            )
        for axis, value in [*fixtures, (StatKey.AMENITY, amenity)]:
            LocationValueModifier.objects.create(
                parent_type=LocationParentType.ROOM,
                room_profile=profile,
                stat_key=axis,
                value=value,
                source="builder",
            )

    def dress(
        self,
        character: ObjectDB,
        clothes: list[tuple[StatKey, int, bool]],
        wards: dict[StatKey, int],
        health: int,
    ) -> None:
        """What the character wears, what wards them, and how hurt they are."""
        sheet = character.sheet_data
        for region, (axis, value, imbued) in zip(BodyRegion.values, clothes, strict=False):
            garment = ItemTemplateFactory()
            GarmentMitigationFactory(
                item_template=garment,
                stat_key=axis,
                value=value,
                resonance=ResonanceFactory() if imbued else None,
            )
            EquippedItemFactory(
                character=sheet,
                body_region=region,
                item_instance=ItemInstanceFactory(template=garment),
            )
        for axis, value in wards.items():
            source_pk, target_pk = self.sources[axis.value]
            CharacterModifierFactory(
                character=sheet, value=value, source_id=source_pk, target_id=target_pk
            )
        CharacterVitalsFactory(
            character_sheet=sheet, health=health, max_health=100, base_max_health=100
        )


class ComfortLevelsAndCrowds(SimpleTestCase):
    """The tables that turn a number into a level or a word."""

    @given(points=st.integers(-20_000, 20_000), more=st.integers(0, 20_000))
    @example(points=0, more=99)
    @example(points=-10_001, more=1)
    @example(points=9_999, more=1)
    @example(points=-1, more=1)
    @example(points=99, more=1)
    def test_a_level_is_the_highest_whose_floor_is_met(self, points: int, more: int) -> None:
        """The shape is fixed: "0-100 = L5" and "±10k ends". The cuts between are tunable."""
        met = [level for floor, level in COMFORT_LEVEL_FLOORS if points >= floor]
        level = comfort_level_for_points(points)
        self.assertEqual(level, max(met, default=1))
        self.assertEqual((level > 5, level < 5), (points >= 100, points < 0))
        self.assertEqual((level == 10, level == 1), (points >= 10_000, points < -10_000))
        # A better level never regenerates slower, and the neutral one changes nothing.
        better = comfort_level_for_points(points + more)
        self.assertGreaterEqual(ap_regen_multiplier_pct(better), ap_regen_multiplier_pct(level))
        self.assertEqual(ap_regen_multiplier_pct(5), 0)

    @given(traffic=st.integers(0, 100))
    @example(traffic=0)
    @example(traffic=69)
    @example(traffic=70)
    @example(traffic=100)
    def test_a_crowd_is_the_highest_band_it_reaches(self, traffic: int) -> None:
        """ "The highest threshold <= the value wins.\" """
        met = [(label, spread) for floor, label, spread in ACTIVITY_BANDS if floor <= traffic]
        band = band_for_traffic(traffic)
        self.assertEqual((band.label, band.multiplier), met[-1])

    def test_an_empty_room_spreads_nothing_and_a_busy_one_is_the_baseline(self) -> None:
        bands = [band_for_traffic(traffic) for traffic in (0, 60, 69, 70, 100)]
        self.assertEqual(
            [band.label for band in bands], ["Empty", "Busy", "Busy", "Bustling", "Thronging"]
        )
        self.assertEqual([bands[0].multiplier, bands[1].multiplier], [0.0, 1.0])
        self.assertGreater(bands[-1].multiplier, 1.0)

    def test_a_place_fills_toward_evening_and_empties_at_night_and_dawn(self) -> None:
        """ "Busy by day, busier at dusk, Quiet at night, Steady at dawn." """
        band = {phase: room_activity_band(None, ic_phase=phase) for phase in TimePhase}
        self.assertEqual(
            [band[phase].label for phase in (TimePhase.DAY, TimePhase.NIGHT, TimePhase.DAWN)],
            ["Busy", "Quiet", "Steady"],
        )
        self.assertGreaterEqual(band[TimePhase.DUSK].multiplier, band[TimePhase.DAY].multiplier)
