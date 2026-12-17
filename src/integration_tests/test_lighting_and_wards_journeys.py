"""Lighting lowers a sense by degrees, and a flight ward has a level (#5350, Tasks 43 and 44).

Journey rows: "Lighting and wards work by degrees" and "Any sense satisfies look" in
``docs/testing/journeys.md``. Staff author two ``LightingCapabilityEffect`` rows for sight
(lighting -1 takes half a level, lighting -2 takes a whole one); the room's felt lighting is a
``LocationValueOverride``. A flight ward is the edge's own ``flight_ward_level``: a flier must
out-level it.

Expected values are the rows built here: sight is level 1 (the foundational seed's innate 10
tenths), a dim room takes 5 tenths, a pitch-dark room 10 tenths, a flier's level is the tenths
of the condition that gives her flight.
"""

from __future__ import annotations

from decimal import Decimal

from django.test import override_settings

from actions.errors import NOT_ABLE_MESSAGE
from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.areas.positioning.constants import CreatureTraversal, PositionKind
from world.areas.positioning.factories import PositionFactory
from world.areas.positioning.models import Position
from world.areas.positioning.services import connect_positions, place_in_position, position_of
from world.conditions.constants import DurationType, FoundationalCapability
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import CapabilityType
from world.conditions.services import apply_condition, get_effective_capability_level
from world.locations.constants import LocationParentType, StatKey
from world.locations.models import LightingCapabilityEffect, LocationValueOverride
from world.mechanics.constants import WayOfPerceiving
from world.mechanics.factories import (
    AerialPropertyFactory,
    ApplicationFactory,
    MovementApplicationFactory,
)
from world.traits.factories import ensure_level_ladder
from world.vitals.seeds import ensure_foundational_capabilities

DIM = -1
PITCH_DARK = -2


def give(character, capability: CapabilityType, tenths: int) -> None:
    """Add ``tenths`` of a level to ``capability`` for ``character``, by a condition."""
    template = ConditionTemplateFactory(
        name=f"{capability.name} {tenths:+d} for {character.key}",
        default_duration_type=DurationType.UNTIL_CURED,
        default_duration_value=0,
    )
    ConditionCapabilityEffectFactory(condition=template, capability=capability, level_tenths=tenths)
    apply_condition(character, template)


def light(room, lighting: int) -> None:
    """Set the felt lighting of ``room`` to ``lighting`` by a room override."""
    LocationValueOverride.objects.create(
        parent_type=LocationParentType.ROOM,
        room_profile=RoomProfileFactory(objectdb=room),
        stat_key=StatKey.LIGHTING,
        value=lighting,
    )


class LightAndWardsWorkByDegrees(JourneyCase):
    """Ysmay has ordinary sight; Wren, Pell and Tove fly at levels 1, 2 and 3."""

    def setUp(self) -> None:
        super().setUp()
        ensure_level_ladder()
        with override_settings(SEED_SAMPLE_CONTENT=True):
            ensure_foundational_capabilities()
        AerialPropertyFactory()
        self.sight = CapabilityType.objects.get(name=FoundationalCapability.SIGHT)
        LightingCapabilityEffect.objects.create(
            lighting=DIM, capability=self.sight, level_tenths=-5
        )
        LightingCapabilityEffect.objects.create(
            lighting=PITCH_DARK, capability=self.sight, level_tenths=-10
        )
        self.lit = self.make_room("The Lit Hall")
        self.dim = self.make_room("The Dim Cellar")
        self.dark = self.make_room("The Pitch-Dark Vault")
        light(self.dim, DIM)
        light(self.dark, PITCH_DARK)
        self.ysmay = self.make_player("Ysmay", room=self.lit)

    def sight_level(self, character) -> Decimal:
        return get_effective_capability_level(character.sheet_data, self.sight)

    def test_a_dim_room_takes_half_a_level_of_sight_and_she_still_looks(self) -> None:
        self.assertEqual(self.sight_level(self.ysmay), Decimal(1))
        self.ysmay.move_to(self.dim, quiet=True)

        self.assertEqual(self.sight_level(self.ysmay), Decimal("0.5"))
        self.assertIn("The Dim Cellar", self.telnet(self.ysmay, "look"))
        self.assertTrue(self.web(self.ysmay, "look").detail.success)

    def test_a_pitch_dark_room_takes_all_of_it_and_look_is_refused(self) -> None:
        self.ysmay.move_to(self.dark, quiet=True)

        self.assertEqual(self.sight_level(self.ysmay), Decimal(0))
        self.assertTrue(self.telnet(self.ysmay, "look").startswith(NOT_ABLE_MESSAGE))
        self.assertFalse(self.web(self.ysmay, "look").detail.success)

    def test_sharper_sight_reads_a_level_in_the_dark_and_looks(self) -> None:
        give(self.ysmay, self.sight, 10)  # level 2
        self.ysmay.move_to(self.dark, quiet=True)

        self.assertEqual(self.sight_level(self.ysmay), Decimal(1))
        self.assertIn("The Pitch-Dark Vault", self.telnet(self.ysmay, "look"))

    def test_a_room_with_no_lighting_row_for_a_capability_moves_nothing(self) -> None:
        speech = CapabilityType.objects.get(name=FoundationalCapability.SPEECH)
        self.ysmay.move_to(self.dark, quiet=True)

        self.assertEqual(get_effective_capability_level(self.ysmay.sheet_data, speech), Decimal(1))
        self.assertIn('You say "hello"', self.telnet(self.ysmay, "say hello"))


class AWardHasALevel(JourneyCase):
    """A ward of level 2 on the way from West to Middle stops fliers of level 1 and 2."""

    def setUp(self) -> None:
        super().setUp()
        ensure_level_ladder()
        with override_settings(SEED_SAMPLE_CONTENT=True):
            ensure_foundational_capabilities()
        AerialPropertyFactory()
        self.flight = CapabilityTypeFactory(name="winged flight", innate_level_tenths=0)
        MovementApplicationFactory(
            name="Fly", capability=self.flight, way_of_moving=CreatureTraversal.FLIES
        )
        self.yard = self.make_room("The Yard")
        self.west = PositionFactory(room=self.yard, name="West")
        self.middle = PositionFactory(room=self.yard, name="Middle")
        connect_positions(self.west, self.middle, flight_ward_level=2)

    def flier(self, name: str, tenths: int):
        character = self.make_player(name, room=self.yard)
        give(character, self.flight, tenths)
        place_in_position(character, self.west)
        self.telnet(character, "position/fly")
        return character

    def fly_over(self, character):
        above_middle = Position.objects.get(
            room=self.yard, kind=PositionKind.AERIAL, elevation_anchor=self.middle
        )
        return self.web(character, "move_to_position", position_id=above_middle.pk), above_middle

    def test_fliers_of_level_one_and_two_are_stopped_and_level_three_passes(self) -> None:
        for name, tenths in (("Wren", 10), ("Pell", 20)):
            flier = self.flier(name, tenths)
            result, _above = self.fly_over(flier)

            self.assertFalse(result.detail.success, name)
            self.assertEqual(result.detail.message, "The way is blocked.", name)
            self.assertEqual(position_of(flier).elevation_anchor, self.west, name)

        tove = self.flier("Tove", 30)
        result, above_middle = self.fly_over(tove)

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(position_of(tove), above_middle)

    def test_a_walker_crosses_the_ground_edge_whatever_its_ward(self) -> None:
        hobb = self.make_player("Hobb", room=self.yard)
        place_in_position(hobb, self.west)

        result = self.web(hobb, "move_to_position", position_id=self.middle.pk)

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(position_of(hobb), self.middle)


BLINDING = 2
BLIND = "You are not able to do that. Looking needs sight."


class AnySenseSatisfiesLook(JourneyCase):
    """Ysmay is blind, and a condition gives her echolocation: a second capability that an
    ``Application`` marks as a way of seeing. She looks, and sees the room as anyone does."""

    def setUp(self) -> None:
        super().setUp()
        ensure_level_ladder()
        with override_settings(SEED_SAMPLE_CONTENT=True):
            ensure_foundational_capabilities()
        self.sight = CapabilityType.objects.get(name=FoundationalCapability.SIGHT)
        self.echo = CapabilityTypeFactory(name="echolocation", innate_level_tenths=0)
        ApplicationFactory(
            name="Echo sight",
            capability=self.echo,
            target_property=None,
            way_of_perceiving=WayOfPerceiving.SEES,
        )
        LightingCapabilityEffect.objects.create(
            lighting=PITCH_DARK, capability=self.sight, level_tenths=-10
        )
        self.hall = self.make_room("The Echoing Hall")
        self.vault = self.make_room("The Pitch-Dark Vault")
        self.glare = self.make_room("The Blinding Glare")
        light(self.vault, PITCH_DARK)
        light(self.glare, BLINDING)
        self.ysmay = self.make_player("Ysmay", room=self.hall)
        give(self.ysmay, self.sight, -10)  # blind
        self.hobb = self.make_player("Hobb", room=self.hall)
        give(self.hobb, self.sight, -10)

    def test_blind_with_no_other_sense_she_cannot_look(self) -> None:
        self.assertEqual(self.telnet(self.hobb, "look"), BLIND)
        self.assertEqual(self.web(self.hobb, "look").detail.message, BLIND)

    def test_a_second_sense_satisfies_look_and_shows_the_ordinary_view(self) -> None:
        give(self.ysmay, self.echo, 10)

        told = self.telnet(self.ysmay, "look")

        self.assertIn("The Echoing Hall", told)
        self.assertNotIn("not able", told)
        self.assertTrue(self.web(self.ysmay, "look").detail.success)

    def test_the_second_sense_sees_in_a_dark_room_that_has_no_lighting_row_for_it(self) -> None:
        give(self.ysmay, self.echo, 10)
        self.ysmay.move_to(self.vault, quiet=True)

        self.assertIn("The Pitch-Dark Vault", self.telnet(self.ysmay, "look"))

    def test_a_blinding_room_with_a_row_for_the_second_sense_refuses_look(self) -> None:
        LightingCapabilityEffect.objects.create(
            lighting=BLINDING, capability=self.echo, level_tenths=-10
        )
        give(self.ysmay, self.echo, 10)
        self.ysmay.move_to(self.glare, quiet=True)

        self.assertEqual(self.telnet(self.ysmay, "look"), BLIND)
        self.assertFalse(self.web(self.ysmay, "look").detail.success)
