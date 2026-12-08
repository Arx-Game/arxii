"""A roster page is a persona's page, and today only the primary face has one (#5403).

The rule (ADR-5403-F): the page never changes when a mask goes on. For every viewer who is not
the owner or staff, the character sheet and the roster entry show the character as their own
primary face. What is read off the body as it is now (worn pieces, their bonuses) is never on
that page, masked or not: others see it by looking in the room.
"""

from decimal import Decimal

from django.test import tag
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory
from evennia_extensions.models import PlayerData
from world.character_sheets.models import CharacterSheet
from world.character_sheets.types import SheetVisibility
from world.covenants.constants import CovenantType
from world.covenants.factories import CharacterCovenantRoleFactory, CovenantFactory
from world.distinctions.factories import (
    CharacterDistinctionFactory,
    DistinctionEffectFactory,
    DistinctionFactory,
)
from world.forms.factories import (
    CharacterFormFactory,
    CharacterFormStateFactory,
    CharacterFormValueFactory,
    FormTraitFactory,
    FormTraitOptionFactory,
)
from world.forms.models import ConcealmentLevel, FormType
from world.forms.services import apply_disguise
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import (
    CraftedItemRecipeFactory,
    CraftingRecipeModifierFactory,
    EquippedItemFactory,
    ItemInstanceFactory,
    QualityTierFactory,
)
from world.magic.factories import CharacterAuraFactory
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.services import create_distinction_modifiers
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.roster.services.selection import set_selected_entry
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory
from world.scenes.services import record_persona_discovery
from world.scenes.tests.friend_helpers import befriend
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory

DESCRIPTION = "A tall woman with a split lip."


def _played(account):
    roster_entry = RosterEntryFactory()
    player_data, _ = PlayerData.objects.get_or_create(account=account)
    RosterTenureFactory(player_data=player_data, roster_entry=roster_entry)
    set_selected_entry(player_data, roster_entry)
    return roster_entry.character_sheet


@tag("regression")
class RosterPageTests(APITestCase):
    """Regression for #5403. The roster page changed into the mask when one was put on."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.alice = AccountFactory()
        cls.bob = AccountFactory()
        cls.staff = AccountFactory(is_staff=True)
        cls.sheet = _played(cls.alice)
        cls.bob_sheet = _played(cls.bob)
        sheet = cls.sheet
        sheet.additional_desc = DESCRIPTION
        sheet.magic_visibility = SheetVisibility.PUBLIC
        sheet.stats_visibility = SheetVisibility.PUBLIC
        sheet.save()
        CharacterAuraFactory(character=sheet)

        eyes = FormTraitFactory(name="eye_color", display_name="Eyes")
        green = FormTraitOptionFactory(trait=eyes, name="green", display_name="Green")
        form = CharacterFormFactory(character=sheet, form_type=FormType.TRUE)
        CharacterFormValueFactory(form=form, trait=eyes, option=green)
        CharacterFormStateFactory(character=sheet, active_form=form)

        cls.mask = PersonaFactory(
            character_sheet=sheet,
            name="stag mask",
            is_fake_name=True,
            description="A figure in antlers.",
        )
        cls.alt = PersonaFactory(
            character_sheet=sheet, name="Maren Vale", persona_type=PersonaType.ESTABLISHED
        )

    def _read(self, account, url):
        self.client.force_authenticate(user=account)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def _page(self, account):
        return self._read(account, f"/api/character-sheets/{self.sheet.pk}/")

    def _entry(self, account):
        return self._read(account, f"/api/roster/entries/{self.sheet.roster_entry.pk}/")

    def _wear(self, persona) -> None:
        self.sheet.active_persona = persona
        self.sheet.save(update_fields=["active_persona"])

    def _wear_kit(self) -> None:
        sheet = CharacterSheet.objects.get(pk=self.sheet.pk)
        kit = CharacterFormFactory(character=sheet, form_type=FormType.DISGUISE)
        apply_disguise(sheet.character, kit, concealment_level=ConcealmentLevel.FULL)

    def test_the_page_and_the_entry_never_change_when_a_mask_goes_on(self) -> None:
        page, entry = self._page(self.bob), self._entry(self.bob)
        self.assertEqual(page["identity"]["name"], self.sheet.primary_persona.name)
        self.assertEqual(page["appearance"]["description"], DESCRIPTION)
        self.assertIsNotNone(page["magic"])

        for persona in (self.mask, self.alt):
            self._wear(persona)
            self.assertEqual(self._page(self.bob), page)
            self.assertEqual(self._entry(self.bob), entry)

    def test_the_page_and_the_entry_never_change_under_a_kit_disguise(self) -> None:
        page, entry = self._page(self.bob), self._entry(self.bob)

        self._wear_kit()

        self.assertEqual(self._page(self.bob), page)
        self.assertEqual(self._entry(self.bob), entry)

    def test_a_viewer_who_saw_through_the_mask_reads_the_same_page(self) -> None:
        page = self._page(self.bob)
        self._wear(self.mask)

        record_persona_discovery(self.mask, self.sheet.primary_persona, self.bob_sheet)

        self.assertEqual(self._page(self.bob), page)

    def test_a_friends_section_still_opens_to_a_friend_while_masked(self) -> None:
        self.sheet.magic_visibility = SheetVisibility.FRIENDS
        self.sheet.save(update_fields=["magic_visibility"])
        befriend(
            PlayerData.objects.get(account=self.alice), PlayerData.objects.get(account=self.bob)
        )

        self._wear(self.mask)

        self.assertIsNotNone(self._page(self.bob)["magic"])

    def test_the_owner_and_staff_still_read_the_mask_over_their_own_name(self) -> None:
        self._wear(self.mask)
        expected = f"stag mask ({self.sheet.primary_persona.name})"

        self.assertEqual(self._page(self.alice)["identity"]["name"], expected)
        self.assertEqual(self._page(self.staff)["identity"]["name"], expected)

    def test_a_worn_piece_and_its_bonus_are_never_on_the_page_for_others(self) -> None:
        stat = ModifierCategoryFactory(name="stat")
        stamina = ModifierTargetFactory(category=stat, name="stamina_page")
        hardy = DistinctionFactory(name="Hardy")
        DistinctionEffectFactory(distinction=hardy, target=stamina, value_per_rank=5)
        create_distinction_modifiers(
            CharacterDistinctionFactory(character=self.sheet, distinction=hardy)
        )
        undressed = self._page(self.bob)
        antlers = ItemInstanceFactory(custom_name="Antler Mask")
        crafted = CraftedItemRecipeFactory(
            item_instance=antlers, quality_tier=QualityTierFactory(stat_multiplier=Decimal(1))
        )
        CraftingRecipeModifierFactory(
            recipe=crafted.recipe, target=stamina, base_value=3, quality_scale_factor=0
        )
        EquippedItemFactory(
            character=self.sheet,
            item_instance=antlers,
            body_region=BodyRegion.FACE,
            equipment_layer=EquipmentLayer.BASE,
        )
        self.sheet.character.equipped_items.invalidate()

        # Unmasked: putting something on changes nothing on the page.
        page = self._page(self.bob)
        self.assertEqual(page, undressed)
        self.assertEqual(page["worn"], [])
        self.assertNotIn("Antler Mask", str(page))

        self._wear(self.mask)

        self.assertEqual(self._page(self.bob), undressed)
        # What is not worn still counts: the card's own bonus stays.
        self.assertIn("Hardy", str(page["bonuses"]))
        self.assertIn("Antler Mask", str(self._page(self.alice)))

    def test_another_faces_vow_and_seat_are_not_on_the_page(self) -> None:
        CharacterCovenantRoleFactory(
            character_sheet=self.sheet,
            sworn_as=self.alt,
            covenant=CovenantFactory(covenant_type=CovenantType.DURANCE, name="Alt Oath"),
        )
        OrganizationMembershipFactory(
            persona=self.alt, organization=OrganizationFactory(name="Alt House")
        )

        self.assertNotIn("Alt Oath", str(self._page(self.bob)))
        self.assertNotIn("Alt House", str(self._page(self.bob)))
        self.assertIsNone(self._entry(self.bob)["character"]["covenant"])
