"""The combo map's reads (#4891, slice 3 of #4843): what sets and reads a property or condition.

Pure reads. A property is set by whatever lands a condition carrying it (on the template,
or on one of its stages); it is read by any row that checks for it. A condition is set by
whatever lands it, and read both by rows that name it and by readers of every property it
carries.

The source list in ``sources`` costs no query per source (#5352). A staff-written table is
loaded whole once per process, with what its rows point at joined into that one load, and
filtered in memory afterwards (``cached_all``). The tables play writes are read together:
one UNION query finds every matching row in all of them, and one more query per source
that has any loads those rows. So a new source field adds no query to a page.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field

from django.db.models import IntegerField, Model, Q, Value
from django.urls import reverse

from web.admin.authoring.links import admin_change_url
from web.admin.combo_map.sources import (
    READER_SOURCES,
    SETTER_SOURCES,
    ReaderSource,
    Reads,
    RowText,
    SetterSource,
)
from world.conditions.models import ConditionStage, ConditionTemplate
from world.mechanics.models import Property

#: Page kinds, shown beside the name and used to pick the page's copy.
PROPERTY_KIND = "property"
CONDITION_KIND = "condition"


@dataclass(frozen=True)
class SourceLink:
    """A row's label and its admin change page, or no link when its model has no admin."""

    label: str
    url: str | None


@dataclass(frozen=True)
class CarrierRow:
    """One condition carrying a property, or one property a condition carries.

    ``stages`` holds the stage numbers when only those stages carry it; empty when the
    template itself does.
    """

    pk: int
    name: str
    stages: tuple[int, ...] = ()

    @property
    def stage_note(self) -> str:
        if not self.stages:
            return ""
        noun = "stage" if len(self.stages) == 1 else "stages"
        return f"({noun} {', '.join(str(n) for n in self.stages)} only)"


@dataclass(frozen=True)
class SetterRow:
    """One authored row landing a condition. ``condition_pk`` is the landed template's pk;
    ``condition`` its name, for display only."""

    source: SourceLink
    kind: str
    condition: str
    lands: str
    condition_pk: int


@dataclass(frozen=True)
class ReaderRow:
    source: SourceLink
    kind: str
    does: str


@dataclass(frozen=True)
class SetterLine:
    """One line of the Set by table: a setter, or a carrying condition nothing sets."""

    setter: SetterRow | None = None
    unset_condition: str = ""


@dataclass(frozen=True)
class ReaderGroup:
    """The readers of one subject. ``heading`` is blank on a property's page (one group)."""

    heading: str
    readers: list[ReaderRow] = field(default_factory=list)


@dataclass(frozen=True)
class ComboMap:
    name: str
    kind: str
    edit_url: str
    carriers: list[CarrierRow]
    set_by: list[SetterLine]
    reader_groups: list[ReaderGroup]

    @property
    def set_by_nothing(self) -> bool:
        return not any(line.setter for line in self.set_by)

    @property
    def read_by_nothing(self) -> bool:
        return not any(group.readers for group in self.reader_groups)


def _resolve(row: Model, path: str) -> Model:
    obj = row
    for part in path.split(".") if path else ():
        obj = getattr(obj, part)
    return obj


def _link(row: Model, owner: str, label: RowText | None) -> SourceLink:
    obj = _resolve(row, owner)
    text = label(row) if label is not None else str(obj)
    return SourceLink(label=text, url=admin_change_url(f"arxii.{type(obj).__name__}", obj.pk))


def conditions_carrying(prop: Property) -> list[CarrierRow]:
    """Every condition carrying ``prop``: on the template, or only on some of its stages."""
    whole = {t.pk: t for t in ConditionTemplate.objects.filter(properties=prop)}
    staged: dict[int, list[ConditionStage]] = defaultdict(list)
    for stage in ConditionStage.objects.filter(properties=prop).select_related("condition"):
        if stage.condition_id not in whole:
            staged[stage.condition_id].append(stage)
    rows = [CarrierRow(pk=t.pk, name=t.name) for t in whole.values()]
    for stages in staged.values():
        template = stages[0].condition
        rows.append(
            CarrierRow(
                pk=template.pk,
                name=template.name,
                stages=tuple(sorted(s.stage_order for s in stages)),
            )
        )
    return sorted(rows, key=lambda row: row.name)


def properties_carried_by(templates: Iterable[ConditionTemplate]) -> dict[int, list[CarrierRow]]:
    """Every property each of ``templates`` carries, keyed by template pk, in two queries.

    A property on the template itself, or only on some of its stages (#4906 reads every
    condition at once for the missing combat content flags).
    """
    template_ids = {t.pk for t in templates}
    by_template: dict[int, list[CarrierRow]] = {pk: [] for pk in template_ids}
    if not template_ids:
        return by_template
    whole: dict[int, dict[int, Property]] = defaultdict(dict)
    template_links = ConditionTemplate.properties.through.objects.filter(
        conditiontemplate_id__in=template_ids
    ).select_related("property")
    for link in template_links:
        whole[link.conditiontemplate_id][link.property_id] = link.property
    staged: dict[int, dict[int, tuple[Property, list[int]]]] = defaultdict(dict)
    stage_links = ConditionStage.properties.through.objects.filter(
        conditionstage__condition_id__in=template_ids
    ).select_related("property", "conditionstage")
    for link in stage_links:
        template_id = link.conditionstage.condition_id
        if link.property_id not in whole[template_id]:
            entry = staged[template_id].setdefault(link.property_id, (link.property, []))
            entry[1].append(link.conditionstage.stage_order)
    for template_id in template_ids:
        rows = [CarrierRow(pk=p.pk, name=p.name) for p in whole[template_id].values()]
        rows.extend(
            CarrierRow(pk=prop.pk, name=prop.name, stages=tuple(sorted(orders)))
            for prop, orders in staged[template_id].values()
        )
        by_template[template_id] = sorted(rows, key=lambda row: row.name)
    return by_template


def properties_carried(template: ConditionTemplate) -> list[CarrierRow]:
    """Every property ``template`` carries: on itself, or only on some of its stages."""
    return properties_carried_by([template])[template.pk]


Source = SetterSource | ReaderSource


def _names_a_stage(source: Source) -> bool:
    return isinstance(source, ReaderSource) and source.reads == Reads.STAGE


def _named_pk(source: Source, row: Model) -> int | None:
    """The pk ``row`` names through the source's field: a stage reader names its template."""
    if _names_a_stage(source):
        stage = getattr(row, source.field)
        return stage.condition_id if stage is not None else None
    return getattr(row, f"{source.field}_id")


def _queried_rows(sources: Sequence[Source], named: set[int]) -> dict[int, list[Model]]:
    """The rows of each ``read_by_query`` source naming one of ``named``, by source index.

    One UNION query over every such table finds the rows; a source with none costs no
    more, and one with some costs one query to load them with what they point at.
    """
    selects = []
    for index, source in enumerate(sources):
        if not source.read_by_query:
            continue
        path = f"{source.field}__condition_id" if _names_a_stage(source) else f"{source.field}_id"
        selects.append(
            source.model.objects.filter(**{f"{path}__in": named})
            .annotate(source_index=Value(index, output_field=IntegerField()))
            .order_by()  # a model's default ordering is not allowed inside a UNION
            .values_list("source_index", "pk")
        )
    if not selects:
        return {}
    found: dict[int, list[int]] = defaultdict(list)
    for index, pk in selects[0].union(*selects[1:], all=True):
        found[index].append(pk)
    return {
        index: list(
            sources[index]
            .model.objects.filter(pk__in=pks)
            .select_related(sources[index].field, *sources[index].related)
        )
        for index, pks in found.items()
    }


def _rows_naming(sources: Sequence[Source], named: set[int]) -> Iterator[tuple[Source, Model, int]]:
    """Each row of ``sources`` whose field names one of ``named``, and the pk it names.

    In the order of ``sources``. See the module docstring for what each kind of table
    costs to read.
    """
    queried = _queried_rows(sources, named)
    for index, source in enumerate(sources):
        if source.read_by_query:
            rows = queried.get(index, [])
        else:
            lookup = source.model.objects.cached_all(source.field, *source.related)
            rows = sorted(lookup, key=lambda row: row.pk)
        for row in rows:
            pk = _named_pk(source, row)
            if pk not in named:
                continue
            if isinstance(source, SetterSource) and source.narrow and not source.narrow(row):
                continue
            yield source, row, pk


def setters_for_conditions(templates: Iterable[ConditionTemplate]) -> list[SetterRow]:
    """Every authored row that lands one of ``templates``, ordered by condition then source."""
    template_ids = {t.pk for t in templates}
    if not template_ids:
        return []
    rows: list[SetterRow] = []
    for source, row, _pk in _rows_naming(SETTER_SOURCES, template_ids):
        condition = getattr(row, source.field)
        rows.append(
            SetterRow(
                source=_link(row, source.owner, source.label),
                kind=source.kind,
                condition=condition.name,
                lands=f"{condition.name} {source.where(row)}",
                condition_pk=condition.pk,
            )
        )
    return sorted(rows, key=lambda r: (r.condition, r.kind, r.source.label))


def _reader_row(source: ReaderSource, row: Model) -> ReaderRow:
    return ReaderRow(
        source=_link(row, source.owner, source.label),
        kind=source.kind,
        does=source.does(row),
    )


def _readers(reads: tuple[Reads, ...], named: Iterable[int]) -> dict[int, list[ReaderRow]]:
    """Every reader of each pk in ``named``, from the sources that read one of ``reads``."""
    named_ids = set(named)
    by_named: dict[int, list[ReaderRow]] = {pk: [] for pk in named_ids}
    if not named_ids:
        return by_named
    sources = [source for source in READER_SOURCES if source.reads in reads]
    for source, row, pk in _rows_naming(sources, named_ids):
        by_named[pk].append(_reader_row(source, row))
    return {
        pk: sorted(rows, key=lambda r: (r.kind, r.source.label)) for pk, rows in by_named.items()
    }


def readers_for_properties(prop_ids: Iterable[int]) -> dict[int, list[ReaderRow]]:
    """Every reader of each property in ``prop_ids``, keyed by property pk."""
    return _readers((Reads.PROPERTY,), prop_ids)


def readers_for_property(prop: Property) -> list[ReaderRow]:
    return readers_for_properties([prop.pk])[prop.pk]


def readers_for_conditions(templates: Iterable[ConditionTemplate]) -> dict[int, list[ReaderRow]]:
    """Every reader naming each of ``templates`` itself, or one of its stages, keyed by pk."""
    return _readers((Reads.CONDITION, Reads.STAGE), (t.pk for t in templates))


def readers_for_condition(template: ConditionTemplate) -> list[ReaderRow]:
    """Every reader naming ``template`` itself, or one of its stages."""
    return readers_for_conditions([template])[template.pk]


def _set_by(templates: list[ConditionTemplate]) -> list[SetterLine]:
    setters = setters_for_conditions(templates)
    set_ids = {row.condition_pk for row in setters}
    lines = [SetterLine(setter=row) for row in setters]
    lines.extend(
        SetterLine(unset_condition=t.name)
        for t in sorted(templates, key=lambda t: t.name)
        if t.pk not in set_ids
    )
    return lines


def property_map(pk: int) -> ComboMap | None:
    """The combo map for one property, or ``None`` when there is no such property."""
    prop = Property.objects.filter(pk=pk).first()
    if prop is None:
        return None
    carriers = conditions_carrying(prop)
    templates = list(
        ConditionTemplate.objects.filter(Q(properties=prop) | Q(stages__properties=prop)).distinct()
    )
    return ComboMap(
        name=prop.name,
        kind=PROPERTY_KIND,
        edit_url=reverse("admin:arxii_property_change", args=[prop.pk]),
        carriers=carriers,
        set_by=_set_by(templates),
        reader_groups=[ReaderGroup(heading="", readers=readers_for_property(prop))],
    )


def condition_map(pk: int) -> ComboMap | None:
    """The combo map for one condition, or ``None`` when there is no such condition."""
    template = ConditionTemplate.objects.filter(pk=pk).first()
    if template is None:
        return None
    carried = properties_carried(template)
    props = list(
        Property.objects.filter(
            Q(condition_templates=template) | Q(condition_stages_carrying__condition=template)
        )
        .distinct()
        .order_by("name")
    )
    by_property = readers_for_properties(p.pk for p in props)
    groups = [ReaderGroup(heading=template.name, readers=readers_for_condition(template))]
    groups.extend(ReaderGroup(heading=p.name, readers=by_property[p.pk]) for p in props)
    return ComboMap(
        name=template.name,
        kind=CONDITION_KIND,
        edit_url=reverse("admin:arxii_conditiontemplate_change", args=[template.pk]),
        carriers=carried,
        set_by=_set_by([template]),
        reader_groups=groups,
    )
