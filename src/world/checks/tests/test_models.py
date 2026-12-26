"""A check type's capability weight is found again by its natural key."""

from decimal import Decimal

from django.test import TestCase

from world.checks.factories import CheckTypeCapabilityModifierFactory, CheckTypeFactory
from world.checks.models import CheckTypeCapabilityModifier
from world.conditions.factories import CapabilityTypeFactory


class CheckTypeCapabilityModifierTests(TestCase):
    """Test CheckTypeCapabilityModifier model."""

    @classmethod
    def setUpTestData(cls):
        cls.check_type = CheckTypeFactory(name="Balance")
        cls.movement = CapabilityTypeFactory(name="test_movement_ctcm")

    def test_natural_key_round_trip(self):
        ctcm = CheckTypeCapabilityModifierFactory(
            check_type=self.check_type, capability=self.movement, weight=Decimal("1.0")
        )
        nk = ctcm.natural_key()
        fetched = CheckTypeCapabilityModifier.objects.get_by_natural_key(*nk)
        assert fetched.pk == ctcm.pk
