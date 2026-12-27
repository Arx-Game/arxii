"""Striking features (#5283): a quality on a feature, stored as the modifier itself.

Covers who may read a feature's name and what a modifier source may name. What the features
add up to, how a quality finds its target and how the sheet lists them are in
``integration_tests/fuzz/test_striking_feature_properties.py``.
"""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.forms.constants import MarkingKind, StrikingQuality
from world.forms.factories import FormTraitFactory
from world.forms.services.markings import grant_marking
from world.forms.services.striking import (
    add_striking_feature,
    striking_features,
)
from world.forms.tests.test_markings import _wear
from world.items.constants import BodyRegion
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.models import ModifierSource
from world.mechanics.services import get_modifier_breakdown


def make_quality_targets(*, majesty_name: str = "Majesty") -> dict[str, object]:
    """The three targets as production holds them: lower-case allure and menace, and a
    capitalised Majesty."""
    category = ModifierCategoryFactory(name="roll_modifier")
    return {
        "allure": ModifierTargetFactory(name="allure", category=category),
        "menace": ModifierTargetFactory(name="menace", category=category),
        "majesty": ModifierTargetFactory(name=majesty_name, category=category),
    }


class AddStrikingFeatureTests(TestCase):
    """``add_striking_feature`` writes one modifier with the feature as its source."""

    @classmethod
    def setUpTestData(cls):
        cls.targets = make_quality_targets()
        cls.sheet = CharacterSheetFactory()
        cls.eyes = FormTraitFactory(name="eye_color", display_name="Eye Color")

    def test_a_rolls_line_says_striking_feature_and_never_which(self):
        """A roll's modifier lines reach everyone who sees the roll."""
        add_striking_feature(self.sheet, quality=StrikingQuality.MENACING, trait=self.eyes)
        breakdown = get_modifier_breakdown(self.sheet, self.targets["menace"])
        assert breakdown.total == 2
        assert [source.source_name for source in breakdown.sources] == ["Striking feature"]

    def test_a_feature_source_can_name_nothing_else(self):
        source = ModifierSource(feature_trait=self.eyes, achievement_reward=True)
        with self.assertRaises(ValidationError):
            source.full_clean()
        ModifierSource(feature_trait=self.eyes).full_clean()

    def test_the_database_refuses_a_source_naming_two_features(self):
        marking = grant_marking(
            self.sheet, body_region=BodyRegion.FACE, kind=MarkingKind.SCAR, name="Burn"
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            ModifierSource.objects.create(feature_trait=self.eyes, feature_marking=marking)


class StrikingFeatureLineTests(TestCase):
    """Who may read which of a character's striking features."""

    @classmethod
    def setUpTestData(cls):
        make_quality_targets()

    def test_a_covered_marking_is_left_out_of_what_a_person_can_see(self):
        sheet = CharacterSheetFactory()
        scar = grant_marking(
            sheet, body_region=BodyRegion.FACE, kind=MarkingKind.SCAR, name="Burn scar"
        )
        eyes = FormTraitFactory(name="eye_color", display_name="Eye Color")
        add_striking_feature(sheet, quality=StrikingQuality.MENACING, marking=scar)
        add_striking_feature(sheet, quality=StrikingQuality.ALLURING, trait=eyes)
        _wear(sheet, BodyRegion.FACE)
        seen = [line.feature for line in striking_features(sheet, visible_only=True)]
        own = [line.feature for line in striking_features(sheet)]
        assert seen == ["Eye Color"]
        assert own == ["Burn scar (face)", "Eye Color"]
        # A roster page reads no marking and no trait that has a spot on the body (#5403).
        assert [line.feature for line in striking_features(sheet, lasting_only=True)] == [
            "Eye Color"
        ]
        eyes.body_region = BodyRegion.FACE
        eyes.save(update_fields=["body_region"])
        assert striking_features(sheet, lasting_only=True) == []
