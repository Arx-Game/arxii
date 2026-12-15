"""A typed name finds a character only by the face that character is wearing (#5403).

Alice is masked as the Grey Fox. Bob types her real name and the game must answer as if
nobody by that name stood there, so nobody can work through a roster of real names to
unmask her. The name a character answers to is the one of the persona worn now.
"""

from unittest.mock import patch

from django.test import TestCase, tag

from actions.registry import get_action
from evennia_extensions.factories import AccountFactory, GMCharacterFactory, RoomProfileFactory
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory
from world.gm.models import GMSummonOffer
from world.roster.factories import RosterEntryFactory, grant_test_tenure
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.scenes.name_search import matches_typed_name
from world.scenes.services import create_mask, record_persona_discovery
from world.stories.factories import StoryFactory
from world.stories.models import StoryProtectedSubject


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
        self.assertEqual(self._found(gm, "Grey Fox"), [self.alice])
        self.assertTrue(matches_typed_name(gm, self.alice, "Alice"))

    def test_a_gm_playing_an_ordinary_character_does_not(self) -> None:
        account = AccountFactory()
        GMProfileFactory(account=account)
        self.bob.db_account = account
        self.bob.save(update_fields=["db_account"])
        self.assertEqual(self._found(self.bob, "Alice", global_search=True), [])
        self.assertFalse(matches_typed_name(self.bob, self.alice, "Alice"))


class GMToolNameSearchTests(TestCase):
    """Gwen runs the scene from her own character; Pat only owns it and a story.

    Alice is in another room, masked as the Grey Fox. A GM tool finds her by her real name
    for Gwen, because Gwen's GM standing passed its gate. Pat finds nobody that way.
    """

    def setUp(self) -> None:
        room = RoomProfileFactory().objectdb
        scene = SceneFactory(room=room)
        self.gwen = self._player("Gwen", room)
        GMProfileFactory(account=self.gwen.active_account, level=GMLevel.JUNIOR)
        SceneParticipationFactory(scene=scene, account=self.gwen.active_account, is_gm=True)
        self.pat = self._player("Pat", room)
        SceneParticipationFactory(scene=scene, account=self.pat.active_account, is_owner=True)
        self.alice = self._player("Alice", RoomProfileFactory().objectdb)
        create_mask(self.alice.sheet_data, name="Grey Fox")

    def _player(self, key: str, room):
        sheet = RosterEntryFactory(character_sheet__character__db_key=key).character_sheet
        account = AccountFactory()
        grant_test_tenure(sheet, account)
        sheet.character.db_account = account
        sheet.character.save(update_fields=["db_account"])
        sheet.character.move_to(room, quiet=True)
        return sheet.character

    def _types(self, character, line: str) -> str:
        with patch.object(character, "msg") as heard:
            character.execute_cmd(line)
        return " ".join(str(call) for call in heard.call_args_list)

    def _protects(self, character) -> str:
        story = StoryFactory(owners=[character.active_account])
        return self._types(character, f"story protect {story.pk} add npc_fate=Alice")

    @tag("regression")
    def test_a_gm_tool_finds_her_by_real_name_from_an_ordinary_character(self) -> None:
        """Regression for #5403."""
        missing = "Could not find 'Alice'"
        granted = get_action("grant_item").run(
            self.gwen, target_name="Alice", template_name="<no such item>"
        )
        self.assertNotIn(missing, granted.message)
        awarded = get_action("gm_award_distinction").run(
            self.gwen, target_name="Alice", distinction_slug="no-such-distinction"
        )
        self.assertNotIn(missing, awarded.message)
        self.assertNotIn(
            "'Alice' not found.", self._types(self.gwen, "moment tag Alice=<no such moment>")
        )
        self._types(self.gwen, "gm summon Alice")
        self.assertTrue(GMSummonOffer.objects.filter(target_sheet=self.alice.sheet_data).exists())
        self._protects(self.gwen)
        self.assertTrue(
            StoryProtectedSubject.objects.filter(subject_sheet=self.alice.sheet_data).exists()
        )
        shade = get_action("gm_apply_shade").run(self.gwen, target_name="Alice")
        self.assertTrue(shade.success, shade.message)

    def test_the_same_tools_tell_an_ordinary_player_nothing(self) -> None:
        self.assertIn(
            "'Alice' not found.", self._types(self.pat, "moment tag Alice=<no such moment>")
        )
        self._types(self.pat, "gm summon Alice")
        self.assertFalse(GMSummonOffer.objects.exists())
        self.assertIn("No character found named", self._protects(self.pat))
        self.assertFalse(StoryProtectedSubject.objects.exists())

    def test_a_gm_tool_lookup_leaves_the_gms_other_commands_as_they_were(self) -> None:
        get_action("grant_item").run(self.gwen, target_name="Alice", template_name="<none>")
        self.assertEqual(list(self.gwen.search("Alice", global_search=True, quiet=True)), [])
