"""Fuzz: the shapes for an NPC she may post and for a city find only what they admit (#5350).

The rules, from the approved spec's shape list:

- An NPC shape names only a functionary placed in the actor's own room, or an NPC asset her
  persona promotes; a functionary of another room is no more reachable by its number.
- A city shape names only areas at the barony level, and left out reads the city her room
  stands in, or nothing when it stands in none.
"""

from __future__ import annotations

from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.definitions.crown import CityShape
from actions.definitions.npc_assignments import AssignableNpc
from evennia_extensions.factories import CharacterFactory, ObjectDBFactory, RoomProfileFactory
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.npc_services.factories import FunctionaryFactory

HERE = "Brannoc"
ELSEWHERE = "Corvin"
CITY = "Luxen"
WARD = "Old Quarter"


class PostAndCityShapeProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        room = ObjectDBFactory(db_key="The Watchhouse", db_typeclass_path="typeclasses.rooms.Room")
        yard = ObjectDBFactory(db_key="The Yard", db_typeclass_path="typeclasses.rooms.Room")
        city = AreaFactory(level=AreaLevel.BARONY, name=CITY)
        ward = AreaFactory(level=AreaLevel.WARD, name=WARD, parent=city)
        RoomProfileFactory(objectdb=room, area=ward)
        yard_profile = RoomProfileFactory(objectdb=yard)
        ysmay = CharacterSheetFactory(character=CharacterFactory(db_key="Ysmay", location=room))
        here = FunctionaryFactory(room=room.room_profile, name_override=HERE)
        there = FunctionaryFactory(room=yard_profile, name_override=ELSEWHERE)
        cls.ysmay_pk = ysmay.pk
        cls.here_pk = here.pk
        cls.there_pk = there.pk
        cls.city_pk = city.pk
        cls.ward_pk = ward.pk
        flush_cache()

    def actor(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.ysmay_pk)

    @given(length=st.integers(1, 7), shout=st.booleans())
    @settings(max_examples=40, deadline=None)
    def test_an_npc_shape_names_only_one_placed_in_her_room(self, length: int, shout: bool) -> None:
        shape = AssignableNpc()
        actor = self.actor()
        for name in (HERE, ELSEWHERE):
            typed = name[:length].upper() if shout else name[:length]
            for each in shape.named(actor, typed, {}):
                self.assertEqual(each.pk, self.here_pk)
                self.assertTrue(shape.admits(actor, each, {}))
        self.assertIsNone(shape.lookup_id(actor, self.there_pk, "functionary_id"))
        self.assertEqual(shape.lookup_id(actor, self.here_pk, "functionary_id").pk, self.here_pk)

    @given(length=st.integers(1, 11), shout=st.booleans())
    @settings(max_examples=40, deadline=None)
    def test_a_city_shape_names_only_baronies(self, length: int, shout: bool) -> None:
        shape = CityShape()
        actor = self.actor()
        for name in (CITY, WARD):
            typed = name[:length].upper() if shout else name[:length]
            for each in shape.named(actor, typed, {}):
                self.assertEqual(each.level, AreaLevel.BARONY)
        self.assertEqual([each.pk for each in shape.offered(actor, {})], [self.city_pk])
        self.assertFalse(shape.admits(actor, shape.lookup_id(actor, self.ward_pk), {}))
