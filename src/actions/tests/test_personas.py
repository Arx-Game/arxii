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
from world.character_sheets.factories import CharacterSheetFactory
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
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
        frame = self.heard[-1]
        rows = frame["characters"] + frame["objects"]
        return next(row for row in rows if row["dbref"] == self.character.dbref)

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

        result = SetActivePersonaAction().run(actor=self.character, persona_id=mask.pk)

        self.assertTrue(result.success, result.message)
        self.assertEqual(self._row()["persona_id"], mask.pk)
        self.assertNotIn(self.sheet.primary_persona.name, str(self.heard[-1]))

    def test_putting_on_a_new_mask_sends_the_room_the_mask(self) -> None:
        mask = create_mask(self.sheet, name="Crow Mask")
        self.assertEqual(self._row()["persona_id"], mask.pk)

    def test_wearing_a_kit_disguise_by_the_action_sends_the_room_its_list(self) -> None:
        item = self._kit()
        result = UseItemAction().run(actor=self.character, item=item.game_object)
        self.assertTrue(result.success, result.message)
        self.assertEqual(self._row()["persona_id"], self.sheet.primary_persona.pk)

    def test_wearing_a_kit_disguise_on_the_web_sends_the_room_its_list(self) -> None:
        item = self._kit()
        client = APIClient()
        client.force_authenticate(user=AccountFactory(is_staff=True))
        response = client.post(f"/api/items/inventory/{item.pk}/use/", {}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self._row()["persona_id"], self.sheet.primary_persona.pk)
