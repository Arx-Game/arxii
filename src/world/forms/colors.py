"""How an exact color is named and what words a feature's coloring reads as (#5611).

A player in character creation may give a hair, eye or skin color an exact shade, a
second color and a place for it. Everything here is arithmetic on ``#rrggbb`` values and
string building, with no database read, so the draft check, the sheet, the look and a
property test all run the same rule.

The naming rule (owner ruling 2026-12-07: "I could take a clearly green color and it will
show as 'Red, Own shade', an inaccurate description"): a color is named by where it
falls, never by the swatch the player started from. Close to a listed color it takes that
color's name and a shade word. Anywhere else it takes the name of its color band, one of
the sixteen words in ``COLOR_BANDS``.
"""

from __future__ import annotations

from collections.abc import Sequence
import math
import re

from world.forms.constants import HEX_COLOR_PATTERN, ColorBand, ColorPattern, ColorShade
from world.forms.types import ColorPart

HEX_PATTERN = re.compile(HEX_COLOR_PATTERN)

#: A color nearer than this to a listed color takes that color's name. The measure is
#: ``distance``; the value is the one the approved mock used.
CLOSE_DISTANCE = 26.0

#: What each shade mixes a color toward, and how far.
SHADE_MIX: dict[str, tuple[str, float]] = {
    ColorShade.PALE: ("#ffffff", 0.5),
    ColorShade.LIGHT: ("#ffffff", 0.25),
    ColorShade.DEEP: ("#000000", 0.25),
    ColorShade.DARK: ("#000000", 0.45),
}

#: The order the page lists a color's shades in. The blank one is the color as it is.
SHADE_ORDER: tuple[str, ...] = (
    ColorShade.PALE,
    ColorShade.LIGHT,
    "",
    ColorShade.DEEP,
    ColorShade.DARK,
)

#: Bands that take no shade word: nothing is a pale white or a dark black.
_PLAIN_BANDS = frozenset({ColorBand.BLACK, ColorBand.WHITE})

_VOWELS = "aeiou"


def is_hex(value: str) -> bool:
    """Whether ``value`` is a color written as ``#rrggbb``."""
    return bool(HEX_PATTERN.fullmatch(value))


def _rgb(color: str) -> tuple[int, int, int]:
    number = int(color[1:], 16)
    return (number >> 16) & 255, (number >> 8) & 255, number & 255


def _hsl(color: str) -> tuple[float, float, float]:
    """Hue in degrees, then saturation and lightness from 0 to 1."""
    red, green, blue = (channel / 255 for channel in _rgb(color))
    high, low = max(red, green, blue), min(red, green, blue)
    lightness = (high + low) / 2
    spread = high - low
    if not spread:
        return 0.0, 0.0, lightness
    saturation = spread / (1 - abs(2 * lightness - 1))
    if high == red:
        hue = ((green - blue) / spread) % 6
    elif high == green:
        hue = (blue - red) / spread + 2
    else:
        hue = (red - green) / spread + 4
    return (hue * 60 + 360) % 360, saturation, lightness


def mix(color: str, target: str, amount: float) -> str:
    """``color`` moved ``amount`` of the way (0 to 1) toward ``target``."""
    mixed = (
        # Half rounds up, as the page's own drawing does.
        math.floor(start + (end - start) * amount + 0.5)
        for start, end in zip(_rgb(color), _rgb(target), strict=True)
    )
    return "#" + "".join(f"{channel:02x}" for channel in mixed)


def shade_of(color: str, shade: str) -> str:
    """``color`` at one of the listed shades. A blank shade is the color as it is."""
    if not shade:
        return color.lower()
    target, amount = SHADE_MIX[shade]
    return mix(color, target, amount)


def distance(first: str, second: str) -> float:
    """How far apart two colors look: a weighted distance over red, green and blue."""
    one, two = _rgb(first), _rgb(second)
    return (
        math.sqrt(
            2 * (one[0] - two[0]) ** 2 + 4 * (one[1] - two[1]) ** 2 + 3 * (one[2] - two[2]) ** 2
        )
        / 3
    )


def _red_band(lightness: float) -> str:
    """A red hue by how light it is: Pink, Red or Auburn."""
    if lightness > 0.72:  # noqa: PLR2004
        return ColorBand.PINK
    return ColorBand.AUBURN if lightness < 0.3 else ColorBand.RED  # noqa: PLR2004


def _orange_band(saturation: float, lightness: float) -> str:
    """An orange hue: Brown when dark and dull, else Blonde or Copper by lightness."""
    if lightness < 0.42 and saturation < 0.6:  # noqa: PLR2004
        return ColorBand.BROWN
    return ColorBand.BLONDE if lightness > 0.72 else ColorBand.COPPER  # noqa: PLR2004


def _yellow_band(lightness: float) -> str:
    """A yellow hue by how light it is: Blonde, Amber or Hazel."""
    if lightness < 0.36:  # noqa: PLR2004
        return ColorBand.HAZEL
    return ColorBand.BLONDE if lightness > 0.6 else ColorBand.AMBER  # noqa: PLR2004


def _warm_band(hue: float, saturation: float, lightness: float) -> str | None:
    """The band of a red, orange or yellow hue; None for any other hue."""
    if hue < 12 or hue >= 345:  # noqa: PLR2004
        return _red_band(lightness)
    if hue < 40:  # noqa: PLR2004
        return _orange_band(saturation, lightness)
    if hue < 62:  # noqa: PLR2004
        return _yellow_band(lightness)
    return None


def band_of(color: str) -> str:
    """The band ``color`` falls in: by lightness and saturation first, then by hue."""
    hue, saturation, lightness = _hsl(color)
    if lightness < 0.13:  # noqa: PLR2004
        return ColorBand.BLACK
    if saturation < 0.13:  # noqa: PLR2004
        return ColorBand.WHITE if lightness > 0.78 else ColorBand.GRAY  # noqa: PLR2004
    warm = _warm_band(hue, saturation, lightness)
    if warm is not None:
        return warm
    for limit, band in (
        (165, ColorBand.GREEN),
        (195, ColorBand.TEAL),
        (255, ColorBand.BLUE),
        (290, ColorBand.VIOLET),
    ):
        if hue < limit:
            return band
    return ColorBand.MAGENTA if hue < 330 else ColorBand.PINK  # noqa: PLR2004


def band_shade(color: str) -> str:
    """The shade word of a color named by its band, from how light it is."""
    if band_of(color) in _PLAIN_BANDS:
        return ""
    lightness = _hsl(color)[2]
    if lightness > 0.78:  # noqa: PLR2004
        return ColorShade.PALE
    if lightness > 0.62:  # noqa: PLR2004
        return ColorShade.LIGHT
    if lightness < 0.2:  # noqa: PLR2004
        return ColorShade.DARK
    if lightness < 0.32:  # noqa: PLR2004
        return ColorShade.DEEP
    return ""


def near_shade(color: str, listed: str) -> str:
    """The shade word of a color close to a listed one: lighter or darker than that
    listed color, not than all colors."""
    difference = _hsl(color)[2] - _hsl(listed)[2]
    if difference > 0.15:  # noqa: PLR2004
        return ColorShade.PALE
    if difference > 0.05:  # noqa: PLR2004
        return ColorShade.LIGHT
    if difference < -0.12:  # noqa: PLR2004
        return ColorShade.DARK
    if difference < -0.05:  # noqa: PLR2004
        return ColorShade.DEEP
    return ""


def _shade_word(shade: str) -> str:
    return str(ColorShade(shade).label) if shade else ""


def _base_words(part: ColorPart, *, described: bool) -> str:
    """A feature's first color: ``Auburn, deep`` or ``Teal (sea-glass)``."""
    words = part.name
    if part.shade:
        words = f"{words}, {_shade_word(part.shade)}"
    if described and part.description:
        words = f"{words} ({part.description})"
    return words


def _second_words(part: ColorPart, *, described: bool) -> str:
    """A feature's second color, read inside a sentence: ``light blonde``."""
    words = part.name.lower()
    if part.shade:
        words = f"{_shade_word(part.shade)} {words}"
    if described and part.description:
        words = f"{words} ({part.description})"
    return words


def _paired_words(part: ColorPart, *, described: bool) -> str:
    """The first of two colors that read as a pair: ``Deep auburn``, to match the
    ``pale blonde`` beside it. With no shade it reads as its name."""
    words = _second_words(part, described=described)
    return words[:1].upper() + words[1:]


def coloring_words(parts: Sequence[ColorPart], pattern: str, *, described: bool = True) -> str:
    """The words one feature's coloring reads as (#5611).

    ``parts`` is the base color and, with a pattern, the second color. ``described``
    False leaves out the player's own words for a color, which is what a viewer reads
    of a face whose descriptions are concealed. The page in character creation, the
    sheet and the look all read a coloring through this.

    ``Auburn, deep`` / ``Auburn, deep, with light blonde streaks`` /
    ``Deep auburn over pale blonde`` / ``Green, with an amber ring`` /
    ``Deep green (left), pale gray (right)`` / ``Teal (sea-glass)``.

    Two-tone and an eye each are two colors side by side, so both read the same way,
    shade first. In the others the second color is a detail of the first.
    """
    base = _base_words(parts[0], described=described)
    if not pattern or len(parts) < 2:  # noqa: PLR2004
        return base
    second = _second_words(parts[1], described=described)
    if pattern == ColorPattern.TWO_TONE:
        return f"{_paired_words(parts[0], described=described)} over {second}"
    if pattern == ColorPattern.EACH_EYE:
        return f"{_paired_words(parts[0], described=described)} (left), {second} (right)"
    if pattern == ColorPattern.RING:
        article = "an" if second[:1] in _VOWELS else "a"
        return f"{base}, with {article} {second} ring"
    place = {
        ColorPattern.STREAKS: "streaks",
        ColorPattern.TIPS: "tips",
        ColorPattern.ROOTS: "roots",
        ColorPattern.FLECKS: "flecks",
    }[ColorPattern(pattern)]
    return f"{base}, with {second} {place}"
