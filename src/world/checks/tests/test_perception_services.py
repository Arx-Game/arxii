"""Tests for resolve_perception_check — the canonical perception-check seam (#2997)."""

from unittest.mock import patch

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.perception_constants import PERCEPTION_CHECK_TYPE_NAME
from world.checks.perception_services import resolve_perception_check
from world.scenes.action_constants import DifficultyChoice
from world.skills.factories import SpecializationFactory
from world.traits.factories import ensure_level_ladder


# Level 1 on the standard ladder: Normal is 0, and Easy is -26 (rank -2 mirrors level 2's baseline).
class ResolvePerceptionCheckTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        ensure_level_ladder()
        cls.sheet = CharacterSheetFactory()
        cls.check_type = CheckTypeFactory(name=PERCEPTION_CHECK_TYPE_NAME)

    def test_passes_character_check_type_and_difficulty_to_the_roll(self):
        """The seam resolves the seeded Perception CheckType; the default word is Normal."""
        with patch("world.checks.perception_services.perform_check_with_modifiers") as mock_perform:
            resolve_perception_check(self.sheet, level=1)

        mock_perform.assert_called_once_with(
            self.sheet.character,
            self.check_type,
            target_difficulty=0,
            specialization=None,
            scene=None,
            silent=False,
        )

    def test_passes_specialization_through_unchanged(self):
        """An owned specialization is forwarded, not swallowed or re-derived."""
        specialization = SpecializationFactory()

        with patch("world.checks.perception_services.perform_check_with_modifiers") as mock_perform:
            resolve_perception_check(
                self.sheet,
                level=1,
                word=DifficultyChoice.EASY,
                specialization=specialization,
            )

        mock_perform.assert_called_once_with(
            self.sheet.character,
            self.check_type,
            target_difficulty=-26,
            specialization=specialization,
            scene=None,
            silent=False,
        )

    def test_returns_perform_check_result(self):
        """The seam is a pure delegation: its return value is the roll's."""
        with patch("world.checks.perception_services.perform_check_with_modifiers") as mock_perform:
            mock_perform.return_value = "sentinel-result"
            result = resolve_perception_check(self.sheet, level=1, word=DifficultyChoice.HARD)

        assert result == "sentinel-result"

    def test_missing_check_type_raises_value_error(self):
        """If the 'Perception' CheckType is not seeded/active, fail loudly."""
        self.check_type.is_active = False
        self.check_type.save()

        with self.assertRaises(ValueError) as ctx:
            resolve_perception_check(self.sheet, level=1)
        assert PERCEPTION_CHECK_TYPE_NAME in str(ctx.exception)
