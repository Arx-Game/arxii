"""Fuzz: a card's percent on a condition, as properties (#5381).

The maintainer's rules, from the issue:

    97. "Shameless is immune through a build rate of minus 100% on Embarrassed, Humiliated
    and Shamed. The condition never gains a point on the character, so it never lands. The
    condition code's rule of 'no binary immunity' stays as written."

    "Vainglorious ... embarrassment advances twice as fast."

    "A card's smaller penalty for a condition" (the ledger row for High Functioning Addict
    and Hubris).

    #5579: "A card that gives -100 on Spotless's fade rate keeps Spotless on its holder.
    A card that gives +100 on a condition's fade rate makes that condition fade twice as
    fast." and "The scaled amount rounds up, as the build rate does, so only a total of
    -100 or lower stops the fade."

Percentages add before they scale. The statements below are those sentences; none is read
back from the code. The arithmetic is pure, so nothing here touches the database.
"""

from __future__ import annotations

from django.test import SimpleTestCase
from hypothesis import example, given, strategies as st

from world.conditions.services import decay_at_fade_rate, severity_at_build_rate
from world.mechanics.levers import scale_by_percent

#: A gain of severity: a single point up to a large jump.
gains = st.integers(1, 500)
#: What one card, or several together, do to a rate.
percents = st.integers(-400, 400)
penalties = st.integers(-200, -1)


class BuildRateProperties(SimpleTestCase):
    @given(gains, st.integers(-400, -100))
    @example(1, -100)
    def test_a_total_of_minus_100_or_lower_gains_nothing(self, gain: int, percent: int) -> None:
        self.assertEqual(severity_at_build_rate(gain, percent), 0)

    @given(gains, st.integers(-99, 400))
    @example(1, -99)
    def test_any_rate_above_minus_100_gains_at_least_a_point(self, gain: int, percent: int) -> None:
        """Only -100 or lower is immunity: a slower build still builds."""
        self.assertGreaterEqual(severity_at_build_rate(gain, percent), 1)

    @given(gains)
    def test_plus_100_is_twice_as_fast_and_no_card_changes_nothing(self, gain: int) -> None:
        self.assertEqual(severity_at_build_rate(gain, 100), 2 * gain)
        self.assertEqual(severity_at_build_rate(gain, 0), gain)

    @given(gains, percents, percents)
    def test_a_higher_rate_never_gains_less(self, gain: int, one: int, other: int) -> None:
        low, high = sorted((one, other))
        self.assertLessEqual(severity_at_build_rate(gain, low), severity_at_build_rate(gain, high))

    @given(gains, st.integers(-99, 400))
    def test_the_gain_is_the_exact_share_rounded_up(self, gain: int, percent: int) -> None:
        """Never more than one point above the exact share, and never below it."""
        landed = severity_at_build_rate(gain, percent)
        exact_hundredths = gain * (100 + percent)
        self.assertGreaterEqual(landed * 100, exact_hundredths)
        self.assertLess(landed * 100, exact_hundredths + 100)


#: What the daily fade job takes off a condition for a bearer with no card.
daily_fades = st.integers(1, 100)


class FadeRateProperties(SimpleTestCase):
    @given(daily_fades, st.integers(-400, -100))
    @example(1, -100)
    def test_a_total_of_minus_100_or_lower_never_fades(self, fade: int, percent: int) -> None:
        self.assertEqual(decay_at_fade_rate(fade, percent), 0)

    @given(daily_fades, st.integers(-99, 400))
    @example(1, -99)
    def test_any_rate_above_minus_100_still_fades(self, fade: int, percent: int) -> None:
        """Only -100 or lower stops the fade: a slower fade takes at least a point a day."""
        self.assertGreaterEqual(decay_at_fade_rate(fade, percent), 1)

    @given(daily_fades)
    def test_plus_100_is_twice_as_fast_and_no_card_changes_nothing(self, fade: int) -> None:
        self.assertEqual(decay_at_fade_rate(fade, 100), 2 * fade)
        self.assertEqual(decay_at_fade_rate(fade, 0), fade)

    @given(daily_fades, percents, percents)
    def test_a_higher_rate_never_fades_less(self, fade: int, one: int, other: int) -> None:
        low, high = sorted((one, other))
        self.assertLessEqual(decay_at_fade_rate(fade, low), decay_at_fade_rate(fade, high))

    @given(daily_fades, st.integers(-99, 400))
    def test_the_fade_is_the_exact_share_rounded_up(self, fade: int, percent: int) -> None:
        taken = decay_at_fade_rate(fade, percent)
        exact_hundredths = fade * (100 + percent)
        self.assertGreaterEqual(taken * 100, exact_hundredths)
        self.assertLess(taken * 100, exact_hundredths + 100)


def scaled_check_penalty(penalty: int, percent: int) -> int:
    """A check penalty (below 0) after a card's percent, as the conditions service reads it:
    the size of the penalty is scaled and the sign kept."""
    return -scale_by_percent(-penalty, percent)


class PenaltyPercentProperties(SimpleTestCase):
    @given(penalties, st.integers(-400, -100))
    def test_at_minus_100_or_lower_no_penalty_is_left(self, penalty: int, percent: int) -> None:
        self.assertEqual(scaled_check_penalty(penalty, percent), 0)

    @given(penalties, percents)
    def test_a_penalty_never_becomes_a_bonus(self, penalty: int, percent: int) -> None:
        self.assertLessEqual(scaled_check_penalty(penalty, percent), 0)

    @given(st.integers(-100, -1))
    def test_minus_50_halves_an_even_penalty_and_plus_100_doubles_any(self, half: int) -> None:
        self.assertEqual(scaled_check_penalty(2 * half, -50), half)
        self.assertEqual(scaled_check_penalty(half, 100), 2 * half)
        self.assertEqual(scaled_check_penalty(half, 0), half)

    @given(penalties, percents, percents)
    def test_a_higher_percent_never_makes_a_penalty_lighter(
        self, penalty: int, one: int, other: int
    ) -> None:
        low, high = sorted((one, other))
        self.assertGreaterEqual(
            scaled_check_penalty(penalty, low), scaled_check_penalty(penalty, high)
        )
