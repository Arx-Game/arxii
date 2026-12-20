"""A feature's natural coloring: which option an exact color belongs to, and how a
value reads (#5611).

Character creation lets a player pick an exact shade from a color wheel. The game
still stores a listed option for every color, because the rule for which colors a
character may have (#5605, ``world.roster.services.heredity.allowed_trait_options``)
is a rule about options. ``resolve_exact_color`` is the one place an exact color is
turned into an option, and it refuses a color the character is not allowed.

``value_look`` is the one place a form value is turned into words. The sheet and the
look read it through ``world.forms.services.appearance``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Sequence
from typing import TYPE_CHECKING

from django.db import transaction

from world.forms.colors import (
    CLOSE_DISTANCE,
    band_of,
    band_shade,
    coloring_words,
    distance,
    is_hex,
    near_shade,
    shade_of,
)
from world.forms.constants import (
    COLOR_PATTERNS_BY_TRAIT,
    EYE_TRAIT_NAMES,
    ColorPattern,
    ColorShade,
)
from world.forms.models import NaturalColor, TraitType
from world.forms.types import ColorPart, NamedColor, ValueLook

if TYPE_CHECKING:
    from world.forms.models import CharacterFormValue, FormTrait, FormTraitOption


class ColorNotAllowedError(ValueError):
    """The character may not have this color (#5611).

    Raised for a color whose listed option the character is not allowed, for a color
    the species does not normally have when the character is not allowed one, and for
    a second color on a feature that takes one color. Carries a fixed ``user_message``.
    """

    user_message = "Your character cannot have that color."


def listed_colors(trait: FormTrait) -> list[FormTraitOption]:
    """Every option of ``trait`` that is one color: the colors an exact shade can be
    named for. The composite and the uncanny option stand for no single color."""
    apart = {trait.composite_option_id, trait.unnatural_option_id}
    return [
        option
        for option in trait.cached_options
        if is_hex(option.color_hex) and option.pk not in apart
    ]


def resolve_listed_color(
    trait: FormTrait,
    option: FormTraitOption,
    shade: str,
    legal_ids: Collection[int],
    *,
    one_color: bool = False,
) -> NamedColor:
    """One of ``option``'s five listed shades, when the character is allowed ``option``.

    ``one_color`` is for a color that goes into a mix: it must be a single listed color,
    never the mixed option itself or the uncanny option with no color.
    """
    if option.trait_id != trait.pk or option.pk not in legal_ids:
        raise ColorNotAllowedError
    if one_color and option not in listed_colors(trait):
        raise ColorNotAllowedError
    if not shade:
        return NamedColor(option=option, color_hex="", shade="")
    if shade not in ColorShade.values or not is_hex(option.color_hex):
        raise ColorNotAllowedError
    return NamedColor(option=option, color_hex=shade_of(option.color_hex, shade), shade=shade)


def resolve_exact_color(trait: FormTrait, color_hex: str, legal_ids: Collection[int]) -> NamedColor:
    """The option an exact color is stored under, or a refusal (#5611).

    ``legal_ids`` are the option ids the character is allowed for ``trait``.

    - A color close to a listed color the character is allowed becomes that color,
      with the shade word that says how it differs. The nearest allowed one wins.
    - A color close only to listed colors the character is not allowed is refused:
      it is another line's color.
    - A color close to no listed color is one the species does not normally have. It
      becomes the trait's uncanny option when the character is allowed it, and is
      refused otherwise.
    """
    if not is_hex(color_hex):
        raise ColorNotAllowedError
    color = color_hex.lower()
    close = sorted(
        (
            (gap, option.pk, option)
            for option in listed_colors(trait)
            if (gap := distance(color, option.color_hex)) < CLOSE_DISTANCE
        ),
        key=lambda entry: entry[:2],
    )
    allowed = [option for _gap, _pk, option in close if option.pk in legal_ids]
    if allowed:
        option = allowed[0]
        if color == option.color_hex.lower():
            return NamedColor(option=option, color_hex="", shade="")
        return NamedColor(option=option, color_hex=color, shade=near_shade(color, option.color_hex))
    uncanny = trait.unnatural_option
    if close or uncanny is None or uncanny.pk not in legal_ids:
        raise ColorNotAllowedError
    return NamedColor(option=uncanny, color_hex=color, shade=band_shade(color))


def offered_patterns(trait: FormTrait, legal_ids: Collection[int]) -> list[ColorPattern]:
    """The patterns a character may give ``trait`` (#5611).

    A pattern makes the feature a mix of two colors, so it is offered only to a
    character who is allowed the trait's composite option (Multihued hair, Mismatched
    eyes), and only on a feature that has patterns.
    """
    if trait.composite_option_id is None or trait.composite_option_id not in legal_ids:
        return []
    _plain, patterns = COLOR_PATTERNS_BY_TRAIT.get(trait.name, ("", ()))
    return [pattern for pattern, _base, _second in patterns]


def color_part(
    trait: FormTrait, option: FormTraitOption, color_hex: str, shade: str, description: str
) -> ColorPart:
    """One stored color as ``coloring_words`` reads it.

    A color on the trait's uncanny option is named by its color band, and only such a
    color keeps the player's description.
    """
    uncanny = option.pk == trait.unnatural_option_id
    return ColorPart(
        name=band_of(color_hex) if uncanny and color_hex else option.display_name,
        shade=shade,
        description=description.strip() if uncanny else "",
        color_hex=color_hex or option.color_hex,
        uncanny=uncanny,
    )


def load_natural_colors(values: Sequence[CharacterFormValue]) -> None:
    """Fill ``cached_natural_colors`` on every value that could show them, in one query.

    Only a color whose option is still the natural one can show its natural coloring,
    so only those are read. A value that already holds its list is left alone.
    """
    wanted = [
        value
        for value in values
        if value.trait.trait_type == TraitType.COLOR
        and value.natural_option_id == value.option_id
        and "cached_natural_colors" not in value.__dict__  # noqa: STRING_LITERAL - the cached property's own name
    ]
    if not wanted:
        return
    by_value: dict[int, list[NaturalColor]] = defaultdict(list)
    rows = NaturalColor.objects.filter(value__in=wanted).select_related("option")
    for row in rows.order_by("sort_order", "pk"):
        by_value[row.value_id].append(row)
    for value in wanted:
        value.cached_natural_colors = by_value.get(value.pk, [])


def natural_colors_showing(value: CharacterFormValue) -> list[NaturalColor]:
    """The value's natural colors when its natural coloring is what the body shows now.

    A dye in play moves ``option`` off ``natural_option`` or lays blend components over
    the value; either hides the natural coloring until it is washed out. A row that
    disagrees with the value (staff changed the option on the sheet editor) is not read.
    """
    trait = value.trait
    if trait.trait_type != TraitType.COLOR or value.natural_option_id != value.option_id:
        return []
    rows = value.cached_natural_colors
    if not rows:
        return []
    if len(rows) > 1:
        # Two colors and where the second sits: stored on the trait's mixed option.
        mixed = value.option_id == trait.composite_option_id
        return rows[:2] if mixed and not value.cached_components else []
    return rows if rows[0].option_id == value.option_id else []


def look_of(trait: FormTrait, parts: Sequence[ColorPart], pattern: str) -> ValueLook:
    """How a coloring reads and is drawn: the base color and, with a pattern, the second.

    The one builder of a coloring's ``ValueLook``: a finished character's value
    (``value_look``) and a draft's (``character_creation.coloring.coloring_look``) both
    come through it, so the waiting sheet and the sheet cannot read differently.
    """
    pattern = pattern if len(parts) > 1 else ""
    return ValueLook(
        plain=coloring_words(parts, pattern, described=False),
        described=coloring_words(parts, pattern),
        pattern=pattern,
        colors=tuple(part.color_hex for part in parts),
        eye=trait.name in EYE_TRAIT_NAMES,
    )


def value_look(value: CharacterFormValue) -> ValueLook:
    """How one form value reads (#5611): a dyed blend, a natural coloring, or its option.

    A blend made in play reads as its components joined by hyphens (#2632). A natural
    coloring reads through ``coloring_words``. Anything else reads as the option's name.
    """
    trait = value.trait
    if value.option_id == trait.composite_option_id and value.cached_components:
        blend = "-".join(row.option.display_name for row in value.cached_components)
        return ValueLook(plain=blend, described=blend)
    rows = natural_colors_showing(value)
    if not rows:
        name = value.option.display_name
        return ValueLook(plain=name, described=name)
    parts = [
        color_part(trait, row.option, row.color_hex, row.shade, row.description) for row in rows
    ]
    return look_of(trait, parts, rows[-1].pattern)


def set_natural_coloring(
    value: CharacterFormValue,
    colors: Sequence[tuple[NamedColor, str]],
    pattern: str = "",
) -> None:
    """Replace the natural colors of ``value`` (#5611).

    ``colors`` is each color with the player's description of it, the base first, and
    ``pattern`` is where a second color sits. An empty list leaves a plain pick: no
    rows. A second color given with no pattern is not written. The caller has already
    put the value on the right option (the listed color, or the composite option for a
    pattern); this writes only the rows.
    """
    kept = colors[:2] if pattern else colors[:1]
    with transaction.atomic():
        for row in list(value.natural_colors.all()):
            row.delete()
        for order, (color, description) in enumerate(kept):
            NaturalColor.objects.create(
                value=value,
                sort_order=order,
                option=color.option,
                color_hex=color.color_hex,
                shade=color.shade,
                description=description.strip(),
                pattern=pattern if order else "",
            )
