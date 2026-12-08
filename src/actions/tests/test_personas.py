"""Tests for SetActivePersonaAction (#1347).

The happy-path switch (owned persona) and foreign-persona rejection are
covered by the E2E journey test ``test_persona_telnet_e2e.py``
(``test_telnet_list_then_switch`` and ``test_foreign_persona_rejected_via_telnet``).
This test retains only the edge case the journey does NOT cover: an unknown
persona id (non-existent pk).
"""

from typing import Any
from unittest.mock import MagicMock, PropertyMock, patch

from django.test import TestCase, tag
from rest_framework.test import APIClient

from actions.definitions.items import UseItemAction
from actions.definitions.personas import SetActivePersonaAction
from evennia_extensions.factories import AccountFactory, ObjectDBFactory
from world.character_creation.sheet_writers import SheetWriteError
from world.character_sheets.factories import CharacterSheetFactory, GenderFactory
from world.character_sheets.group_writer import remove_persona
from world.forms.factories import AlternateSelfFactory, CharacterFormStateFactory
from world.forms.services import assume_alternate_self, assume_alternate_self_for_audere
from world.forms.services.details_editor import edit_details
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.items.services.usage import use_item
from world.scenes.constants import PersonaType
from world.scenes.factories import InteractionFactory, PersonaFactory
from world.scenes.models import Persona
from world.scenes.services import ActivePersonaError, create_mask


class SetActivePersonaActionTests(TestCase):
    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()
        self.character = self.sheet.character

    def test_rejects_unknown_id(self) -> None:
        result = SetActivePersonaAction().run(actor=self.character, persona_id=999999)
        self.assertFalse(result.success)
        self.assertEqual(result.message, ActivePersonaError.user_message)


@tag("regression")
class FaceChangeRoomListTests(TestCase):
    """Regression for #5403.

    Switching face, putting on a mask or putting on a kit disguise sent the room nothing, so
    other players' room lists kept the old face until they reloaded.
    """

    def setUp(self) -> None:
        self.room = ObjectDBFactory(db_typeclass_path="typeclasses.rooms.Room")
        self.sheet = CharacterSheetFactory()
        self.character = self.sheet.character
        self.watcher = CharacterSheetFactory().character
        for who in (self.character, self.watcher):
            who.location = self.room
            who.save()
        self.heard: list[dict[str, Any]] = []

        def record(*_args: Any, **kwargs: Any) -> None:
            if "room_state" in kwargs:
                self.heard.append(kwargs["room_state"][1])

        self.watcher.msg = record
        self.addCleanup(self.watcher.__dict__.pop, "msg", None)
        for patcher in (
            patch.object(self.watcher.sessions, "all", return_value=[MagicMock()]),
            patch.object(type(self.watcher), "has_account", new_callable=PropertyMock),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _row(self) -> dict[str, Any]:
        """The changing character's row in the last room frame the watcher was sent."""
        self.assertTrue(self.heard, "the watcher was sent no room_state")
        return self._row_in(self.heard[-1])

    def _row_in(self, frame: dict[str, Any]) -> dict[str, Any]:
        rows = frame["characters"] + frame["objects"]
        faces = set(
            Persona.objects.filter(character_sheet_id=self.character.pk).values_list(
                "pk", flat=True
            )
        )
        return next(row for row in rows if row["persona_id"] in faces)

    def _persona_in(self, frame: dict[str, Any]) -> int:
        return self._row_in(frame)["persona_id"]

    def _kit(self) -> Any:
        template = ItemTemplateFactory(is_consumable=True, max_charges=2)
        template.disguise_kit_effects.create()
        return ItemInstanceFactory(
            template=template,
            charges=2,
            holder_character_sheet=self.sheet,
            game_object=ObjectDBFactory(db_key="a disguise kit", location=self.character),
        )

    def test_switching_face_sends_the_room_the_new_face(self) -> None:
        mask = create_mask(self.sheet, name="Crow Mask")
        SetActivePersonaAction().run(actor=self.character, persona_id=self.sheet.primary_persona.pk)
        self.heard.clear()

        with self.captureOnCommitCallbacks(execute=True):
            result = SetActivePersonaAction().run(actor=self.character, persona_id=mask.pk)

        self.assertTrue(result.success, result.message)
        self.assertEqual(self._row()["persona_id"], mask.pk)
        self.assertNotIn(self.sheet.primary_persona.name, str(self.heard[-1]))

    def test_putting_on_a_new_mask_sends_the_room_the_mask(self) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            mask = create_mask(self.sheet, name="Crow Mask")
        self.assertEqual(self._row()["persona_id"], mask.pk)

    def test_wearing_a_kit_disguise_by_the_action_sends_the_room_its_list(self) -> None:
        item = self._kit()
        with self.captureOnCommitCallbacks(execute=True):
            result = UseItemAction().run(actor=self.character, item=item.game_object)
        self.assertTrue(result.success, result.message)
        self.assertEqual(self._row()["persona_id"], self.sheet.primary_persona.pk)

    def test_wearing_a_kit_disguise_on_the_web_sends_the_room_its_list(self) -> None:
        item = self._kit()
        client = APIClient()
        client.force_authenticate(user=AccountFactory(is_staff=True))
        with self.captureOnCommitCallbacks(execute=True):
            response = client.post(f"/api/items/inventory/{item.pk}/use/", {}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self._row()["persona_id"], self.sheet.primary_persona.pk)

    def test_a_refused_removal_of_the_worn_face_sends_the_room_nothing(self) -> None:
        """Regression for #5403.

        The removal switched the wearer to the true face, sent the room its list, and only
        then failed on the face's history and rolled back.
        """
        mask = create_mask(self.sheet, name="Crow Mask")
        InteractionFactory(persona=mask)
        self.heard.clear()

        with self.captureOnCommitCallbacks(execute=True), self.assertRaises(SheetWriteError):
            remove_persona(mask)

        self.assertEqual(self.heard, [])

    def test_a_swap_of_alternate_selves_sends_the_room_only_the_last_face(self) -> None:
        """Regression for #5403.

        The swap took the first self off and then put the second on, and the room was sent
        the face in between.
        """
        first, second = (
            AlternateSelfFactory(
                character=self.sheet,
                persona=PersonaFactory(
                    character_sheet=self.sheet, persona_type=PersonaType.ALTERNATE, name=name
                ),
            )
            for name in ("First Self", "Second Self")
        )
        CharacterFormStateFactory(active_form__character=self.sheet)
        assume_alternate_self(self.sheet, first)
        self.heard.clear()

        with self.captureOnCommitCallbacks(execute=True):
            self.assertTrue(assume_alternate_self_for_audere(self.sheet, second))

        self.assertEqual([self._persona_in(frame) for frame in self.heard], [second.persona_id])

    def test_editing_the_worn_mask_or_kit_sends_the_room_its_list(self) -> None:
        """Regression for #5403.

        The room list names an unknown face from its claimed gender, and an edit of the
        face being worn sent the room nothing.
        """
        gender = GenderFactory()
        mask = create_mask(self.sheet, name="Crow Mask")
        with self.captureOnCommitCallbacks(execute=True):
            edit_details(self.sheet, persona_id=mask.pk, claims={"gender_id": gender.pk})
        self.assertEqual([self._persona_in(frame) for frame in self.heard], [mask.pk])

        use_item(item_instance=self._kit(), user=self.character)
        self.heard.clear()
        with self.captureOnCommitCallbacks(execute=True):
            edit_details(self.sheet, persona_id=None, claims={"gender_id": gender.pk})
        self.assertEqual([self._persona_in(frame) for frame in self.heard], [mask.pk])

    def test_editing_a_face_not_worn_sends_the_room_nothing(self) -> None:
        mask = create_mask(self.sheet, name="Crow Mask")
        SetActivePersonaAction().run(actor=self.character, persona_id=self.sheet.primary_persona.pk)
        self.heard.clear()
        with self.captureOnCommitCallbacks(execute=True):
            edit_details(self.sheet, persona_id=mask.pk, claims={"gender_id": GenderFactory().pk})
        self.assertEqual(self.heard, [])
