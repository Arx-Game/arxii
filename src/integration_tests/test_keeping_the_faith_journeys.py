"""Journeys for the commands ledger (#3657, tranche 16): the worship group. An officiant
conducts a ceremony; a convert answers a conversion rite; a character prays and staff
answer with a vision; a would-be vower asks the Sphinx of Black Quartz. Each types what
the person types through the real command handler and asserts what they were told and
what the rows now hold."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

from django.test import tag
from django.utils import timezone
from evennia.utils.idmapper.models import flush_cache

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from actions.types import ActionResult
from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.ceremonies.constants import (
    CeremonyStatus,
    CeremonyTypeKey,
    ConversionOfferStatus,
    SeanceOfferStatus,
)
from world.ceremonies.factories import CeremonyTypeFactory
from world.ceremonies.models import (
    Ceremony,
    Coronation,
    SeanceManifestationOffer,
    WeddingConsentOffer,
    WorshipConversionOffer,
)
from world.ceremonies.services import (
    CEREMONY_CHECK_TYPE_NAME,
    CeremonyError,
    finish_ceremony,
    open_funeral_for,
)
from world.checks.factories import (
    CheckTypeFactory,
    ConsequenceEffectFactory,
    ConsequenceFactory,
)
from world.checks.test_helpers import force_check_outcome
from world.conditions.factories import ConditionTemplateFactory
from world.covenants.factories import CovenantRoleFactory, CovenantRoleTechniqueSpecialtyFactory
from world.game_clock.tasks import abandon_stale_ceremonies
from world.items.factories import meaningful_item_for
from world.items.models import ItemInstance
from world.magic.constants import GainSource, TechniqueFunction
from world.magic.factories import (
    CharacterGiftFactory,
    CharacterTechniqueFactory,
    TechniqueFactory,
    TechniqueFunctionTagFactory,
)
from world.magic.models.grant import ResonanceGrant
from world.roster.factories import FamilyFactory, KinspersonFactory, UnionKindFactory
from world.roster.models import Kinsperson, Union, UnionKind
from world.roster.services.kinship import record_marriage
from world.scenes.factories import SceneFactory
from world.scenes.services import create_mask
from world.secrets.factories import SecretFactory
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.houses.models import MarriagePact, Title
from world.societies.houses.pact_services import propose_betrothal
from world.societies.models import LegendEntry
from world.traits.services import ensure_canonical_check_outcome
from world.vitals.constants import CharacterLifeState
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.services import retire_character
from world.worship.constants import BeingResonanceTier, FavorAwardKind, MiracleTrigger, RiteTier
from world.worship.factories import (
    DevotionConfigFactory,
    FavorOutcomeAwardFactory,
    RiteKindFactory,
    ShrineDetailsFactory,
    WorshipDeclarationFactory,
    WorshippedBeingFactory,
    WorshipRiteFactory,
    WorshipRiteTierAwardFactory,
)
from world.worship.models import (
    DevotionStanding,
    Miracle,
    Prayer,
    Vision,
    WorshipDeclaration,
    WorshippedBeing,
    WorshipRitePerformance,
)


def staff(case: JourneyCase, character) -> None:
    """Make ``character``'s account staff, with the Admin permission a staff lock reads."""
    account = case.account_of(character)
    account.is_staff = True
    account.save(update_fields=["is_staff"])
    account.permissions.add("Admin")


def carried(character, name: str) -> ItemInstance:
    """An item called ``name`` in ``character``'s hands, their own work and held a month.

    An offering feeds a being by what the item means to the giver, never by its price
    (#4500): a bought thing feeds nothing, so the journey's chalice carries a history.
    """
    obj = ObjectDBFactory(db_key=name, db_typeclass_path="typeclasses.objects.Object")
    obj.db_location = character
    obj.save(update_fields=["db_location"])
    return meaningful_item_for(
        character.sheet_data,
        template__name=name,
        template__value=10,
        game_object=obj,
    )


def worships(character, being: WorshippedBeing) -> WorshipDeclaration:
    """``character`` publicly worships ``being``."""
    return WorshipDeclarationFactory(character_sheet=character.sheet_data, public_being=being)


def pool_of(being: WorshippedBeing) -> int:
    return WorshippedBeing.objects.get(pk=being.pk).resonance_pool


class ConductingACeremony(JourneyCase):
    """Ysmay, who worships the Shepherd, officiates in the chapel; Hobb and Marrow stand
    with her; Wat lies dead. Every ceremony type the telnet verb opens is typed."""

    def setUp(self) -> None:
        super().setUp()
        self.chapel = self.make_room("The Chapel")
        RoomProfileFactory(objectdb=self.chapel)
        self.ysmay = self.make_player("Ysmay", room=self.chapel)
        self.hobb = self.make_player("Hobb", room=self.chapel)
        self.marrow = self.make_player("Marrow", room=self.chapel)
        self.wat = self.make_player("Wat", room=self.make_room("The Crypt"))
        CharacterVitalsFactory(
            character_sheet=self.wat.sheet_data, life_state=CharacterLifeState.DEAD
        )
        self.shepherd = WorshippedBeingFactory(name="The Shepherd")
        self.tide = WorshippedBeingFactory(name="The Tide")
        worships(self.ysmay, self.shepherd)
        for key, name in (
            (CeremonyTypeKey.FUNERAL, "Funeral"),
            (CeremonyTypeKey.BLESSING, "Blessing"),
            (CeremonyTypeKey.SERMON, "Sermon"),
            (CeremonyTypeKey.RITE, "Rite"),
        ):
            CeremonyTypeFactory(key=key, name=name)
        perilous = RiteKindFactory(name="Perilous", tier=RiteTier.PERILOUS)
        self.walk_of_ash = WorshipRiteFactory(
            being=self.shepherd, kind=perilous, name="The Walk of Ash"
        )
        WorshipRiteFactory(being=self.tide, kind=perilous, name="The Tide Hymn")
        WorshipRiteFactory(
            being=self.shepherd,
            kind=RiteKindFactory(name="Devotional", tier=RiteTier.DEVOTIONAL),
            name="The Morning Vigil",
        )

    def _open(self) -> Ceremony:
        return Ceremony.objects.get(status=CeremonyStatus.OPEN)

    def test_a_blessing_with_an_offering_and_a_speech_is_concluded(self) -> None:
        self.assertIn("No ceremony is underway here.", self.telnet(self.ysmay, "ceremony"))
        self.assertIn(
            "ceremony funeral <honorees> [=<being>]",
            self.telnet(self.ysmay, "ceremony banquet"),
        )
        self.assertIn("'chalice' not found.", self.telnet(self.ysmay, "ceremony/offering chalice"))
        self.assertIn(
            "Hobb is still alive, so you can't hold a rite of passing for them.",
            self.telnet(self.ysmay, "ceremony/funeral Hobb"),
        )
        self.assertIn(
            "A funeral needs at least one deceased to honor.",
            self.telnet(self.ysmay, "ceremony/funeral"),
        )
        self.assertIn("'Nobody' not found.", self.telnet(self.ysmay, "ceremony/blessing Nobody"))
        self.assertIn(
            "'The Void' not found.",
            self.telnet(self.ysmay, "ceremony/blessing Hobb=The Void"),
        )
        # Marrow worships nobody publicly, so a rite of his must name its being.
        self.assertIn(
            "You must name the being this rite is for",
            self.telnet(self.marrow, "ceremony/blessing Hobb"),
        )
        self.assertFalse(Ceremony.objects.exists())

        self.assertIn(
            "You open a blessing in the name of The Shepherd.",
            self.telnet(self.ysmay, "ceremony/blessing Hobb"),
        )
        ceremony = self._open()
        self.assertEqual(ceremony.officiant_id, self.ysmay.sheet_data.primary_persona.pk)
        # Her public faith is served, and nothing else behind it.
        self.assertEqual((ceremony.being, ceremony.presented_being), (self.shepherd,) * 2)
        self.assertEqual(
            [h.honoree_sheet_id for h in ceremony.honorees.all()], [self.hobb.sheet_data.pk]
        )
        shown = self.telnet(self.ysmay, "ceremony")
        self.assertIn("Blessing in the name of The Shepherd", shown)
        self.assertIn("Officiant: Ysmay", shown)
        self.assertIn("Honoring: Hobb", shown)
        self.assertIn("Offerings: 0", shown)
        self.assertIn("Speeches: 0", shown)
        self.assertIn(
            "A ceremony is already underway here.",
            self.telnet(self.marrow, "ceremony/sermon=The Tide"),
        )

        # Only the officiant directs it.
        self.assertIn(
            "Only the officiant may direct the ceremony.",
            self.telnet(self.hobb, "ceremony/speech Marrow"),
        )
        self.assertIn(
            "Only the officiant or staff may abandon the ceremony.",
            self.telnet(self.hobb, "ceremony/abandon"),
        )

        # The offering: an item in her hands is consumed and feeds the being's pool.
        chalice = carried(self.ysmay, "golden chalice")
        pool_before = pool_of(self.shepherd)
        self.assertIn("ceremony offering <items>", self.telnet(self.ysmay, "ceremony/offering"))
        self.assertIn(
            "'candle' not found.",
            self.telnet(self.ysmay, "ceremony/offering candle"),
        )
        self.assertIn(
            "The offering is consumed: golden chalice.",
            self.telnet(self.ysmay, "ceremony/offering golden chalice"),
        )
        self.assertIsNotNone(ItemInstance.objects.get(pk=chalice.pk).destroyed_at)
        self.assertGreater(pool_of(self.shepherd), pool_before)
        self.assertEqual(ceremony.offerings.get().item_value, 10)  # what it was worth, on record

        # The speech.
        self.assertIn(
            "ceremony speech <speaker> [=<honoree>]", self.telnet(self.ysmay, "ceremony/speech")
        )
        self.assertIn("'Nobody' not found.", self.telnet(self.ysmay, "ceremony/speech Nobody"))
        self.assertIn(
            "'Ysmay' is not honored by this rite.",
            self.telnet(self.ysmay, "ceremony/speech Marrow=Ysmay"),
        )
        self.assertIn(
            "Marrow is recognized before the gathering.",
            self.telnet(self.ysmay, "ceremony/speech Marrow=Hobb"),
        )
        speech = ceremony.speeches.get()
        self.assertEqual(speech.speaker_id, self.marrow.sheet_data.primary_persona.pk)
        self.assertEqual(speech.target_honoree.honoree_sheet_id, self.hobb.sheet_data.pk)
        shown = self.telnet(self.ysmay, "ceremony")
        self.assertIn("Offerings: 1", shown)
        self.assertIn("Speeches: 1", shown)

        # The conclusion tallies Hobb's honor as a deed.
        self.assertIn(
            "The rite concludes. Its honors are spoken and recorded.",
            self.telnet(self.ysmay, "ceremony/finish"),
        )
        ceremony = Ceremony.objects.get(pk=ceremony.pk)
        self.assertEqual(ceremony.status, CeremonyStatus.COMPLETED)
        with self.assertRaises(CeremonyError):  # however it is reached
            finish_ceremony(ceremony=ceremony)
        self.assertGreater(ceremony.honorees.get().prestige_awarded, 0)
        self.assertTrue(
            LegendEntry.objects.filter(
                persona=self.hobb.sheet_data.primary_persona,
                title="Honored at a blessing",
            ).exists()
        )
        self.assertIn("No ceremony is underway here.", self.telnet(self.ysmay, "ceremony/finish"))
        self.assertIn("No ceremony is underway here.", self.telnet(self.ysmay, "ceremony"))

    def test_a_funeral_and_a_sermon_left_unfinished_honor_nobody(self) -> None:
        staff(self, self.marrow)
        self.assertIn(
            "You open a funeral in the name of The Shepherd.",
            self.telnet(self.ysmay, "ceremony/funeral Wat"),
        )
        shown = self.telnet(self.hobb, "ceremony")
        self.assertIn("Funeral in the name of The Shepherd", shown)
        self.assertIn("Honoring: Wat", shown)
        self.assertEqual(open_funeral_for(self.wat.sheet_data), self._open())
        self.assertIn("The rite is left unfinished.", self.telnet(self.ysmay, "ceremony/abandon"))
        self.assertEqual(Ceremony.objects.get().status, CeremonyStatus.ABANDONED)
        self.assertIsNone(open_funeral_for(self.wat.sheet_data))  # his ghost's time is over
        # A rite left unfinished honors nobody.
        self.assertFalse(LegendEntry.objects.exists())
        self.assertEqual(Ceremony.objects.get().honorees.get().prestige_awarded, 0)

        # The space form opens a sermon with nobody honored; staff may abandon it.
        self.assertIn(
            "You open a sermon in the name of The Shepherd.",
            self.telnet(self.ysmay, "ceremony sermon"),
        )
        self.assertEqual(self._open().honorees.count(), 0)
        self.assertIn("The rite is left unfinished.", self.telnet(self.marrow, "ceremony/abandon"))

    def test_a_tier_three_rite_is_a_ceremony_and_a_lesser_or_foreign_one_is_not(self) -> None:
        self.assertIn(
            "ceremony rite <rite>[,<honorees>] [=<being>]", self.telnet(self.ysmay, "ceremony/rite")
        )
        self.assertIn("'Nothing' not found.", self.telnet(self.ysmay, "ceremony/rite Nothing"))
        self.assertIn(
            "That rite is not held as a ceremony. Perform it where you stand.",
            self.telnet(self.ysmay, "ceremony/rite The Morning Vigil"),
        )
        self.assertIn(
            "That rite is not one of this being's.",
            self.telnet(self.ysmay, "ceremony/rite The Tide Hymn"),
        )
        self.assertIn(
            "'The Walk of Ash' not found.",
            self.telnet(self.ysmay, "ceremony/rite The Walk of Ash=The Tide"),
        )
        self.assertIn(
            "You open The Walk of Ash in the name of The Shepherd.",
            self.telnet(self.ysmay, "ceremony/rite The Walk of Ash,Hobb"),
        )
        rite = self._open()
        self.assertEqual(rite.worship_rite_id, self.walk_of_ash.pk)
        self.assertEqual(rite.honorees.get().honoree_sheet_id, self.hobb.sheet_data.pk)
        self.assertIn("Rite in the name of The Shepherd", self.telnet(self.ysmay, "ceremony"))
        self.assertIn("The rite is left unfinished.", self.telnet(self.ysmay, "ceremony/abandon"))

    def test_the_web_names_a_rite_by_its_number_and_keeps_the_rules(self) -> None:
        named = self.web(self.ysmay, "ceremony_rite", rite_id=self.walk_of_ash.pk).detail
        self.assertEqual(named.message, "You open The Walk of Ash in the name of The Shepherd.")
        self.telnet(self.ysmay, "ceremony/abandon")
        self.assertEqual(
            self._open_on_the_web(CeremonyTypeKey.RITE), "Name the rite this ceremony performs."
        )
        self.assertEqual(
            self._open_on_the_web(CeremonyTypeKey.BLESSING, rite=self.walk_of_ash),
            "Only a rite ceremony performs a worship rite.",
        )
        self.walk_of_ash.is_active = False
        self.walk_of_ash.save(update_fields=["is_active"])
        self.assertEqual(
            self._open_on_the_web(CeremonyTypeKey.RITE, rite=self.walk_of_ash),
            "That rite is not one of this being's.",
        )

    def _open_on_the_web(self, type_key: str, **kwargs) -> str:
        return self.web(self.ysmay, "ceremony_open", type_key=type_key, **kwargs).detail.message

    def test_a_perilous_rite_pays_its_award_and_the_favor_once_a_week(self) -> None:
        CheckTypeFactory(name=CEREMONY_CHECK_TYPE_NAME)
        success = ensure_canonical_check_outcome("Success")
        botch = ensure_canonical_check_outcome("Critical Failure")
        self.walk_of_ash.resonance.tier = BeingResonanceTier.ASSOCIATED
        self.walk_of_ash.resonance.save(update_fields=["tier"])
        WorshipRiteTierAwardFactory(
            tier=RiteTier.PERILOUS, outcome_tier=success, resonance_amount=12, favor_amount=9
        )
        FavorOutcomeAwardFactory(
            config=DevotionConfigFactory(),
            kind=FavorAwardKind.OFFICIANT,
            outcome_tier=success,
            amount=10,
        )

        def hold(line: str, outcome) -> str:
            self.telnet(self.ysmay, line)
            with force_check_outcome(outcome):
                return self.telnet(self.ysmay, "ceremony/finish")

        # A blessing pays its officiant favor and performs no rite.
        told = hold("ceremony/blessing", success)
        self.assertIn("As officiant you earn +10 favor with The Shepherd.", told)
        self.assertFalse(WorshipRitePerformance.objects.exists())

        hold("ceremony/rite The Walk of Ash", success)
        hold("ceremony/rite The Walk of Ash", success)

        first, second = WorshipRitePerformance.objects.order_by("pk")
        self.assertEqual((first.rite, first.outcome_tier), (self.walk_of_ash, success))
        self.assertEqual((first.resonance_granted, first.favor_granted), (12, 9))
        # Each belongs to the ceremony that held it, which is how its room's shrine is found.
        self.assertEqual(
            [paid.ceremony.worship_rite for paid in (first, second)], [self.walk_of_ash] * 2
        )
        self.assertEqual((second.resonance_granted, second.favor_granted), (12, 0))
        grants = ResonanceGrant.objects.filter(source=GainSource.WORSHIP_RITE).order_by("pk")
        self.assertEqual(
            [grant.source_worship_rite_performance for grant in grants], [first, second]
        )
        standing = DevotionStanding.objects.get(
            character_sheet=self.ysmay.sheet_data, being=self.shepherd
        )
        self.assertEqual(standing.favor, 10 + (10 + 9) + 10)

        # A result staff wrote no award for ends nothing and pays nothing.
        deeds = LegendEntry.objects.count()
        told = hold("ceremony/rite The Walk of Ash", botch)
        self.assertNotIn("The rite concludes", told)
        self.assertEqual(self._open().worship_rite, self.walk_of_ash)
        self.assertEqual(LegendEntry.objects.count(), deeds)
        standing.refresh_from_db()
        self.assertEqual(standing.favor, 39)

    def test_a_rite_left_open_is_closed_after_a_day_or_when_its_scene_ends(self) -> None:
        self.telnet(self.ysmay, "ceremony/blessing")
        abandon_stale_ceremonies()
        rite = Ceremony.objects.get()
        self.assertEqual(rite.status, CeremonyStatus.OPEN)
        rite.opened_at = timezone.now() - timedelta(days=2)
        rite.save(update_fields=["opened_at"])
        abandon_stale_ceremonies()
        self.assertIn("No ceremony is underway here.", self.telnet(self.ysmay, "ceremony"))
        self.assertEqual(Ceremony.objects.get().status, CeremonyStatus.ABANDONED)

        self.telnet(self.ysmay, "ceremony/blessing")
        rite = self._open()
        rite.scene = SceneFactory()
        rite.save(update_fields=["scene"])
        rite.scene.finish_scene()
        abandon_stale_ceremonies()
        shown = self.telnet(self.ysmay, "ceremony")
        self.assertIn("No ceremony is underway here.", shown)  # nor one whose scene is over


class AnsweringAConversion(JourneyCase):
    """Ysmay opens a conversion rite for Hobb, who answers it from his own inbox; Marrow
    is nobody's convert. A conversion of her own needs no answer."""

    def setUp(self) -> None:
        super().setUp()
        self.chapel = self.make_room("The Chapel")
        RoomProfileFactory(objectdb=self.chapel)
        self.ysmay = self.make_player("Ysmay", room=self.chapel)
        self.hobb = self.make_player("Hobb", room=self.chapel)
        self.marrow = self.make_player("Marrow", room=self.chapel)
        self.shepherd = WorshippedBeingFactory(name="The Shepherd")
        self.tide = WorshippedBeingFactory(name="The Tide")
        worships(self.ysmay, self.shepherd)
        CeremonyTypeFactory(key=CeremonyTypeKey.CONVERSION, name="Conversion")

    def _offer(self) -> WorshipConversionOffer:
        return WorshipConversionOffer.objects.get()

    def _open_for_hobb(self) -> WorshipConversionOffer:
        self.assertIn(
            "You open a conversion in the name of The Shepherd.",
            self.telnet(self.ysmay, "ceremony/conversion Hobb"),
        )
        offer = self._offer()
        self.assertEqual(offer.status, ConversionOfferStatus.PENDING)
        return offer

    def test_a_conversion_has_exactly_one_convert(self) -> None:
        self.assertIn(
            "A conversion rite has exactly one convert.",
            self.telnet(self.ysmay, "ceremony/conversion"),
        )
        self.assertIn(
            "A conversion rite has exactly one convert.",
            self.telnet(self.ysmay, "ceremony/conversion Hobb,Marrow"),
        )
        self.assertFalse(Ceremony.objects.exists())

    def test_the_convert_accepts_and_the_rite_converts_him(self) -> None:
        self.assertIn(
            "No conversion rite is waiting on your answer.",
            self.telnet(self.hobb, "accept conversion"),
        )
        offer = self._open_for_hobb()
        listing = self.telnet(self.hobb, "accept conversion")
        self.assertIn("Pending conversion offers:", listing)
        self.assertIn(f"  [{offer.pk}] Hobb, called to The Shepherd at The Chapel", listing)
        self.assertIn(f"[{offer.pk}]", self.telnet(self.hobb, "accept conversion"))
        self.assertIn(
            "No conversion rite is waiting on your answer.",
            self.telnet(self.marrow, "accept conversion"),
        )
        self.assertIn(
            "That is not an offer number.", self.telnet(self.hobb, "accept conversion banquet")
        )
        self.assertIn(
            "Usage: decline conversion <id>", self.telnet(self.hobb, "decline conversion")
        )
        self.assertIn(
            "That is not an offer number.", self.telnet(self.hobb, "decline conversion soon")
        )
        self.assertIn(
            "Which offer? Give its number.",
            self.telnet(self.hobb, "accept conversion 999999"),
        )
        self.assertIn(
            "That isn't your character to answer for.",
            self.telnet(self.marrow, f"accept conversion {offer.pk}"),
        )
        self.assertEqual(self._offer().status, ConversionOfferStatus.PENDING)

        self.assertIn(
            "You accept the offered conversion.",
            self.telnet(self.hobb, f"accept conversion {offer.pk}"),
        )
        offer = self._offer()
        self.assertEqual(offer.status, ConversionOfferStatus.ACCEPTED)
        self.assertTrue(offer.is_sincere)
        self.assertIn(
            "That offer has already been answered.",
            self.telnet(self.hobb, f"accept conversion {offer.pk}"),
        )
        self.assertIn(
            "No conversion rite is waiting on your answer.",
            self.telnet(self.hobb, "accept conversion"),
        )
        # Hobb's worship is repointed only when the rite concludes.
        self.assertFalse(WorshipDeclaration.objects.filter(character_sheet=self.hobb.sheet_data))
        self.assertIn(
            "The rite concludes. Its honors are spoken and recorded.",
            self.telnet(self.ysmay, "ceremony/finish"),
        )
        declaration = WorshipDeclaration.objects.get(character_sheet=self.hobb.sheet_data)
        self.assertEqual(declaration.public_being_id, self.shepherd.pk)
        self.assertTrue(
            LegendEntry.objects.filter(
                persona=self.hobb.sheet_data.primary_persona,
                title="Converted to The Shepherd",
            ).exists()
        )

    def test_the_convert_declines_and_a_closed_rite_takes_no_answer(self) -> None:
        offer = self._open_for_hobb()
        self.assertIn(
            "You decline the offered conversion.",
            self.telnet(self.hobb, f"decline conversion {offer.pk}"),
        )
        self.assertEqual(self._offer().status, ConversionOfferStatus.DECLINED)
        self.assertIsNone(self._offer().is_sincere)
        self.assertIn(
            "That offer has already been answered.",
            self.telnet(self.hobb, f"accept conversion {offer.pk}"),
        )
        self.assertIn(
            "The rite concludes. Its honors are spoken and recorded.",
            self.telnet(self.ysmay, "ceremony/finish"),
        )
        self.assertFalse(WorshipDeclaration.objects.filter(character_sheet=self.hobb.sheet_data))
        self.assertFalse(LegendEntry.objects.filter(persona=self.hobb.sheet_data.primary_persona))

        # A second rite, abandoned before he answers: the inbox no longer lists it.
        self.telnet(self.ysmay, "ceremony/conversion Hobb")
        pending = WorshipConversionOffer.objects.get(status=ConversionOfferStatus.PENDING)
        self.assertIn(f"[{pending.pk}]", self.telnet(self.hobb, "accept conversion"))
        self.assertIn("The rite is left unfinished.", self.telnet(self.ysmay, "ceremony/abandon"))
        self.assertIn(
            "That conversion rite has already closed.",
            self.telnet(self.hobb, f"accept conversion {pending.pk}"),
        )
        self.assertIn(
            "No conversion rite is waiting on your answer.",
            self.telnet(self.hobb, "accept conversion"),
        )

    def test_her_own_conversion_needs_no_answer(self) -> None:
        self.assertIn(
            "You open a conversion in the name of The Tide.",
            self.telnet(self.ysmay, "ceremony/conversion Ysmay=The Tide"),
        )
        self.assertFalse(WorshipConversionOffer.objects.exists())
        self.assertIn(
            "No conversion rite is waiting on your answer.",
            self.telnet(self.ysmay, "accept conversion"),
        )
        self.assertIn(
            "The rite concludes. Its honors are spoken and recorded.",
            self.telnet(self.ysmay, "ceremony/finish"),
        )
        declaration = WorshipDeclaration.objects.get(character_sheet=self.ysmay.sheet_data)
        self.assertEqual(declaration.public_being_id, self.tide.pk)
        self.assertTrue(declaration.public_is_sincere)  # unless she says otherwise


class _TheChapel(JourneyCase):
    """Ysmay, who worships the Shepherd, officiates; Hobb and Marrow stand before her."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        chapel = cls.make_room("The Chapel")
        RoomProfileFactory(objectdb=chapel)
        built = {
            "chapel": chapel,
            "ysmay": cls.make_player("Ysmay", room=chapel),
            "hobb": cls.make_player("Hobb", room=chapel),
            "marrow": cls.make_player("Marrow", room=chapel),
            "shepherd": WorshippedBeingFactory(name="The Shepherd"),
            "tide": WorshippedBeingFactory(name="The Tide"),
        }
        worships(built["ysmay"], built["shepherd"])
        for key, name in (
            (CeremonyTypeKey.WEDDING, "Wedding"),
            (CeremonyTypeKey.CORONATION, "Coronation"),
            (CeremonyTypeKey.SEANCE, "Seance"),
            (CeremonyTypeKey.CONVERSION, "Conversion"),
        ):
            CeremonyTypeFactory(key=key, name=name)
        cls.built = {name: (type(row), row.pk) for name, row in built.items()}
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        for name, (model, pk) in self.built.items():
            setattr(self, name, model.objects.get(pk=pk))

    def finish(self) -> str:
        return self.telnet(self.ysmay, "ceremony/finish")


class AWeddingInTheChapel(_TheChapel):
    """A wedding needs no betrothal, and both spouses must consent to it (#2358, #4232)."""

    def _law_of_marriage(self) -> UnionKind:
        return UnionKindFactory(name="Marriage")

    def _open(self, honorees: str = "Hobb,Marrow") -> None:
        self.assertIn(
            "You open a wedding in the name of The Shepherd.",
            self.telnet(self.ysmay, f"ceremony/wedding {honorees}"),
        )

    def _offer_to(self, character) -> WeddingConsentOffer:
        return WeddingConsentOffer.objects.get(
            ceremony_honoree__honoree_sheet=character.sheet_data, status=SeanceOfferStatus.PENDING
        )

    def _consent(self, *spouses) -> None:
        for spouse in spouses:
            offer = self._offer_to(spouse)
            self.assertIn(f"[{offer.pk}]", self.telnet(spouse, "accept wedding"))
            self.assertIn(
                "You accept the wedding.", self.telnet(spouse, f"accept wedding {offer.pk}")
            )

    @staticmethod
    def _unions(*spouses) -> list[Union]:
        found = Union.objects.all()
        for spouse in spouses:
            found = found.filter(members__sheet=spouse.sheet_data)
        return list(found)

    def test_two_commoners_are_married_once_both_consent(self) -> None:
        kind = self._law_of_marriage()
        self.assertFalse(Kinsperson.objects.exists())  # the rite gives each a place in a family
        self._open()
        asked = WeddingConsentOffer.objects.order_by("pk")
        self.assertEqual([offer.status for offer in asked], [SeanceOfferStatus.PENDING] * 2)
        self._consent(self.hobb)
        self.assertIn("Not every spouse has consented", self.finish())
        self.assertEqual(Union.objects.count(), 0)
        self._consent(self.marrow)

        self.assertIn("The rite concludes", self.finish())  # both consent

        (union,) = self._unions(self.hobb, self.marrow)
        self.assertEqual(union.kind, kind)
        self.assertIsNotNone(union.started_at)
        self.assertIsNone(union.ended_at)
        self.assertTrue(union.is_public_record)
        # No betrothal, so no pact between houses; and neither takes the other's family.
        self.assertFalse(MarriagePact.objects.exists())
        spouses = Kinsperson.objects.filter(
            sheet__in=[self.hobb.sheet_data, self.marrow.sheet_data]
        )
        self.assertEqual([spouse.family for spouse in spouses], [None, None])

        # Wed again, they are still married once.
        self._open()
        self._consent(self.hobb, self.marrow)
        self.assertIn("The rite concludes", self.finish())  # a second rite
        self.assertEqual(self._unions(self.hobb, self.marrow), [union])

    def test_one_who_declines_ends_the_rite(self) -> None:
        self._law_of_marriage()
        self._open()
        offer = self._offer_to(self.hobb)
        self.assertIn(
            "That isn't your character to answer for.",
            self.telnet(self.marrow, f"accept wedding {offer.pk}"),
        )

        self.assertIn(
            "You decline the wedding.", self.telnet(self.hobb, f"decline wedding {offer.pk}")
        )

        self.assertEqual(Ceremony.objects.get().status, CeremonyStatus.ABANDONED)
        self.assertIn("No ceremony is underway here.", self.finish())
        with self.assertRaises(CeremonyError):  # however it is reached
            finish_ceremony(ceremony=Ceremony.objects.get())
        self.assertEqual(Union.objects.count(), 0)

    def test_a_betrothed_pair_wed_and_their_houses_pact_begins(self) -> None:
        self._law_of_marriage()
        solemn, vow = FamilyFactory(name="Solemn"), FamilyFactory(name="Vow")
        senior = OrganizationFactory(name="House Solemn", family=solemn)
        junior = OrganizationFactory(name="House Vow", family=vow)
        OrganizationMembershipFactory(
            organization=senior, persona=self.ysmay.sheet_data.primary_persona, rank=1
        )
        propose_betrothal(
            proposer=self.ysmay.sheet_data.primary_persona,
            kinsperson_a=KinspersonFactory(family=solemn, sheet=self.hobb.sheet_data),
            kinsperson_b=KinspersonFactory(family=vow, sheet=self.marrow.sheet_data),
            senior_house=senior,
            junior_house=junior,
        )
        self._open()
        self.assertEqual(Union.objects.count(), 0)
        self._consent(self.hobb, self.marrow)

        self.assertIn("The rite concludes", self.finish())

        (union,) = self._unions(self.hobb, self.marrow)
        self.assertTrue(MarriagePact.objects.filter(union=union).exists())

    def test_who_cannot_be_wed(self) -> None:
        self._open()
        self._consent(self.hobb, self.marrow)
        self.assertIn("No law of marriage exists to wed under.", self.finish())
        self.telnet(self.ysmay, "ceremony/abandon")

        self._law_of_marriage()
        wat = self.make_player("Wat", room=self.chapel)
        self._open("Hobb,Marrow,Wat")
        self._consent(self.hobb, self.marrow, wat)
        self.assertIn("A marriage is between two people.", self.finish())
        self.telnet(self.ysmay, "ceremony/abandon")

        hobbs_node = Kinsperson.objects.get(sheet=self.hobb.sheet_data)
        first = record_marriage([hobbs_node, KinspersonFactory(name="First Spouse")])
        self._open()
        self._consent(self.hobb, self.marrow)
        self.assertIn("is already married; that marriage must end first.", self.finish())
        self.assertEqual(list(Union.objects.all()), [first])


class CrowningATitle(_TheChapel):
    """A coronation solemnizes a title its holder already has, once for each title (#2358)."""

    def setUp(self) -> None:
        super().setUp()
        self.family = FamilyFactory(name="Crownward")
        self.house = OrganizationFactory(name="House Crownward", family=self.family)
        self.holder = KinspersonFactory(family=self.family, sheet=self.hobb.sheet_data)
        self.duchy = self.title("Duchy of Crownward", "duchy")

    def title(self, name: str, tier: str) -> Title:
        return Title.objects.create(
            name=name,
            tier=tier,
            realm=self.house.society.realm,
            house=self.house,
            holder=self.holder,
        )

    def test_the_holder_is_crowned_once_for_each_title(self) -> None:
        self.assertIn(
            "Marrow does not hold Duchy of Crownward",
            self.telnet(self.ysmay, "ceremony/coronation Marrow=Duchy of Crownward"),
        )
        self.assertIn(
            "A coronation honors exactly one sovereign.",
            self.telnet(self.ysmay, "ceremony/coronation Hobb,Marrow=Duchy of Crownward"),
        )
        untitled = self.web(
            self.ysmay,
            "ceremony_open",
            type_key=CeremonyTypeKey.CORONATION,
            honorees=[self.hobb.sheet_data.primary_persona],
        ).detail
        self.assertEqual(untitled.message, "A coronation must name the title being solemnized.")
        self.assertFalse(Ceremony.objects.exists())

        self.assertIn(
            "You open a coronation in the name of The Shepherd.",
            self.telnet(self.ysmay, "ceremony/coronation Hobb=Duchy of Crownward"),
        )
        self.assertEqual(Ceremony.objects.get().title, self.duchy)
        self.assertIn("The rite concludes", self.finish())
        record = Coronation.objects.get()
        self.assertEqual((record.honoree_sheet, record.title), (self.hobb.sheet_data, self.duchy))
        self.assertGreater(record.ceremony.honorees.get().prestige_awarded, 0)

        self.assertIn(
            "Hobb has already been crowned for Duchy of Crownward.",
            self.telnet(self.ysmay, "ceremony/coronation Hobb=Duchy of Crownward"),
        )
        empire = self.title("Empire of Everything", "empire")
        self.assertIn(
            "You open a coronation",
            self.telnet(self.ysmay, "ceremony/coronation Hobb=Empire of Everything"),
        )
        self.assertEqual(Ceremony.objects.get(status=CeremonyStatus.OPEN).title, empire)

    def test_staff_may_crown_one_who_does_not_hold_it(self) -> None:
        staff(self, self.ysmay)
        self.assertIn(
            "You open a coronation",
            self.telnet(self.ysmay, "ceremony/coronation Marrow=Duchy of Crownward"),
        )
        self.assertEqual(Ceremony.objects.get().title, self.duchy)


class CallingTheDead(_TheChapel):
    """A seance calls the dead, who may answer though their player retired them (#2393)."""

    def setUp(self) -> None:
        super().setUp()
        self.crypt = self.make_room("The Crypt")
        self.wat = self.make_player("Wat", room=self.crypt)
        CharacterVitalsFactory(
            character_sheet=self.wat.sheet_data, life_state=CharacterLifeState.DEAD
        )

    def call(self, *dead) -> ActionResult:
        return self.web(
            self.ysmay,
            "ceremony_open",
            type_key=CeremonyTypeKey.SEANCE,
            honorees=[character.sheet_data.primary_persona for character in dead],
        ).detail

    def test_only_the_dead_are_called(self) -> None:
        self.assertEqual(self.call().message, "A seance needs at least one dead soul to call.")
        self.assertEqual(
            self.call(self.hobb).message,
            "Hobb is still alive, so you can't hold a rite of passing for them.",
        )
        self.assertFalse(Ceremony.objects.exists())

    def test_a_retired_soul_answers_and_stands_in_the_chapel(self) -> None:
        retire_character(self.wat.sheet_data)
        called = self.call(self.wat)
        self.assertTrue(called.success, called.message)
        listing = self.telnet(self.wat, "accept seance")
        offer = SeanceManifestationOffer.objects.get()
        self.assertIn(f"[{offer.pk}] Wat, called at The Chapel", listing)
        self.assertIn(
            "That isn't your character to answer for.",
            self.telnet(self.hobb, f"accept seance {offer.pk}"),
        )
        self.assertEqual(self.wat.location, self.crypt)

        self.assertIn(
            "You answer the seance's call.", self.telnet(self.wat, f"accept seance {offer.pk}")
        )

        self.assertEqual(self.wat.location, self.chapel)
        offer.refresh_from_db()
        self.assertIsNotNone(offer.responded_at)
        self.assertIn(
            "That offer has already been answered.",
            self.telnet(self.wat, f"accept seance {offer.pk}"),
        )

        self.assertLetGoWhenItEnds("abandon")
        self.assertEqual(Ceremony.objects.get().status, CeremonyStatus.ABANDONED)

    def test_finishing_the_seance_lets_the_retired_soul_go(self) -> None:
        retire_character(self.wat.sheet_data)
        self.call(self.wat)
        offer = SeanceManifestationOffer.objects.get()
        self.telnet(self.wat, f"accept seance {offer.pk}")
        self.assertLetGoWhenItEnds("finish")
        self.assertEqual(Ceremony.objects.get().status, CeremonyStatus.COMPLETED)

    def assertLetGoWhenItEnds(self, ending: str) -> None:  # noqa: N802 - unittest style
        """When the rite ends, the player of the retired Wat stops playing him."""
        account = self.account_of(self.wat)
        session = self.connect_session(account)
        with (
            patch.object(self.wat.sessions, "all", return_value=[session]),
            patch.object(type(account), "unpuppet_object") as let_go,
        ):
            self.telnet(self.ysmay, f"ceremony/{ending}")
        self.assertEqual([call.args for call in let_go.call_args_list], [(session,)])

    def test_one_who_declines_stays_where_they_lie(self) -> None:
        self.call(self.wat)
        offer = SeanceManifestationOffer.objects.get()
        self.assertIn(
            "You decline the seance's call.", self.telnet(self.wat, f"decline seance {offer.pk}")
        )
        self.assertEqual(self.wat.location, self.crypt)
        offer.refresh_from_db()
        self.assertEqual(offer.status, SeanceOfferStatus.DECLINED)


class TurningFromAnOldFaith(_TheChapel):
    """A conversion changes only the public faith, and holds what the convert meant (#2361)."""

    def test_lip_service_is_the_converts_own_choice_and_the_old_faith_leaves_its_marks(
        self,
    ) -> None:
        hollow = WorshippedBeingFactory(name="The Hollow Flame")
        secret = SecretFactory(subject_sheet=self.hobb.sheet_data)
        WorshipDeclarationFactory(
            character_sheet=self.hobb.sheet_data,
            public_being=self.tide,
            secret_being=hollow,
            secret=secret,
        )
        standing = DevotionStanding.objects.create(
            character_sheet=self.hobb.sheet_data, being=self.tide, favor=50, lifetime_favor=50
        )
        self.telnet(self.ysmay, "ceremony/conversion Hobb")
        offer = WorshipConversionOffer.objects.get()
        inbox = "/api/ceremonies/conversion-offers/"
        his = self.api(self.account_of(self.hobb))
        (row,) = his.get(inbox).json()
        self.assertEqual((row["id"], row["presented_being_name"]), (offer.pk, "The Shepherd"))

        answered = his.post(f"{inbox}{offer.pk}/accept/", {"sincere": False}, format="json")

        self.assertEqual(answered.status_code, 200, answered.content)
        self.assertIn("The rite concludes", self.finish())
        faith = WorshipDeclaration.objects.get(character_sheet=self.hobb.sheet_data)
        self.assertEqual(faith.public_being, self.shepherd)
        self.assertFalse(faith.public_is_sincere)
        self.assertEqual((faith.secret_being, faith.secret), (hollow, secret))
        kept = DevotionStanding.objects.filter(pk=standing.pk).values_list(
            "favor", "lifetime_favor"
        )
        self.assertEqual(list(kept), [(50, 50)])

    def test_an_offer_nobody_answers_changes_nothing(self) -> None:
        worships(self.hobb, self.tide)
        self.telnet(self.ysmay, "ceremony/conversion Hobb")

        self.assertIn("The rite concludes", self.finish())

        faith = WorshipDeclaration.objects.get(character_sheet=self.hobb.sheet_data)
        self.assertEqual(faith.public_being, self.tide)
        self.assertEqual(Ceremony.objects.get().honorees.get().prestige_awarded, 0)

    def test_a_web_convert_is_taken_at_their_word_or_declines(self) -> None:
        inbox = "/api/ceremonies/conversion-offers/"
        his = self.api(self.account_of(self.hobb))
        worships(self.hobb, self.tide)
        self.telnet(self.ysmay, "ceremony/conversion Hobb")
        first = WorshipConversionOffer.objects.get()
        self.assertEqual(his.post(f"{inbox}{first.pk}/decline/").status_code, 200)
        self.assertEqual(his.get(inbox).json(), [])
        self.finish()
        faith = WorshipDeclaration.objects.get(character_sheet=self.hobb.sheet_data)
        self.assertEqual(faith.public_being, self.tide)
        self.assertEqual(Ceremony.objects.get().honorees.get().prestige_awarded, 0)

        self.telnet(self.ysmay, "ceremony/conversion Hobb")
        second = WorshipConversionOffer.objects.get(status=ConversionOfferStatus.PENDING)
        self.assertEqual(his.post(f"{inbox}{second.pk}/accept/").status_code, 200)
        self.finish()

        faith.refresh_from_db()
        self.assertEqual(faith.public_being, self.shepherd)
        self.assertTrue(faith.public_is_sincere)

    def test_her_own_rite_records_what_she_says_she_meant(self) -> None:
        self.telnet(self.ysmay, "ceremony/conversion Ysmay=The Tide")

        done = self.web(self.ysmay, "ceremony_finish", sincere=False).detail

        self.assertTrue(done.success, done.message)
        faith = WorshipDeclaration.objects.get(character_sheet=self.ysmay.sheet_data)
        self.assertEqual(faith.public_being, self.tide)
        self.assertFalse(faith.public_is_sincere)

        # She goes back, and this time says that she means it.
        self.telnet(self.ysmay, "ceremony/conversion Ysmay=The Shepherd")
        self.web(self.ysmay, "ceremony_finish", sincere=True)
        faith.refresh_from_db()
        self.assertEqual(faith.public_being, self.shepherd)
        self.assertTrue(faith.public_is_sincere)


class PrayingAndTheVision(JourneyCase):
    """Ysmay prays at the Shepherd's shrine and Hobb from the gallery; Marrow, staff,
    answers Hobb with a vision."""

    def setUp(self) -> None:
        super().setUp()
        self.chapel = self.make_room("The Chapel")
        chapel_profile = RoomProfileFactory(objectdb=self.chapel)
        self.gallery = self.make_room("The Gallery")
        RoomProfileFactory(objectdb=self.gallery)
        self.ysmay = self.make_player("Ysmay", room=self.chapel)
        self.hobb = self.make_player("Hobb", room=self.gallery)
        self.marrow = self.make_player("Marrow", room=self.gallery)
        staff(self, self.marrow)
        self.shepherd = WorshippedBeingFactory(name="The Shepherd", resonance_pool=0)
        ShrineDetailsFactory(feature_instance__room_profile=chapel_profile, being=self.shepherd)

    def test_prayers_at_the_shrine_and_away_from_it(self) -> None:
        usage = "pray [ap=<number>] <being>=<text>"
        self.assertIn(usage, self.telnet(self.ysmay, "pray"))
        self.assertIn(usage, self.telnet(self.ysmay, "pray The Shepherd"))
        self.assertIn(usage, self.telnet(self.ysmay, "pray The Shepherd="))
        self.assertIn("'The Void' not found.", self.telnet(self.ysmay, "pray The Void=hear me"))
        self.assertFalse(Prayer.objects.exists())

        # Time given at the shrine earns favor: 15 AP at 5 AP a favor is 3.
        told = self.telnet(self.ysmay, "pray ap=15 The Shepherd=keep us whole")
        self.assertIn("You pray to The Shepherd.", told)
        self.assertIn("You spend 15 AP in prayer: +3 favor with The Shepherd.", told)
        prayer = Prayer.objects.get()
        self.assertEqual(prayer.text, "keep us whole")
        self.assertEqual(prayer.room_profile_id, self.chapel.pk)
        self.assertEqual((prayer.ap_spent, prayer.devotion_granted), (15, 3))

        # The weekly limit refuses what would pass it, and nothing is spent or logged.
        told = self.telnet(self.ysmay, "pray ap=20 The Shepherd=and keep us still")
        self.assertIn(
            "You can spend 15 more action points praying to The Shepherd this week.", told
        )
        self.assertEqual(Prayer.objects.filter(character_sheet=self.ysmay.sheet_data).count(), 1)

        # A prayer with no AP is still heard, and earns nothing.
        told = self.telnet(self.ysmay, "pray The Shepherd=amen")
        self.assertIn("You pray to The Shepherd.", told)
        self.assertNotIn("favor", told)
        self.assertIn(
            "That prayer is too long.",
            self.telnet(self.ysmay, "pray The Shepherd=" + "o" * 2001),
        )

        # Away from any holy site a prayer is heard, spends nothing and pays nothing.
        told = self.telnet(self.hobb, "pray ap=10 The Shepherd=a word from the gallery")
        self.assertIn("You pray to The Shepherd.", told)
        self.assertNotIn("favor", told)
        hobbs = Prayer.objects.get(character_sheet=self.hobb.sheet_data)
        self.assertEqual((hobbs.ap_spent, hobbs.devotion_granted), (0, 0))

    def test_staff_answer_a_prayer_with_a_vision(self) -> None:
        self.telnet(self.hobb, "pray The Shepherd=show me the road")
        hobbs_prayer = Prayer.objects.get(character_sheet=self.hobb.sheet_data)
        self.telnet(self.ysmay, "pray The Shepherd=keep us whole")
        ysmays_prayer = Prayer.objects.get(character_sheet=self.ysmay.sheet_data)

        self.assertIn(
            "Command 'vision Hobb from The Shepherd=A door opens.' is not available.",
            self.telnet(self.ysmay, "vision Hobb from The Shepherd=A door opens."),
        )
        usage = "vision[/reveal] [prayer=<number>] <recipient> from <being>=<body>"
        self.assertIn(usage, self.telnet(self.marrow, "vision"))
        self.assertIn(usage, self.telnet(self.marrow, "vision Hobb=A door opens."))
        self.assertIn(
            "'prayer' must be a whole number of 1 or more.",
            self.telnet(self.marrow, "vision prayer=soon Hobb from The Shepherd=A door opens."),
        )
        self.assertIn(
            "'Nobody' not found.",
            self.telnet(self.marrow, "vision Nobody from The Shepherd=A door opens."),
        )
        self.assertIn(
            "'The Void' not found.",
            self.telnet(self.marrow, "vision Hobb from The Void=A door opens."),
        )
        self.assertIn(usage, self.telnet(self.marrow, "vision Hobb from The Shepherd="))
        self.assertIn(
            "That being's pool cannot pay for a vision.",
            self.telnet(self.marrow, "vision Hobb from The Shepherd=A door opens."),
        )
        self.assertFalse(Vision.objects.exists())

        self.shepherd.resonance_pool = 100
        self.shepherd.save(update_fields=["resonance_pool"])
        self.assertIn(
            "A vision from The Shepherd reaches Hobb.",
            self.telnet(self.marrow, "vision Hobb from The Shepherd=A door opens."),
        )
        vision = Vision.objects.get()
        self.assertEqual(vision.recipient_id, self.hobb.sheet_data.pk)
        self.assertEqual(vision.body, "A door opens.")
        self.assertFalse(vision.reveal_source)
        self.assertEqual(vision.message.body, "A door opens.")
        self.assertEqual(vision.message.category, "visions")
        self.assertEqual(pool_of(self.shepherd), 90)

        self.assertIn(
            "A vision from The Shepherd reaches Hobb.",
            self.telnet(self.marrow, "vision/reveal Hobb from The Shepherd=The road bends."),
        )
        revealed = Vision.objects.get(body="The road bends.")
        self.assertTrue(revealed.reveal_source)
        self.assertEqual(
            revealed.message.body,
            "The road bends.\n\nYou know whose vision this is: The Shepherd.",
        )

        self.assertIn(
            "That prayer was not this character's.",
            self.telnet(
                self.marrow, f"vision prayer={ysmays_prayer.pk} Hobb from The Shepherd=Not yours."
            ),
        )
        self.assertIn(
            "No prayer with id 999999.",
            self.telnet(self.marrow, "vision prayer=999999 Hobb from The Shepherd=Nobody's."),
        )
        self.assertIn(
            "A vision from The Shepherd reaches Hobb.",
            self.telnet(
                self.marrow,
                f"vision prayer={hobbs_prayer.pk} Hobb from The Shepherd=The road is east.",
            ),
        )
        self.assertEqual(Vision.objects.get(body="The road is east.").prayer_id, hobbs_prayer.pk)
        self.assertEqual(pool_of(self.shepherd), 70)


class AskingTheSphinx(JourneyCase):
    """Ysmay asks the Sphinx of Black Quartz whether a vow would take on her."""

    def setUp(self) -> None:
        super().setUp()
        self.academy = self.make_room("The Shroudwatch Academy")
        self.ysmay = self.make_player("Ysmay", room=self.academy)
        self.sheet = self.ysmay.sheet_data

    def test_the_sphinx_judges_three_vows(self) -> None:
        self.assertIn("sphinx <vow>", self.telnet(self.ysmay, "sphinx"))
        self.assertIn(
            "'Nonexistent Vow' not found.",
            self.telnet(self.ysmay, "sphinx Nonexistent Vow"),
        )

        # Every demand answered: the vow takes.
        sundering = CovenantRoleFactory(name="Sundering Vow")
        CovenantRoleTechniqueSpecialtyFactory(
            covenant_role=sundering, function=TechniqueFunction.WEAKEN
        )
        blow = TechniqueFactory(name="Sundering Blow")
        TechniqueFunctionTagFactory(technique=blow, function=TechniqueFunction.WEAKEN)
        CharacterTechniqueFactory(character=self.sheet, technique=blow)
        told = self.telnet(self.ysmay, "sphinx sundering vow")
        self.assertIn("Sphinx of Black Quartz, judge my vow: Sundering Vow.", told)
        self.assertIn("The vow will take.", told)
        self.assertIn("Answered by: Sundering Blow.", told)

        # One demand of two answered: dormant in places.
        half = CovenantRoleFactory(name="Half Answered Vow")
        CovenantRoleTechniqueSpecialtyFactory(covenant_role=half, function=TechniqueFunction.WEAKEN)
        CovenantRoleTechniqueSpecialtyFactory(covenant_role=half, function=TechniqueFunction.CHARM)
        told = self.telnet(self.ysmay, "sphinx Half Answered Vow")
        self.assertIn("The vow would lie dormant in places:", told)
        self.assertIn("unanswered.", told)
        self.assertNotIn("Seek:", told)

        # Nothing answered, and a technique of a gift she holds would: the Sphinx names it.
        unready = CovenantRoleFactory(name="Unready Vow")
        CovenantRoleTechniqueSpecialtyFactory(
            covenant_role=unready, function=TechniqueFunction.BARRIER
        )
        ward = TechniqueFactory(name="Ward of Black Quartz")
        TechniqueFunctionTagFactory(technique=ward, function=TechniqueFunction.BARRIER)
        CharacterGiftFactory(character=self.sheet, gift=ward.gift)
        told = self.telnet(self.ysmay, "sphinx Unready Vow")
        self.assertIn("The vow will not take. Yet.", told)
        self.assertIn("unanswered.", told)
        self.assertIn("Seek:", told)
        self.assertIn("Ward of Black Quartz", told)


class CallingOnTheGodsInDanger(JourneyCase):
    """Hobb lies at the knees of the field; Ysmay, who keeps the Shepherd, prays for him and
    then for herself. The roll is forced each way; what each player is told and what the
    rows hold are read back (#4349)."""

    def setUp(self) -> None:
        super().setUp()
        self.field = self.make_room("The Field")
        RoomProfileFactory(objectdb=self.field)
        self.ysmay = self.make_player("Ysmay", room=self.field)
        self.hobb = self.make_player("Hobb", room=self.field)
        CharacterVitalsFactory(character_sheet=self.ysmay.sheet_data, health=100, max_health=100)
        CharacterVitalsFactory(character_sheet=self.hobb.sheet_data, health=5, max_health=100)
        self.shepherd = WorshippedBeingFactory(name="The Shepherd", resonance_pool=500)
        self.outcomes = {
            name: ensure_canonical_check_outcome(name)
            for name in ("Critical Failure", "Failure", "Partial Success", "Success")
        }
        config = DevotionConfigFactory(invocation_check_type=CheckTypeFactory(name="Invocation"))
        for kind, amount in (
            (FavorAwardKind.INTERVENTION_SPEND, 20),
            (FavorAwardKind.INTERVENTION_DEBT, 10),
            (FavorAwardKind.INTERVENTION_WAIT_HOURS, 72),
        ):
            FavorOutcomeAwardFactory(
                config=config, kind=kind, outcome_tier=self.outcomes["Success"], amount=amount
            )
        ConditionTemplateFactory(name="Divine Intervention Cooldown")
        Miracle.objects.create(
            name="A Hand Closes the Wound",
            being=self.shepherd,
            resonance_pool_cost=100,
            intervention_trigger=MiracleTrigger.NEAR_DEATH,
            favor_threshold=0,
            narrative_text="[PLACEHOLDER] A hand closes the wound.",
        )
        self.standing = DevotionStanding.objects.create(
            character_sheet=self.ysmay.sheet_data, being=self.shepherd, favor=75
        )

    def test_an_ally_prays_for_the_fallen_and_pays_the_price(self) -> None:
        with force_check_outcome(self.outcomes["Success"]):
            told = self.telnet(self.ysmay, "pray for Hobb to The Shepherd=Spare him.")

        self.assertIn("You pray to The Shepherd.", told)
        self.assertIn(
            "The Shepherd answered your prayer for Hobb (Success); favor spent 20; favor owed 5; "
            "it will not answer again for 36 hours.",
            told,
        )
        self.standing.refresh_from_db()
        self.assertEqual((self.standing.favor, self.standing.owed_favor), (55, 5))
        self.assertEqual(
            self.shepherd.miracle_performances.get().target_character, self.hobb.sheet_data
        )
        # The being now ignores her until the debt is paid: a second call rolls nothing.
        self.assertNotIn(
            "answered", self.telnet(self.ysmay, "pray for Hobb to The Shepherd=Again, please.")
        )

    @tag("regression")
    def test_a_lesser_answer_on_a_masked_ally_names_only_the_mask(self) -> None:
        """Regression for #5403. The line saying what landed named the one under the mask."""
        row = ConsequenceFactory(outcome_tier=self.outcomes["Partial Success"], label="Warmth")
        ConsequenceEffectFactory(
            consequence=row,
            condition_template=ConditionTemplateFactory(name="Warmed"),
            target="self",
        )
        self.shepherd.intervention_pool = ConsequencePoolFactory(name="The Answers")
        self.shepherd.save(update_fields=["intervention_pool"])
        ConsequencePoolEntryFactory(pool=self.shepherd.intervention_pool, consequence=row)
        create_mask(self.hobb.sheet_data, name="Stag")

        with force_check_outcome(self.outcomes["Partial Success"]):
            told = self.telnet(self.ysmay, "pray for Stag to The Shepherd=Spare them.")

        self.assertIn("Warmed", told)
        self.assertIn("Stag", told)
        self.assertNotIn("Hobb", told)

    @tag("regression")
    def test_a_miracle_on_a_masked_ally_is_posted_under_the_mask(self) -> None:
        """Regression for #5403. The miracle's line was posted under the real face."""
        scene = SceneFactory(room=self.field)
        create_mask(self.hobb.sheet_data, name="Stag")

        with force_check_outcome(self.outcomes["Success"]):
            self.telnet(self.ysmay, "pray for Stag to The Shepherd=Spare them.")

        feed = self.api(self.account_of(self.ysmay)).get(f"/api/interactions/?scene={scene.pk}")
        self.assertIn("A hand closes the wound.", str(feed.json()))
        self.assertNotIn("Hobb", str(feed.json()))

    def test_a_stranger_far_from_the_god_is_told_nothing_on_a_failure(self) -> None:
        with force_check_outcome(self.outcomes["Failure"]):
            told = self.telnet(self.ysmay, "pray for Hobb to The Shepherd=Spare him.")

        self.assertEqual(told.count("You pray to The Shepherd."), 1)
        self.assertNotIn("answered", told)
        self.standing.refresh_from_db()
        self.assertEqual((self.standing.favor, self.standing.owed_favor), (75, 0))

    def test_she_cannot_pray_for_someone_who_is_not_in_danger(self) -> None:
        told = self.telnet(self.hobb, "pray for Ysmay to The Shepherd=Spare her.")

        self.assertIn("You can pray for another only while they are here and in danger.", told)
        self.assertFalse(Prayer.objects.filter(character_sheet=self.hobb.sheet_data).exists())
