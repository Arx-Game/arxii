"""What she wears counts with her gods (#4520, #4462 section 6.4, folds #4333 slice 8).

Example numbers (staff tune them): a worn piece's meaning points, capped at 8, times the
favored facet's ease per point (2 here); the earning bonus is 1% a point; three pieces
count and all worn ease together is capped at 40. A bought piece with no other history
adds nothing, whatever it cost or how many favored facets it carries.
"""

from django.test import TestCase
from django.urls import reverse
from evennia.accounts.models import AccountDB

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import (
    EquippedItemFactory,
    ItemFacetFactory,
    TemplateSlotFactory,
    meaningful_item_for,
)
from world.magic.factories import FacetFactory
from world.traits.factories import CheckOutcomeFactory
from world.worship.factories import (
    BeingFacetFactory,
    DevotionConfigFactory,
    DevotionStandingFactory,
    WorshippedBeingFactory,
)
from world.worship.invocation_services import invoke_favor

_REGIONS = (
    BodyRegion.TORSO,
    BodyRegion.HEAD,
    BodyRegion.NECK,
    BodyRegion.WAIST,
    BodyRegion.FEET,
)


class WornPiecesTestBase(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        DevotionConfigFactory(invocation_check_type=CheckTypeFactory())
        cls.being = WorshippedBeingFactory(name="Highwind")
        cls.kestrel = FacetFactory(name="Kestrel")
        BeingFacetFactory(
            being=cls.being, facet=cls.kestrel, invocation_ease_points=2, earning_bonus_percent=1
        )

    def setUp(self) -> None:
        self.character = CharacterFactory(db_key="Linnet")
        self.sheet = CharacterSheetFactory(character=self.character)
        self._slots = iter(_REGIONS)

    def wear(self, item, *facets):
        """Put the item on a free body region and attach ``facets`` to it."""
        region = next(self._slots)
        TemplateSlotFactory(
            template=item.template, body_region=region, equipment_layer=EquipmentLayer.BASE
        )
        EquippedItemFactory(
            character=self.sheet,
            item_instance=item,
            body_region=region,
            equipment_layer=EquipmentLayer.BASE,
        )
        for facet in facets:
            ItemFacetFactory(item_instance=item, facet=facet)
        self.character.equipped_items.invalidate()
        return item

    def made_piece(self, *facets, days: int = 30, **kwargs):
        """A piece she made and has carried ``days`` days, worn: own work plus carried."""
        item = meaningful_item_for(self.sheet, days=days, **kwargs)
        return self.wear(item, *facets)


class InvocationUsesWornPiecesTests(WornPiecesTestBase):
    def test_the_snapshot_survives_the_piece_changing_afterwards(self) -> None:
        DevotionStandingFactory(character_sheet=self.sheet, being=self.being, favor=10)
        piece = self.made_piece(self.kestrel, days=400)
        with force_check_outcome(CheckOutcomeFactory(name="Success", success_level=1)):
            outcome = invoke_favor(self.sheet, self.being, actor_name="Linnet")
        piece.delete()

        self.assertEqual(outcome.invocation.pieces.count(), 1)


class InvocationDetailAdminTests(WornPiecesTestBase):
    """The GM's invocation detail: the pieces that counted, their signals, the favored
    facet that made each count and the ease it gave (#4520)."""

    def test_the_invocation_page_lists_each_counted_piece_with_its_signals(self) -> None:
        self.made_piece(self.kestrel, days=400, template__name="riding coat")
        DevotionStandingFactory(character_sheet=self.sheet, being=self.being, favor=10)
        with force_check_outcome(CheckOutcomeFactory(name="Success", success_level=1)):
            outcome = invoke_favor(self.sheet, self.being, actor_name="Linnet")
        staff = AccountDB.objects.create_superuser("gmdetail", "gm@example.com", "pw-1234567")
        self.client.force_login(staff)

        response = self.client.get(
            reverse("admin:arxii_favorinvocation_change", args=(outcome.invocation.pk,))
        )

        body = response.content.decode()
        self.assertEqual(response.status_code, 200)
        self.assertIn("riding coat", body)
        self.assertIn("Kestrel (the gate; ease 2 per point)", body)
        self.assertIn("held 400 days", body)
        self.assertIn("made by the holder", body)
        self.assertIn("4 points, eased 8 before the cap; eased 8 on the roll", body)
        self.assertNotIn("value", body.split("Worn pieces that counted")[-1].lower())

    def test_an_invocation_with_nothing_counted_says_so(self) -> None:
        DevotionStandingFactory(character_sheet=self.sheet, being=self.being, favor=10)
        with force_check_outcome(CheckOutcomeFactory(name="Success", success_level=1)):
            outcome = invoke_favor(self.sheet, self.being, actor_name="Linnet")
        staff = AccountDB.objects.create_superuser("gmdetail2", "gm2@example.com", "pw-1234567")
        self.client.force_login(staff)

        response = self.client.get(
            reverse("admin:arxii_favorinvocation_change", args=(outcome.invocation.pk,))
        )

        self.assertContains(
            response, "No worn piece, keepsake or Relic counted on this invocation."
        )
