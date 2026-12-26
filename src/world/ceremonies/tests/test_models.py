"""Model tests for the ceremonies framework (#2289)."""

from django.test import TestCase

from world.ceremonies.factories import (
    CeremonyFactory,
)


class CeremonyModelTests(TestCase):
    def test_is_twisted_property(self) -> None:
        from world.worship.factories import WorshippedBeingFactory

        open_rite = CeremonyFactory()
        self.assertFalse(open_rite.is_twisted)
        twisted = CeremonyFactory(presented_being=WorshippedBeingFactory())
        self.assertTrue(twisted.is_twisted)
