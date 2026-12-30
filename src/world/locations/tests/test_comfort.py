"""The AP-regen percentage of each comfort level (#1514).

The table is a ruling, so its values are checked here. The rest of the comfort rules are
properties in ``integration_tests/fuzz/test_comfort_properties.py``.
"""

from unittest.mock import patch

from django.db import connection
from django.test import SimpleTestCase, TestCase, tag
from django.test.utils import CaptureQueriesContext

from world.locations.character_comfort import _add_modifier_mitigation
from world.locations.constants import COMFORT_MITIGATION_TARGET_NAMES
from world.locations.services import ap_regen_multiplier_pct
from world.mechanics.factories import ModifierTargetFactory


class ComfortLevelTests(SimpleTestCase):
    def test_ap_regen_multiplier_table(self) -> None:
        assert ap_regen_multiplier_pct(5) == 0
        assert ap_regen_multiplier_pct(1) == -50
        assert ap_regen_multiplier_pct(8) == 25
        assert ap_regen_multiplier_pct(10) == 100


class ComfortModifierQueryTests(TestCase):
    @tag("regression")
    def test_modifier_targets_are_read_in_one_query(self):
        """Regression for #6118: one read covers every comfort modifier target."""
        axis, name = next(iter(COMFORT_MITIGATION_TARGET_NAMES.items()))
        ModifierTargetFactory(name=name, category__display_order=20)
        preferred = ModifierTargetFactory(name=name, category__display_order=10)
        sheet = object()
        mitigation = {axis: 2}

        with (
            patch("world.mechanics.services.get_modifier_total", return_value=3) as total,
            CaptureQueriesContext(connection) as queries,
        ):
            _add_modifier_mitigation(sheet, mitigation)

        self.assertEqual(len(queries), 1)
        total.assert_called_once_with(sheet, preferred)
        self.assertEqual(mitigation, {axis: 5})
