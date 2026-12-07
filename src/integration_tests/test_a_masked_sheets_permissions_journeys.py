"""A masked character's sheet uses masked permissions (#5403).

Alice lets everyone read the magic section of her sheet (her aura, her Glimpse story), and
lets her friends read the stats. While she wears a mask, or a kit disguise lies over her face,
that widening stops: Bob, who opens the mask's sheet, reads neither section, because the aura
would give her away. Alice herself and staff keep reading everything. Taking the mask off
gives Bob his access back.

Expected values come from the owner's ruling: while masked, whatever she normally shows to
friends or to everyone is hidden from others.
"""

from __future__ import annotations

from typing import Any

from django.test import tag

from evennia_extensions.factories import AccountFactory
from evennia_extensions.models import PlayerAllowList
from integration_tests.harness import JourneyCase
from world.character_sheets.types import SheetVisibility
from world.forms.factories import CharacterFormFactory, CharacterFormStateFactory
from world.forms.models import FormType
from world.magic.factories import CharacterAuraFactory


@tag("regression")
class AMaskedSheetUsesMaskedPermissions(JourneyCase):
    """Regression for #5403. A widened magic section still showed a masked character's aura."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.alice = self.make_player("Alice", room=self.lantern)
        self.bob = self.make_player("Bob", room=self.lantern)
        self.sheet = self.alice.sheet_data
        CharacterAuraFactory(character=self.sheet)
        self.sheet.magic_visibility = SheetVisibility.PUBLIC
        self.sheet.save(update_fields=["magic_visibility"])

    def read_sheet(self, account: Any) -> dict[str, Any]:
        response = self.api(account).get(f"/api/character-sheets/{self.sheet.pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def bob_reads_magic(self) -> Any:
        return self.read_sheet(self.account_of(self.bob))["magic"]

    def test_a_worn_mask_hides_the_aura_the_player_showed_everyone(self) -> None:
        self.assertIsNotNone(self.bob_reads_magic()["aura"])

        self.telnet(self.alice, "persona mask Owl Mask")

        self.assertIsNone(self.bob_reads_magic())
        self.assertIsNotNone(self.read_sheet(self.account_of(self.alice))["magic"]["aura"])
        staff = AccountFactory(is_staff=True)
        self.assertIsNotNone(self.read_sheet(staff)["magic"]["aura"])

    def test_taking_the_mask_off_gives_the_widened_section_back(self) -> None:
        self.telnet(self.alice, "persona mask Owl Mask")
        self.assertIsNone(self.bob_reads_magic())

        self.telnet(self.alice, "persona Alice")

        self.assertIsNotNone(self.bob_reads_magic()["aura"])

    def test_a_friends_tier_and_a_named_alternate_face_are_hidden_too(self) -> None:
        self.sheet.magic_visibility = SheetVisibility.FRIENDS
        self.sheet.stats_visibility = SheetVisibility.FRIENDS
        self.sheet.save(update_fields=["magic_visibility", "stats_visibility"])
        PlayerAllowList.objects.create(
            owner=self.account_of(self.alice).player_data,
            allowed_player=self.account_of(self.bob).player_data,
        )
        self.assertIsNotNone(self.bob_reads_magic()["aura"])

        self.telnet(self.alice, "persona create Gray Fox")
        self.telnet(self.alice, "persona Gray Fox")

        self.assertIsNone(self.bob_reads_magic())

    def test_a_kit_disguise_over_her_own_face_hides_it_as_a_mask_does(self) -> None:
        # A character made in creation has a form state; this test character is given one.
        true_form = CharacterFormFactory(character=self.sheet, form_type=FormType.TRUE)
        state = CharacterFormStateFactory(character=self.sheet, active_form=true_form)
        disguise = CharacterFormFactory(character=self.sheet, form_type=FormType.DISGUISE)
        self.assertIsNotNone(self.bob_reads_magic()["aura"])

        state.active_fake_overlay = disguise
        state.save(update_fields=["active_fake_overlay"])

        self.assertIsNone(self.bob_reads_magic())
