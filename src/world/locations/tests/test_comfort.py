"""The AP-regen percentage of each comfort level (#1514).

The table is a ruling, so its values are checked here. The rest of the comfort rules are
properties in ``integration_tests/fuzz/test_comfort_properties.py``.
"""

from django.test import SimpleTestCase

from world.locations.services import ap_regen_multiplier_pct


class ComfortLevelTests(SimpleTestCase):
    def test_ap_regen_multiplier_table(self) -> None:
        assert ap_regen_multiplier_pct(5) == 0
        assert ap_regen_multiplier_pct(1) == -50
        assert ap_regen_multiplier_pct(8) == 25
        assert ap_regen_multiplier_pct(10) == 100
