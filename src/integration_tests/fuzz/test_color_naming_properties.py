"""Fuzz: how an exact color is named and kept to the allowed colors (#5611), as properties.

The rules, from the issue's Decisions:

    "A color's name must match the color." (the maintainer, 2026-12-07: "I could take a
    clearly green color and it will show as 'Red, Own shade', an inaccurate description")

    "The color wheel accepts only a color the character is allowed. A wheel color is
    stored as the listed color it sits closest to, plus its exact shade."

    "An Uncanny color needs the Uncanny color to be allowed. For any other character, a
    wheel color that is far from every listed color is not accepted."

    "The game names an Uncanny color with one of sixteen fixed color words."

The oracles below are written from those sentences. "Close" is the weighted distance the
approved mock measured, under 26, restated here on its own so the check does not read the
code's answer back.
"""

from __future__ import annotations

import math

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from core.testing import flush_test_caches
from world.forms.colors import band_of
from world.forms.constants import ColorBand
from world.forms.factories import FormTraitFactory, FormTraitOptionFactory
from world.forms.models import TraitType
from world.forms.services.coloring import (
    ColorNotAllowedError,
    color_part,
    resolve_exact_color,
)

#: The listed hair colors of the test: three the character may have and two of another line.
LISTED = {
    "Auburn": "#7a3220",
    "Blonde": "#d9b96a",
    "Black": "#1c1a1a",
    "Green": "#3f7d4a",
    "Violet": "#7a4ea0",
}
OWN = ("Auburn", "Blonde", "Black")

colors = st.integers(0, 0xFFFFFF).map(lambda number: f"#{number:06x}")


def _channels(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def _gap(first: str, second: str) -> float:
    """The mock's distance between two colors, written out here on its own."""
    red, green, blue = (a - b for a, b in zip(_channels(first), _channels(second), strict=True))
    return math.sqrt(2 * red * red + 4 * green * green + 3 * blue * blue) / 3


def _close_names(color: str) -> set[str]:
    return {name for name, listed in LISTED.items() if _gap(color, listed) < 26}


class ColorNamingProperties(HypothesisTestCase):
    def _rows(self) -> tuple[object, dict[str, object], object]:
        # Each example builds its rows again inside its own rolled-back transaction, so
        # the identity map must not hand back the last example's rows.
        flush_test_caches()
        trait = FormTraitFactory(
            name="fz_hair_color", display_name="Hair Color", trait_type=TraitType.COLOR
        )
        options = {
            name: FormTraitOptionFactory(
                trait=trait, name=name.lower(), display_name=name, color_hex=color
            )
            for name, color in LISTED.items()
        }
        uncanny = FormTraitOptionFactory(trait=trait, name="unnatural", display_name="Uncanny")
        trait.unnatural_option = uncanny
        trait.save()
        return trait, options, uncanny

    @settings(max_examples=150, deadline=None)
    @given(color=colors, uncanny_allowed=st.booleans())
    @example(color="#7a3220", uncanny_allowed=False)
    @example(color="#3f7d4a", uncanny_allowed=True)
    @example(color="#3f9c8c", uncanny_allowed=False)
    @example(color="#3f9c8c", uncanny_allowed=True)
    def test_a_color_is_named_for_where_it_falls_or_refused(
        self, color: str, uncanny_allowed: bool
    ) -> None:
        trait, options, uncanny = self._rows()
        legal = {options[name].pk for name in OWN}
        if uncanny_allowed:
            legal.add(uncanny.pk)
        close = _close_names(color)
        close_and_allowed = close & set(OWN)

        try:
            named = resolve_exact_color(trait, color, legal)
        except ColorNotAllowedError:
            # Refused only when no allowed listed color is close, and either another
            # line's color is close or the character may not have an uncanny one.
            self.assertFalse(close_and_allowed)
            self.assertTrue(close or not uncanny_allowed)
            return

        # Never the name of a color the character is not allowed.
        self.assertIn(named.option.pk, legal)
        part = color_part(trait, named.option, named.color_hex, named.shade, "")
        if close_and_allowed:
            # The name is a listed color the exact color is close to.
            self.assertIn(part.name, close_and_allowed)
            self.assertFalse(part.uncanny)
        else:
            # Far from every listed color: an uncanny color, named by one of the sixteen.
            self.assertFalse(close)
            self.assertTrue(uncanny_allowed)
            self.assertTrue(part.uncanny)
            self.assertIn(part.name, ColorBand.values)
        # The exact color is kept, or it is the listed color itself.
        self.assertEqual(part.color_hex, color)

    @settings(max_examples=300, deadline=None)
    @given(strong=st.integers(110, 255), weak=st.tuples(st.integers(0, 127), st.integers(0, 127)))
    @example(strong=255, weak=(0, 0))
    def test_a_color_word_matches_the_color(self, strong: int, weak: tuple[int, int]) -> None:
        """A color one channel clearly leads is never named for another channel's color.

        The oracle is the channels themselves, not hue arithmetic: with one channel at
        least twice each of the others, a green-led color is Green, a blue-led one is Blue
        or Violet, and a red-led one is none of Green, Teal or Blue.
        """
        first, second = (min(part, strong // 2) for part in weak)
        green = f"#{first:02x}{strong:02x}{second:02x}"
        blue = f"#{first:02x}{second:02x}{strong:02x}"
        red = f"#{strong:02x}{first:02x}{second:02x}"
        self.assertEqual(band_of(green), ColorBand.GREEN)
        self.assertIn(band_of(blue), {ColorBand.BLUE, ColorBand.VIOLET})
        self.assertNotIn(band_of(red), {ColorBand.GREEN, ColorBand.TEAL, ColorBand.BLUE})

    @settings(max_examples=100, deadline=None)
    @given(level=st.integers(0, 255))
    def test_a_color_with_no_hue_is_black_gray_or_white(self, level: int) -> None:
        gray = f"#{level:02x}{level:02x}{level:02x}"
        self.assertIn(band_of(gray), {ColorBand.BLACK, ColorBand.GRAY, ColorBand.WHITE})
