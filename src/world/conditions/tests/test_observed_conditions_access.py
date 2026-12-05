"""Who may read the conditions an onlooker sees (#5403)."""

from django.test import tag
from rest_framework import status
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory, ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import (
    EquippedItemFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    TemplateSlotFactory,
)
from world.magic.factories import MagicalAlterationTemplateFactory
from world.roster.factories import RosterTenureFactory


def _room(name: str):
    return ObjectDBFactory(db_key=name, db_typeclass_path="typeclasses.rooms.Room")


def _played_sheet(account, room):
    """A character sheet ``account`` plays, standing in ``room``."""
    sheet = CharacterSheetFactory()
    sheet.character.location = room
    sheet.character.save()
    RosterTenureFactory(
        roster_entry__character_sheet__character=sheet.character,
        player_data__account=account,
    )
    return sheet


@tag("regression")
class ObservedConditionsAccessTests(APITestCase):
    """Regression for #5403.

    Ysmay stands in the Lantern with a fever anyone can see and a Mage Scar on her neck
    that her collar covers.
    """

    def setUp(self) -> None:
        self.room = _room("The Lantern")
        self.account = AccountFactory()
        self.sheet = _played_sheet(self.account, self.room)
        fever = ConditionTemplateFactory(
            name="Known Fever", is_visible_to_others=True, observer_description="flushed"
        )
        ConditionInstanceFactory(target=self.sheet.character, condition=fever)
        scar = ConditionTemplateFactory(
            name="<covered scar>", is_visible_to_others=True, observer_description="<scar eye>"
        )
        MagicalAlterationTemplateFactory(condition_template=scar, body_region=BodyRegion.NECK)
        ConditionInstanceFactory(target=self.sheet.character, condition=scar)
        collar = ItemTemplateFactory(is_revealing=False)
        TemplateSlotFactory(
            template=collar, body_region=BodyRegion.NECK, equipment_layer=EquipmentLayer.BASE
        )
        EquippedItemFactory(
            character=self.sheet,
            item_instance=ItemInstanceFactory(template=collar, holder_character_sheet=self.sheet),
            body_region=BodyRegion.NECK,
            equipment_layer=EquipmentLayer.BASE,
        )
        self.sheet.character.equipped_items.invalidate()
        self.url = f"/api/conditions/character/observed/?target_id={self.sheet.character.pk}"

    def _read(self, account, sheet=None):
        self.client.force_authenticate(user=account)
        headers = {} if sheet is None else {"HTTP_X_CHARACTER_ID": str(sheet.character.pk)}
        return self.client.get(self.url, **headers)

    def _names(self, response) -> list[str]:
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return sorted(row["name"] for row in response.data)

    def test_an_account_with_no_character_is_not_answered(self) -> None:
        response = self._read(AccountFactory())
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_a_character_in_another_room_is_not_answered(self) -> None:
        account = AccountFactory()
        elsewhere = _played_sheet(account, _room("The Cellar"))
        response = self._read(account, elsewhere)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_a_viewer_in_the_room_does_not_read_a_covered_scar(self) -> None:
        account = AccountFactory()
        neighbour = _played_sheet(account, self.room)
        self.assertEqual(self._names(self._read(account, neighbour)), ["Known Fever"])

    def test_a_scar_he_reads_is_filled_in_and_not_named(self) -> None:
        scar = ConditionTemplateFactory(
            name="<seen scar>",
            is_visible_to_others=True,
            observer_description="{name} bears <seen eye>",
            icon="flame",
            color_hex="#112233",
        )
        MagicalAlterationTemplateFactory(condition_template=scar)
        ConditionInstanceFactory(target=self.sheet.character, condition=scar)
        account = AccountFactory()
        neighbour = _played_sheet(account, self.room)

        response = self._read(account, neighbour)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        [row] = [row for row in response.data if row["name"] != "Known Fever"]
        self.assertEqual(row["description"], f"{self.sheet.primary_persona.name} bears <seen eye>")
        self.assertEqual((row["name"], row["category_name"]), ("", ""))
        # A scar's icon and colour tell which one it is as well as its name does.
        self.assertEqual((row["icon"], row["color_hex"]), ("", ""))

    def test_her_own_player_and_staff_read_all_of_it(self) -> None:
        both = ["<covered scar>", "Known Fever"]
        self.assertEqual(self._names(self._read(self.account, self.sheet)), both)
        self.assertEqual(self._names(self._read(AccountFactory(is_staff=True))), both)
