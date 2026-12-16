"""Journeys for the actions ledger (#3657, tranche 6 step 3): a GM stages authored
content in the room she stands in. Each types what a GM types and asserts what she
was told and what rows the room now holds."""

from __future__ import annotations

from django.test import tag

from integration_tests.harness import JourneyCase
from world.gm.constants import CatalogSuggestionProposalKind, GMLevel
from world.gm.factories import GMProfileFactory, SituationKindFactory
from world.gm.models import CatalogSuggestion
from world.mechanics.constants import DiscoveryType
from world.mechanics.factories import ChallengeTemplateFactory, SituationTemplateFactory
from world.mechanics.models import ChallengeInstance, SituationInstance
from world.scenes.action_constants import DIFFICULTY_BAND_SHIFT_TENTHS
from world.traits.factories import ensure_level_ladder


class StagingASituation(JourneyCase):
    """Ravenna, a Junior GM, dresses the cellar with an authored situation and a single
    challenge; Hobb, newly approved, may only browse; Marrow is staff."""

    def setUp(self) -> None:
        super().setUp()
        ensure_level_ladder()
        self.cellar = self.make_room("The Flooded Cellar")
        self.ysmay = self.make_player("Ysmay", room=self.cellar)
        self.hobb = self.make_player("Hobb", room=self.cellar)
        self.ravenna = self.make_player("Ravenna", room=self.cellar)
        self.marrow = self.make_player("Marrow", room=self.cellar)
        staff = self.account_of(self.marrow)
        staff.is_staff = True
        staff.save(update_fields=["is_staff"])
        GMProfileFactory(account=self.account_of(self.ravenna), level=GMLevel.JUNIOR)
        GMProfileFactory(account=self.account_of(self.hobb), level=GMLevel.STARTING)
        self.rising_water = SituationTemplateFactory(name="Rising Water")
        self.barred_gate = ChallengeTemplateFactory(name="Barred Gate", severity_level=2)

    def test_a_junior_gm_sets_the_situation_and_staff_may_too(self) -> None:
        self.assertIn("stage situation <situation>", self.telnet(self.ravenna, "stage situation"))
        self.assertIn(
            "'Low Tide' not found.", self.telnet(self.ravenna, "stage situation Low Tide")
        )
        self.assertIn("GM trust required.", self.telnet(self.ysmay, "stage situation Rising Water"))
        self.assertIn(
            "Requires Junior GM or higher.", self.telnet(self.hobb, "stage situation Rising Water")
        )
        self.assertFalse(SituationInstance.objects.filter(template=self.rising_water).exists())

        self.telnet(self.ravenna, "stage situation Rising Water")
        self.assertTrue(
            SituationInstance.objects.filter(
                template=self.rising_water, location=self.cellar
            ).exists()
        )
        self.telnet(self.marrow, f"stage situation {self.rising_water.pk}")
        self.assertEqual(
            SituationInstance.objects.filter(
                template=self.rising_water, location=self.cellar
            ).count(),
            2,
        )

    def test_the_catalog_is_browsed_by_anyone_the_game_trusts_a_little(self) -> None:
        self.assertIn("GM trust required.", self.telnet(self.ysmay, "stage situation find Water"))
        told = self.telnet(self.hobb, "stage situation find Water")
        self.assertIn("Situations matching 'Water':", told)
        self.assertIn(f"[{self.rising_water.pk}] Rising Water", told)
        told = self.telnet(self.ravenna, "stage situation find Gate")
        self.assertIn("No situation templates matched 'Gate'.", told)
        self.assertIn(f"[{self.barred_gate.pk}] Barred Gate (level 2)", told)

        # A kind is found by name with its guidance; a bare find is the kind list, not the
        # templates; browsing never places anything.
        SituationKindFactory(name="Chase", minimum_gm_level=GMLevel.STARTING)
        self.assertIn(
            "Kind: Chase (min tier: Starting GM)",
            self.telnet(self.hobb, "stage situation find Chase"),
        )
        told = self.telnet(self.hobb, "stage situation find")
        self.assertIn("Kind: Chase", told)
        self.assertNotIn("Rising Water", told)
        self.assertIn(
            "No situation kind matched 'Nothing' at your GM tier.",
            self.telnet(self.hobb, "stage situation find Nothing"),
        )
        self.assertEqual(SituationInstance.objects.count(), 0)

    def test_one_challenge_is_placed_on_a_named_thing_and_shifted_a_band(self) -> None:
        self.assertIn(
            "stage situation challenge <template>=<target>",
            self.telnet(self.ravenna, "stage situation challenge Barred Gate"),
        )
        self.assertIn(
            "'Portcullis' not found.",
            self.telnet(self.ravenna, "stage situation challenge Portcullis=the gate"),
        )
        self.assertIn(
            "stage situation challenge <template>=<target>",
            self.telnet(self.ravenna, "stage situation challenge Barred Gate="),
        )
        self.assertIn(
            "Requires Junior GM or higher.",
            self.telnet(self.hobb, "stage situation challenge Barred Gate=the barred gate"),
        )
        self.assertFalse(ChallengeInstance.objects.exists())

        told = self.telnet(self.ravenna, "stage situation challenge Barred Gate=the barred gate")
        self.assertIn("Barred Gate placed on the barred gate (level 2).", told)
        placed = ChallengeInstance.objects.get(template=self.barred_gate)
        self.assertIsNone(placed.situation_instance)
        self.assertEqual(placed.location, self.cellar)
        self.assertEqual(placed.target_object.db_key, "the barred gate")
        self.assertEqual((placed.severity_adjustment_tenths, placed.adjustment_reason), (0, ""))
        self.assertTrue(placed.is_active)

        told = self.telnet(
            self.ravenna,
            "stage situation challenge Barred Gate=the far gate setback=they braced it",
        )
        self.assertIn("Barred Gate placed on the far gate (level 5)", told)
        self.assertIn("Setback makes it level 5: they braced it", told)
        braced = ChallengeInstance.objects.get(target_object__db_key="the far gate")
        self.assertEqual(braced.severity_adjustment_tenths, DIFFICULTY_BAND_SHIFT_TENTHS)
        self.assertEqual(braced.adjustment_reason, "they braced it")
        # level 2's 26 plus three levels' width (24): level 5's baseline
        self.assertEqual(braced.effective_severity, 50)

        told = self.telnet(
            self.marrow,
            "stage situation challenge Barred Gate=the rusted gate edge=the hinges are half-rusted",
        )
        self.assertIn("Barred Gate placed on the rusted gate (level 0)", told)
        rusted = ChallengeInstance.objects.get(target_object__db_key="the rusted gate")
        self.assertEqual(rusted.severity_adjustment_tenths, -DIFFICULTY_BAND_SHIFT_TENTHS)
        # 26 less 24: 2 points, nearest level 0
        self.assertEqual(rusted.effective_severity, 2)

        self.assertIn(
            "Shift with edge or setback, not both.",
            self.telnet(
                self.ravenna,
                "stage situation challenge Barred Gate=the gate edge=rusted setback=braced",
            ),
        )
        self.assertEqual(ChallengeInstance.objects.count(), 3)

    @tag("regression")
    def test_the_hardest_band_refuses_to_go_harder_and_a_hidden_seam_stays_hidden(self) -> None:
        """Regression for #5350. A setback on a challenge at the top level read the step up
        from a level-31 row no ladder holds, and told the GM that staff had not finished
        setting it up. It is the refusal "Already at the hardest band." """
        # The top level's baseline cannot be shifted harder: the ladder ends there.
        ChallengeTemplateFactory(name="Sealed Vault", severity_level=30)
        self.assertIn(
            "Already at the hardest band.",
            self.telnet(
                self.ravenna,
                "stage situation challenge Sealed Vault=the vault door setback=and it is warded",
            ),
        )
        self.assertFalse(ChallengeInstance.objects.exists())

        ChallengeTemplateFactory(name="Hidden Seam", discovery_type=DiscoveryType.DISCOVERABLE)
        told = self.telnet(
            self.ravenna, "stage situation challenge Hidden Seam=the seam in the panelling"
        )
        self.assertIn("(hidden until discovered).", told)
        seam = ChallengeInstance.objects.get(target_object__db_key="the seam in the panelling")
        self.assertFalse(seam.is_revealed)

    def test_a_new_gm_suggests_to_the_catalog_and_staff_hear_it(self) -> None:
        told = self.telnet(self.hobb, "gm suggest new_situation=A dockside smuggling scene.")
        self.assertIn("Suggestion submitted to staff for review.", told)
        suggestion = CatalogSuggestion.objects.get()
        self.assertEqual(suggestion.proposal_kind, CatalogSuggestionProposalKind.NEW_SITUATION)
        self.assertEqual(suggestion.proposal_text, "A dockside smuggling scene.")
        self.assertIn(
            "gm suggest <new_situation||check_fit||difficulty_guide||pool_guide||other>=",
            self.telnet(self.hobb, "gm suggest not a valid grammar"),
        )
        self.assertIn(
            "Suggesting a pool_guide needs Experienced GM trust or higher.",
            self.telnet(self.hobb, "gm suggest pool_guide=Use the Mishap pool."),
        )
        self.assertIn(
            "GM trust required.", self.telnet(self.ysmay, "gm suggest other=Anything at all.")
        )
        self.assertEqual(CatalogSuggestion.objects.count(), 1)

    def test_the_web_names_the_template_by_id_and_is_sent_to_the_catalog_without_one(self) -> None:
        result = self.web(self.ravenna, "place_challenge", target="the gate")
        self.assertFalse(result.detail.success)
        result = self.web(self.ravenna, "place_challenge", template_id=999999, target="x")
        self.assertFalse(result.detail.success)
        self.assertEqual(ChallengeInstance.objects.count(), 0)
        result = self.web(
            self.ravenna, "place_challenge", template_id=self.barred_gate.pk, target="the gate"
        )
        self.assertTrue(result.detail.success, result.detail.message)
        result = self.web(self.ravenna, "set_situation")
        self.assertFalse(result.detail.success)
        result = self.web(self.ravenna, "set_situation", situation_id=999999)
        self.assertFalse(result.detail.success)
        self.assertEqual(SituationInstance.objects.count(), 0)
        result = self.web(self.ravenna, "set_situation", situation_id=self.rising_water.pk)
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertTrue(SituationInstance.objects.filter(template=self.rising_water).exists())
