"""The lever rows the code reads, created for staff with one press (#5581).

A lever is a ``ModifierTarget`` the code finds by its category's name and its own name
(``LEVER_TARGETS``), or, for a condition's card levers, by its category and the
condition it names. The rows are content (ADR-0168), so no seeder writes them on
production: a missing one makes its lever read as 0 and says nothing. Before #5581
staff typed each one by hand, in the exact spelling the code expects.

The two writers here create what is missing and nothing else. Neither changes or
deletes a row. Each is called from an admin page a signed-in superuser presses a button
on, and credits the rows to that person. ``world.seeds.levers.ensure_lever_targets``
calls ``create_missing_lever_rows`` for a dev or E2E database.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from world.mechanics.constants import (
    CONDITION_FADE_PERCENT_CATEGORY_NAME,
    CONDITION_INTENSITY_PERCENT_CATEGORY_NAME,
    CONDITION_PENALTY_PERCENT_CATEGORY_NAME,
    LEVER_TARGETS,
)
from world.mechanics.models import ModifierCategory, ModifierTarget

if TYPE_CHECKING:
    from world.conditions.models import ConditionTemplate
    from world.contributors.models import ContentContributor

#: The card levers a condition can have, with what each target's name ends in. The
#: control percent is left out: no rule reads it yet.
CONDITION_CARD_LEVERS: tuple[tuple[str, str, str], ...] = (
    (
        CONDITION_INTENSITY_PERCENT_CATEGORY_NAME,
        "build_rate",
        "Percent change to how fast {condition} builds on the character.",
    ),
    (
        CONDITION_PENALTY_PERCENT_CATEGORY_NAME,
        "penalty",
        "Percent change to each check penalty {condition} gives the character.",
    ),
    (
        CONDITION_FADE_PERCENT_CATEGORY_NAME,
        "fade",
        "Percent change to how fast {condition} fades on the character.",
    ),
)
_CONDITION_CATEGORY_DESCRIPTIONS = {
    CONDITION_INTENSITY_PERCENT_CATEGORY_NAME: (
        "Percent change to how fast one condition builds on a character. One target for "
        "each condition, named by its Target condition."
    ),
    CONDITION_PENALTY_PERCENT_CATEGORY_NAME: (
        "Percent change to the check penalties one condition gives its bearer. One target "
        "for each condition, named by its Target condition."
    ),
    CONDITION_FADE_PERCENT_CATEGORY_NAME: (
        "Percent change to how fast one condition fades on a character. One target for "
        "each condition, named by its Target condition."
    ),
}


@dataclass(frozen=True)
class MissingLeverRow:
    """One lever the code reads and the database lacks."""

    category_name: str
    target_name: str
    #: False when the category itself is missing and would be created too.
    category_exists: bool


@dataclass
class LeverRowsCreated:
    """What one press created."""

    categories: list[ModifierCategory] = field(default_factory=list)
    targets: list[ModifierTarget] = field(default_factory=list)
    #: Card levers not created because another target in the category has the name.
    name_taken: list[str] = field(default_factory=list)


def missing_lever_rows() -> list[MissingLeverRow]:
    """Each ``LEVER_TARGETS`` row with no target of that name in that category.

    Names are matched exactly, as the readers match them
    (``world.mechanics.levers.lever_target``): a row spelled with a capital is a row
    the reader does not find, so it is listed as missing. Two queries.
    """
    held = set(ModifierTarget.objects.values_list("category__name", "name"))
    categories = set(ModifierCategory.objects.values_list("name", flat=True))
    return [
        MissingLeverRow(category_name, target_name, category_name in categories)
        for category_name, target_name in LEVER_TARGETS
        if (category_name, target_name) not in held
    ]


def _credit(written_by: ContentContributor | None) -> dict[str, object]:
    """The credit fields for a new row: the operator and today, or nothing."""
    if written_by is None:
        return {}
    return {"written_by": written_by, "written_on": timezone.now().date()}


def _category(
    name: str,
    description: str,
    written_by: ContentContributor | None,
    created: LeverRowsCreated,
) -> ModifierCategory:
    category = ModifierCategory.objects.filter(name=name).first()
    if category is None:
        category = ModifierCategory.objects.create(
            name=name, description=description, **_credit(written_by)
        )
        created.categories.append(category)
    return category


@transaction.atomic
def create_missing_lever_rows(*, written_by: ContentContributor | None = None) -> LeverRowsCreated:
    """Create every lever category and target ``missing_lever_rows`` lists.

    A category and its targets take the description the category has in
    ``world.seeds.levers.category_descriptions``. A second call creates nothing.
    """
    # world.seeds.levers reads world.secrets' entry names, which this module has no
    # other reason to load.
    from world.seeds.levers import category_descriptions  # noqa: PLC0415

    descriptions = category_descriptions()
    created = LeverRowsCreated()
    for row in missing_lever_rows():
        description = descriptions[row.category_name]
        category = _category(row.category_name, description, written_by, created)
        created.targets.append(
            ModifierTarget.objects.create(
                category=category,
                name=row.target_name,
                description=description,
                **_credit(written_by),
            )
        )
    return created


def condition_lever_name(condition: ConditionTemplate, suffix: str) -> str:
    """A condition's card lever as staff find it in a card's effect picker.

    Lower case with underscores, the spelling every other target has. The code never
    reads this name: a card lever is found by its category and its Target condition.
    """
    return f"{condition.name.lower().replace(' ', '_')}_{suffix}"


@transaction.atomic
def create_condition_card_levers(
    conditions: Iterable[ConditionTemplate],
    *,
    written_by: ContentContributor | None = None,
) -> LeverRowsCreated:
    """Create, for each condition, the card levers in ``CONDITION_CARD_LEVERS`` it lacks.

    A lever the condition already has in a category is left as it is, whatever its name.
    When another target in the category already has the name the new lever would take,
    that lever is not created and its name is returned in ``name_taken``.
    """
    conditions = list(conditions)
    created = LeverRowsCreated()
    category_names = [name for name, _, _ in CONDITION_CARD_LEVERS]
    held = set(
        ModifierTarget.objects.filter(
            category__name__in=category_names,
            target_condition__in=conditions,
        ).values_list("category__name", "target_condition_id")
    )
    names_taken = set(
        ModifierTarget.objects.filter(category__name__in=category_names).values_list(
            "category__name", "name"
        )
    )
    for category_name, suffix, description in CONDITION_CARD_LEVERS:
        wanted = [c for c in conditions if (category_name, c.pk) not in held]
        if not wanted:
            continue
        category = _category(
            category_name, _CONDITION_CATEGORY_DESCRIPTIONS[category_name], written_by, created
        )
        for condition in wanted:
            name = condition_lever_name(condition, suffix)
            if (category_name, name) in names_taken:
                created.name_taken.append(f"{name} ({category_name})")
                continue
            # Two conditions in one batch can give one name ("Wet Hair", "wet hair").
            names_taken.add((category_name, name))
            created.targets.append(
                ModifierTarget.objects.create(
                    category=category,
                    name=name,
                    target_condition=condition,
                    description=description.format(condition=condition.name),
                    **_credit(written_by),
                )
            )
    return created
