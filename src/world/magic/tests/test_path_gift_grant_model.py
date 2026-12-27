"""Tests for the PathGiftGrant model (#1579, ADR-0055).

PathGiftGrant authors the (Path x Gift) -> curated starter technique set that a
character receives when they cross into a path.
"""

from django.db import IntegrityError, transaction
from django.test import TestCase

from world.classes.factories import PathFactory
from world.magic.factories import GiftFactory
from world.magic.models import PathGiftGrant


class PathGiftGrantModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.path = PathFactory(name="Steel Warden")
        cls.gift = GiftFactory(name="Pyromancy")

    def test_str(self):
        grant = PathGiftGrant.objects.create(path=self.path, gift=self.gift)
        self.assertEqual(str(grant), f"{self.path} grants {self.gift}")

    def test_unique_per_path_and_gift(self):
        PathGiftGrant.objects.create(path=self.path, gift=self.gift)
        with self.assertRaises(IntegrityError), transaction.atomic():
            PathGiftGrant.objects.create(path=self.path, gift=self.gift)
