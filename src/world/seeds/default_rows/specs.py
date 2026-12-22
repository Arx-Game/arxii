"""The four kinds of write the default-rows list is made of, and the key each one has.

A ``RowSpec`` creates a row that is missing. A ``FillSpec`` fills one column of a row that
exists, only while it is null or blank. A ``LinkSpec`` adds one many-to-many link. A
``ChangeSpec`` changes a value once, only while the row still holds the listed old one
(#5640). ``reader`` says which of them the database lacks and ``writer`` does them.

**Keys.** ``row_key`` names a row by its table and the natural key the list finds it under,
and every spec's ``key`` starts from it. A ``DefaultRowRecord`` stores that key with the id
of the row, so the row is found again after staff rename it. A lookup is therefore an
identity: changing one in code, or renaming the model or a column it names, makes a new
write, and the next press does it beside the old row. A lookup never holds a name read from
the database, which staff may change; it holds the id (``facts``).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, ClassVar

from django.db import models

if TYPE_CHECKING:
    from core.identity_map import CacheGuard

#: The text a required field gets when the press must fill it and the owner has not written it.
PLACEHOLDER = "PLACEHOLDER"


def _key_text(lookup: Mapping[str, object]) -> str:
    return ", ".join(f"{name}={value}".casefold() for name, value in sorted(lookup.items()))


def row_key(model: type[models.Model], lookup: Mapping[str, object]) -> str:
    """The key of the row of ``model`` that ``lookup`` names, with the case of it ignored."""
    return f"{model._meta.model_name}[{_key_text(lookup)}]"  # noqa: SLF001 - Django's model options


@dataclass(frozen=True)
class Relation:
    """A row another row points at, found by the target's natural key.

    ``field`` is the column of the row that holds the pointer: a foreign key, or the
    many-to-many field on a ``LinkSpec``.
    """

    field: str
    model: type[models.Model]
    lookup: Mapping[str, object]


@dataclass(frozen=True)
class Copy:
    """Columns a new row copies from a row that exists, found by its natural key."""

    model: type[models.Model]
    lookup: Mapping[str, object]
    columns: tuple[str, ...]


@dataclass(frozen=True)
class ValueChange:
    """One column of a ``ChangeSpec`` as staff read it."""

    field: str
    before: str
    after: str


def column_name(model: type[models.Model], column: str) -> str:
    """What admin calls ``column``."""
    return str(model._meta.get_field(column).verbose_name)  # noqa: SLF001 - Django's model options


@dataclass(frozen=True)
class _Spec:
    """What every spec says: where it is listed and which row it is about.

    ``lookup`` is the natural key. A name in it may reach through a foreign key
    (``condition__name``); the row it reaches is found the same way, so a parent staff
    renamed is still found. Text matches with its case ignored.
    """

    group: str
    label: str
    model: type[models.Model]
    lookup: Mapping[str, object]
    #: What the page calls this kind of write.
    action: ClassVar[str] = ""

    @property
    def key(self) -> str:
        """What a ``DefaultRowRecord`` stores for this write."""
        return row_key(self.model, self.lookup)


@dataclass(frozen=True)
class RowSpec(_Spec):
    """A row to create: ``fields`` are the columns it is written with, ``relations`` its
    foreign keys, which are found when the row is created.

    ``needs`` are rows the new one names without a foreign key, in a flow step's parameters
    say. ``copies`` names a row whose columns the new row takes. ``or_lookup`` is a second natural
    key the row may be found under: a pair stored the other way round, or a leftover name a
    ``ChangeSpec`` corrects. ``after_create`` makes the rows that must come with this one and
    returns them; it is given the credit fields the new row got and the press's
    ``CacheGuard``, to keep any existing row it changes.
    """

    action: ClassVar[str] = "Create"
    fields: Mapping[str, object] = field(default_factory=dict)
    relations: tuple[Relation, ...] = ()
    needs: tuple[Relation, ...] = ()
    copies: Copy | None = None
    or_lookup: Mapping[str, object] | None = None
    after_create: (
        Callable[[models.Model, dict[str, object], CacheGuard], list[models.Model]] | None
    ) = None

    def sets(self, column: str) -> bool:
        """Whether the row is created with ``column`` already written."""
        return column in self.fields or any(r.field == column for r in self.relations)


@dataclass(frozen=True)
class FillSpec(_Spec):
    """One column of a row that exists, filled while it is null or blank (#5609).

    The column takes ``value``, or the row ``target`` points at when it is a foreign key. A
    row whose column holds anything is left as it is.
    """

    action: ClassVar[str] = "Fill blank"
    column: str
    value: object = None
    target: Relation | None = None

    def __post_init__(self) -> None:
        if (self.target is None) == (self.value is None):
            msg = f"{self.label}: a fill takes exactly one of a value and a target."
            raise ValueError(msg)

    @property
    def key(self) -> str:
        return f"{row_key(self.model, self.lookup)}.{self.column}"


@dataclass(frozen=True)
class LinkSpec(_Spec):
    """One many-to-many link a row lacks (#5609): ``target.field`` is the field on the row,
    ``target`` the row it should link to. A link is added and never removed.

    ``capped_by`` names a column holding the most links the row may have; a row at its
    cap gets none (a Path holds no more stats than its stage number). ``on_link`` drops the
    caches the row keeps of the field, which a many-to-many write does not.
    """

    action: ClassVar[str] = "Add link"
    target: Relation
    capped_by: str = ""
    on_link: Callable[[models.Model], None] | None = None

    @property
    def key(self) -> str:
        target = _key_text(self.target.lookup)
        return f"{row_key(self.model, self.lookup)}.{self.target.field}+[{target}]"


@dataclass(frozen=True)
class ChangeSpec(_Spec):
    """Listed values that change once, from the listed old ones (#5640).

    ``old`` is every column that must still hold its old value; a name in it may reach
    through a foreign key, as a lookup does. ``new`` is what the columns take, and
    ``targets`` the rows its foreign keys take. A row that is missing, or that holds anything
    else, is left as it is, and so is a row staff set back to the old value afterwards.
    """

    action: ClassVar[str] = "Change value"
    old: Mapping[str, object]
    new: Mapping[str, object] = field(default_factory=dict)
    targets: tuple[Relation, ...] = ()

    def __post_init__(self) -> None:
        if not self.old or not self.columns:
            msg = f"{self.label}: a change names its old values and its new ones."
            raise ValueError(msg)

    @property
    def columns(self) -> tuple[str, ...]:
        """The columns the change writes."""
        return (*self.new, *(target.field for target in self.targets))

    @property
    def key(self) -> str:
        return f"{row_key(self.model, self.lookup)}>{','.join(self.columns)}"

    @property
    def changes(self) -> tuple[ValueChange, ...]:
        """What the page and the admin log show for each column the change writes."""
        after = {**self.new, **{t.field: next(iter(t.lookup.values())) for t in self.targets}}
        old = {name.partition("__")[0]: value for name, value in self.old.items()}
        return tuple(
            ValueChange(column_name(self.model, column), _shown(old.get(column)), _shown(value))
            for column, value in after.items()
        )


#: How the page shows a value that is not there.
_BLANK = "blank"


def _shown(value: object) -> str:
    """A value as the page shows it."""
    if value is None or value == "":
        return _BLANK
    if isinstance(value, bool):
        return "ticked" if value else "unticked"
    if isinstance(value, models.Choices):
        return str(value.label)
    return str(value)


DefaultSpec = RowSpec | FillSpec | LinkSpec | ChangeSpec
