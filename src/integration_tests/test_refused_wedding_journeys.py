"""Journeys: a rite that is refused, and one that is interrupted (#5710).

``_solemnize_wedding_honorees`` says a refusal "reaches the officiant as a
``CeremonyError``", and the rite stays open. The honors belong to a rite that concludes, so a
refused one, finished again and again, leaves every deed, prestige and favor as it was. The
crowning comes before the honors too, so a rite an error stops after it can still be finished.
"""

from __future__ import annotations

from unittest.mock import patch

from django.test import tag

from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.ceremonies.constants import CeremonyStatus, CeremonyTypeKey, SeanceOfferStatus
from world.ceremonies.factories import CeremonyTypeFactory
from world.ceremonies.models import Ceremony, CeremonyHonoree, Coronation, WeddingConsentOffer
from world.roster.factories import FamilyFactory, KinspersonFactory, UnionKindFactory
from world.roster.models import Union
from world.societies.factories import OrganizationFactory
from world.societies.houses.models import Title
from world.societies.models import LegendEntry
from world.traits.services import ensure_canonical_check_outcome
from world.worship.constants import FavorAwardKind
from world.worship.factories import (
    DevotionConfigFactory,
    FavorOutcomeAwardFactory,
    WorshipDeclarationFactory,
    WorshippedBeingFactory,
)
from world.worship.models import DevotionStanding


class ARefusedWedding(JourneyCase):
    """Ysmay officiates for the Shepherd; Hobb and Marrow have both consented."""

    def setUp(self) -> None:
        super().setUp()
        chapel = self.make_room("The Chapel")
        RoomProfileFactory(objectdb=chapel)
        self.ysmay = self.make_player("Ysmay", room=chapel)
        self.hobb = self.make_player("Hobb", room=chapel)
        self.marrow = self.make_player("Marrow", room=chapel)
        self.shepherd = WorshippedBeingFactory(name="The Shepherd")
        WorshipDeclarationFactory(character_sheet=self.ysmay.sheet_data, public_being=self.shepherd)
        CeremonyTypeFactory(key=CeremonyTypeKey.WEDDING, name="Wedding")
        # What an officiant earns when no Rites check is written: the Partial Success row.
        FavorOutcomeAwardFactory(
            config=DevotionConfigFactory(),
            kind=FavorAwardKind.OFFICIANT,
            outcome_tier=ensure_canonical_check_outcome("Partial Success"),
            amount=10,
        )
        self.telnet(self.ysmay, "ceremony/wedding Hobb,Marrow")
        for spouse in (self.hobb, self.marrow):
            offer = WeddingConsentOffer.objects.get(
                ceremony_honoree__honoree_sheet=spouse.sheet_data,
                status=SeanceOfferStatus.PENDING,
            )
            self.telnet(spouse, f"accept wedding {offer.pk}")

    def finish(self) -> str:
        return self.telnet(self.ysmay, "ceremony/finish")

    def honors(self) -> tuple[int, int, int]:
        """Deeds recorded, prestige awarded to the couple, and the officiant's favor."""
        prestige = CeremonyHonoree.objects.values_list("prestige_awarded", flat=True)
        favor = DevotionStanding.objects.filter(
            character_sheet=self.ysmay.sheet_data, being=self.shepherd
        ).values_list("favor", flat=True)
        return LegendEntry.objects.count(), sum(p or 0 for p in prestige), sum(favor)

    @tag("regression")
    def test_a_refused_wedding_pays_nothing_until_it_is_allowed(self) -> None:
        """Regression for #5710. Each try at a refused wedding paid the honors once more."""
        for _ in range(3):
            self.assertIn("No law of marriage exists to wed under.", self.finish())
        self.assertEqual(Ceremony.objects.get().status, CeremonyStatus.OPEN)
        self.assertEqual(self.honors(), (0, 0, 0))

        UnionKindFactory(name="Marriage")
        self.assertIn("The rite concludes", self.finish())

        self.assertEqual(Union.objects.count(), 1)
        deeds, prestige, favor = self.honors()
        # One deed each for the couple and one for the officiant, paid once.
        self.assertEqual((deeds, favor), (3, 10))
        self.assertGreater(prestige, 0)


class AnInterruptedCoronation(JourneyCase):
    """Ysmay crowns Hobb, who holds the title already, and the server fails partway."""

    @tag("regression")
    def test_a_rite_that_failed_after_the_crowning_can_be_finished(self) -> None:
        """Regression for #5710. The retry was refused, because the first try had crowned him."""
        chapel = self.make_room("The Chapel")
        RoomProfileFactory(objectdb=chapel)
        ysmay = self.make_player("Ysmay", room=chapel)
        hobb = self.make_player("Hobb", room=chapel)
        WorshipDeclarationFactory(
            character_sheet=ysmay.sheet_data, public_being=WorshippedBeingFactory()
        )
        CeremonyTypeFactory(key=CeremonyTypeKey.CORONATION, name="Coronation")
        family = FamilyFactory(name="Crownfast")
        house = OrganizationFactory(name="House Crownfast", family=family)
        title = Title.objects.create(
            name="Duke of Crownfast",
            tier="duchy",
            realm=house.society.realm,
            house=house,
            holder=KinspersonFactory(family=family, sheet=hobb.sheet_data),
        )
        self.telnet(ysmay, "ceremony/coronation Hobb=Duke of Crownfast")
        with (
            patch(
                "world.ceremonies.services._pay_officiant_favor", side_effect=RuntimeError("down")
            ),
            self.assertRaisesMessage(RuntimeError, "down"),
        ):
            self.telnet(ysmay, "ceremony/finish")
        self.assertEqual(Ceremony.objects.get().status, CeremonyStatus.OPEN)

        self.assertIn("The rite concludes", self.telnet(ysmay, "ceremony/finish"))

        self.assertEqual(Ceremony.objects.get().status, CeremonyStatus.COMPLETED)
        crowned = Coronation.objects.get()
        self.assertEqual((crowned.honoree_sheet, crowned.title), (hobb.sheet_data, title))
