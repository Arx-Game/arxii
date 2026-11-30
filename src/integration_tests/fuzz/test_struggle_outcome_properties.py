"""Fuzz: the struggle rolls' default outcome rows and the graded resists (#5353).

The maintainer's rulings (2026-11-30):

    1. "Outcome rows staff author say what each result does to severity (free, ease by an
    amount, hold, worsen by an amount). Defaults reproduce today's behaviour."

    5. "resisting a condition as it is laid on her sets how much of it lands (a great roll
    blocks it, a middling one lands it at lower severity, a bad one lands it full); holding
    back while feeding likewise grades how much of the feeding lands."

    6. "Severity is the struggle meter ... at zero she is free."

The properties: across any two outcomes, the better one is never worse for her, on every
default table; a share of a condition that lands at all lands at severity 1 or more and never
more than in full; and a partial slip while feeding takes at least her choice and never more
than everything.
"""

from __future__ import annotations

from hypothesis import example, given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.conditions.constants import BreakFreeOutcome
from world.conditions.services import _landed_severity
from world.conditions.struggle_outcomes import (
    default_application_resist,
    default_break_free,
    default_feeding_restraint,
    default_rally,
)
from world.magic.services.feeding import FeedMode, _feed_take

levels = st.integers(-4, 5)

#: Best for her first.
_BREAK_FREE_ORDER = (
    BreakFreeOutcome.SHATTERED,
    BreakFreeOutcome.WEAKENED,
    BreakFreeOutcome.HELD,
    BreakFreeOutcome.STRENGTHENED,
)


def _break_free_rank(level: int) -> tuple[int, int]:
    """How good a Break Free default is for her: lower is better."""
    row = default_break_free(level)
    rank = _BREAK_FREE_ORDER.index(row["result"])
    amount = row["severity_amount"]
    # A bigger ease is better; a bigger worsening is worse.
    return rank, -amount if row["result"] == BreakFreeOutcome.WEAKENED else amount


class TheDefaultsNeverPunishABetterRoll(HypothesisTestCase):
    @given(levels, levels)
    @example(1, 2)
    @example(-2, -1)
    def test_a_better_break_free_is_never_worse_for_her(self, low: int, high: int) -> None:
        low, high = sorted((low, high))
        self.assertLessEqual(_break_free_rank(high), _break_free_rank(low))

    @given(levels, levels)
    def test_a_better_rally_never_gives_her_less(self, low: int, high: int) -> None:
        low, high = sorted((low, high))
        worse, better = default_rally(low), default_rally(high)
        for column in ("lands", "breaks_free_now", "inspires", "restores_summon_morale"):
            self.assertLessEqual(worse[column], better[column], column)
        self.assertLessEqual(worse["break_free_bonus"], better["break_free_bonus"])

    @given(levels, levels)
    def test_a_better_resist_never_lands_more(self, low: int, high: int) -> None:
        low, high = sorted((low, high))
        self.assertGreaterEqual(
            default_application_resist(low)["lands_percent"],
            default_application_resist(high)["lands_percent"],
        )
        self.assertGreaterEqual(
            default_feeding_restraint(low)["overrun_percent"],
            default_feeding_restraint(high)["overrun_percent"],
        )


class AGradedResistLandsAShare(HypothesisTestCase):
    @given(st.integers(1, 50), st.integers(1, 100))
    @example(1, 50)
    @example(4, 50)
    def test_a_share_lands_between_one_and_in_full(self, severity: int, percent: int) -> None:
        landed = _landed_severity(severity, percent)
        self.assertGreaterEqual(landed, 1)
        self.assertLessEqual(landed, severity)

    @given(st.sampled_from([FeedMode.SIP, FeedMode.DRINK]), st.integers(0, 40), st.integers(0, 99))
    def test_a_slip_takes_at_least_her_choice_and_never_more_than_all(
        self, mode: str, available: int, overrun: int
    ) -> None:
        chosen = _feed_take(mode, available, 0)
        taken = _feed_take(mode, available, overrun)
        self.assertGreaterEqual(taken, chosen)
        self.assertLessEqual(taken, available)
