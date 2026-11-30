"""Striking features (#5283): a quality on a feature, stored as the modifier itself.

Covers the write seam (``add_striking_feature``), how a quality finds its modifier
target, the sheet's lines, the rule that a covered marking gives no bonus, and how a
described trait reads.
"""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.forms.constants import STRIKING_FEATURE_VALUE, MarkingKind, StrikingQuality
from world.forms.factories import FormTraitFactory
from world.forms.services.markings import grant_marking, remove_marking
from world.forms.services.striking import (
    StrikingFeatureHeldError,
    StrikingFeatureNeedsOneFeatureError,
    StrikingFeatureNotOwnError,
    StrikingQualityUnavailableError,
    add_striking_feature,
    quality_targets,
    striking_features,
)
from world.forms.types import described_value
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import (
    EquippedItemFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    TemplateSlotFactory,
)
from world.mechanics.constants import SOURCE_TYPE_FEATURE
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.models import CharacterModifier, ModifierSource
from world.mechanics.services import get_modifier_breakdown, get_modifier_total


def make_quality_targets(*, majesty_name: str = "Majesty") -> dict[str, object]:
    """The three targets as production holds them: lower-case allure and menace, and a
    capitalised Majesty."""
    category = ModifierCategoryFactory(name="roll_modifier")
    return {
        "allure": ModifierTargetFactory(name="allure", category=category),
        "menace": ModifierTargetFactory(name="menace", category=category),
        "majesty": ModifierTargetFactory(name=majesty_name, category=category),
    }


def _wear(sheet, region):
    """Cover ``region`` with a plain garment."""
    template = ItemTemplateFactory(is_revealing=False)
    TemplateSlotFactory(template=template, body_region=region, equipment_layer=EquipmentLayer.BASE)
    instance = ItemInstanceFactory(template=template, holder_character_sheet=sheet)
    EquippedItemFactory(
        character=sheet,
        item_instance=instance,
        body_region=region,
        equipment_layer=EquipmentLayer.BASE,
    )
    sheet.character.equipped_items.invalidate()


class QualityTargetTests(TestCase):
    """A quality is offered exactly while its modifier target exists."""

    def test_a_target_is_found_whatever_its_capitals(self):
        targets = make_quality_targets()
        found = quality_targets()
        assert found[StrikingQuality.MAJESTIC] == targets["majesty"]
        assert list(found) == [
            StrikingQuality.ALLURING,
            StrikingQuality.MENACING,
            StrikingQuality.MAJESTIC,
        ]

    def test_a_missing_target_leaves_its_quality_out(self):
        category = ModifierCategoryFactory(name="roll_modifier")
        ModifierTargetFactory(name="allure", category=category)
        assert list(quality_targets()) == [StrikingQuality.ALLURING]

    def test_an_inactive_target_leaves_its_quality_out(self):
        targets = make_quality_targets()
        targets["menace"].is_active = False
        targets["menace"].save(update_fields=["is_active"])
        assert StrikingQuality.MENACING not in quality_targets()

    def test_the_roll_modifier_target_wins_over_a_namesake(self):
        other = ModifierTargetFactory(name="allure", category=ModifierCategoryFactory(name="aaa"))
        targets = make_quality_targets()
        assert quality_targets()[StrikingQuality.ALLURING] == targets["allure"]
        assert other.pk != targets["allure"].pk


class AddStrikingFeatureTests(TestCase):
    """``add_striking_feature`` writes one modifier with the feature as its source."""

    @classmethod
    def setUpTestData(cls):
        cls.targets = make_quality_targets()
        cls.sheet = CharacterSheetFactory()
        cls.eyes = FormTraitFactory(name="eye_color", display_name="Eye Color")

    def test_a_trait_feature_adds_two_to_its_target(self):
        modifier = add_striking_feature(
            self.sheet, quality=StrikingQuality.ALLURING, trait=self.eyes
        )
        assert modifier.value == STRIKING_FEATURE_VALUE == 2
        assert modifier.target == self.targets["allure"]
        assert modifier.source.source_type == SOURCE_TYPE_FEATURE
        assert modifier.source.source_display == "Eye Color"
        assert get_modifier_total(self.sheet, self.targets["allure"]) == 2

    def test_the_breakdown_names_the_feature(self):
        add_striking_feature(self.sheet, quality=StrikingQuality.MENACING, trait=self.eyes)
        breakdown = get_modifier_breakdown(self.sheet, self.targets["menace"])
        assert breakdown.total == 2
        assert [source.source_name for source in breakdown.sources] == ["Eye Color"]

    def test_one_feature_holds_two_qualities(self):
        add_striking_feature(self.sheet, quality=StrikingQuality.ALLURING, trait=self.eyes)
        add_striking_feature(self.sheet, quality=StrikingQuality.MENACING, trait=self.eyes)
        assert get_modifier_total(self.sheet, self.targets["allure"]) == 2
        assert get_modifier_total(self.sheet, self.targets["menace"]) == 2
        # One source row names the trait, however many qualities sit on it.
        assert ModifierSource.objects.filter(feature_trait=self.eyes).count() == 1

    def test_a_quality_held_on_the_feature_is_refused(self):
        add_striking_feature(self.sheet, quality=StrikingQuality.ALLURING, trait=self.eyes)
        with self.assertRaises(StrikingFeatureHeldError):
            add_striking_feature(self.sheet, quality=StrikingQuality.ALLURING, trait=self.eyes)
        assert get_modifier_total(self.sheet, self.targets["allure"]) == 2

    def test_two_characters_share_the_traits_source(self):
        other = CharacterSheetFactory()
        add_striking_feature(self.sheet, quality=StrikingQuality.ALLURING, trait=self.eyes)
        add_striking_feature(other, quality=StrikingQuality.ALLURING, trait=self.eyes)
        assert ModifierSource.objects.filter(feature_trait=self.eyes).count() == 1
        assert get_modifier_total(other, self.targets["allure"]) == 2

    def test_a_feature_is_a_trait_or_a_marking_never_both_or_neither(self):
        marking = grant_marking(
            self.sheet, body_region=BodyRegion.FACE, kind=MarkingKind.SCAR, name="Burn"
        )
        with self.assertRaises(StrikingFeatureNeedsOneFeatureError):
            add_striking_feature(self.sheet, quality=StrikingQuality.ALLURING)
        with self.assertRaises(StrikingFeatureNeedsOneFeatureError):
            add_striking_feature(
                self.sheet, quality=StrikingQuality.ALLURING, trait=self.eyes, marking=marking
            )

    def test_a_marking_on_another_characters_body_is_refused(self):
        other = CharacterSheetFactory()
        theirs = grant_marking(
            other, body_region=BodyRegion.FACE, kind=MarkingKind.SCAR, name="Not mine"
        )
        with self.assertRaises(StrikingFeatureNotOwnError):
            add_striking_feature(self.sheet, quality=StrikingQuality.MENACING, marking=theirs)
        assert not CharacterModifier.objects.filter(character=self.sheet).exists()

    def test_a_feature_source_can_name_nothing_else(self):
        source = ModifierSource(feature_trait=self.eyes, achievement_reward=True)
        with self.assertRaises(ValidationError):
            source.full_clean()
        ModifierSource(feature_trait=self.eyes).full_clean()

    def test_a_quality_with_no_target_is_refused(self):
        self.targets["majesty"].delete()
        with self.assertRaises(StrikingQualityUnavailableError):
            add_striking_feature(self.sheet, quality=StrikingQuality.MAJESTIC, trait=self.eyes)

    def test_the_database_refuses_a_source_naming_two_features(self):
        marking = grant_marking(
            self.sheet, body_region=BodyRegion.FACE, kind=MarkingKind.SCAR, name="Burn"
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            ModifierSource.objects.create(feature_trait=self.eyes, feature_marking=marking)


class MarkingFeatureTests(TestCase):
    """A marking's striking feature counts only while the marking shows."""

    @classmethod
    def setUpTestData(cls):
        cls.targets = make_quality_targets()

    def setUp(self):
        self.sheet = CharacterSheetFactory()
        self.scar = grant_marking(
            self.sheet, body_region=BodyRegion.FACE, kind=MarkingKind.SCAR, name="Burn scar"
        )
        add_striking_feature(self.sheet, quality=StrikingQuality.MENACING, marking=self.scar)

    def test_a_bare_marking_gives_its_bonus(self):
        assert get_modifier_total(self.sheet, self.targets["menace"]) == 2

    def test_a_covered_marking_gives_nothing(self):
        _wear(self.sheet, BodyRegion.FACE)
        assert get_modifier_total(self.sheet, self.targets["menace"]) == 0

    def test_a_garment_elsewhere_hides_nothing(self):
        _wear(self.sheet, BodyRegion.TORSO)
        assert get_modifier_total(self.sheet, self.targets["menace"]) == 2

    def test_a_trait_feature_is_not_hidden_by_clothing(self):
        eyes = FormTraitFactory(name="eye_color", display_name="Eye Color")
        add_striking_feature(self.sheet, quality=StrikingQuality.MENACING, trait=eyes)
        _wear(self.sheet, BodyRegion.FACE)
        assert get_modifier_total(self.sheet, self.targets["menace"]) == 2

    def test_the_bonus_goes_with_the_marking(self):
        remove_marking(self.scar)
        assert not CharacterModifier.objects.filter(character=self.sheet).exists()
        assert not ModifierSource.objects.filter(feature_marking__isnull=False).exists()


class StrikingFeatureLineTests(TestCase):
    """The sheet lists one line per feature with its quality words."""

    @classmethod
    def setUpTestData(cls):
        cls.targets = make_quality_targets()
        cls.sheet = CharacterSheetFactory()
        cls.eyes = FormTraitFactory(name="eye_color", display_name="Eye Color")
        cls.scar = grant_marking(
            cls.sheet, body_region=BodyRegion.FACE, kind=MarkingKind.SCAR, name="Burn scar"
        )
        # Added out of the page's order on purpose.
        add_striking_feature(cls.sheet, quality=StrikingQuality.MENACING, trait=cls.eyes)
        add_striking_feature(cls.sheet, quality=StrikingQuality.ALLURING, trait=cls.eyes)
        add_striking_feature(cls.sheet, quality=StrikingQuality.MAJESTIC, marking=cls.scar)

    def test_a_feature_reads_its_qualities_in_the_pages_order(self):
        lines = striking_features(self.sheet)
        assert [(line.feature, line.qualities) for line in lines] == [
            ("Burn scar (face)", ["Majestic"]),
            ("Eye Color", ["Alluring", "Menacing"]),
        ]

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

    def test_a_character_with_none_reads_empty(self):
        assert striking_features(CharacterSheetFactory()) == []


class DescribedValueTests(TestCase):
    """A described trait keeps its value and adds the description in brackets."""

    def test_the_description_follows_the_value(self):
        assert described_value("Grey", "grey as a winter sea") == "Grey (grey as a winter sea)"

    def test_no_description_reads_the_value_alone(self):
        assert described_value("Grey", "") == "Grey"
        assert described_value("Grey", "   ") == "Grey"
