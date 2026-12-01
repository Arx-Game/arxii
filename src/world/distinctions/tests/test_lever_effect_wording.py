"""Regression for #5337: lever targets read to a player in words, never their code name."""

from django.test import TestCase, tag

from world.distinctions.factories import DistinctionEffectFactory, DistinctionFactory
from world.distinctions.serializers import DistinctionListSerializer
from world.mechanics.constants import (
    INCOME_CATEGORY_NAME,
    INCOME_TARGET_NAME,
    SELF_TEACHING_CATEGORY_NAME,
    SELF_TEACHING_TARGET_NAME,
)
from world.mechanics.test_helpers import lever_target


@tag("regression")
class LeverEffectWordingTests(TestCase):
    """Regression for #5337: a self-teaching card read "+1 self_teaching" and an income card
    "+10 income" with no percent sign, in the distinction list a player picks from."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.distinction = DistinctionFactory(name="Hedge Scholar")
        DistinctionEffectFactory(
            distinction=cls.distinction,
            target=lever_target(SELF_TEACHING_CATEGORY_NAME, SELF_TEACHING_TARGET_NAME),
            value_per_rank=1,
            description="",
        )
        DistinctionEffectFactory(
            distinction=cls.distinction,
            target=lever_target(INCOME_CATEGORY_NAME, INCOME_TARGET_NAME),
            value_per_rank=10,
            description="",
        )

    def test_a_lever_effect_reads_in_words_with_its_unit(self) -> None:
        """Regression for #5337: the yes or no lever reads as a sentence with no number, and
        the percent lever reads with a percent sign."""
        lines = [
            row["text"]
            for row in DistinctionListSerializer(self.distinction).data["effects_summary"]
        ]
        self.assertIn("Can train magic skills without a mentor", lines)
        self.assertIn("+10% income", lines)
        self.assertFalse(any("self_teaching" in line for line in lines), lines)
