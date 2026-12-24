"""The one bump rule no player can reach (#1699): every way in refuses a self-target first.

The rest are journeys: ``integration_tests/test_keeping_ties_journeys.py``."""

from django.core.exceptions import ValidationError
from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.relationships.services import apply_relationship_bump
from world.scenes.factories import InteractionFactory


class ApplyRelationshipBumpTests(TestCase):
    """Service-level behavior of apply_relationship_bump (#3957: gauges, not tracks)."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.source = CharacterSheetFactory()
        cls.interaction = InteractionFactory()

    def test_self_target_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            apply_relationship_bump(
                source=self.source.primary_persona,
                target=self.source.primary_persona,
                interaction=self.interaction,
                valence=1,
            )
