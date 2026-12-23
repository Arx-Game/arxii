"""Tests for SpeciesGiftGrant through-model (#1580)."""

from django.core.exceptions import ValidationError
from django.test import TestCase

from world.conditions.factories import ConditionTemplateFactory
from world.magic.constants import GiftKind
from world.magic.factories import GiftFactory
from world.species.factories import SpeciesFactory
from world.species.models import SpeciesGiftGrant


class SpeciesGiftGrantModelTests(TestCase):
    """Tests for the SpeciesGiftGrant through-model."""

    @classmethod
    def setUpTestData(cls):
        cls.species = SpeciesFactory(name="TestVampire")
        cls.minor_gift = GiftFactory(name="Nocturnal Sight", kind=GiftKind.MINOR)
        cls.major_gift = GiftFactory(name="Shadow Majesty", kind=GiftKind.MAJOR)
        cls.drawback = ConditionTemplateFactory(name="Sunlight Vulnerability")

    def test_grant_rejects_major_gift(self):
        """A grant whose gift.kind == MAJOR should raise ValidationError on full_clean()."""
        grant = SpeciesGiftGrant(species=self.species, gift=self.major_gift)
        with self.assertRaises(ValidationError) as ctx:
            grant.full_clean()
        self.assertIn("gift", ctx.exception.message_dict)
