"""A masked character's sheet uses masked permissions (#5403).

Alice lets everyone (or her friends) read the magic section of her sheet. While a mask or a kit
disguise is worn, Bob does not read it; Alice and staff still do.
"""

from django.test import tag
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory
from evennia_extensions.models import PlayerAllowList, PlayerData
from world.character_sheets.types import SheetVisibility
from world.forms.factories import CharacterFormFactory, CharacterFormStateFactory
from world.forms.models import FormType
from world.magic.factories import CharacterAuraFactory
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.roster.services.selection import set_selected_entry
from world.scenes.factories import PersonaFactory


def _played(account):
    roster_entry = RosterEntryFactory()
    player_data, _ = PlayerData.objects.get_or_create(account=account)
    RosterTenureFactory(player_data=player_data, roster_entry=roster_entry)
    set_selected_entry(player_data, roster_entry)
    return roster_entry.character_sheet


@tag("regression")
class MaskedSheetPermissionTests(APITestCase):
    """Regression for #5403. A widened magic section still showed a masked character's aura."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.alice = AccountFactory()
        cls.bob = AccountFactory()
        cls.staff = AccountFactory(is_staff=True)
        cls.sheet = _played(cls.alice)
        _played(cls.bob)
        CharacterAuraFactory(character=cls.sheet)
        cls.sheet.magic_visibility = SheetVisibility.PUBLIC
        cls.sheet.save(update_fields=["magic_visibility"])

    def _magic(self, account):
        self.client.force_authenticate(user=account)
        response = self.client.get(f"/api/character-sheets/{self.sheet.pk}/")
        self.assertEqual(response.status_code, 200)
        return response.data["magic"]

    def _put_on_mask(self) -> None:
        mask = PersonaFactory(character_sheet=self.sheet, name="stag mask", is_fake_name=True)
        self.sheet.active_persona = mask
        self.sheet.save(update_fields=["active_persona"])

    def test_a_public_magic_section_is_hidden_while_a_mask_is_worn(self) -> None:
        self.assertIsNotNone(self._magic(self.bob)["aura"])
        self._put_on_mask()
        self.assertIsNone(self._magic(self.bob))
        self.assertIsNotNone(self._magic(self.alice)["aura"])
        self.assertIsNotNone(self._magic(self.staff)["aura"])

    def test_a_friends_magic_section_is_hidden_from_a_friend_while_masked(self) -> None:
        self.sheet.magic_visibility = SheetVisibility.FRIENDS
        self.sheet.save(update_fields=["magic_visibility"])
        PlayerAllowList.objects.create(
            owner=PlayerData.objects.get(account=self.alice),
            allowed_player=PlayerData.objects.get(account=self.bob),
        )
        self._put_on_mask()
        self.assertIsNone(self._magic(self.bob))

    def test_a_kit_disguise_hides_a_widened_section_as_a_mask_does(self) -> None:
        disguise = CharacterFormFactory(character=self.sheet, form_type=FormType.DISGUISE)
        state = CharacterFormStateFactory(character=self.sheet)
        self.assertIsNotNone(self._magic(self.bob)["aura"])
        state.active_fake_overlay = disguise
        state.save(update_fields=["active_fake_overlay"])
        self.assertIsNone(self._magic(self.bob))
