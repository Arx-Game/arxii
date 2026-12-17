"""Journeys for ``trap disarm <trap>`` (#5350): Kell types the line in a room with traps.

A trap is named among those she sees here: a plain one by its name in any case, a hidden one
only once she has detected it. A name no trap here answers is the shared not-found line.
"""

from __future__ import annotations

from integration_tests.harness import JourneyCase
from world.checks.test_helpers import force_check_outcome
from world.room_features.factories import TrapFactory
from world.traits.factories import CheckSystemSetupFactory
from world.traits.models import CheckOutcome


class DisarmingATrap(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        self.room = self.make_room("The Lantern")
        self.kell = self.make_player("Kell", room=self.room)
        self.success = CheckOutcome.objects.get(name="Success")

    def disarm(self, line: str) -> str:
        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(self.success):
            return self.telnet(self.kell, line)

    def test_a_trap_in_view_is_disarmed_by_its_name_in_any_case(self) -> None:
        trap = TrapFactory(room_profile__objectdb=self.room, name="Obvious Snare", is_hidden=False)

        told = self.disarm("trap disarm obvious snare")

        self.assertIn("You disarm Obvious Snare.", told)
        trap.refresh_from_db()
        self.assertFalse(trap.is_armed)

    def test_a_trap_no_one_here_answers_to_is_not_found(self) -> None:
        trap = TrapFactory(room_profile__objectdb=self.room, name="Obvious Snare", is_hidden=False)

        told = self.disarm("trap disarm Nonexistent Trap")

        self.assertIn("'Nonexistent Trap' not found.", told)
        trap.refresh_from_db()
        self.assertTrue(trap.is_armed)

    def test_a_hidden_trap_cannot_be_named_until_she_has_detected_it(self) -> None:
        trap = TrapFactory(room_profile__objectdb=self.room, name="Hidden Pit", is_hidden=True)

        self.assertIn("'Hidden Pit' not found.", self.disarm("trap disarm Hidden Pit"))
        trap.refresh_from_db()
        self.assertTrue(trap.is_armed)

        trap.detected_by.add(self.kell.sheet_data)
        self.assertIn("You disarm Hidden Pit.", self.disarm("trap disarm Hidden Pit"))

    def test_naming_no_trap_shows_the_usage(self) -> None:
        self.assertIn("trap disarm <trap>", self.disarm("trap disarm"))
