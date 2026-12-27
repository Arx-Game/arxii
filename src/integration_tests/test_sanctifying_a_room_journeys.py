"""Journeys for ``sanctum`` (#1497, #5350): a mage consecrates the room she owns, a helper weaves
into it, and they type every verb of the lifecycle through the real command handler.

Expected lines and rows come from the rules, not from a run: a verb typed in a room with no
Sanctum is refused with the shared "nothing here" reason; an input the line leaves out or gets
wrong is refused by the shared input line (``actions/inputs``); a weave is refused for the
slot kind it names, so each slot word is shown to reach its own kind (the personal slot is the
owner's, the covenant slot a covenant member's, the helper slot someone else's); a Sanctum at
level 1 holds one live thread.

Ysmay owns the Orchard Shrine and founds the Sanctum; Hobb is her helper. Both stand in it.
"""

from __future__ import annotations

from decimal import Decimal

from django.test import override_settings, tag
from django.utils import timezone

from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.checks.test_helpers import force_every_check_outcome
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.locations.constants import HolderType, LocationParentType
from world.locations.factories import LocationOwnershipFactory
from world.magic.constants import SanctumSlotKind, TargetKind
from world.magic.factories import ResonanceFactory, map_ritual_working_skill
from world.magic.models import (
    CharacterResonance,
    ResonanceTier,
    SanctumDetails,
    SanctumOwnerMode,
    SanctumPendingPayout,
    Thread,
)
from world.magic.models.sanctum import (
    SanctumDissolutionRecoveryAward,
    SanctumHomecomingGainAward,
    SanctumPurgingRetentionAward,
)
from world.magic.seeds_checks import ensure_magic_check_content
from world.magic.seeds_sanctum import ensure_sanctum_rituals
from world.magic.seeds_touchstone_content import ensure_touchstone_content
from world.magic.services.sanctum_lvm import sum_homecoming_value
from world.magic.tests.test_sanctum_rituals import _grant_sanctum_unlock
from world.room_features.constants import RoomFeatureServiceStrategy
from world.room_features.factories import RoomFeatureInstanceFactory, RoomFeatureKindFactory
from world.room_features.models import RoomFeatureInstance
from world.room_features.seeds import ensure_sanctum_kind
from world.traits.factories import CheckOutcomeFactory

NO_SANCTUM = "That cannot be done now. There is no Sanctum in this room."
NO_AMOUNT = "'amount' must be a whole number of 1 or more."
NO_OWNER_WORD = "'owner' must be one of: personal, covenant."
NO_SLOT_WORD = "'slot' must be one of: personal, covenant, helper."
NOT_THE_OWNER = "Only the Sanctum's owner can take the personal slot."
NOT_A_COVENANT_MEMBER = "Only active covenant members can weave into this Sanctum."
OWNER_AS_HELPER = "The Sanctum's owner cannot take a helper slot in their own Sanctum."
NO_SLOT_LEFT = "This Sanctum has no remaining weaving slots at its current level."
NOT_A_COVENANT_LEADER = "You must be an active covenant member to lead this Sanctification."


@override_settings(SEED_SAMPLE_CONTENT=True)
class SanctifyingARoom(JourneyCase):
    """Ysmay and Hobb in the Orchard Shrine, every ritual seeded and every roll a success."""

    def setUp(self) -> None:
        super().setUp()
        ensure_sanctum_kind()
        ensure_sanctum_rituals()
        map_ritual_working_skill()
        ensure_magic_check_content()
        success = CheckOutcomeFactory(name="SanctumJourney_Success", success_level=1)
        self.enterContext(force_every_check_outcome(success))
        SanctumHomecomingGainAward.objects.create(
            outcome_tier=success, gain_multiplier=Decimal("1.00")
        )
        SanctumPurgingRetentionAward.objects.create(
            outcome_tier=success, retention_modifier=Decimal("0.000")
        )
        SanctumDissolutionRecoveryAward.objects.create(
            outcome_tier=success, recovery_fraction=Decimal("0.50")
        )
        self.dusk = ResonanceFactory(name="Dusk")
        self.dawn = ResonanceFactory(name="Dawn")

        self.shrine = self.make_room("The Orchard Shrine")
        self.profile = RoomProfileFactory(objectdb=self.shrine)
        self.ysmay = self.make_player("Ysmay", room=self.shrine)
        self.hobb = self.make_player("Hobb", room=self.shrine)
        for who in (self.ysmay, self.hobb):
            _grant_sanctum_unlock(who.sheet_data)
        LocationOwnershipFactory(
            parent_type=LocationParentType.ROOM,
            area=None,
            room_profile=self.profile,
            holder_type=HolderType.PERSONA,
            holder_persona=self.ysmay.sheet_data.primary_persona,
            holder_organization=None,
        )
        CharacterResonance.objects.create(
            character_sheet=self.ysmay.sheet_data,
            resonance=self.dusk,
            balance=200,
            lifetime_earned=200,
        )
        self.carry_the_ritual_components()

    def carry_the_ritual_components(self) -> None:
        """A touchstone tied to Dusk, attuned to Ysmay, and the seeded reagents."""
        _, reagent_templates = ensure_touchstone_content()
        touchstone = ItemTemplateFactory(
            tied_resonance=self.dusk, resonance_tier=ResonanceTier.objects.get(tier_level=1)
        )
        for template, attuned in [
            (touchstone, True),
            *[(each, False) for each in reagent_templates],
        ]:
            obj = ObjectDBFactory(db_typeclass_path="typeclasses.objects.Object")
            obj.location = self.ysmay
            obj.save()
            ItemInstanceFactory(
                template=template,
                game_object=obj,
                attuned_to_character_sheet=self.ysmay.sheet_data if attuned else None,
            )

    def the_sanctum(self) -> SanctumDetails:
        return SanctumDetails.objects.get(founder_character_sheet=self.ysmay.sheet_data)

    def found_it(self) -> SanctumDetails:
        told = self.telnet(self.ysmay, "sanctum install Dusk owner=personal")
        self.assertIn("You sanctify the room.", told)
        return self.the_sanctum()

    def test_a_room_with_no_sanctum_refuses_each_verb_that_acts_on_one(self) -> None:
        hub = self.telnet(self.ysmay, "sanctum")
        self.assertIn("Sanctum actions", hub)
        self.assertIn("You have no standing Sanctums.", hub)
        self.assertNotIn("A Sanctum stands here.", hub)
        self.assertEqual(self.telnet(self.ysmay, "sanctum status"), hub)
        for line in (
            "sanctum dissolve",
            "sanctum absorb",
            "sanctum weave slot=helper",
            "sanctum homecoming amount=5",
            "sanctum purging Dawn amount=1",
        ):
            with self.subTest(line=line):
                self.assertIn(NO_SANCTUM, self.telnet(self.ysmay, line))

    @tag("regression")
    def test_a_room_whose_old_library_is_gone_can_be_sanctified(self) -> None:
        """Regression for #5988. A removed feature of another kind gives the room to the rite."""
        RoomFeatureInstanceFactory(
            room_profile=self.profile,
            feature_kind=RoomFeatureKindFactory(
                service_strategy=RoomFeatureServiceStrategy.LIBRARY
            ),
            dissolved_at=timezone.now(),
        )

        self.assertEqual(self.found_it().feature_instance.room_profile, self.profile)

    def test_an_install_line_that_leaves_out_or_misnames_a_word_is_refused(self) -> None:
        self.assertIn(
            "'Nowhere' not found.",
            self.telnet(self.ysmay, "sanctum install Nowhere owner=personal"),
        )
        self.assertIn(NO_OWNER_WORD, self.telnet(self.ysmay, "sanctum install Dusk"))
        self.assertIn(NO_OWNER_WORD, self.telnet(self.ysmay, "sanctum install Dusk owner=queen"))
        self.assertIn(NO_AMOUNT, self.telnet(self.ysmay, "sanctum homecoming"))
        self.assertFalse(SanctumDetails.objects.exists())

    def test_owner_covenant_is_read_as_the_covenant_rite_and_a_lone_owner_may_not_lead_it(
        self,
    ) -> None:
        told = self.telnet(self.ysmay, "sanctum install Dusk owner=covenant")

        self.assertIn(NOT_A_COVENANT_LEADER, told)
        self.assertFalse(SanctumDetails.objects.exists())

    def test_the_whole_life_of_a_sanctum(self) -> None:
        # Install: the room is consecrated to Dusk for her, and the hub names it.
        sanctum = self.found_it()
        self.assertEqual(sanctum.owner_mode, SanctumOwnerMode.PERSONAL)
        self.assertEqual(sanctum.resonance_type, self.dusk)
        self.assertTrue(RoomFeatureInstance.objects.filter(room_profile=self.profile).exists())
        hub = self.telnet(self.ysmay, "sanctum")
        self.assertIn("A Sanctum stands here.", hub)
        self.assertIn(f"#{sanctum.pk} - Dusk Sanctum", hub)

        # Weave: each slot word reaches its own slot kind, and each is refused for its own reason.
        self.assertIn(NO_SLOT_WORD, self.telnet(self.hobb, "sanctum weave"))
        self.assertIn(NO_SLOT_WORD, self.telnet(self.hobb, "sanctum weave slot=queen"))
        self.assertIn(NOT_THE_OWNER, self.telnet(self.hobb, "sanctum weave slot=personal"))
        self.assertIn(NOT_A_COVENANT_MEMBER, self.telnet(self.hobb, "sanctum weave slot=covenant"))
        self.assertIn(OWNER_AS_HELPER, self.telnet(self.ysmay, "sanctum weave slot=helper"))
        self.assertFalse(Thread.objects.filter(target_kind=TargetKind.SANCTUM).exists())

        self.assertIn(
            "You weave a thread into the Sanctum.",
            self.telnet(self.ysmay, "sanctum weave slot=personal"),
        )
        owner_thread = Thread.objects.get(target_kind=TargetKind.SANCTUM)
        self.assertEqual(
            (owner_thread.owner, owner_thread.slot_kind),
            (self.ysmay.sheet_data, SanctumSlotKind.PERSONAL_OWN),
        )
        # A level-1 Sanctum holds one live thread, so the helper's weave waits for the severing.
        self.assertIn(NO_SLOT_LEFT, self.telnet(self.hobb, "sanctum weave slot=helper"))

        # Sever: a thread is named by its name or its number, and only among her own here.
        owner_thread.name = "Orchard Vigil"
        owner_thread.save(update_fields=["name"])
        self.assertIn("'99999' not found.", self.telnet(self.ysmay, "sanctum sever 99999"))
        self.assertIn(
            f"'{owner_thread.pk}' not found.",
            self.telnet(self.hobb, f"sanctum sever {owner_thread.pk}"),
        )
        self.assertIn("sanctum sever <thread>", self.telnet(self.ysmay, "sanctum sever"))
        self.assertIn(
            "You sever the thread.", self.telnet(self.ysmay, "sanctum sever orchard vigil")
        )
        owner_thread.refresh_from_db()
        self.assertIsNotNone(owner_thread.retired_at)

        self.assertIn(
            "You weave a thread into the Sanctum.",
            self.telnet(self.hobb, "sanctum weave slot=helper"),
        )
        helper_thread = Thread.objects.get(
            target_kind=TargetKind.SANCTUM, owner=self.hobb.sheet_data, retired_at__isnull=True
        )
        self.assertEqual(helper_thread.slot_kind, SanctumSlotKind.HELPER)
        self.assertIn(
            "You sever the thread.", self.telnet(self.hobb, f"sanctum sever {helper_thread.pk}")
        )
        helper_thread.refresh_from_db()
        self.assertIsNotNone(helper_thread.retired_at)

        # Homecoming: 100 of her Dusk becomes Homecoming value, and the amount is what she typed.
        self.assertIn(
            "The Homecoming ritual is complete.",
            self.telnet(self.ysmay, "sanctum homecoming amount=100 narrative=I give it gladly"),
        )
        self.assertGreater(sum_homecoming_value(sanctum), 0)
        dusk = CharacterResonance.objects.get(
            character_sheet=self.ysmay.sheet_data, resonance=self.dusk
        )
        self.assertEqual(dusk.balance, 100)

        # Purging: the Sanctum is consecrated to Dawn instead.
        self.assertIn(
            "The Purging ritual is complete.",
            self.telnet(self.ysmay, "sanctum purging Dawn amount=1"),
        )
        sanctum.refresh_from_db()
        self.assertEqual(sanctum.resonance_type, self.dawn)

        # Absorb: the weaving pool is drained into her resonance.
        SanctumPendingPayout.objects.create(
            sanctum=sanctum,
            weaver_character_sheet=self.ysmay.sheet_data,
            pending_weaving=15,
            pending_owner_bonus=5,
        )
        self.assertIn(
            "You absorb the Sanctum's resonance pool.", self.telnet(self.ysmay, "sanctum absorb")
        )
        self.assertEqual(
            SanctumPendingPayout.objects.get(sanctum=sanctum).total_pending(),
            0,
        )

        # Dissolve: the feature is soft-deleted and the room has no Sanctum again.
        self.assertIn("The Sanctum is dissolved.", self.telnet(self.ysmay, "sanctum dissolve"))
        feature = RoomFeatureInstance.objects.get(pk=sanctum.feature_instance_id)
        self.assertIsNotNone(feature.dissolved_at)
        self.assertTrue(SanctumDetails.objects.filter(pk=sanctum.pk).exists())
        self.assertIn(NO_SANCTUM, self.telnet(self.ysmay, "sanctum absorb"))
        self.assertIn("You have no standing Sanctums.", self.telnet(self.ysmay, "sanctum"))
