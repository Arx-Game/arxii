"""Model tests for the ties shape (#3957): labels, depth, tiers, gauges."""

from django.db import IntegrityError
from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.relationships.constants import TypeValence
from world.relationships.factories import (
    CharacterRelationshipFactory,
    RelationshipTierFactory,
    RelationshipTypeFactory,
)
from world.relationships.models import CharacterRelationship, RelationshipType


class RelationshipTypeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.friend = RelationshipTypeFactory(name="Friend", valence=TypeValence.WARM)

    def test_natural_key_is_name(self):
        self.assertEqual(RelationshipType.objects.get_by_natural_key("Friend").pk, self.friend.pk)


class CharacterRelationshipDepthTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.a = CharacterSheetFactory()
        cls.b = CharacterSheetFactory()
        cls.ab = CharacterRelationshipFactory(
            source=cls.a, target=cls.b, scene_depth=48, invested_depth=184
        )
        cls.ba = CharacterRelationshipFactory(
            source=cls.b, target=cls.a, scene_depth=48, invested_depth=60
        )
        RelationshipTierFactory(tier_number=1, depth_threshold=25)
        RelationshipTierFactory(tier_number=2, depth_threshold=100)
        RelationshipTierFactory(tier_number=3, depth_threshold=500)

    def test_self_relationship_rejected(self):
        with self.assertRaises(IntegrityError):
            CharacterRelationship.objects.create(source=self.a, target=self.a)

    def test_reverse_row(self):
        self.assertEqual(self.ab.reverse.pk, self.ba.pk)
        lone = CharacterRelationshipFactory(source=self.a, target=CharacterSheetFactory())
        self.assertIsNone(lone.reverse)

    def test_next_tier_reads_the_ladder(self):
        self.ab.tier = 2
        self.assertEqual(self.ab.next_tier().tier_number, 3)
        self.ab.tier = 3
        self.assertIsNone(self.ab.next_tier())


class GrowthConfigTests(TestCase):
    def test_capstone_needs_entry_unless_ritual(self):
        from world.relationships.models import RelationshipCapstone

        side = CharacterRelationshipFactory()
        with self.assertRaises(IntegrityError):
            RelationshipCapstone.objects.create(relationship=side, tier_claimed=1)
