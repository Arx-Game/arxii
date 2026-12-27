"""Which of the listed default writes the database lacks.

``Held`` answers every question from memory: it reads each table once, whole, and each link
table once. A row is found by the record of an earlier press first (``DefaultRowRecord``) and
by its natural key second, so a row staff renamed is still the listed one.

``pending_writes`` walks the list in the order a press makes the writes. It never looks at
which boxes are ticked except to say what a ticked group still waits on.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass

from django.contrib.admin.models import ADDITION, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.db import models

from world.seeds.default_rows.specs import (
    ChangeSpec,
    DefaultSpec,
    FillSpec,
    LinkSpec,
    Relation,
    RowSpec,
    ValueChange,
    row_key,
)
from world.seeds.models import DefaultRowRecord

#: How each press since #5607 has begun the admin log line of a row it created.
CREATED_LOG_PREFIX = "Created as a missing default row"
#: ``LogEntry.object_repr`` keeps this much of the row's text.
_LOGGED_REPR_LENGTH = 200

_Values = dict[str, object]
_Index = dict[tuple[object, ...], int]


def is_blank(value: object) -> bool:
    return value is None or value == ""


def attname(model: type[models.Model], column: str) -> str:
    """The attribute a column's stored value is under (``skill_id`` for ``skill``)."""
    return model._meta.get_field(column).attname  # noqa: SLF001 - Django's model options


def _folded(values: Collection[object]) -> tuple[object, ...]:
    """``values`` with the case of their text ignored."""
    return tuple(value.casefold() if isinstance(value, str) else value for value in values)


def _row_text(model: type[models.Model], lookup: Mapping[str, object]) -> str:
    name = model._meta.verbose_name  # noqa: SLF001 - Django's model options
    return f"{name} {', '.join(str(value) for value in lookup.values())}"


@dataclass(frozen=True)
class MissingDefaultRow:
    """One write the database lacks: a row, a blank column, a link or a listed old value."""

    spec: DefaultSpec
    #: What the write waits on when a row it needs is missing and nothing ticked would create
    #: it; empty when the press can do it.
    blocked_by: str = ""
    #: The other groups that make a row this one needs.
    needs_groups: tuple[str, ...] = ()

    @property
    def model_name(self) -> str:
        """The kind of row, for the page. A template cannot read ``spec.model._meta``, and
        calling ``spec.model`` there would build an instance, so this one stays."""
        return str(self.spec.model._meta.verbose_name)  # noqa: SLF001 - Django's model options

    @property
    def action(self) -> str:
        """What the press does: create, fill a blank, add a link or change a value."""
        return self.spec.action

    @property
    def changes(self) -> tuple[ValueChange, ...]:
        """The old and new values, for a write that changes a listed value."""
        return self.spec.changes if isinstance(self.spec, ChangeSpec) else ()


class Held:
    """The rows the database holds, and which listed write each one stands for."""

    def __init__(self) -> None:
        self._tables: dict[type[models.Model], dict[int, _Values]] = {}
        self._indexes: dict[type[models.Model], dict[tuple[str, ...], _Index]] = {}
        self._links: dict[tuple[type[models.Model], str], set[tuple[int, int]]] = {}
        self.records: dict[str, int] = dict(DefaultRowRecord.objects.values_list("key", "row_id"))
        #: Writes found done with no record of them yet. A press stores them.
        self.unrecorded: dict[str, int] = {}

    def table(self, model: type[models.Model]) -> dict[int, _Values]:
        """Every row of ``model`` by its id."""
        if model not in self._tables:
            rows = model._default_manager.order_by("pk").values()  # noqa: SLF001
            pk_name = model._meta.pk.attname  # noqa: SLF001 - Django's model options
            self._tables[model] = {row[pk_name]: row for row in rows}
        return self._tables[model]

    def find(self, model: type[models.Model], lookup: Mapping[str, object]) -> int | None:
        """The id of the row ``lookup`` names, or ``None`` when there is none."""
        if set(lookup) == {"pk"}:
            return lookup["pk"] if lookup["pk"] in self.table(model) else None
        recorded = self.records.get(row_key(model, lookup))
        if recorded is not None and recorded in self.table(model):
            return recorded
        columns = self.columns_of(model, lookup)
        if columns is None:
            return None
        return self._index(model, tuple(columns)).get(_folded(columns.values()))

    def find_listed(self, spec: RowSpec) -> int | None:
        """The id of the row ``spec`` lists, under either of its natural keys."""
        found = self.find(spec.model, spec.lookup)
        if found is None and spec.or_lookup is not None:
            found = self.find(spec.model, spec.or_lookup)
        return found

    def columns_of(self, model: type[models.Model], lookup: Mapping[str, object]) -> _Values | None:
        """``lookup`` as the values the row's own columns hold, or ``None`` when a row it
        reaches through is missing."""
        columns: _Values = {}
        through: dict[str, dict[str, object]] = {}
        for name, value in lookup.items():
            column, _, rest = name.partition("__")
            if not rest:
                columns[attname(model, column)] = value
            elif value is None:
                columns[attname(model, column)] = None
            else:
                through.setdefault(column, {})[rest] = value
        for column, inner in through.items():
            related = model._meta.get_field(column).related_model  # noqa: SLF001
            pk = self.find(related, inner)
            if pk is None:
                return None
            columns[attname(model, column)] = pk
        return columns

    def _index(self, model: type[models.Model], names: tuple[str, ...]) -> _Index:
        """The first row that holds each set of values in the columns ``names``."""
        indexes = self._indexes.setdefault(model, {})
        if names not in indexes:
            index: _Index = {}
            for pk, row in self.table(model).items():
                index.setdefault(_folded([row[name] for name in names]), pk)
            indexes[names] = index
        return indexes[names]

    def linked(self, model: type[models.Model], field_name: str) -> set[tuple[int, int]]:
        """Every ``(row pk, target pk)`` pair the many-to-many field ``field_name`` holds."""
        cache_key = (model, field_name)
        if cache_key not in self._links:
            m2m = model._meta.get_field(field_name)  # noqa: SLF001
            through = m2m.remote_field.through
            row_column = f"{m2m.m2m_field_name()}_id"
            target_column = f"{m2m.m2m_reverse_field_name()}_id"
            pairs = through._default_manager.values_list(row_column, target_column)  # noqa: SLF001
            self._links[cache_key] = set(pairs)
        return self._links[cache_key]

    def note_written(self, row: models.Model) -> None:
        """Remember what a row the press just wrote holds, so the writes after it find it."""
        fields = row._meta.concrete_fields  # noqa: SLF001 - Django's model options
        values = {field.attname: getattr(row, field.attname) for field in fields}
        self.table(type(row))[row.pk] = values
        for names, index in self._indexes.get(type(row), {}).items():
            index.setdefault(_folded([values[name] for name in names]), row.pk)

    def note_done(self, spec: DefaultSpec, row_pk: int) -> None:
        """Remember that ``spec`` is done, to the row ``row_pk``."""
        self.records[spec.key] = row_pk
        self.unrecorded[spec.key] = row_pk


class _Presses:
    """The rows earlier presses created, read from the admin log.

    The presses of #5607 and #5609 kept no records. Their log lines hold the id of the row
    and what it was called when it was made, which finds a row staff renamed since.
    """

    def __init__(self, held: Held, specs: Sequence[DefaultSpec]) -> None:
        self._held = held
        self._specs = specs
        self._made: dict[tuple[int, str], list[int]] | None = None

    def _read(self) -> dict[tuple[int, str], list[int]]:
        taken = {
            (ContentType.objects.get_for_model(spec.model, for_concrete_model=False).pk, pk)
            for spec in self._specs
            if isinstance(spec, RowSpec) and (pk := self._held.find_listed(spec)) is not None
        }
        made: dict[tuple[int, str], list[int]] = {}
        lines = LogEntry.objects.filter(
            action_flag=ADDITION, change_message__startswith=CREATED_LOG_PREFIX
        ).values_list("content_type_id", "object_id", "object_repr")
        for content_type_id, object_id, text in lines:
            if object_id.isdecimal() and (content_type_id, int(object_id)) not in taken:
                made.setdefault((content_type_id, text), []).append(int(object_id))
        return made

    def row_made_for(self, spec: RowSpec) -> int | None:
        """The id of the one row an earlier press made for ``spec``, whatever it is called
        now and whether or not it still exists. ``None`` when no line, or more than one, fits."""
        if set(spec.lookup) == {"pk"}:
            return None
        if self._made is None:
            self._made = self._read()
        content_type = ContentType.objects.get_for_model(spec.model, for_concrete_model=False)
        if not any(owner == content_type.pk for owner, _ in self._made):
            return None
        targets = {}
        for relation in spec.relations:
            pk = self._held.find(relation.model, relation.lookup)
            if pk is None:
                return None
            targets[relation.field] = relation.model._default_manager.get(pk=pk)  # noqa: SLF001
        text = str(spec.model(**spec.fields, **targets))[:_LOGGED_REPR_LENGTH]
        found = self._made.get((content_type.pk, text), [])
        return found[0] if len(found) == 1 else None


@dataclass(frozen=True)
class _Need:
    """What stands between a write and the row it needs."""

    blocked_by: str = ""
    groups: tuple[str, ...] = ()
    #: The row is one staff deleted, so the write is not wanted either.
    gone: bool = False


class _Reading:
    """One walk of the list, keeping what the earlier writes would create."""

    def __init__(
        self, held: Held, specs: Sequence[DefaultSpec], groups: Collection[str] | None
    ) -> None:
        self.held = held
        self.specs = specs
        self.groups = groups
        self.presses = _Presses(held, specs)
        #: The rows a press would create, by key, and the rows a fill makes findable by the
        #: column it fills: a Gift found by its substance has none until the fill.
        self.coming: dict[str, RowSpec | FillSpec] = {}
        #: The keys of listed rows staff deleted, and of the rows that needed one of them.
        self.gone: set[str] = set()

    def walk(self) -> Iterator[MissingDefaultRow]:
        for spec in self.specs:
            match spec:
                case RowSpec():
                    row = self._row(spec)
                case FillSpec():
                    row = self._fill(spec)
                case LinkSpec():
                    row = self._link(spec)
                case ChangeSpec():
                    row = self._change(spec)
            if row is not None:
                yield row

    def _need(
        self, group: str, rows: Sequence[tuple[type[models.Model], Mapping[str, object]]]
    ) -> _Need:
        """What ``rows`` still wait on, for a write in ``group``: the first one nothing would
        create, or the other groups that make them."""
        makers: list[str] = []
        for model, lookup in rows:
            if self.held.find(model, lookup) is not None:
                continue
            key = row_key(model, lookup)
            if key in self.gone:
                return _Need(gone=True)
            maker = self.coming.get(key)
            text = f"needs the {_row_text(model, lookup)} row first"
            if maker is None:
                return _Need(blocked_by=text)
            if maker.group == group:
                continue
            if self.groups is not None and maker.group not in self.groups:
                return _Need(blocked_by=f"{text}, from the group {maker.group}")
            makers.append(maker.group)
        return _Need(groups=tuple(dict.fromkeys(makers)))

    def _missing(
        self, spec: DefaultSpec, relations: Sequence[Relation], *others: tuple
    ) -> MissingDefaultRow | None:
        """``spec`` as a missing write, or ``None`` when staff deleted a row it needs."""
        rows = [*others, *((relation.model, relation.lookup) for relation in relations)]
        need = self._need(spec.group, rows)
        if need.gone:
            self.gone.add(spec.key)
            return None
        return MissingDefaultRow(spec, need.blocked_by, need.groups)

    def _done(self, spec: DefaultSpec, row_pk: int) -> bool:
        """Whether a record says ``spec`` was done to the row ``row_pk``."""
        return self.held.records.get(spec.key) == row_pk

    def _row(self, spec: RowSpec) -> MissingDefaultRow | None:
        held = self.held
        found = held.find_listed(spec)
        if found is not None:
            if not self._done(spec, found):
                held.note_done(spec, found)
            return None
        if spec.key in held.records:
            self.gone.add(spec.key)
            return None
        made = self.presses.row_made_for(spec)
        if made is not None:
            held.note_done(spec, made)
            if made not in held.table(spec.model):
                self.gone.add(spec.key)
            return None
        copied = [(spec.copies.model, spec.copies.lookup)] if spec.copies is not None else []
        row = self._missing(spec, (*spec.relations, *spec.needs), *copied)
        if row is not None and not row.blocked_by:
            self.coming[spec.key] = spec
        return row

    def _fill(self, spec: FillSpec) -> MissingDefaultRow | None:
        targets = (spec.target,) if spec.target is not None else ()
        found = self.held.find(spec.model, spec.lookup)
        if found is None:
            if spec.key in self.held.records:
                return None  # done, and staff renamed or deleted the row since
            maker = self.coming.get(row_key(spec.model, spec.lookup))
            if isinstance(maker, RowSpec) and maker.sets(spec.column):
                return None
            return self._missing(spec, targets, (spec.model, spec.lookup))
        if self._done(spec, found):
            return None
        value = self.held.table(spec.model)[found][attname(spec.model, spec.column)]
        if not is_blank(value):
            self.held.note_done(spec, found)
            return None
        row = self._missing(spec, targets)
        if row is not None and not row.blocked_by and spec.target is not None:
            filled = {f"{spec.column}__{name}": v for name, v in spec.target.lookup.items()}
            self.coming.setdefault(row_key(spec.model, filled), spec)
        return row

    def _link(self, spec: LinkSpec) -> MissingDefaultRow | None:
        found = self.held.find(spec.model, spec.lookup)
        if found is None:
            if spec.key in self.held.records:
                return None  # done, and staff renamed or deleted the row since
            return self._missing(spec, (spec.target,), (spec.model, spec.lookup))
        if self._done(spec, found):
            return None
        links = self.held.linked(spec.model, spec.target.field)
        target = self.held.find(spec.target.model, spec.target.lookup)
        if target is not None and (found, target) in links:
            self.held.note_done(spec, found)
            return None
        if spec.capped_by:
            cap = self.held.table(spec.model)[found][attname(spec.model, spec.capped_by)]
            if sum(1 for owner, _ in links if owner == found) >= cap:
                return None
        return self._missing(spec, (spec.target,))

    def _change(self, spec: ChangeSpec) -> MissingDefaultRow | None:
        found = self.held.find(spec.model, spec.lookup)
        if found is None or self._done(spec, found):
            return None
        old = self.held.columns_of(spec.model, spec.old)
        row = self.held.table(spec.model)[found]
        if old is None or any(row[name] != value for name, value in old.items()):
            self.held.note_done(spec, found)
            return None
        return self._missing(spec, spec.targets)


def pending_writes(
    held: Held, specs: Sequence[DefaultSpec], groups: Collection[str] | None = None
) -> list[MissingDefaultRow]:
    """Each write in ``specs`` the database lacks, in the order a press makes them.

    ``groups`` are the ones being pressed; ``None`` reads the list as if every group were. A
    write that needs a row nothing would create is listed with ``blocked_by``, and so is one
    whose row belongs to a group that is not pressed. A write staff undid is not listed, and
    neither is one that needs a row they deleted. ``held`` keeps every write found done that
    has no record yet.
    """
    return list(_Reading(held, specs, groups).walk())
