"""An unmet RelationshipRequirement never names the other party (#2116, #3957).

What it counts is ``integration_tests/fuzz/test_unlock_requirement_properties``.
"""

from __future__ import annotations

from django.test import TestCase

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.classes.factories import CharacterClassFactory
from world.progression.models import ClassLevelUnlock, RelationshipRequirement
from world.relationships.factories import (
    CharacterRelationshipFactory,
    RelationshipLabelFactory,
    RelationshipTypeFactory,
)


class RelationshipRequirementNoLeakTests(TestCase):
    """Unmet text renders only the authored gate + the character's own progress."""

    @classmethod
    def setUpTestData(cls):
        cls.character_class = CharacterClassFactory()
        cls.unlock = ClassLevelUnlock.objects.create(
            character_class=cls.character_class, target_level=4
        )
        cls.type = RelationshipTypeFactory(name="Secretive")

    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()
        self.character = self.sheet.character
        self.sheet = CharacterSheetFactory(character=self.character)
        self.other_sheet = CharacterSheetFactory(character=CharacterFactory(db_key="OtherParty"))

    def test_unmet_message_never_names_other_character(self) -> None:
        relationship = CharacterRelationshipFactory(
            source=self.sheet, target=self.other_sheet, is_active=True, tier=1
        )
        RelationshipLabelFactory(relationship=relationship, type=self.type)
        req = RelationshipRequirement.objects.create(
            class_level_unlock=self.unlock,
            required_type=self.type,
            minimum_tier=3,
            minimum_count=1,
        )
        met, message = req.is_met_by_character(self.character)
        assert met is False
        assert "OtherParty" not in message
