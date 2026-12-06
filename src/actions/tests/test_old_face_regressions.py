"""What an action must refuse once the face it was aimed at is no longer worn (#5403).

Bob met Alice as the Grey Fox. She has taken the mask off. A look at the Fox already answers
"You can't see them from here."; every other action that takes a persona id gets the same
answer from the one gate in ``Action.check_availability``, so none of them tells Bob that
the Fox is whoever stands there now.
"""

from django.test import TestCase, tag

from actions.constants import CANNOT_SEE_THEM_MESSAGE
from actions.definitions.perception import LOOK_NOT_VISIBLE_MESSAGE
from actions.registry import get_action
from evennia_extensions.factories import RoomProfileFactory
from world.character_sheets.models import CharacterSheet
from world.roster.factories import RosterEntryFactory
from world.scenes.services import create_mask, record_persona_discovery

# Actions that take the aimed-at face as ``target_persona_id``.
BY_TARGET_PERSONA_ID = (
    "look",
    "glance",
    "identify",
    "sense_mood",
    "rally",
    "challenge",
    "cast_technique",
    "persuade",
    "flirt",
    "intimidate",
    "charm_asset",
    "coerce",
    "start_frame_job",
    "mint_accusation",
    "smear_accusation",
    "issue_org_task",
    "send_away",
    "invite_to_voyage",
    "org_invite",
    "scene_succor",
    "scene_interpose",
)

# Actions that also read the face as an integer ``target``, which is how the persona menu sends it.
BY_TARGET = ("identify", "sense_mood", "rally", "challenge")


class OldFaceAcrossActionsTests(TestCase):
    """Rook is remembered by two faces in the Lantern: his own and a stag mask. Wren can aim an
    action at either one by its id.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.room = RoomProfileFactory().objectdb
        cls.viewer = RosterEntryFactory().character_sheet.character
        cls.viewer.move_to(cls.room, quiet=True)
        cls.sheet = RosterEntryFactory().character_sheet
        cls.rook = cls.sheet.character
        cls.rook.move_to(cls.room, quiet=True)
        cls.own_face = cls.sheet.primary_persona
        cls.mask = create_mask(cls.sheet, name="Stag Mask")

    def _wear(self, persona) -> None:
        # The shared sheet row is the one the action reads; ``self.sheet`` is this test's own copy.
        sheet = CharacterSheet.objects.get(pk=self.sheet.pk)
        sheet.active_persona = persona
        sheet.save(update_fields=["active_persona"])

    def _assert_refused(self, actor, persona) -> None:
        for key in BY_TARGET_PERSONA_ID:
            result = get_action(key).run(actor, target_persona_id=persona.pk)
            self.assertFalse(result.success, key)
            self.assertEqual(result.message, LOOK_NOT_VISIBLE_MESSAGE, key)
            self.assertFalse(result.data, key)
        for key in BY_TARGET:
            result = get_action(key).run(actor, target=persona.pk)
            self.assertEqual(result.message, LOOK_NOT_VISIBLE_MESSAGE, key)

    def _assert_not_refused(self, actor, persona) -> None:
        for key in BY_TARGET_PERSONA_ID:
            gate = get_action(key).persona_not_worn_refusal(
                actor, {"target_persona_id": persona.pk}
            )
            self.assertIsNone(gate, key)

    def test_the_one_refusal_line_is_the_look_line(self) -> None:
        self.assertEqual(LOOK_NOT_VISIBLE_MESSAGE, CANNOT_SEE_THEM_MESSAGE)

    @tag("regression")
    def test_an_old_mask_is_refused_by_every_action(self) -> None:
        """Regression for #5403."""
        self._wear(self.mask)
        self._wear(self.own_face)
        self._assert_refused(self.viewer, self.mask)

    @tag("regression")
    def test_the_face_under_a_worn_mask_is_refused_by_every_action(self) -> None:
        """Regression for #5403."""
        self._wear(self.mask)
        self._assert_refused(self.viewer, self.own_face)

    def test_the_face_being_worn_is_not_refused_on_that_ground(self) -> None:
        self._wear(self.mask)
        self._assert_not_refused(self.viewer, self.mask)

    def test_the_character_and_one_who_knows_both_faces_are_not_refused(self) -> None:
        self._wear(self.own_face)
        self._assert_not_refused(self.rook, self.mask)
        record_persona_discovery(self.mask, self.own_face, self.viewer.sheet_data)
        self._assert_not_refused(self.viewer, self.mask)
