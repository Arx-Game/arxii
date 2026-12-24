"""Tests for distinctions serializers."""

from django.test import TestCase

from world.codex.factories import CodexEntryFactory
from world.distinctions.factories import DistinctionFactory
from world.distinctions.serializers import (
    DistinctionDetailSerializer,
)
from world.mechanics.factories import ModifierTargetFactory


class DistinctionDetailSerializerTest(TestCase):
    """Tests for DistinctionDetailSerializer."""

    @classmethod
    def setUpTestData(cls):
        """Set up test data."""
        cls.modifier_target = ModifierTargetFactory(name="Charm")
        cls.distinction = DistinctionFactory(name="Charming")

    def test_detail_includes_codex_entry_ids_from_grant_table(self):
        """DistinctionDetailSerializer surfaces codex_entry_ids via DistinctionCodexGrant."""
        from world.codex.models import DistinctionCodexGrant

        entry = CodexEntryFactory(name="Distinction Lore")
        DistinctionCodexGrant.objects.create(distinction=self.distinction, entry=entry)
        self.distinction.cached_codex_grants  # noqa: B018

        serializer = DistinctionDetailSerializer(self.distinction)
        data = serializer.data

        self.assertIn("codex_entry_ids", data)
        self.assertEqual(data["codex_entry_ids"], [entry.id])
