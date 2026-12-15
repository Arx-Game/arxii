"""Fuzz: what batch 7 of the command syntax finds and parses reads as the rules say (#5350).

- An expulsion bar is named by the face it holds out, never by the real name of the character
  behind a mask (the masked-naming rule, ADR-5403-C): a typed name that is only the real name's
  start finds no bar, and a list of bars prints the face.
- A bar in another room, or one already lifted, is not one the actor may lift.
- A ``when=`` text of any shape is read as a timezone-aware moment or is refused in a line:
  never an exception, and never a naive datetime (``USE_TZ`` compares it to an aware now).
"""

from __future__ import annotations

from django.test import tag
from django.utils import timezone
from evennia.utils.idmapper.models import flush_cache
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.definitions.events import parse_when
from actions.definitions.expulsion_inputs import BarHere, BarredOne
from evennia_extensions.factories import CharacterFactory, ObjectDBFactory, RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.npc_services.models import ExpulsionBar
from world.scenes.factories import PersonaFactory

REAL = "Rook"
MASK = "Stag"
LETTERS = st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=6)


@tag("regression")
class BarHereProperties(HypothesisTestCase):
    """Regression for #5403 (a bar named by the face it holds out) as #5350 moves ``expel``."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.room = ObjectDBFactory(db_key="Parlor", db_typeclass_path="typeclasses.rooms.Room")
        cls.elsewhere = ObjectDBFactory(db_key="Street", db_typeclass_path="typeclasses.rooms.Room")
        cls.owner = CharacterFactory(db_key="Owner", location=cls.room)
        sheet = CharacterSheetFactory(character=CharacterFactory(db_key=REAL, location=cls.room))
        mask = PersonaFactory(character_sheet=sheet, name=MASK, is_fake_name=True)
        profile = RoomProfileFactory(objectdb=cls.room)
        cls.bar_pk = ExpulsionBar.objects.create(
            room=profile, barred_sheet=sheet, barred_persona=mask, imposed_by=mask
        ).pk
        far = RoomProfileFactory(objectdb=cls.elsewhere)
        other = CharacterSheetFactory(character=CharacterFactory(db_key="Elsewhere"))
        cls.far_bar_pk = ExpulsionBar.objects.create(
            room=far,
            barred_sheet=other,
            barred_persona=PersonaFactory(character_sheet=other, name="Far", is_fake_name=True),
            imposed_by=mask,
        ).pk
        flush_cache()

    @settings(max_examples=40, deadline=None)
    @given(typed=LETTERS)
    def test_a_bar_is_found_by_its_face_and_never_by_the_real_name(self, typed: str) -> None:
        found = BarHere().named(self.owner, typed, {})
        for each in found:
            self.assertIsInstance(each, BarredOne)
            self.assertEqual(str(each), MASK)
            self.assertNotIn(REAL.lower(), str(each).lower())
        wanted = typed.lower()
        if REAL.lower().startswith(wanted) and not MASK.lower().startswith(wanted):
            self.assertEqual(found, [])
        if MASK.lower().startswith(wanted):
            self.assertEqual([each.bar.pk for each in found], [self.bar_pk])

    def test_a_bar_in_another_room_or_a_lifted_one_is_not_the_actors_to_lift(self) -> None:
        shape = BarHere()
        elsewhere = ExpulsionBar.objects.get(pk=self.far_bar_pk)
        self.assertFalse(shape.admits(self.owner, BarredOne(elsewhere, "Far"), {}))
        self.assertIsNone(shape.lookup_id(self.owner, self.far_bar_pk))
        bar = ExpulsionBar.objects.get(pk=self.bar_pk)
        bar.lifted_at = timezone.now()
        bar.save(update_fields=["lifted_at"])
        self.assertIsNone(shape.lookup_id(self.owner, self.bar_pk))
        self.assertEqual(shape.named(self.owner, MASK, {}), [])


class WhenTextProperties(HypothesisTestCase):
    @settings(max_examples=80, deadline=None)
    @given(text=st.text(max_size=30))
    def test_a_when_text_is_an_aware_moment_or_a_refusal_line(self, text: str) -> None:
        read = parse_when(text)
        if isinstance(read, str):
            self.assertTrue(read)
        else:
            self.assertIsNotNone(read.tzinfo)
