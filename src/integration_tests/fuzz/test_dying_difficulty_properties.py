"""Fuzz: how hard it is to stay up, stay alive, shake off a wound, and wake (#5405, #2287).

The rules are the ones ``VitalsConsequenceConfig`` and the four difficulty functions state:

    A knockout check is asked at 20% health or less, a death check at 0 or less, a wound check
    when one blow does half of maximum health or more. "Returns 0 if above threshold (no check
    needed)."
    "The check starts the config's number of levels above [the scene's level] and scales from
    there", by the config's tenths of a level's width for each percentage point past the
    threshold.
    A wake check "scales up with missing health and eases per round spent unconscious, floored
    at 0 - an untended character trends toward waking, never away from it".

Every knob is drawn, because staff tune them "without a code deploy". The level ladder is the
doubling one, so a step sized at the wrong level gives a different number.

Health and maximum are whole numbers, as the game stores them. The oracle divides them as whole
numbers and drops what is left of a point; the code takes a float share.
"""

from __future__ import annotations

from fractions import Fraction

from django.test import tag
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.checks.modifier_models import LevelTier
from world.checks.test_helpers import DOUBLING_LADDER, seed_doubling_ladder
from world.vitals.services import (
    calculate_death_difficulty,
    calculate_knockout_difficulty,
    calculate_wake_difficulty,
    calculate_wound_difficulty,
    get_vitals_consequence_config,
)

scene_levels = st.integers(1, 5)
levels_above = st.integers(0, 3)
tenths = st.integers(0, 25)
maximums = st.integers(1, 500)


def start_of(level: int) -> int:
    """The points a check at ``level`` begins from: the ladder's own row."""
    return DOUBLING_LADDER[level - 1]


def steps(level: int, points: int, tenths_each: int) -> int:
    """``points`` steps of ``tenths_each`` tenths of ``level``'s width, halves rounded up."""
    width = DOUBLING_LADDER[level] - DOUBLING_LADDER[level - 1]
    return int(Fraction(points * tenths_each * width, 10) + Fraction(1, 2))


class HowHardTheCheckIs(HypothesisTestCase):
    """Each check, over the health, the scene's level and staff's settings."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_doubling_ladder()
        # The bonus points of a tier are another rule's: here a level is its own row and no more.
        LevelTier.objects.all().delete()

    def _tune(self, **knobs: int) -> None:
        flush_cache()
        config = get_vitals_consequence_config()
        for field, value in knobs.items():
            setattr(config, field, value)
        config.save(update_fields=list(knobs))
        # The reader must see what is stored, never this instance.
        flush_cache()

    @tag("regression")
    @settings(max_examples=60)
    @given(
        maximum=maximums,
        share=st.integers(-100, 100),
        level=scene_levels,
        above=levels_above,
        each=tenths,
    )
    @example(maximum=100, share=20, level=1, above=0, each=6)
    @example(maximum=100, share=21, level=1, above=0, each=6)
    @example(maximum=100, share=-70, level=1, above=0, each=6)
    def test_a_knockout_check_starts_at_twenty_percent_and_hardens_below_it(
        self, maximum: int, share: int, level: int, above: int, each: int
    ) -> None:
        """Regression for #5676. The last percentage point was dropped at some shares below 0.

        Damage never asks this check below 0 health, so no player met that. The rule is one.
        """
        self._tune(knockout_base_difficulty_level=above, knockout_scaling_per_percent_tenths=each)
        health = maximum * share // 100

        asked = calculate_knockout_difficulty(health_pct=health / maximum, level=level)

        anchor = level + above
        points = (20 * maximum - 100 * health) // maximum
        assert asked == (
            start_of(anchor) + steps(anchor, points, each) if 5 * health <= maximum else 0
        )

    @tag("regression")
    @settings(max_examples=60)
    @given(
        maximum=maximums,
        share=st.integers(-300, 100),
        level=scene_levels,
        above=levels_above,
        each=tenths,
    )
    @example(maximum=100, share=0, level=1, above=1, each=10)
    @example(maximum=100, share=1, level=1, above=1, each=10)
    @example(maximum=100, share=-29, level=1, above=1, each=10)
    @example(maximum=190, share=-58, level=1, above=1, each=10)
    def test_a_death_check_starts_at_no_health_and_hardens_below_it(
        self, maximum: int, share: int, level: int, above: int, each: int
    ) -> None:
        """Regression for #5676. At 29 below 0 of 100 the check was asked as if at 28."""
        self._tune(death_base_difficulty_level=above, death_scaling_per_percent_tenths=each)
        health = maximum * share // 100

        asked = calculate_death_difficulty(health_pct=health / maximum, level=level)

        anchor = level + above
        points = 100 * -health // maximum
        assert asked == (start_of(anchor) + steps(anchor, points, each) if health <= 0 else 0)

    @tag("regression")
    @settings(max_examples=60)
    @given(
        maximum=maximums,
        share=st.integers(0, 200),
        level=scene_levels,
        above=levels_above,
        each=tenths,
    )
    @example(maximum=100, share=49, level=1, above=0, each=4)
    @example(maximum=100, share=50, level=1, above=0, each=4)
    @example(maximum=100, share=57, level=1, above=0, each=4)
    @example(maximum=190, share=58, level=1, above=0, each=10)
    def test_a_wound_check_starts_at_half_of_maximum_health_and_hardens_above_it(
        self, maximum: int, share: int, level: int, above: int, each: int
    ) -> None:
        """Regression for #5676. A blow of 57% of maximum health was read as 56%.

        110 of 190 is 57.9%, which is 57 whole points and not 58.
        """
        self._tune(wound_base_difficulty_level=above, wound_scaling_per_percent_tenths=each)
        damage = maximum * share // 100

        asked = calculate_wound_difficulty(damage=damage, max_health=maximum, level=level)

        anchor = level + above
        points = (100 * damage - 50 * maximum) // maximum
        assert asked == (
            start_of(anchor) + steps(anchor, points, each) if 2 * damage >= maximum else 0
        )

    @given(damage=st.integers(0, 500), level=scene_levels)
    def test_a_body_with_no_maximum_health_is_asked_no_wound_check(
        self, damage: int, level: int
    ) -> None:
        flush_cache()
        assert calculate_wound_difficulty(damage=damage, max_health=0, level=level) == 0

    @tag("regression")
    @settings(max_examples=80)
    @given(
        maximum=maximums,
        share=st.integers(0, 100),
        rounds=st.integers(0, 200),
        level=scene_levels,
        above=levels_above,
        each=tenths,
        ease=tenths,
    )
    @example(maximum=100, share=100, rounds=0, level=1, above=0, each=2, ease=4)
    @example(maximum=100, share=100, rounds=10_000, level=1, above=0, each=2, ease=4)
    @example(maximum=100, share=34, rounds=0, level=1, above=0, each=10, ease=4)
    def test_waking_is_harder_hurt_and_easier_each_round_and_never_below_nothing(  # noqa: PLR0913
        self, maximum: int, share: int, rounds: int, level: int, above: int, each: int, ease: int
    ) -> None:
        """Regression for #5676. At some health values the last percentage point was dropped."""
        self._tune(
            wake_base_difficulty_level=above,
            wake_scaling_per_percent_tenths=each,
            wake_ease_per_round_tenths=ease,
        )
        health = maximum * share // 100

        asked = calculate_wake_difficulty(
            health_pct=health / maximum, rounds_elapsed=rounds, level=level
        )

        anchor = level + above
        hurt = steps(anchor, 100 * (maximum - health) // maximum, each)
        eased = steps(anchor, rounds, ease)
        assert asked == max(0, start_of(anchor) + hurt - eased)
