"""A draft's customized colors (#5611): the Customize panel of the Appearance stage.

A color feature (hair color, eye color, skin tone) is picked as a named swatch, kept as
an option id in ``draft_data["form_traits"]``. The Customize panel adds an exact shade,
a second color with a place for it, and the player's own words for a color the species
does not normally have. Those live on one ``DraftColoring`` row per feature.

This module is the one place a draft's coloring is written, checked against the colors
the draft is allowed (#5605), put into words, and carried onto the finished character.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.db import transaction

from world.character_creation.models import CharacterDraft, DraftColoring
from world.forms.colors import SHADE_ORDER, band_of, coloring_words, is_hex, shade_of
from world.forms.constants import (
    COLOR_DESCRIPTION_MAX_LENGTH,
    COLOR_UNSHADED_LABEL,
    ColorShade,
)
from world.forms.models import TraitType
from world.forms.services.coloring import (
    ColorNotAllowedError,
    color_part,
    listed_colors,
    look_of,
    offered_patterns,
    resolve_exact_color,
    resolve_listed_color,
)
from world.forms.types import NamedColor, TraitColoring, ValueLook

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from world.forms.models import FormTrait, FormTraitOption


@dataclass(frozen=True)
class ColorRequest:
    """One color as the page asks for it.

    Either a listed option at one of its five shades (``option`` and ``shade``), or an
    exact color from the wheel (``color_hex``), which the server names. ``description``
    is the player's own words, kept only for a color the species does not normally have.
    """

    option: FormTraitOption | None = None
    shade: str = ""
    color_hex: str = ""
    description: str = ""


@dataclass(frozen=True)
class ShadeSwatch:
    """One of a color's five shades as the page draws it. A blank ``shade`` is the
    color as it is. ``label`` names the shade on its button."""

    shade: str
    label: str
    color_hex: str


@dataclass(frozen=True)
class ShownColor:
    """One color of a draft's coloring as the page shows it.

    ``custom`` says the color came off the wheel and is none of its option's five
    listed shades. ``shades`` are the five the page offers next: the option's own for a
    listed shade, and lighter and darker steps of the color itself for a custom one.
    """

    option: int
    name: str
    shade: str
    color_hex: str
    description: str
    uncanny: bool
    custom: bool
    words: str
    shades: list[ShadeSwatch]


def shade_swatches(color_hex: str) -> list[ShadeSwatch]:
    """The five shades of ``color_hex``; none for an option that has no single color."""
    if not is_hex(color_hex):
        return []
    return [
        ShadeSwatch(
            shade=shade,
            label=str(ColorShade(shade).label).capitalize() if shade else COLOR_UNSHADED_LABEL,
            color_hex=shade_of(color_hex, shade),
        )
        for shade in SHADE_ORDER
    ]


def shown_color(
    trait: FormTrait, option: FormTraitOption, color_hex: str, shade: str, description: str
) -> ShownColor:
    """One stored color with everything the page draws for it."""
    part = color_part(trait, option, color_hex, shade, description)
    own = {swatch.color_hex for swatch in shade_swatches(option.color_hex)}
    custom = bool(color_hex) and color_hex not in own
    return ShownColor(
        option=option.pk,
        name=part.name,
        shade=shade,
        color_hex=part.color_hex,
        description=part.description,
        uncanny=part.uncanny,
        custom=custom,
        words=coloring_words([part], ""),
        shades=shade_swatches(part.color_hex if custom else option.color_hex),
    )


def legal_color_ids(draft: CharacterDraft) -> dict[int, set[int]]:
    """Every option id the draft is allowed, by trait id (#5605). Empty with no species."""
    from world.character_creation.validators import get_draft_parent_lines  # noqa: PLC0415
    from world.roster.services.heredity import allowed_trait_options  # noqa: PLC0415

    species = draft.selected_species
    if species is None:
        return {}
    allowed = allowed_trait_options(
        species, get_draft_parent_lines(draft), draft.layered_base_species
    )
    return allowed.legal_option_ids()


def _resolve(
    trait: FormTrait, request: ColorRequest, legal: Collection[int], *, one_color: bool
) -> NamedColor:
    """The stored color a request asks for. ``one_color`` is for a color in a mix, which
    must be a single color: never the mixed option, nor the uncanny one with no color."""
    if request.color_hex:
        return resolve_exact_color(trait, request.color_hex, legal)
    if request.option is None:
        raise ColorNotAllowedError
    return resolve_listed_color(trait, request.option, request.shade, legal, one_color=one_color)


def _one_color(trait: FormTrait, option_id: int | None, color_hex: str) -> bool:
    """Whether a stored color is a single color, as a color in a mix must be."""
    if option_id == trait.unnatural_option_id:
        return bool(color_hex)
    return any(option.pk == option_id for option in listed_colors(trait))


def _mix_allowed(row: DraftColoring, allowed: Collection[int]) -> bool:
    """Whether the row's pattern and second color still stand for a draft allowed
    ``allowed``: the pattern is offered, the second color is the draft's to have, and
    both colors are single colors."""
    trait = row.trait
    return (
        row.pattern in offered_patterns(trait, allowed)
        and row.second_option_id in allowed
        and _one_color(trait, row.option_id, row.color_hex)
        and _one_color(trait, row.second_option_id, row.second_color_hex)
    )


def _description(
    trait: FormTrait,
    color: NamedColor,
    requested: str,
    before: tuple[int | None, str],
) -> str:
    """The description a color keeps (owner ruling 2026-12-07: "when I change to any color
    it still says (sea-glass)").

    Only a color the species does not normally have is described. The words belong to
    the color they were written for: a small change inside the same color band keeps
    them, and a move to another band clears them.
    """
    if color.option.pk != trait.unnatural_option_id:
        return ""
    before_option_id, before_hex = before
    moved = bool(before_hex) and bool(color.color_hex) and before_hex != color.color_hex
    if (
        moved
        and before_option_id == trait.unnatural_option_id
        and band_of(before_hex) != band_of(color.color_hex)
    ):
        return ""
    # One line of plain words: the look prints it, so it carries no line break and no
    # telnet color code.
    words = " ".join(requested.replace("|", " ").split())
    return words[:COLOR_DESCRIPTION_MAX_LENGTH].strip()


def set_draft_coloring(
    draft: CharacterDraft,
    trait: FormTrait,
    *,
    base: ColorRequest,
    pattern: str = "",
    second: ColorRequest | None = None,
) -> DraftColoring:
    """Set how the draft customizes one color feature, and the pick with it (#5611).

    Each color is resolved to the option it is stored under and checked against the
    colors the draft is allowed. The base color's option becomes the feature's pick in
    ``draft_data["form_traits"]``, because a color from the wheel can land on another
    listed color than the swatch the player started from. A pattern needs a second
    color, and is refused on a feature or a draft that may not mix colors.

    Raises ``ColorNotAllowedError`` and writes nothing when any part is refused. The
    pick and the row are written together or not at all, and two saves of one draft
    take their turn: the second finds the row the first made.
    """
    if trait.trait_type != TraitType.COLOR:
        raise ColorNotAllowedError
    with transaction.atomic():
        CharacterDraft.objects.select_for_update().filter(pk=draft.pk).values_list("pk").first()
        return _write_coloring(draft, trait, base, pattern, second)


def _write_coloring(
    draft: CharacterDraft,
    trait: FormTrait,
    base: ColorRequest,
    pattern: str,
    second: ColorRequest | None,
) -> DraftColoring:
    legal = legal_color_ids(draft).get(trait.pk, set())
    row = DraftColoring.objects.filter(draft=draft, trait=trait).first()
    color = _resolve(trait, base, legal, one_color=bool(pattern))
    description = _description(
        trait, color, base.description, (row.option_id, row.color_hex) if row else (None, "")
    )
    second_color: NamedColor | None = None
    second_description = ""
    if pattern:
        if second is None or pattern not in offered_patterns(trait, legal):
            raise ColorNotAllowedError
        second_color = _resolve(trait, second, legal, one_color=True)
        second_description = _description(
            trait,
            second_color,
            second.description,
            (row.second_option_id, row.second_color_hex) if row else (None, ""),
        )

    picks = dict(draft.draft_data.get("form_traits") or {})
    if picks.get(trait.name) != color.option.pk:
        picks[trait.name] = color.option.pk
        draft.draft_data["form_traits"] = picks
        draft.save(update_fields=["draft_data"])

    if row is None:
        row = DraftColoring(draft=draft, trait=trait)
    row.option = color.option
    row.color_hex = color.color_hex
    row.shade = color.shade
    row.description = description
    row.pattern = pattern
    row.second_option = second_color.option if second_color is not None else None
    row.second_color_hex = second_color.color_hex if second_color is not None else ""
    row.second_shade = second_color.shade if second_color is not None else ""
    row.second_description = second_description
    row.save()
    return row


def _clear_second(row: DraftColoring) -> None:
    row.pattern = ""
    row.second_option = None
    row.second_color_hex = ""
    row.second_shade = ""
    row.second_description = ""


def reconcile_colorings(draft: CharacterDraft) -> None:
    """Bring each coloring row back in line with the draft's picks (#5611).

    Called after every draft save, after ``drop_unavailable_form_picks``. A row whose
    feature has no pick is deleted. A row whose pick moved to another option (the
    player pressed another swatch) loses its shade and description, which were worked
    out for the old option, and keeps its pattern. A second color or a pattern the
    draft is no longer allowed is cleared. One query for a draft with no rows.
    """
    rows = draft.coloring_rows()
    if not rows:
        return
    picks = draft.draft_data.get("form_traits") or {}
    legal = legal_color_ids(draft)
    for row in rows:
        pick = picks.get(row.trait.name)
        if not isinstance(pick, int):
            row.delete()
            continue
        changed = False
        if pick != row.option_id:
            row.option_id = pick
            row.color_hex = ""
            row.shade = ""
            row.description = ""
            changed = True
        if row.pattern and not _mix_allowed(row, legal.get(row.trait_id, set())):
            _clear_second(row)
            changed = True
        if changed:
            row.save()


# The to-do line of a draft whose second color its species or parents no longer give.
SECOND_COLOR_GONE_LINE = "Invalid color: Heritage may have changed to remove that color choice."


def _pick_line(feature: str) -> str:
    """The to-do line that asks for a feature: "Pick hair color:", "Pick eye color:"."""
    return f"Pick {feature}:"


def coloring_errors(
    draft: CharacterDraft,
    legal: Mapping[int, Collection[int]],
    traits: Mapping[str, FormTrait],
) -> list[str]:
    """What the Appearance stage's check says of the draft's colorings (#5611).

    The base color is the pick, which the form-trait check already covers. This names a
    pattern or a second color the draft is not allowed, and a pick of the uncanny option
    with no exact color: that option stands for no color, so the feature is not chosen
    yet. The page reaches it only through the color wheel, which always gives a color.
    ``traits`` is the draft's offered traits by name.
    """
    rows = draft.coloring_rows()
    picks = draft.draft_data.get("form_traits") or {}
    colored = {row.trait_id for row in rows if row.color_hex}
    errors = [
        _pick_line(trait.display_name.lower())
        for name, trait in sorted(traits.items())
        if trait.unnatural_option_id is not None
        and picks.get(name) == trait.unnatural_option_id
        and trait.pk not in colored
    ]
    # One line however many features lost a second color: the line names no feature.
    if any(row.pattern and not _mix_allowed(row, legal.get(row.trait_id, set())) for row in rows):
        errors.append(SECOND_COLOR_GONE_LINE)
    return errors


def _counts(row: DraftColoring, pick: object) -> bool:
    """Whether ``row`` describes the pick the draft holds now and adds anything to it."""
    if row.option_id != pick:
        return False
    return bool(row.color_hex or row.description or row.pattern)


def trait_colorings(draft: CharacterDraft) -> dict[int, TraitColoring]:
    """What each customized feature of the draft becomes on the character, by trait id.

    A row that says nothing more than its pick, or that no longer matches the pick, is
    left out: that feature is a plain pick. Finalize and the waiting sheet both read
    this, so they write and show the same thing.
    """
    picks = draft.draft_data.get("form_traits") or {}
    colorings: dict[int, TraitColoring] = {}
    for row in draft.coloring_rows():
        if not _counts(row, picks.get(row.trait.name)):
            continue
        colors = [(NamedColor(row.option, row.color_hex, row.shade), row.description)]
        if row.pattern and row.second_option is not None:
            colors.append(
                (
                    NamedColor(row.second_option, row.second_color_hex, row.second_shade),
                    row.second_description,
                )
            )
        colorings[row.trait_id] = TraitColoring(
            trait=row.trait, colors=tuple(colors), pattern=row.pattern
        )
    return colorings


def coloring_look(coloring: TraitColoring) -> ValueLook:
    """How a customized feature reads, as the finished character's sheet will read it."""
    trait = coloring.trait
    parts = [
        color_part(trait, color.option, color.color_hex, color.shade, description)
        for color, description in coloring.colors
    ]
    return look_of(trait, parts, coloring.pattern)


def row_words(row: DraftColoring) -> str:
    """The words a coloring row reads as on the page, a plain row included."""
    parts = [color_part(row.trait, row.option, row.color_hex, row.shade, row.description)]
    if row.pattern and row.second_option is not None:
        parts.append(
            color_part(
                row.trait,
                row.second_option,
                row.second_color_hex,
                row.second_shade,
                row.second_description,
            )
        )
    return coloring_words(parts, row.pattern)
