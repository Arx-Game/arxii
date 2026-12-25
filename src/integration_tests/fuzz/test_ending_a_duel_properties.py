"""Fuzz: a player is never made to lose a duel to somebody who is away (#5840).

The arena duel of ``integration_tests.test_ending_a_duel_journeys``. Hypothesis draws an
order of steps: Tobias leaves, comes back, goes `afk` or idle, and Wynn presses either button
or types ``combat yield``. After every press:

- while Tobias is away, no press gives him the win;
- "End the duel" never gives him the win, away or not;
- a press on Yield, on either seam, while he is at the keyboard gives him the win as before.
"""

from __future__ import annotations

from unittest.mock import patch

from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from integration_tests.test_ending_a_duel_journeys import DuelInTheArena
from world.scenes.constants import RoundStatus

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

    def come_or_go(self, step: str) -> None:
        """Tobias does ``step``; a player with no connection can do nothing but return."""
        if step == "return":
            if not self.connected:
                self.arrive(self.tobias)
                self.connected, self.idle = True, False
            return
        if not self.connected:
            return
        if step == "leave":
            self.leave(self.tobias)
            self.connected = False
        elif step == "idle":
            self.fall_idle(self.windows[self.tobias_pk][0])
            self.idle = True
        else:
            self.telnet(self.tobias, "afk")
            # A typed line is input; the harness's handler call skips that stamp.
            self.windows[self.tobias_pk][0].update_session_counters()
            self.afk, self.idle = not self.afk, False

    def press_and_check(self, step: str, steps: list[str]) -> None:
        away = not self.connected or self.afk or self.idle
        winner = self.duel().duel_winner_id
        if self.duel().status != RoundStatus.COMPLETED and not away and step != "end":
            winner = self.tobias.sheet_data.pk
        if step == "telnet":
            with self.captureOnCommitCallbacks(execute=True):
                self.telnet(self.wynn, "combat yield")
        else:
            self.press(end=step == "end")
        self.assertEqual(self.duel().duel_winner_id, winner, steps)

    @settings(deadline=None)
    @example(steps=["leave", "telnet"])
    @example(steps=["idle", "yield"])
    @example(steps=["afk", "afk", "end"])
    @given(steps=st.lists(st.sampled_from(COMINGS + PRESSES), min_size=1, max_size=6))
    def test_no_order_of_steps_loses_to_somebody_away(self, steps: list[str]) -> None:
        self.begin()
        self.connected, self.afk, self.idle = True, False, False
        for step in steps:
            if step in PRESSES:
                self.press_and_check(step, steps)
            else:
                self.come_or_go(step)
