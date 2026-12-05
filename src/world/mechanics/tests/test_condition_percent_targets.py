"""Condition percent targets on ModifierTarget (#5381): the link rules and the cached lookup."""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from world.conditions.factories import ConditionTemplateFactory
from world.mechanics.constants import (
    BOTCH_IMMUNITY_CATEGORY_NAME,
    CONDITION_CONTROL_PERCENT_CATEGORY_NAME,
    CONDITION_INTENSITY_PERCENT_CATEGORY_NAME,
    CONDITION_PENALTY_PERCENT_CATEGORY_NAME,
)
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.models import ModifierTarget


class ConditionPercentTargetTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.build = ModifierCategoryFactory(name=CONDITION_INTENSITY_PERCENT_CATEGORY_NAME)
        cls.penalty = ModifierCategoryFactory(name=CONDITION_PENALTY_PERCENT_CATEGORY_NAME)
        cls.control = ModifierCategoryFactory(name=CONDITION_CONTROL_PERCENT_CATEGORY_NAME)
        cls.other_category = ModifierCategoryFactory(name="condition_percent_test_other")
        cls.embarrassed = ConditionTemplateFactory(name="Percent Test Embarrassed")
        cls.angry = ConditionTemplateFactory(name="Percent Test Angry")

    def setUp(self) -> None:
        ModifierTarget.clear_trait_cache()

    def tearDown(self) -> None:
        ModifierTarget.clear_trait_cache()

    def test_clean_needs_a_condition_in_each_of_the_three_categories(self) -> None:
        """Unit: admin authoring validation; no player seam reaches clean()."""
        for category in (self.build, self.penalty, self.control):
            target = ModifierTarget(name="unlinked", category=category)
            with self.assertRaises(ValidationError) as ctx:
                target.clean()
            self.assertIn("target_condition", ctx.exception.message_dict)

    def test_clean_accepts_a_linked_target(self) -> None:
        """Unit: admin authoring validation; no player seam reaches clean()."""
        ModifierTarget(
            name="linked", category=self.build, target_condition=self.embarrassed
        ).clean()

    def test_clean_refuses_a_condition_outside_the_three_categories(self) -> None:
        """Unit: admin authoring validation; no player seam reaches clean()."""
        target = ModifierTarget(
            name="stray", category=self.other_category, target_condition=self.embarrassed
        )
        with self.assertRaises(ValidationError) as ctx:
            target.clean()
        self.assertIn("target_condition", ctx.exception.message_dict)

    def test_clean_refuses_a_condition_on_a_botch_immunity_target(self) -> None:
        """Unit: admin authoring validation; no player seam reaches clean()."""
        botch = ModifierCategoryFactory(name=BOTCH_IMMUNITY_CATEGORY_NAME)
        target = ModifierTarget(name="stray", category=botch, target_condition=self.embarrassed)
        with self.assertRaises(ValidationError):
            target.clean()

    def test_one_target_for_a_condition_in_a_category(self) -> None:
        """Unit: the database constraint; staff authoring, no player seam."""
        ModifierTargetFactory(name="first", category=self.build, target_condition=self.embarrassed)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ModifierTarget.objects.create(
                name="second", category=self.build, target_condition=self.embarrassed
            )

    def test_a_condition_has_a_target_in_each_category(self) -> None:
        build = ModifierTargetFactory(
            name="build", category=self.build, target_condition=self.embarrassed
        )
        penalty = ModifierTargetFactory(
            name="penalty", category=self.penalty, target_condition=self.embarrassed
        )

        self.assertEqual(
            ModifierTarget.get_for_condition(self.build.name, self.embarrassed.pk), build
        )
        self.assertEqual(
            ModifierTarget.get_for_condition(self.penalty.name, self.embarrassed.pk), penalty
        )
        self.assertIsNone(ModifierTarget.get_for_condition(self.control.name, self.embarrassed.pk))
        self.assertIsNone(ModifierTarget.get_for_condition(self.build.name, self.angry.pk))

    def test_lookup_runs_no_query_once_built(self) -> None:
        """Unit: the cache's query count is invisible to any journey."""
        ModifierTarget.get_for_condition(self.build.name, self.embarrassed.pk)
        with self.assertNumQueries(0):
            self.assertIsNone(ModifierTarget.get_for_condition(self.build.name, self.angry.pk))

    def test_cache_follows_a_new_link_a_moved_link_and_a_delete(self) -> None:
        """Unit: cache invalidation on save/delete; staff edits, no player seam."""
        self.assertIsNone(ModifierTarget.get_for_condition(self.build.name, self.embarrassed.pk))
        target = ModifierTargetFactory(
            name="build", category=self.build, target_condition=self.embarrassed
        )
        self.assertEqual(
            ModifierTarget.get_for_condition(self.build.name, self.embarrassed.pk), target
        )

        target.target_condition = self.angry
        target.save()
        self.assertIsNone(ModifierTarget.get_for_condition(self.build.name, self.embarrassed.pk))
        self.assertEqual(ModifierTarget.get_for_condition(self.build.name, self.angry.pk), target)

        target.target_condition = None
        target.save()
        self.assertIsNone(ModifierTarget.get_for_condition(self.build.name, self.angry.pk))

        target.target_condition = self.angry
        target.save()
        target.delete()
        self.assertIsNone(ModifierTarget.get_for_condition(self.build.name, self.angry.pk))
