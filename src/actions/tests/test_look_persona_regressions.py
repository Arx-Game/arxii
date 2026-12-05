"""Looking at a face that is not the one worn must not connect it to the one that is (#5403)."""

from django.test import TestCase, tag

from actions.definitions.perception import LOOK_NOT_VISIBLE_MESSAGE
from actions.persona_menu import build_persona_menu
from actions.registry import get_action
from evennia_extensions.factories import AccountFactory, RoomProfileFactory
from world.roster.factories import RosterEntryFactory
from world.scenes.services import create_mask, record_persona_discovery


@tag("regression")
class OldFaceLookTests(TestCase):
    """Regression for #5403.

    Rook is remembered by two faces in the Lantern: his own, on an old pose, and a stag
    mask. Wren can click either.
    """

    def setUp(self) -> None:
        room = RoomProfileFactory().objectdb
        self.viewer_sheet = RosterEntryFactory().character_sheet
        self.viewer = self.viewer_sheet.character
        self.viewer.move_to(room, quiet=True)
        self.sheet = RosterEntryFactory().character_sheet
        self.rook = self.sheet.character
        self.rook.move_to(room, quiet=True)
        self.own_face = self.sheet.primary_persona

    def _wear_the_mask(self):
        return create_mask(self.sheet, name="Stag Mask")

    def _take_it_off(self) -> None:
        self.sheet.active_persona = self.own_face
        self.sheet.save(update_fields=["active_persona"])

    def _run(self, key: str, actor, persona):
        return get_action(key).run(actor, target_persona_id=persona.pk)

    def _assert_refused(self, persona) -> None:
        for key in ("look", "glance"):
            result = self._run(key, self.viewer, persona)
            self.assertFalse(result.success, key)
            self.assertEqual(result.message, LOOK_NOT_VISIBLE_MESSAGE)
            self.assertFalse(result.data)
        menu = build_persona_menu(self.viewer, persona)
        self.assertEqual([item.key for item in menu.items], ["look", "mute", "block"])
        self.assertFalse(menu.items[0].available)
        self.assertEqual(menu.items[0].reason, LOOK_NOT_VISIBLE_MESSAGE)

    def test_his_own_face_does_not_show_the_mask_he_wears(self) -> None:
        self._wear_the_mask()
        self._assert_refused(self.own_face)

    def test_an_old_mask_does_not_show_the_face_under_it(self) -> None:
        mask = self._wear_the_mask()
        self._take_it_off()
        self._assert_refused(mask)

    def test_the_face_he_wears_is_answered(self) -> None:
        mask = self._wear_the_mask()
        self.assertTrue(self._run("look", self.viewer, mask).success)
        self.assertTrue(build_persona_menu(self.viewer, mask).items[0].available)

    def test_he_staff_and_a_viewer_who_knows_both_are_answered(self) -> None:
        mask = self._wear_the_mask()
        self.assertTrue(self._run("look", self.rook, self.own_face).success)

        staff = RosterEntryFactory().character_sheet.character
        staff.move_to(self.rook.location, quiet=True)
        staff.db_account = AccountFactory(is_staff=True)
        self.assertTrue(self._run("look", staff, self.own_face).success)

        record_persona_discovery(mask, self.own_face, self.viewer_sheet)
        self.assertTrue(self._run("look", self.viewer, self.own_face).success)
        self.assertTrue(build_persona_menu(self.viewer, self.own_face).items[0].available)

    def test_an_unseen_target_is_never_named(self) -> None:
        self.rook.move_to(RoomProfileFactory().objectdb, quiet=True)
        for key in ("look", "glance"):
            result = get_action(key).run(self.viewer, target=self.rook)
            self.assertEqual(result.message, LOOK_NOT_VISIBLE_MESSAGE)
