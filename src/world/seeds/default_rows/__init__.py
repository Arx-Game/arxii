"""The default rows the code reads, created for staff with one press (#5607, #5609, #5640,
#5660, #5662, #5669, #5961, #5965, #5967).

Each row listed here has a name, a key or a tier the code finds it by, or settings the
authoring guide gives in full. Before #5607 staff typed them into admin by hand.
``missing_default_rows`` lists what the database lacks and ``create_missing_default_rows``
does that for the groups staff tick, and nothing else.

**Four kinds of write, each one a spec** (``specs``). A ``RowSpec`` creates a missing row, a
``FillSpec`` fills one blank column, a ``LinkSpec`` adds one many-to-many link, and a
``ChangeSpec`` changes a listed value from its listed old one.

**Each write is done once.** A ``DefaultRowRecord`` keeps the list's key for a write and the
id of the row it was done to. So a row staff renamed is still the listed one, a row they
deleted stays deleted, and a value, a link or a blank they put back stays as they left it.
The first press after #5640 records every listed row it finds by name, and finds the renamed
ones of earlier presses in the admin log.

**The press never deletes and never removes a link.** Staff delete junk rows in admin
(owner ruling, 2026-12-21). It writes to a row that exists in two cases only: the column is
blank, or it still holds the listed old value. Two pages of their own remove the old fighting
styles (``world.seeds.fighting_styles``, #5961) and the old techniques
(``world.seeds.starter_techniques``, #5965) once this list has made the new ones.

Required text is the word ``PLACEHOLDER``, text that may be blank stays blank, and no prose
is written. A row that needs a name takes ``PLACEHOLDER`` and a few words saying what it does.

This is the same shape as ``world.mechanics.lever_rows`` (#5581), which stays where it is.
The page is ``web.admin.default_rows_views``; the Required content line is ``default-rows``.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import TYPE_CHECKING

from world.seeds.default_rows.condition_rows import condition_rows
from world.seeds.default_rows.corrections import corrections
from world.seeds.default_rows.facts import Facts, read_facts
from world.seeds.default_rows.fighting_style_rows import fighting_style_rows
from world.seeds.default_rows.first_rows import feeling_links, first_rows
from world.seeds.default_rows.magic_rows import magic_rows
from world.seeds.default_rows.named_rows import modifier_categories, named_rows
from world.seeds.default_rows.notes import GROUP_NOTES
from world.seeds.default_rows.people_rows import people_rows
from world.seeds.default_rows.play_rows import play_rows
from world.seeds.default_rows.pressure_rows import pressure_rows
from world.seeds.default_rows.reader import (
    CREATED_LOG_PREFIX,
    Held,
    MissingDefaultRow,
    pending_writes,
)
from world.seeds.default_rows.setting_rows import setting_rows
from world.seeds.default_rows.specs import DefaultSpec
from world.seeds.default_rows.starter_technique_rows import starter_technique_rows
from world.seeds.default_rows.style_rows import style_rows
from world.seeds.default_rows.system_rows import system_rows
from world.seeds.default_rows.vow_bonus_rows import vow_bonus_rows
from world.seeds.default_rows.vow_rows import vow_rows
from world.seeds.default_rows.writer import DefaultRowsCreated, press

if TYPE_CHECKING:
    from world.contributors.models import ContentContributor

__all__ = [
    "CREATED_LOG_PREFIX",
    "DEFAULT_ROWS",
    "GROUP_NOTES",
    "DefaultRowsCreated",
    "MissingDefaultRow",
    "create_missing_default_rows",
    "default_specs",
    "missing_default_rows",
]


def _specs(facts: Facts) -> tuple[DefaultSpec, ...]:
    """Every listed write, in the order a press makes them."""
    return (
        *modifier_categories(),
        *first_rows(facts),
        *magic_rows(facts),
        *named_rows(),
        *condition_rows(facts),
        *play_rows(facts),
        *pressure_rows(),
        *people_rows(facts),
        *system_rows(),
        *vow_rows(),
        *vow_bonus_rows(),
        *style_rows(),
        *fighting_style_rows(facts),
        *starter_technique_rows(facts),
        *setting_rows(),
        *feeling_links(),
        *corrections(facts),
    )


#: Every default write that needs no row read from the database. ``default_specs`` adds the
#: ones that do.
DEFAULT_ROWS: tuple[DefaultSpec, ...] = _specs(Facts())


def default_specs() -> tuple[DefaultSpec, ...]:
    """``DEFAULT_ROWS`` with the rows made for what the database holds."""
    return _specs(read_facts())


def missing_default_rows() -> list[MissingDefaultRow]:
    """Each listed write the database lacks, in the order listed. It writes nothing."""
    return pending_writes(Held(), default_specs())


def create_missing_default_rows(
    groups: Collection[str], *, written_by: ContentContributor | None = None
) -> DefaultRowsCreated:
    """Do every write of ``groups`` the database lacks. A second call does nothing."""
    return press(default_specs(), groups, written_by=written_by)
