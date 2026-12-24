"""Fuzz: how much sun and moon reaches a character, and what the sun does to one it harms
(#5697).

The rules come from ``docs/systems/species.md`` ("Sunlight Bane & Allergy", #2846) and the
docstrings of ``world.species.sun_exposure``, ``sun_sensitivity`` and ``moon_pull``:

    "residual = max(0, base(phase, sky) - shade - coverage - authored - resonance - magic)",
        the full sun by day, half of it at dawn and dusk and none at night; an indoor room or
        an authored ROOFED or SEALED one has none.
    Clothing: a garment that is not revealing protects each sun-relevant region it is worn
        over, up to a cap; fingers and ears are jewelry. A revealing one gives only what staff
        authored on it, and resonance-imbued protection is its own field.
    Bane: "clothing and magic stop the damage, but only real shadow clears the debuff".
        Allergy: no floor, and it "shrugs off" a little before feeling anything.
    The five promises #2846 made: "A fully covered vampire is debuffed but takes no damage.
        Parasol + shade keeps a vampire at zero damage. Only real shadow clears a vampire's
        condition. A covered dhampir feels a token penalty at most. A nude allergy-tier
        sunbather escalates into genuine peril."
    Moon: "pull = max(0, base(illumination, NIGHT, sky) - shade)"; "mundane clothing and
        modifier magic never enter it"; a shift there is worth "1.0 baseline, rising linearly
        with the felt pull" to half again under a clear full moon.

The magnitudes are the placeholder tuning the constants file documents.
"""

from __future__ import annotations

from unittest.mock import patch

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase
import pytest

from evennia_extensions.constants import RoomEnclosure
from evennia_extensions.factories import RoomProfileFactory
from world.areas.positioning.models import PositionShelter
from world.areas.positioning.services import create_position, place_in_position
from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.factories import ensure_radiant_damage_type
from world.game_clock.constants import TimePhase
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import EquippedItemFactory, ItemInstanceFactory, ItemTemplateFactory
from world.items.models import GarmentMitigation
from world.locations.constants import KeyType, StatKey
from world.locations.models import LocationValueOverride
from world.magic.factories import ResonanceFactory
from world.magic.models import Resonance
from world.mechanics.factories import CharacterModifierFactory, ModifierTargetFactory
from world.mechanics.models import ModifierTarget
from world.species.moon_pull import felt_moon_pull, moon_clarity_instance_value
from world.species.sun_exposure import SunExposure, felt_sun_exposure
from world.species.sun_sensitivity import SunSensitivity, sun_severity

SUNLIGHT = {TimePhase.DAY: 10, TimePhase.DAWN: 5, TimePhase.DUSK: 5, TimePhase.NIGHT: 0}
#: Where covered skin keeps the sun off, one point each and at most six.
SKIN = (
    BodyRegion.HEAD,
    BodyRegion.FACE,
    BodyRegion.NECK,
    BodyRegion.SHOULDERS,
    BodyRegion.TORSO,
    BodyRegion.BACK,
    BodyRegion.LEFT_ARM,
    BodyRegion.RIGHT_ARM,
    BodyRegion.LEFT_HAND,
    BodyRegion.RIGHT_HAND,
    BodyRegion.LEFT_LEG,
    BodyRegion.RIGHT_LEG,
    BodyRegion.FEET,
)
MOST_COVER = 6
#: The severity at which the sun starts to burn, and the shade that clears a bane.
BURNS_AT = 6
SHADOW_CLEARS_AT = 2

amounts = st.integers(0, 12)
phases = st.sampled_from(list(TimePhase))


def _exposure(base: int, shade: int, coverage: int, authored: int, magic: int) -> SunExposure:
    return SunExposure(
        base=base,
        shade=shade,
        coverage=coverage,
        authored_sun=authored,
        resonance_sun=0,
        magic=magic,
        residual=max(0, base - shade - coverage - authored - magic),
        shade_only_residual=max(0, base - shade),
    )


class WhatTheSunDoes(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        base=st.sampled_from([0, 5, 10]),
        shade=amounts,
        coverage=st.integers(0, MOST_COVER),
        authored=amounts,
        magic=amounts,
    )
    def test_clothing_and_magic_stop_the_burning_and_only_shadow_ends_a_bane(
        self, base: int, shade: int, coverage: int, authored: int, magic: int
    ) -> None:
        exposure = _exposure(base, shade, coverage, authored, magic)
        bane = sun_severity(SunSensitivity.BANE, exposure)
        allergy = sun_severity(SunSensitivity.ALLERGY, exposure)

        assert sun_severity(SunSensitivity.NONE, exposure) == 0
        in_shadow = exposure.shade_only_residual <= SHADOW_CLEARS_AT
        assert bane == (0 if in_shadow else exposure.residual + 1)
        assert allergy == max(0, exposure.residual - 3)
        # A bane is never the lighter of the two while any real sun is there.
        assert in_shadow or bane > allergy

    def test_the_five_promises_hold(self) -> None:
        nude = _exposure(10, 0, 0, 0, 0)
        covered = _exposure(10, 0, MOST_COVER, 0, 0)
        parasol_and_shade = _exposure(10, 3, MOST_COVER, 3, 0)
        clothed_to_nothing = _exposure(10, 0, MOST_COVER, 2, 2)

        assert 0 < sun_severity(SunSensitivity.BANE, covered) < BURNS_AT
        assert 0 < sun_severity(SunSensitivity.BANE, parasol_and_shade) < BURNS_AT
        assert sun_severity(SunSensitivity.BANE, _exposure(10, 8, 0, 0, 0)) == 0
        assert sun_severity(SunSensitivity.BANE, clothed_to_nothing) >= 1
        assert sun_severity(SunSensitivity.ALLERGY, covered) <= 1
        assert sun_severity(SunSensitivity.ALLERGY, nude) >= BURNS_AT


class HowMuchReachesHer(HypothesisTestCase):
    """A real room, real garments and a real ward."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.radiant_pk = ensure_radiant_damage_type().pk
        cls.ward_target_id = ModifierTargetFactory(name="sun_mitigation").pk
        cls.resonance_id = ResonanceFactory().pk

    @property
    def ward_target(self) -> ModifierTarget:
        return ModifierTarget.objects.get(pk=self.ward_target_id)

    @property
    def resonance(self) -> Resonance:
        return Resonance.objects.get(pk=self.resonance_id)

    def _wear(self, sheet, region, *, revealing: bool, mitigation: dict) -> None:
        template = ItemTemplateFactory(is_revealing=revealing)
        for (stat_key, resonance), value in mitigation.items():
            GarmentMitigation.objects.create(
                item_template=template, stat_key=stat_key, resonance=resonance, value=value
            )
        EquippedItemFactory(
            character=sheet,
            item_instance=ItemInstanceFactory(template=template),
            body_region=region,
            equipment_layer=EquipmentLayer.BASE,
        )

    @settings(max_examples=30)
    @given(
        phase=phases,
        outdoor=st.booleans(),
        enclosure=st.sampled_from(list(RoomEnclosure)),
        shades=st.tuples(st.integers(0, 6), st.integers(0, 6)),
        plain=st.sets(st.sampled_from([*SKIN, BodyRegion.LEFT_FINGER, BodyRegion.LEFT_EAR])),
        sheer=st.booleans(),
        parasol=st.integers(0, 6),
        imbued=st.integers(0, 9),
        ward=st.integers(0, 6),
        moonlight=st.sampled_from([0.0, 0.25, 0.4, 0.5, 1.0]),
    )
    @example(
        phase=TimePhase.DAY,
        outdoor=True,
        enclosure=RoomEnclosure.WALLED,
        shades=(0, 0),
        plain=set(SKIN),
        sheer=False,
        parasol=0,
        imbued=0,
        ward=0,
        moonlight=1.0,
    )
    @example(
        phase=TimePhase.DAY,
        outdoor=True,
        enclosure=RoomEnclosure.WALLED,
        shades=(4, 3),
        plain={BodyRegion.LEFT_FINGER, BodyRegion.TORSO},
        sheer=True,
        parasol=0,
        imbued=2,
        ward=0,
        moonlight=1.0,
    )
    @example(
        phase=TimePhase.DUSK,
        outdoor=True,
        enclosure=RoomEnclosure.WALLED,
        shades=(0, 0),
        plain=set(),
        sheer=True,
        parasol=2,
        imbued=0,
        ward=1,
        moonlight=1.0,
    )
    @example(
        phase=TimePhase.NIGHT,
        outdoor=True,
        enclosure=RoomEnclosure.WALLED,
        shades=(2, 1),
        plain=set(SKIN),
        sheer=False,
        parasol=6,
        imbued=9,
        ward=6,
        moonlight=1.0,
    )
    @example(
        phase=TimePhase.DAY,
        outdoor=True,
        enclosure=RoomEnclosure.ROOFED,
        shades=(0, 0),
        plain=set(),
        sheer=False,
        parasol=0,
        imbued=0,
        ward=0,
        moonlight=1.0,
    )
    @example(
        phase=TimePhase.DAWN,
        outdoor=True,
        enclosure=RoomEnclosure.WALLED,
        shades=(6, 6),
        plain=set(),
        sheer=False,
        parasol=0,
        imbued=0,
        ward=0,
        moonlight=1.0,
    )
    def test_every_part_is_what_was_authored_and_the_rest_reaches_her(  # noqa: PLR0913 - one argument per thing between her and the sky
        self,
        phase: str,
        outdoor: bool,
        enclosure: str,
        shades: tuple[int, int],
        plain: set[str],
        sheer: bool,
        parasol: int,
        imbued: int,
        ward: int,
        moonlight: float,
    ) -> None:
        profile = RoomProfileFactory(is_outdoor=outdoor, enclosure=enclosure)
        room = profile.objectdb
        sheet = CharacterSheetFactory()
        character = sheet.character
        character.location = room
        room_shade, tent_shade = shades
        if room_shade:
            LocationValueOverride.objects.create(
                parent_type="room",
                room_profile=profile,
                key_type=KeyType.DAMAGE_TYPE,
                damage_type_id=self.radiant_pk,
                value=room_shade,
            )
        tent = create_position(room, "Tent")
        PositionShelter.objects.create(
            position=tent, damage_type_id=self.radiant_pk, value=tent_shade
        )
        place_in_position(character, tent)
        for region in sorted(plain):
            self._wear(sheet, region, revealing=False, mitigation={})
        if sheer:
            # Skin shows through it, wherever the sun would reach her, and warmth is not shade.
            bare = next((region for region in SKIN if region not in plain), BodyRegion.WAIST)
            self._wear(sheet, bare, revealing=True, mitigation={(StatKey.COLD, None): 50})
        self._wear(
            sheet,
            BodyRegion.RIGHT_FINGER,
            revealing=True,
            mitigation={(StatKey.SUN, None): parasol, (StatKey.SUN, self.resonance): imbued},
        )
        character.equipped_items.invalidate()
        if ward:
            CharacterModifierFactory(character=sheet, target=self.ward_target, value=ward)

        with (
            patch("world.species.sun_exposure.get_ic_phase", return_value=phase),
            patch("world.species.moon_pull.get_ic_phase", return_value=phase),
            patch("world.species.moon_pull.get_moon_illumination", return_value=moonlight),
        ):
            sun = felt_sun_exposure(character, room)
            moon = felt_moon_pull(character, room)
            clarity = moon_clarity_instance_value(character, room)
            assert felt_sun_exposure(character, None).residual == 0

        open_sky = outdoor and enclosure not in (RoomEnclosure.ROOFED, RoomEnclosure.SEALED)
        shade = room_shade + tent_shade
        base = SUNLIGHT[phase] if open_sky else 0
        if base:
            cover = min(MOST_COVER, len(plain & set(SKIN)))
            assert sun == SunExposure(
                base=base,
                shade=shade,
                coverage=cover,
                authored_sun=parasol,
                resonance_sun=imbued,
                magic=ward,
                residual=max(0, base - shade - cover - parasol - imbued - ward),
                shade_only_residual=max(0, base - shade),
            )
        else:
            assert set(sun) == {0}

        moonlit = round(moonlight * 10) if open_sky and phase == TimePhase.NIGHT else 0
        assert moon.pull == max(0, moonlit - shade)
        assert clarity == pytest.approx(1.0 + 0.5 * moon.pull / 10)
