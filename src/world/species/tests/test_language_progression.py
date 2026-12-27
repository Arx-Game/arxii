"""Language training config and XP-lock tests (#4090 amendment)."""

from __future__ import annotations

from unittest import mock

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.progression.factories import DevelopmentPointsFactory, ExperiencePointsDataFactory
from world.progression.models import TraitRatingUnlock, TraitXPCost, XPCostChart, XPCostEntry
from world.progression.models.rewards import (
    DevelopmentPoints,
    ExperiencePointsData,
)
from world.progression.services.dev_cost import cumulative_dp_for_level
from world.roster.factories import grant_test_tenure
from world.species.factories import LanguageFactory
from world.species.language_progression import (
    get_language_training_config,
    purchase_language_breakthrough,
)
from world.species.models import LanguageTrainingConfig
from world.traits.factories import TraitFactory
from world.traits.models import (
    CharacterTraitValue,
    TraitType,
)


class LanguageTrainingConfigTests(TestCase):
    def setUp(self) -> None:
        LanguageTrainingConfig.objects.flush_singleton_cache()

    def test_accessor_lazily_creates_defaults(self) -> None:
        self.assertFalse(LanguageTrainingConfig.objects.exists())
        config = get_language_training_config()
        self.assertEqual(config.teacher_dp_per_session, 15)
        self.assertEqual(config.self_study_dp_per_session, 8)
        self.assertEqual(LanguageTrainingConfig.objects.count(), 1)


class LanguageXPLockTests(TestCase):
    """award_points parks a LANGUAGE trait one below an authored TraitRatingUnlock."""

    def setUp(self) -> None:
        DevelopmentPoints.flush_instance_cache()
        CharacterTraitValue.flush_instance_cache()
        self.trait = TraitFactory(name="LockTestTongue", trait_type=TraitType.LANGUAGE)
        self.language = LanguageFactory(name="LockTestTongue", trait=self.trait)
        self.sheet = CharacterSheetFactory()
        CharacterTraitValue.objects.create(character=self.sheet, trait=self.trait, value=18)
        self.tracker = DevelopmentPointsFactory(
            character_sheet=self.sheet,
            trait=self.trait,
            total_earned=cumulative_dp_for_level(18),
        )

    def test_a_skill_trait_is_not_gated_by_an_authored_unlock(self) -> None:
        """A skill parks only at its XP boundaries (#5010), never at a language-style lock."""
        skill_trait = TraitFactory(name="LockTestSkill", trait_type=TraitType.SKILL)
        TraitRatingUnlock.objects.create(trait=skill_trait, target_rating=25)
        CharacterTraitValue.objects.create(character=self.sheet, trait=skill_trait, value=20)
        tracker = DevelopmentPointsFactory(
            character_sheet=self.sheet, trait=skill_trait, total_earned=0
        )
        tracker.award_points(cumulative_dp_for_level(28) - cumulative_dp_for_level(20))
        value = CharacterTraitValue.objects.get(character=self.sheet, trait=skill_trait).value
        self.assertEqual(value, 28)

    def test_a_non_language_award_makes_no_new_query(self) -> None:
        """The LANGUAGE gate returns before any query, so other traits pay nothing for it."""
        skill_trait = TraitFactory(name="LockQuerySkill", trait_type=TraitType.SKILL)
        TraitRatingUnlock.objects.create(trait=skill_trait, target_rating=20)
        gated = DevelopmentPointsFactory(
            character_sheet=CharacterSheetFactory(), trait=skill_trait, total_earned=0
        )
        ungated = DevelopmentPointsFactory(
            character_sheet=CharacterSheetFactory(), trait=skill_trait, total_earned=0
        )

        with CaptureQueriesContext(connection) as with_gate:
            gated.award_points(cumulative_dp_for_level(12))
        with (
            mock.patch.object(DevelopmentPoints, "_rating_ceiling", return_value=None),
            CaptureQueriesContext(connection) as without_gate,
        ):
            ungated.award_points(cumulative_dp_for_level(12))

        self.assertEqual(len(with_gate), len(without_gate))
        unlock_table = TraitRatingUnlock._meta.db_table
        self.assertFalse(any(unlock_table in query["sql"] for query in with_gate.captured_queries))


class PurchaseLanguageBreakthroughTests(TestCase):
    def setUp(self) -> None:
        DevelopmentPoints.flush_instance_cache()
        CharacterTraitValue.flush_instance_cache()
        self.account = AccountFactory(username="langlocktester")
        self.sheet = CharacterSheetFactory()
        grant_test_tenure(self.sheet, self.account)
        self.trait = TraitFactory(name="BuyTestTongue", trait_type=TraitType.LANGUAGE)
        self.language = LanguageFactory(name="BuyTestTongue", trait=self.trait)
        chart = XPCostChart.objects.create(name="BuyTestTongue chart")
        XPCostEntry.objects.create(chart=chart, level=30, xp_cost=60)
        TraitXPCost.objects.create(trait=self.trait, cost_chart=chart)
        TraitRatingUnlock.objects.create(trait=self.trait, target_rating=30)

    def test_value_moving_between_the_read_and_the_lock_refuses_the_stale_purchase(self) -> None:
        """Simulates a race: something else moves the trait's value between the unlocked
        read (which still sees it parked at 29, below the 30 lock) and the locked
        re-read inside the atomic block. The re-check must catch the mismatch and
        refuse, rather than spend XP against a cost computed off the stale value
        (#4090 double-spend fix)."""
        trait_value = CharacterTraitValue.objects.create(
            character=self.sheet, trait=self.trait, value=29
        )
        ExperiencePointsDataFactory(account=self.account, total_earned=100, total_spent=0)

        real_select_for_update = CharacterTraitValue.objects.select_for_update

        def racing_select_for_update(*args: object, **kwargs: object) -> object:
            racer = CharacterTraitValue.objects.get(pk=trait_value.pk)
            racer.value = 30
            racer.save(update_fields=["value"])
            return real_select_for_update(*args, **kwargs)

        with mock.patch.object(
            CharacterTraitValue.objects,
            "select_for_update",
            side_effect=racing_select_for_update,
        ):
            success, message = purchase_language_breakthrough(self.sheet, self.language)

        self.assertFalse(success)
        self.assertEqual(message, f"Your {self.language.name} is not waiting at a breakthrough.")
        ledger = ExperiencePointsData.objects.get(account=self.account)
        self.assertEqual(ledger.total_spent, 0)
