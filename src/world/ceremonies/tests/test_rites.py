"""Tier 3 rites as ceremonies and the favored-facet offering bonus (#3777)."""

from __future__ import annotations

from django.test import TestCase

from evennia_extensions.factories import RoomProfileFactory
from world.ceremonies.constants import CeremonyTypeKey
from world.ceremonies.factories import CeremonyTypeFactory
from world.ceremonies.models import CeremonyConfig, CeremonyOffering
from world.ceremonies.services import (
    CEREMONY_CHECK_TYPE_NAME,
    finish_ceremony,
    open_ceremony,
    record_offering,
)
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.items.factories import ItemFacetFactory, meaningful_item_for
from world.roster.factories import grant_test_tenure
from world.scenes.factories import PersonaFactory
from world.traits.factories import CheckOutcomeFactory
from world.worship.constants import BeingResonanceTier, RiteTier
from world.worship.factories import (
    BeingFacetFactory,
    RiteKindFactory,
    WorshipFeastDayFactory,
    WorshippedBeingFactory,
    WorshipRiteFactory,
    WorshipRiteTierAwardFactory,
)
from world.worship.invocation_services import get_devotion_config
from world.worship.models import DevotionStanding, WorshipDeclaration, WorshipRitePerformance


class RiteCeremonyTestBase(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.rite_type = CeremonyTypeFactory(key=CeremonyTypeKey.RITE, name="Rite")
        cls.blessing_type = CeremonyTypeFactory(key=CeremonyTypeKey.BLESSING, name="Blessing")
        cls.being = WorshippedBeingFactory()
        cls.location = RoomProfileFactory()
        cls.persona = PersonaFactory()
        cls.sheet = cls.persona.character_sheet
        grant_test_tenure(cls.sheet)
        WorshipDeclaration.objects.create(character_sheet=cls.sheet, public_being=cls.being)
        cls.ordeal = WorshipRiteFactory(
            being=cls.being,
            kind=RiteKindFactory(name="Ordeal", tier=RiteTier.PERILOUS),
            name="The Walk of Ash",
        )
        cls.ordeal.resonance.tier = BeingResonanceTier.ASSOCIATED
        cls.ordeal.resonance.save(update_fields=["tier"])
        cls.rites_check = CheckTypeFactory(name=CEREMONY_CHECK_TYPE_NAME)
        cls.success = CheckOutcomeFactory(name="Success", success_level=1)
        WorshipRiteTierAwardFactory(
            tier=RiteTier.PERILOUS, outcome_tier=cls.success, resonance_amount=12, favor_amount=9
        )

    def _open(self, rite=None, type_key=CeremonyTypeKey.RITE, being=None):
        return open_ceremony(
            officiant_persona=self.persona,
            type_key=type_key,
            honoree_sheets=[],
            location_profile=self.location,
            being=being,
            worship_rite=rite,
        )


class FinishRiteCeremonyTests(RiteCeremonyTestBase):
    def test_feast_day_doubles_the_ceremony_award_too(self) -> None:
        from unittest.mock import patch

        WorshipFeastDayFactory(being=self.being, ic_month=1, ic_day=1)
        ceremony = self._open(self.ordeal)

        with (
            patch("world.worship.rite_services.is_feast_day_today", return_value=True),
            force_check_outcome(self.success),
        ):
            finish_ceremony(ceremony=ceremony)

        performance = WorshipRitePerformance.objects.get(character_sheet=self.sheet)
        self.assertEqual(performance.resonance_granted, 24)


class FavoredOfferingTests(RiteCeremonyTestBase):
    def _funeral_less_ceremony(self):
        return self._open(None, type_key=CeremonyTypeKey.BLESSING)

    def test_an_item_with_a_favored_facet_is_credited_at_the_multiplier(self) -> None:
        config = CeremonyConfig.objects.first() or CeremonyConfig.objects.create()
        config.offering_favored_facet_multiplier_percent = 300
        config.save(update_fields=["offering_favored_facet_multiplier_percent"])
        favored = BeingFacetFactory(being=self.being)
        plain = meaningful_item_for(self.sheet, template__value=10)
        blessed = meaningful_item_for(self.sheet, template__value=10)
        ItemFacetFactory(item_instance=blessed, facet=favored.facet)
        ItemFacetFactory(item_instance=plain)  # some other facet the being does not favor
        ceremony = self._funeral_less_ceremony()

        record_offering(ceremony=ceremony, item_instances=[plain, blessed])

        by_name = {o.item_name: o for o in CeremonyOffering.objects.filter(ceremony=ceremony)}
        plain_grant = by_name[str(plain)].worship_grant
        blessed_grant = by_name[str(blessed)].worship_grant
        # Two meaning points each (own work, carried); the favored one is tripled to six.
        self.assertEqual(plain_grant.amount, 2 * config.offering_pool_per_point)
        self.assertEqual(blessed_grant.amount, 6 * config.offering_pool_per_point)
        standing = DevotionStanding.objects.get(character_sheet=self.sheet, being=self.being)
        self.assertEqual(standing.favor, config.devotion_per_offering_point * (2 + 6))

    def test_a_being_that_favors_nothing_credits_every_item_plainly(self) -> None:
        item = meaningful_item_for(self.sheet, template__value=10)
        ItemFacetFactory(item_instance=item)
        ceremony = self._funeral_less_ceremony()
        config = CeremonyConfig.objects.first() or CeremonyConfig.objects.create()

        record_offering(ceremony=ceremony, item_instances=[item])

        offering = CeremonyOffering.objects.get(ceremony=ceremony)
        self.assertEqual(offering.worship_grant.amount, 2 * config.offering_pool_per_point)

    def test_ceremony_offerings_share_the_weekly_limit(self) -> None:
        limit = get_devotion_config().sacrifices_per_week
        items = [meaningful_item_for(self.sheet) for _ in range(limit + 1)]
        ceremony = self._funeral_less_ceremony()

        record_offering(ceremony=ceremony, item_instances=items)

        counted = [o.counted for o in CeremonyOffering.objects.filter(ceremony=ceremony)]
        self.assertEqual(counted, [True] * limit + [False])
