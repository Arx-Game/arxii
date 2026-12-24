from decimal import Decimal

from django.test import TestCase

from world.forms.factories import BuildFactory
from world.forms.services import calculate_weight


class CalculateWeightTest(TestCase):
    def test_weight_rounds_to_int(self):
        # 71 inches x 2.5 = 177.5 -> 177. No document says which way a half pound goes.
        athletic = BuildFactory(name="athletic", weight_factor=Decimal("2.5"))
        self.assertEqual(calculate_weight(71, athletic), 177)
