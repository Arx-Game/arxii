"""Fuzz: a player is never made to lose a duel to somebody who is away (#5840).

The arena duel of ``integration_tests.test_ending_a_duel_journeys``. Hypothesis draws an
order of steps: Tobias leaves, comes back, goes `afk` or idle, and Wynn presses either button
or types ``combat yield``. The issue's two rules hold after every press:

- while Tobias is away, no press gives him the win;
- "End the duel" never gives him the win, away or not.

So Tobias wins only by a press on Yield, on either seam, while he is at the keyboard.
"""

from __future__ import annotations

from unittest.mock import patch

from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from integration_tests.test_ending_a_duel_journeys import DuelInTheArena

COMINGS = ("leave", "return", "afk", "idle")
PRESSES = ("end", "yield", "telnet")


class NobodyLosesToAnAbsentPlayer(HypothesisTestCase, DuelInTheArena):
    def begin(self) -> None:
        """Both arrive afresh, with nothing left of the example before."""
        patch.stopall()
        flush_cache()
        self._mailboxes.clear()
        self._account_sessions.clear()
        self.windows.clear()
        self.arrive(self.wynn)
        self.arrive(self.tobias)

    @settings(deadline=None)
    @example(steps=["leave", "telnet"])
    @example(steps=["idle", "yield"])
    @example(steps=["afk", "afk", "end"])
    @given(steps=st.lists(st.sampled_from(COMINGS + PRESSES), min_size=1, max_size=6))
    def test_no_order_of_steps_loses_to_somebody_away(self, steps: list[str]) -> None:
        self.begin()
        connected, afk, idle = True, False, False
        for step in steps:
            if step == "leave":
                if connected:
                    self.leave(self.tobias)
                    connected = False
            elif step == "return":
                if not connected:
                    self.arrive(self.tobias)
                    connected, idle = True, False
            elif step == "afk":
                if connected:
                    self.telnet(self.tobias, "afk")
                    afk = not afk
            elif step == "idle":
                if connected:
                    self.fall_idle(self.windows[self.tobias_pk][0])
                    idle = True
            else:
                away = not connected or afk or idle
                before = self.duel().duel_winner_id
                if step == "telnet":
                    with self.captureOnCommitCallbacks(execute=True):
                        self.telnet(self.wynn, "combat yield")
                else:
                    self.press(end=step == "end")
                if away or step == "end":
                    self.assertEqual(self.duel().duel_winner_id, before, steps)
            if step == "afk" and connected:
                idle = False  # typing the command is input
