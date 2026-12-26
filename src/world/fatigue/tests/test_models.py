"""Tests for fatigue models."""

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.fatigue.models import FatiguePool


class FatiguePoolTests(TestCase):
    """Tests for FatiguePool model."""

    def setUp(self) -> None:
        """Clear SharedMemoryModel cache between tests."""
        FatiguePool.flush_instance_cache()

    @classmethod
    def setUpTestData(cls) -> None:
        """Create shared test data."""
        cls.sheet = CharacterSheetFactory()

    def test_set_current_clamps_to_zero(self) -> None:
        """set_current clamps negative values to 0."""
        pool = FatiguePool.objects.create(character_sheet=self.sheet)
        pool.set_current("physical", -5)
        assert pool.physical_current == 0

    def test_get_current_invalid_category_raises(self) -> None:
        """get_current raises ValueError for an invalid category."""
        pool = FatiguePool.objects.create(character_sheet=self.sheet)
        with self.assertRaises(ValueError):
            pool.get_current("invalid")

    def test_set_current_invalid_category_raises(self) -> None:
        """set_current raises ValueError for an invalid category."""
        pool = FatiguePool.objects.create(character_sheet=self.sheet)
        with self.assertRaises(ValueError):
            pool.set_current("invalid", 5)
