"""
Tests for the traits system.

Tests models, handlers, and check resolution functionality.
"""

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.modifier_models import ModifierTaper, ModifierValue
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionModifierEffectFactory,
    ConditionTemplateFactory,
)
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.traits.factories import CharacterTraitValueFactory, TraitFactory
from world.traits.handlers import TraitHandler
from world.traits.models import (
    CharacterTraitValue,
    PointConversionRange,
    Trait,
    TraitCategory,
    TraitType,
)


class TraitHandlerTests(TestCase):
    """Test trait handler caching functionality."""

    def setUp(self):
        """Set up test data."""

        self.sheet = CharacterSheetFactory()
        self.character = self.sheet.character

        self.trait = Trait.objects.create(
            name="swords",
            trait_type=TraitType.SKILL,
            category=TraitCategory.COMBAT,
        )

        self.handler = self.character.traits

        # Set up point conversion
        PointConversionRange.objects.create(
            trait_type=TraitType.SKILL,
            min_value=1,
            max_value=50,
            points_per_level=1,
        )

    def test_calculate_check_points(self):
        """Test calculating check points."""
        self.handler.set_trait_value("swords", 20)

        points = self.handler.calculate_check_points(["swords"])
        assert points == 20  # 1 point per level for skills

    def test_get_public_traits(self):
        """Test filtering public vs private traits."""
        # Create a private trait
        private_trait = Trait.objects.create(
            name="secret_skill",
            trait_type=TraitType.SKILL,
            category=TraitCategory.OTHER,
            is_public=False,
        )

        # Set values for both traits
        self.handler.set_trait_value("swords", 30)
        CharacterTraitValue.objects.create(
            character=self.sheet,
            trait=private_trait,
            value=40,
        )

        # Get all traits
        all_traits = self.handler.get_all_traits()
        assert "swords" in str(all_traits)
        assert "secret_skill" in str(all_traits)

        # Get only public traits
        public_traits = self.handler.get_public_traits()
        assert "swords" in str(public_traits)
        assert "secret_skill" not in str(public_traits)


class TraitHandlerStatModifierTests(TestCase):
    """What a card adds is in ``integration_tests/fuzz/test_trait_value_properties.py``."""

    def test_trait_value_no_sheet_returns_base(self):
        """Characters without sheet get unmodified trait values."""

        character_no_sheet = ObjectDBFactory(db_key="NoSheetChar")
        # The sheet-FK schema makes trait rows impossible for sheet-less objects;
        # the handler must simply degrade to the unset default.
        handler = TraitHandler(character_no_sheet)

        value = handler.get_trait_value("strength")

        # No sheet means no trait rows and no modifiers — the unset default.
        assert value == 0


class StatLaneReadQueryTests(TestCase):
    """The stat read loads stat-lane rows only when it needs them (#4726, #552 hot path)."""

    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()
        cls.character = cls.sheet.character
        cls.strength = TraitFactory(
            name="strength", trait_type=TraitType.STAT, category=TraitCategory.PHYSICAL
        )
        cls.target = ModifierTargetFactory(
            category=ModifierCategoryFactory(name="stat"),
            name="strength",
            target_trait=cls.strength,
        )
        CharacterTraitValueFactory(character=cls.sheet, trait=cls.strength, value=30)

    def buff(self, name: str) -> None:
        condition = ConditionTemplateFactory(name=name)
        ConditionModifierEffectFactory(condition=condition, modifier_target=self.target, value=10)
        ConditionInstanceFactory(target=self.character, condition=condition)

    def lane_queries(self) -> list[str]:
        tables = (ModifierValue._meta.db_table, ModifierTaper._meta.db_table)
        handler = TraitHandler(self.character)
        handler.setup_cache()
        with CaptureQueriesContext(connection) as captured:
            handler.get_trait_value("strength")
        return [q["sql"] for q in captured.captured_queries if any(t in q["sql"] for t in tables)]

    def test_one_unsized_buff_reads_no_lane_rows(self):
        self.buff("Dockside Cheer")
        self.assertEqual(self.lane_queries(), [])

    def test_a_pile_reads_the_taper_rows_only(self):
        self.buff("Dockside Cheer")
        self.buff("Second Wind")
        queries = self.lane_queries()
        self.assertEqual(len(queries), 1)
        self.assertIn(ModifierTaper._meta.db_table, queries[0])


class PrimaryStatTests(TestCase):
    """Test primary stat constants and trait creation."""

    @classmethod
    def setUpTestData(cls):
        """Create primary stats for testing."""
        from world.traits.constants import PrimaryStat

        cls.stats = []
        for name, category, description in PrimaryStat.get_stat_metadata():
            stat, _ = Trait.objects.get_or_create(
                name=name,
                defaults={
                    "trait_type": TraitType.STAT,
                    "category": category,
                    "description": description,
                    "is_public": True,
                },
            )
            cls.stats.append(stat)

    def test_primary_stats_have_categories(self):
        """Test that primary stats have correct categories."""
        physical_stats = ["strength", "agility", "stamina"]
        for stat_name in physical_stats:
            stat = Trait.objects.get(name=stat_name, trait_type=TraitType.STAT)
            assert stat.category == TraitCategory.PHYSICAL, f"{stat_name} should be PHYSICAL"

        social_stats = ["charm", "presence", "composure"]
        for stat_name in social_stats:
            stat = Trait.objects.get(name=stat_name, trait_type=TraitType.STAT)
            assert stat.category == TraitCategory.SOCIAL, f"{stat_name} should be SOCIAL"

        mental_stats = ["intellect", "wits", "stability"]
        for stat_name in mental_stats:
            stat = Trait.objects.get(name=stat_name, trait_type=TraitType.STAT)
            assert stat.category == TraitCategory.MENTAL, f"{stat_name} should be MENTAL"

        meta_stats = ["luck", "perception", "willpower"]
        for stat_name in meta_stats:
            stat = Trait.objects.get(name=stat_name, trait_type=TraitType.STAT)
            assert stat.category == TraitCategory.META, f"{stat_name} should be META"

    def test_primary_stats_have_descriptions(self):
        """Every stat says what it is, in the words the game ships."""
        assert len(self.stats) == 12
        for stat in self.stats:
            assert stat.description, stat.name


class StatHandlerTests(TestCase):
    def test_set_stat(self):
        """A stat written through ``character.stats`` is read back there."""
        Trait.objects.get_or_create(
            name="strength",
            defaults={"trait_type": TraitType.STAT, "category": TraitCategory.PHYSICAL},
        )
        stats = CharacterSheetFactory().character.stats
        assert stats.set_stat("strength", 30)
        assert stats.get_stat("strength") == 30
