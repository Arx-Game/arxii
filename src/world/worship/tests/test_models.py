"""Model tests for the worship foundation (#2355)."""

from django.db import transaction
from django.db.models import ProtectedError
from django.test import TestCase

from world.codex.factories import CodexEntryFactory
from world.worship.constants import BeingRelationshipValence
from world.worship.factories import WorshippedBeingFactory
from world.worship.models import BeingRelationship


class WorshipModelTests(TestCase):
    def test_bound_codex_entry_is_protected(self) -> None:
        """PROTECT: deleting a linked entry must not silently orphan the being's
        Codex link, matching Gift/Technique/HouseCharterOption's own codex_entry."""
        entry = CodexEntryFactory()
        WorshippedBeingFactory(codex_entry=entry)
        with transaction.atomic(), self.assertRaises(ProtectedError):
            entry.delete()


class BeingRelationshipTests(TestCase):
    def test_relationship_has_only_public_stories(self) -> None:
        fleshreaper = WorshippedBeingFactory(name="Fleshreaper")
        leviathan = WorshippedBeingFactory(name="Leviathan")
        rel = BeingRelationship.objects.create(
            being_a=fleshreaper,
            being_b=leviathan,
            valence=BeingRelationshipValence.ALLY,
            story_from_a="Old friends since before the Godswar.",
        )
        self.assertEqual(rel.story_from(fleshreaper.pk), "Old friends since before the Godswar.")
        self.assertEqual(rel.story_from(leviathan.pk), "")
        self.assertFalse(hasattr(rel, "hidden_truth"))
