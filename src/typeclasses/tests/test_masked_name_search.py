"""A typed name finds a character only by the face that character is wearing (#5403).

Alice is masked as the Grey Fox. Bob types her real name and the game must answer as if
nobody by that name stood there, so nobody can work through a roster of real names to
unmask her. The name a character answers to is the one of the persona worn now.
"""

from django.test import TestCase, tag

from evennia_extensions.factories import AccountFactory, GMCharacterFactory, RoomProfileFactory
from world.gm.factories import GMProfileFactory
from world.roster.factories import RosterEntryFactory
from world.scenes.name_search import matches_typed_name
from world.scenes.services import create_mask, record_persona_discovery


class MaskedNameSearchTests(TestCase):
    """Bob and Alice stand in the Lantern. Alice wears a mask called the Grey Fox."""

    @classmethod
    def setUpTestData(cls) -> None:
        room = RoomProfileFactory().objectdb
        cls.bob = RosterEntryFactory().character_sheet.character
        cls.bob.move_to(room, quiet=True)
        cls.alice_sheet = RosterEntryFactory(
            character_sheet__character__db_key="Alice"
        ).character_sheet
        cls.alice = cls.alice_sheet.character
        cls.alice.move_to(room, quiet=True)
        cls.mask = create_mask(cls.alice_sheet, name="Grey Fox")

    def _found(self, searcher, name: str, **kwargs) -> list:
        return list(searcher.search(name, quiet=True, **kwargs))

    def _take_the_mask_off(self) -> None:
        self.alice_sheet.active_persona = self.alice_sheet.primary_persona
        self.alice_sheet.save(update_fields=["active_persona"])

    @tag("regression")
    def test_a_real_name_finds_nobody_while_she_is_masked(self) -> None:
        """Regression for #5403."""
        self.assertEqual(self._found(self.bob, "alice"), [])
        self.assertEqual(self._found(self.bob, "Alice"), [])
        self.assertEqual(self._found(self.bob, "ali"), [])
        self.assertEqual(self._found(self.bob, "Alice", global_search=True), [])

    @tag("regression")
    def test_the_name_of_the_face_worn_finds_her(self) -> None:
        """Regression for #5403."""
        self.assertEqual(self._found(self.bob, "grey fox"), [self.alice])
        self.assertEqual(self._found(self.bob, "Grey"), [self.alice])
        self.assertEqual(self._found(self.bob, "Grey Fox", global_search=True), [self.alice])

    def test_a_face_taken_off_stops_answering(self) -> None:
        self._take_the_mask_off()
        self.assertEqual(self._found(self.bob, "grey fox"), [])
        self.assertEqual(self._found(self.bob, "alice"), [self.alice])

    @tag("regression")
    def test_one_who_knows_who_is_under_the_mask_finds_her_by_either_name(self) -> None:
        """Regression for #5403."""
        record_persona_discovery(self.mask, self.alice_sheet.primary_persona, self.bob.sheet_data)
        self.assertEqual(self._found(self.bob, "alice"), [self.alice])
        self.assertEqual(self._found(self.bob, "grey fox"), [self.alice])

    def test_she_still_finds_herself_by_her_real_name(self) -> None:
        self.assertEqual(self._found(self.alice, "alice"), [self.alice])
        self.assertEqual(self._found(self.alice, "me"), [self.alice])

    @tag("regression")
    def test_a_gm_acting_as_a_gm_finds_her_by_her_real_name(self) -> None:
        """Regression for #5403."""
        gm = GMCharacterFactory()
        gm.move_to(self.alice.location, quiet=True)
        self.assertEqual(self._found(gm, "Alice"), [self.alice])
        self.assertEqual(self._found(gm, "Alice", global_search=True), [self.alice])
        self.assertTrue(matches_typed_name(gm, self.alice, "Alice"))

    def test_a_gm_playing_an_ordinary_character_does_not(self) -> None:
        account = AccountFactory()
        GMProfileFactory(account=account)
        self.bob.db_account = account
        self.bob.save(update_fields=["db_account"])
        self.assertEqual(self._found(self.bob, "Alice", global_search=True), [])
        self.assertFalse(matches_typed_name(self.bob, self.alice, "Alice"))
