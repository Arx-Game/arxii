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
from world.character_creation.factories import OriginTemplateSlotFactory
from world.character_creation.models import CharacterOriginSlot
from world.character_sheets.factories import ProfileFactory
from world.character_sheets.models import PlateInk
from world.character_sheets.types import SheetVisibility
from world.classes.factories import PathFactory
from world.distinctions.factories import CharacterDistinctionFactory, DistinctionFactory
from world.forms.factories import CharacterFormFactory, CharacterFormStateFactory
from world.forms.models import FormType
from world.magic.factories import CharacterAuraFactory
from world.progression.factories import CharacterPathHistoryFactory
from world.relationships.constants import LabelAwareness
from world.relationships.factories import CharacterRelationshipFactory, RelationshipLabelFactory
from world.scenes.models import Persona
from world.scenes.services import record_persona_discovery
from world.worship.factories import WorshippedBeingFactory
from world.worship.models import WorshipDeclaration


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

    def record_her_life(self) -> None:
        """Facts on her own record that none of the sheet's tiers cover."""
        CharacterDistinctionFactory(
            character=self.sheet, distinction=DistinctionFactory(name="<real distinction>")
        )
        CharacterPathHistoryFactory(character=self.sheet, path=PathFactory(name="<real path>"))
        WorshipDeclaration.objects.create(
            character_sheet=self.sheet,
            public_being=WorshippedBeingFactory(name="<real god>"),
        )
        CharacterOriginSlot.objects.create(
            sheet=self.sheet, slot=OriginTemplateSlotFactory(), value="<real childhood>"
        )
        tie = CharacterRelationshipFactory(source=self.sheet, summary="<real tie>")
        RelationshipLabelFactory(relationship=tie, awareness=LabelAwareness.PUBLIC)
        self.sheet.plate_ink = PlateInk.NIGHT
        self.sheet.save(update_fields=["plate_ink"])

    def assert_her_record_is_read(self, shown: dict[str, Any]) -> None:
        for fact in ("<real distinction>", "<real path>", "<real god>", "<real tie>"):
            self.assertIn(fact, str(shown))
        self.assertEqual(shown["plate_ink"], PlateInk.NIGHT)

    def test_a_mask_with_a_cover_story_sends_nothing_off_her_own_record(self) -> None:
        self.record_her_life()
        self.assert_her_record_is_read(self.read_sheet(self.account_of(self.bob)))
        self.telnet(self.alice, "persona mask Owl Mask")
        mask = Persona.objects.get(character_sheet=self.sheet, name="Owl Mask")
        mask.profile = ProfileFactory(background="<cover story>")
        mask.save(update_fields=["profile"])

        shown = self.read_sheet(self.account_of(self.bob))

        self.assertEqual(shown["story"]["background"], "<cover story>")
        self.assertEqual(shown["story"]["origin_slots"], [])
        self.assertEqual(
            (shown["distinctions"], shown["path"], shown["ties"], shown["plate_ink"]),
            ([], None, [], PlateInk.EMBER),
        )
        self.assertIsNone(shown["identity"]["worship"])
        self.assertNotIn("<real", str(shown))
        self.assert_her_record_is_read(self.read_sheet(self.account_of(self.alice)))

    def test_knowing_who_wears_the_mask_does_not_open_her_distinctions(self) -> None:
        self.record_her_life()
        self.telnet(self.alice, "persona mask Owl Mask")
        mask = Persona.objects.get(character_sheet=self.sheet, name="Owl Mask")
        record_persona_discovery(mask, self.sheet.primary_persona, self.bob.sheet_data)

        shown = self.read_sheet(self.account_of(self.bob))

        self.assertEqual((shown["distinctions"], shown["path"]), ([], None))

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
