"""Worship rites (#3777): cost, tiered payout, multipliers and the weekly favor cap.

Checks are forced through ``world.checks.test_helpers.force_check_outcome``,
the official seam; everything else is the real service path.
"""

from __future__ import annotations

from django.test import TestCase

from evennia_extensions.factories import ObjectDBFactory
from world.action_points.factories import ActionPointPoolFactory
from world.action_points.models import ActionPointPool
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import force_check_outcome
from world.roster.factories import grant_test_tenure
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.traits.factories import CheckOutcomeFactory
from world.worship.constants import BeingResonanceTier, RiteTier
from world.worship.exceptions import (
    RiteAwardMissing,
    RiteScenePrerequisiteFailed,
)
from world.worship.factories import (
    BeingResonanceFactory,
    RiteKindFactory,
    WorshipRiteFactory,
    WorshipRiteTierAwardFactory,
)
from world.worship.models import WorshipRitePerformance
from world.worship.rite_services import award_for, perform_worship_rite


class RiteTestBase(TestCase):
    """A performer in a live scene, a tier 1 rite on an ASSOCIATED resonance,
    and one award row for the forced outcome."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet = CharacterSheetFactory()
        cls.character = cls.sheet.character
        cls.tenure = grant_test_tenure(cls.sheet)
        cls.account = cls.tenure.player_data.account
        cls.room = ObjectDBFactory(db_key="Chapel", db_typeclass_path="typeclasses.rooms.Room")
        cls.character.db_location = cls.room
        cls.character.save(update_fields=["db_location"])
        cls.scene = SceneFactory(room=cls.room, is_active=True)
        SceneParticipationFactory(scene=cls.scene, account=cls.account)
        cls.pool = ActionPointPoolFactory(character=cls.sheet, current=10, maximum=10)

        cls.kind = RiteKindFactory(name="Vigil", tier=RiteTier.DEVOTIONAL)
        cls.rite = WorshipRiteFactory(kind=cls.kind, name="The Long Watch")
        cls.rite.resonance.tier = BeingResonanceTier.ASSOCIATED
        cls.rite.resonance.save(update_fields=["tier"])
        cls.being = cls.rite.being
        cls.success = CheckOutcomeFactory(name="Success", success_level=1)
        cls.award = WorshipRiteTierAwardFactory(
            tier=RiteTier.DEVOTIONAL, outcome_tier=cls.success, resonance_amount=4, favor_amount=2
        )

    def _perform(self, outcome=None):
        with force_check_outcome(outcome or self.success):
            return perform_worship_rite(self.sheet, self.rite, scene=self.scene)


class PerformRiteTests(RiteTestBase):
    def test_needs_a_live_scene_the_performer_entered(self) -> None:
        stranger = CharacterSheetFactory()
        grant_test_tenure(stranger)
        ActionPointPoolFactory(character=stranger)

        with self.assertRaises(RiteScenePrerequisiteFailed), force_check_outcome(self.success):
            perform_worship_rite(stranger, self.rite, scene=self.scene)

        self.scene.is_active = False
        self.scene.save(update_fields=["is_active"])
        with self.assertRaises(RiteScenePrerequisiteFailed):
            self._perform()

    def test_an_incomplete_award_table_refuses_before_anything_is_charged(self) -> None:
        # A second CheckOutcome with no award row for this tier: the gap is
        # detected before the cost spend, so neither the database row nor the
        # identity-mapped pool instance is touched (ADR-0008 rollback staleness).
        botch = CheckOutcomeFactory(name="Critical Failure", success_level=-2)

        with self.assertRaises(RiteAwardMissing):
            self._perform(botch)

        self.assertFalse(WorshipRitePerformance.objects.exists())
        stored = (
            ActionPointPool.objects.filter(pk=self.pool.pk).values_list("current", flat=True).get()
        )
        self.assertEqual(stored, 10)

    def test_a_tier_above_critical_success_needs_no_award_and_reads_the_one_below(self) -> None:
        """#5381: a tier with no row reads the nearest lower success tier that has one."""
        lifted = CheckOutcomeFactory(name="Spectacular Success", success_level=3)

        # The table still counts as complete, and a plain Success performs as before.
        self.assertEqual(self._perform().favor_granted, 2)
        self.assertEqual(award_for(self.rite, lifted), self.award)

    def test_rite_must_channel_its_own_beings_resonance(self) -> None:
        from django.core.exceptions import ValidationError

        foreign = BeingResonanceFactory()
        self.rite.resonance = foreign
        with self.assertRaises(ValidationError):
            self.rite.full_clean()
