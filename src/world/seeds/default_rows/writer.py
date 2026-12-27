"""Doing the listed default writes, for the groups staff ticked.

**The writer never deletes and never removes a link.** It calls no ``update_or_create``, no
``update``, no ``delete`` and no helper that corrects a row:
``world.traits.services.ensure_canonical_check_outcome``, for example, moves a drifted tier
back to its level, so it is not used here. A row that exists is written to in two places
only: ``_fill`` writes a column that is blank, and ``_change`` writes a listed value over the
listed old one, once (#5640). The one write beside a created row is ``is_styleable`` on the
bonus row a new skill makes (``building.skill_row``). Production holds rows staff
have edited, and overwriting one is the worst thing this page could do.

Every write that is done leaves a ``DefaultRowRecord``, and so does every listed write found
done already. That is what makes a second press do nothing, even to a row staff renamed,
deleted or set back.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone

from core.identity_map import CacheGuard
from world.contributors.models import CreditedContent
from world.magic.services.technique_effects import bump_technique_catalog_revision
from world.mechanics.models import ModifierTarget
from world.seeds.default_rows.reader import (
    Held,
    MissingDefaultRow,
    attname,
    is_blank,
    pending_writes,
)
from world.seeds.default_rows.specs import (
    ChangeSpec,
    Copy,
    DefaultSpec,
    FillSpec,
    LinkSpec,
    Relation,
    RowSpec,
)
from world.seeds.models import DefaultRowRecord

if TYPE_CHECKING:
    from world.contributors.models import ContentContributor

_Columns = dict[str, object]


@dataclass(frozen=True)
class RefusedRow:
    """A write the press did not make because the row's own validation refused it."""

    group: str
    label: str
    reason: str


@dataclass(frozen=True)
class FilledColumn:
    """A blank column the press filled."""

    group: str
    row: models.Model
    column: str


@dataclass(frozen=True)
class AddedLink:
    """A many-to-many link the press added."""

    group: str
    row: models.Model
    field: str
    target: models.Model


@dataclass(frozen=True)
class ChangedValue:
    """A listed value the press changed from its listed old one."""

    row: models.Model
    spec: ChangeSpec


@dataclass
class DefaultRowsCreated:
    """What one press did."""

    rows: list[models.Model] = field(default_factory=list)
    filled: list[FilledColumn] = field(default_factory=list)
    linked: list[AddedLink] = field(default_factory=list)
    changed_values: list[ChangedValue] = field(default_factory=list)
    #: Writes left undone because a row they need does not exist.
    blocked: list[MissingDefaultRow] = field(default_factory=list)
    refused: list[RefusedRow] = field(default_factory=list)
    #: How many writes each group got, in the order listed.
    per_group: dict[str, int] = field(default_factory=dict)

    @property
    def changed(self) -> int:
        """Rows created, columns filled, links added and values changed."""
        return sum(self.per_group.values())

    def count(self, group: str, writes: int = 1) -> None:
        self.per_group[group] = self.per_group.get(group, 0) + writes


def _credit(model: type[models.Model], written_by: ContentContributor | None) -> dict[str, object]:
    """The credit fields for a new row: the operator and today, on a model that has them."""
    if written_by is None or not issubclass(model, CreditedContent):
        return {}
    return {"written_by": written_by, "written_on": timezone.now().date()}


def _unique_with(model: type[models.Model], columns: Collection[str]) -> set[str]:
    """The fields a uniqueness rule of ``model`` names together with one of ``columns``.

    Django skips such a rule when one of its fields is excluded from validation, and the
    database then refuses the save, which would lose the whole press.
    """
    options = model._meta  # noqa: SLF001 - Django's model options
    rules = [*options.unique_together, *(rule.fields for rule in options.total_unique_constraints)]
    return {name for rule in rules if set(rule) & set(columns) for name in rule}


class _Press:
    """One press: the rows the database holds, what has been done so far, and the guard that
    puts the cached rows back if the transaction does not commit."""

    def __init__(self, held: Held, written_by: ContentContributor | None) -> None:
        self.held = held
        self.written_by = written_by
        self.done = DefaultRowsCreated()
        self.guard = CacheGuard()

    def write(self, spec: DefaultSpec) -> bool:
        """Do ``spec``, or report why its row refused it. ``False`` when a row is not there."""
        match spec:
            case RowSpec():
                return self._create(spec)
            case FillSpec():
                return self._fill(spec)
            case LinkSpec():
                return self._link(spec)
            case ChangeSpec():
                return self._change(spec)

    def _find(self, model: type[models.Model], lookup: Mapping[str, object]) -> models.Model | None:
        pk = self.held.find(model, lookup)
        return None if pk is None else model._default_manager.get(pk=pk)  # noqa: SLF001

    def _resolve(self, relations: Sequence[Relation]) -> dict[str, models.Model] | None:
        """The rows ``relations`` point at, or ``None`` when one is not there."""
        found: dict[str, models.Model] = {}
        for relation in relations:
            target = self._find(relation.model, relation.lookup)
            if target is None:
                return None
            found[relation.field] = target
        return found

    def _copied(self, copies: Copy | None) -> dict[str, object] | None:
        """The columns a new row copies, or ``None`` when the row it copies from is not there."""
        if copies is None:
            return {}
        source = self._find(copies.model, copies.lookup)
        if source is None:
            return None
        attnames = (attname(copies.model, column) for column in copies.columns)
        return {name: getattr(source, name) for name in attnames}

    def _refuse(self, spec: DefaultSpec, refusal: ValidationError) -> None:
        reason = "; ".join(refusal.messages)
        self.done.refused.append(RefusedRow(spec.group, spec.label, reason))

    def _create(self, spec: RowSpec) -> bool:
        found = self.held.find_listed(spec)
        if found is not None:
            # A blank this press filled is what the row is found by, a Gift's substance say.
            self.held.note_done(spec, found)
            return True
        targets = self._resolve(spec.relations)
        copied = self._copied(spec.copies)
        if targets is None or copied is None or self._resolve(spec.needs) is None:
            return False
        credit = _credit(spec.model, self.written_by)
        instance = spec.model(**spec.fields, **targets, **copied, **credit)
        try:
            instance.full_clean()
        except ValidationError as refusal:
            self._refuse(spec, refusal)
            return True
        instance.save(force_insert=True)
        extra = spec.after_create(instance, credit, self.guard) if spec.after_create else []
        self.done.rows.extend([instance, *extra])
        self.done.count(spec.group, 1 + len(extra))
        self.held.note_written(instance)
        self.held.note_done(spec, instance.pk)
        return True

    def _write_columns(self, spec: DefaultSpec, row: models.Model, values: _Columns) -> bool:
        """Write ``values`` to a row that exists; ``False`` when its validation refuses them.

        The row is the shared one every reader holds. It goes back as it was when the write
        is refused (``refused``), and when the press does not commit (``guard``).
        """
        refused = CacheGuard()
        refused.keep(row)
        self.guard.keep(row)
        for column, value in values.items():
            setattr(row, column, value)
        # Only these columns are checked, and the ones a uniqueness rule names with them:
        # another column staff left in a state the model would refuse is not this press's to
        # report. ``clean`` and the constraints that name them still run.
        checked = set(values) | _unique_with(type(row), values)
        others = [f.name for f in row._meta.concrete_fields if f.name not in checked]  # noqa: SLF001
        try:
            row.full_clean(exclude=others)
        except ValidationError as refusal:
            refused.restore()
            self._refuse(spec, refusal)
            return False
        row.save(update_fields=list(values))
        self.done.count(spec.group)
        self.held.note_written(row)
        self.held.note_done(spec, row.pk)
        return True

    def _fill(self, spec: FillSpec) -> bool:
        row = self._find(spec.model, spec.lookup)
        targets = self._resolve((spec.target,) if spec.target is not None else ())
        if row is None or targets is None:
            return False
        if not is_blank(getattr(row, attname(spec.model, spec.column))):
            return True
        value = targets[spec.column] if spec.target is not None else spec.value
        if self._write_columns(spec, row, {spec.column: value}):
            self.done.filled.append(FilledColumn(spec.group, row, spec.column))
        return True

    def _link(self, spec: LinkSpec) -> bool:
        row = self._find(spec.model, spec.lookup)
        target = self._find(spec.target.model, spec.target.lookup)
        if row is None or target is None:
            return False
        links = getattr(row, spec.target.field)
        full = bool(spec.capped_by) and links.count() >= getattr(row, spec.capped_by)
        if full or links.filter(pk=target.pk).exists():
            return True
        links.add(target)
        if spec.on_link is not None:
            spec.on_link(row)
        self.done.linked.append(AddedLink(spec.group, row, spec.target.field, target))
        self.done.count(spec.group)
        self.held.note_done(spec, row.pk)
        return True

    def _change(self, spec: ChangeSpec) -> bool:
        row = self._find(spec.model, spec.lookup)
        targets = self._resolve(spec.targets)
        old = self.held.columns_of(spec.model, spec.old)
        if row is None or targets is None or old is None:
            return False
        if any(getattr(row, name) != value for name, value in old.items()):
            return True
        if self._write_columns(spec, row, {**spec.new, **targets}):
            self.done.changed_values.append(ChangedValue(row, spec))
        return True


def _store_records(held: Held) -> None:
    """Write a record for every listed write that is done and has none."""
    kept = {
        record.key: record for record in DefaultRowRecord.objects.filter(key__in=held.unrecorded)
    }
    DefaultRowRecord.objects.bulk_create(
        DefaultRowRecord(key=key, row_id=row_id)
        for key, row_id in held.unrecorded.items()
        if key not in kept
    )
    # The row a record named is gone and staff made another under its name.
    for key, record in kept.items():
        record.row_id = held.unrecorded[key]
        record.save(update_fields=["row_id"])


def press(
    specs: Sequence[DefaultSpec],
    groups: Collection[str],
    *,
    written_by: ContentContributor | None = None,
) -> DefaultRowsCreated:
    """Do every write of ``groups`` the database lacks, and nothing in another group.

    Each new row and each written column is validated first; one the validation refuses (a
    Fury share that would sit below a worse tier's, say) is reported in ``refused`` and the
    rest go on. A write whose row is missing is reported in ``blocked``. The whole press is
    one transaction, and when a write fails the rows the idmapper holds go back as they were
    with the table. Listed writes found done are recorded whatever their group.
    """
    held = Held()
    pressed = _Press(held, written_by)
    # A new row is cached the moment it is saved, and a rolled-back press must not leave it.
    pressed.guard.watch_created(
        ModifierTarget,
        DefaultRowRecord,
        *{
            spec.model
            for spec in specs
            if isinstance(spec, RowSpec) and hasattr(spec.model, "get_all_cached_instances")
        },
    )
    try:
        with transaction.atomic():
            for row in pending_writes(held, specs, groups):
                if row.spec.group not in groups:
                    continue
                if row.blocked_by or not pressed.write(row.spec):
                    pressed.done.blocked.append(row)
            # A second walk finds what the press made done: a listed change to a row it
            # created with the new value already, say, which must not be written if staff set
            # it back.
            pending_writes(held, specs)
            _store_records(held)
    except BaseException:
        # Whatever went wrong, the commit included, the table is as it was.
        pressed.guard.restore()
        raise
    if pressed.done.changed:
        bump_technique_catalog_revision()
    return pressed.done
