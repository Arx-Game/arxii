"""A codex requirement read for a character with no sheet (#2603).

What each requirement asks is ``integration_tests/fuzz/test_unlock_requirement_properties``.
"""

from django.test import TestCase

from evennia_extensions.factories import CharacterFactory
from world.classes.factories import (
    PathFactory,
)
from world.codex.factories import CodexEntryFactory
from world.progression.models import (
    CodexKnowledgeRequirement,
)


class CodexKnowledgeRequirementTests(TestCase):
    """Tests for CodexKnowledgeRequirement gating (#2603)."""

    def test_is_met_degrades_gracefully_without_sheet(self):
        """is_met_by_character returns False (not crash) when no CharacterSheet."""
        path = PathFactory()
        entry = CodexEntryFactory()
        req = CodexKnowledgeRequirement.objects.create(path=path, codex_entry=entry, is_active=True)
        bare_obj = CharacterFactory()
        met, msg = req.is_met_by_character(bare_obj)
        self.assertFalse(met)
        self.assertIn(entry.name, msg)
