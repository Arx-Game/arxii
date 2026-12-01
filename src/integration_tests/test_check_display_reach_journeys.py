"""Journeys for who a check's wheel and line reach, and the name they carry (#5373).

A roll is public: whoever reads the line that reports a roll reads the wheel for it too, and
a check made for one character is named by its category, never by that character's sheet id.
"""

from __future__ import annotations

from django.test import tag

from integration_tests import test_standoff_ending_journeys as standoff_base
from integration_tests.harness import JourneyCase


class _Wheels(JourneyCase):
    """Reads the ``roulette_result`` frames a character was sent."""

    def wheels_sent_to(self, character) -> list[dict]:
        return [
            kwargs["roulette_result"][1]
            for _args, kwargs in self.mailbox(character).calls
            if "roulette_result" in kwargs
        ]


@tag("regression")
class AStandoffTermsWheelReachesTheRoom(standoff_base.StandoffEndingBase, _Wheels):
    """Ysmay names terms to the Roadside Toughs while Corin stands at the gate."""

    def test_the_wheel_for_her_terms_reaches_the_onlooker_as_well_as_her(self) -> None:
        """Regression for #5373. The wheel for a standoff's terms went to the roller alone."""
        self.say(self.success)
        self.assertEqual(len(self.wheels_sent_to(self.ysmay)), 1)
        onlooker = self.wheels_sent_to(self.corin)
        self.assertEqual(len(onlooker), 1)
        self.assertEqual(onlooker[0]["roller_name"], "Ysmay")
