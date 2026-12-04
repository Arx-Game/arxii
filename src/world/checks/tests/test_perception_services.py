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


# Level 1 on the standard ladder: Easy is -16, Normal 0 and Hard 26.
class ResolvePerceptionCheckTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        ensure_level_ladder()
        cls.sheet = CharacterSheetFactory()
        cls.check_type = CheckTypeFactory(name=PERCEPTION_CHECK_TYPE_NAME)

    def test_passes_character_check_type_and_difficulty_to_perform_check(self):
        """The seam resolves the seeded Perception CheckType; the default word is Normal."""
        with patch("world.checks.perception_services.perform_check") as mock_perform:
            resolve_perception_check(self.sheet, level=1)

        mock_perform.assert_called_once_with(
            self.sheet.character,
            self.check_type,
            target_difficulty=0,
            specialization=None,
        )

    def test_passes_specialization_through_unchanged(self):
        """An owned specialization is forwarded, not swallowed or re-derived."""
        specialization = SpecializationFactory()

        with patch("world.checks.perception_services.perform_check") as mock_perform:
            resolve_perception_check(
                self.sheet,
                level=1,
                word=DifficultyChoice.EASY,
                specialization=specialization,
            )

        mock_perform.assert_called_once_with(
            self.sheet.character,
            self.check_type,
            target_difficulty=-16,
            specialization=specialization,
        )

    def test_returns_perform_check_result(self):
        """The seam is a pure delegation — its return value IS perform_check's."""
        with patch("world.checks.perception_services.perform_check") as mock_perform:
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


class PerceptionDifficultyWordTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        ensure_level_ladder()
        cls.sheet = CharacterSheetFactory()
        CheckTypeFactory(name=PERCEPTION_CHECK_TYPE_NAME)

    def test_a_harder_word_asks_more(self):
        """Easy < Normal < Hard at the same level."""
        asked = []
        with patch("world.checks.perception_services.perform_check") as mock_perform:
            for word in (DifficultyChoice.EASY, DifficultyChoice.NORMAL, DifficultyChoice.HARD):
                resolve_perception_check(self.sheet, level=1, word=word)
                asked.append(mock_perform.call_args.kwargs["target_difficulty"])

        assert asked == [-16, 0, 26]
