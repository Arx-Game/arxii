"""Fuzz: the shapes for a named row, a known face, the real person behind a GM tool and an
item-or-room object find only what they admit (#5350).

The rules, from the approved spec ("Verified leak analysis" and the shape list):

- A row shape names only rows in the actor's scope: a typed name or ``#id``, and an id the web
  sends, never reach a row outside it, and ``offered`` is exactly the scope.
- A GM tool finds a character game-wide only for an actor with the standing. Below it, the
  search is a player's own, in the room.
- A face shape's ``named`` matches only among what its ``admits`` passes.
- ``get`` and ``steal`` find a bare object in the room, never a person, and the act then
  refuses it as not a valid target; they never answer that it is not there.
"""

from __future__ import annotations

from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.errors import TARGET_INVALID_MESSAGE, InputRefused
from actions.inputs.binding import bind_inputs
from actions.inputs.kinds import Target
from actions.inputs.requirements import IsItem
from actions.inputs.shapes import FaceScope, ItemOrRoomObject, KnownFace, NamedRow, RealPerson
from actions.types import PersonInput
from evennia_extensions.factories import AccountFactory, CharacterFactory, ObjectDBFactory
from integration_tests.fuzz.test_input_shape_properties import probe
from world.character_sheets.factories import CharacterSheetFactory
from world.gm.constants import GMLevel
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory, OutfitFactory
from world.items.models import Outfit
from world.roster.factories import grant_test_tenure

OWN_OUTFITS = ("Court Attire", "Gala Dress")
OTHER_OUTFIT = "Court Armour"
FAR_AWAY = "Faraway"
STONE = "Loose Stone"


def _own_outfits(actor: ObjectDB) -> object:
    return Outfit.objects.filter(character_sheet=actor.character_sheet)


class RowAndFaceShapeProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        room = ObjectDBFactory(db_key="The Lantern", db_typeclass_path="typeclasses.rooms.Room")
        yard = ObjectDBFactory(db_key="The Yard", db_typeclass_path="typeclasses.rooms.Room")
        ysmay = CharacterSheetFactory(character=CharacterFactory(db_key="Ysmay", location=room))
        CharacterSheetFactory(character=CharacterFactory(db_key="Charlie", location=room))
        far = CharacterSheetFactory(character=CharacterFactory(db_key=FAR_AWAY, location=yard))
        marshal = CharacterSheetFactory(character=CharacterFactory(db_key="Marshal", location=room))
        grant_test_tenure(marshal, AccountFactory(username="marshal", is_staff=True))
        wardrobe = ItemInstanceFactory(
            template=ItemTemplateFactory(name="Cedar Wardrobe", is_container=True),
            game_object=ObjectDBFactory(db_key="Cedar Wardrobe", location=ysmay.character),
            holder_character_sheet=ysmay,
        )
        for name in OWN_OUTFITS:
            OutfitFactory(character_sheet=ysmay, wardrobe=wardrobe, name=name)
        other = OutfitFactory(character_sheet=far, wardrobe=wardrobe, name=OTHER_OUTFIT)
        ObjectDBFactory(db_key=STONE, location=room)
        cls.ysmay_pk = ysmay.pk
        cls.marshal_pk = marshal.pk
        cls.far_pk = far.pk
        cls.other_outfit_pk = other.pk
        flush_cache()

    def actor(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.ysmay_pk)

    def staff(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.marshal_pk)

    @given(length=st.integers(1, 12), shout=st.booleans(), pick=st.sampled_from(["#", ""]))
    @settings(max_examples=40, deadline=None)
    def test_a_row_shape_names_only_rows_in_scope(
        self, length: int, shout: bool, pick: str
    ) -> None:
        shape = NamedRow(Outfit, _own_outfits)
        actor = self.actor()
        for name in (*OWN_OUTFITS, OTHER_OUTFIT):
            typed = name[:length].upper() if shout else name[:length]
            for each in shape.named(actor, typed, {}):
                self.assertIn(each.name, OWN_OUTFITS)
        # An id outside the scope is no more reachable by number than by name.
        self.assertEqual(shape.named(actor, f"{pick}{self.other_outfit_pk}", {}), [])
        self.assertIsNone(shape.lookup_id(actor, self.other_outfit_pk))
        self.assertEqual(
            sorted(each.name for each in shape.offered(actor, {})), sorted(OWN_OUTFITS)
        )

    @given(length=st.integers(2, len(FAR_AWAY)), shout=st.booleans())
    @settings(max_examples=30, deadline=None)
    def test_a_gm_tool_finds_a_person_game_wide_only_with_standing(
        self, length: int, shout: bool
    ) -> None:
        typed = FAR_AWAY[:length].upper() if shout else FAR_AWAY[:length]
        shape = RealPerson(GMLevel.JUNIOR)
        below = [each.character.pk for each in shape.named(self.actor(), typed, {})]
        self.assertNotIn(self.far_pk, below)
        staff = [each.character.pk for each in shape.named(self.staff(), typed, {})]
        self.assertEqual(staff, [self.far_pk])

    @given(length=st.integers(2, len(FAR_AWAY)), scope=st.sampled_from(list(FaceScope)))
    @settings(max_examples=30, deadline=None)
    def test_a_face_shape_names_only_what_it_admits(self, length: int, scope: FaceScope) -> None:
        shape = KnownFace(scope)
        actor = self.actor()
        for name in (FAR_AWAY, "Charlie"):
            for each in shape.named(actor, name[:length], {}):
                self.assertIsInstance(each, PersonInput)
                self.assertTrue(shape.admits(actor, each, {}))
                self.assertEqual(each.persona.character_sheet_id, each.character.pk)

    @given(length=st.integers(2, len(STONE)), shout=st.booleans())
    @settings(max_examples=40, deadline=None)
    def test_a_bare_object_is_found_then_refused_never_missing(
        self, length: int, shout: bool
    ) -> None:
        typed = STONE[:length].upper() if shout else STONE[:length]
        shape = ItemOrRoomObject()
        actor = self.actor()
        found = shape.named(actor, typed, {})
        self.assertEqual([each.key for each in found], [STONE])
        self.assertTrue(all(each.character_sheet is None for each in found))
        action = probe({"target": Target(shape, needs=(IsItem(),))})
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(action, actor, {"target": typed})
        self.assertEqual(caught.exception.user_message, TARGET_INVALID_MESSAGE)
