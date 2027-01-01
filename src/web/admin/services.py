"""
Import analysis and execution for fixture data.

Provides two main entry points:
- analyze_fixture(): dry-run comparison of fixture data against DB
- execute_import(): adds the file's new rows, all of them or none

An upload never changes or deletes a row that exists (ADR-6192).

These are designed to be called from views (or tests) with raw JSON strings.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
import json
import logging
from typing import Any

from django.core import serializers
from django.db import models, transaction
from django.db.models.fields.related import ForeignKey

from core.app_domains import resolve_model_by_name
from core.natural_keys import (
    NaturalKeyMixin,
    count_natural_key_args,
    flush_natural_key_indexes,
)
from core.row_caches import forget_rows_after_rollback, pop_parent_lists_of
from core.table_cache import forget_table_reads
from evennia_extensions.mixins import RelatedCacheClearingMixin
from web.admin.constants import ImportAction
from world.checks.models import CheckType
from world.conditions.models import ConditionStage, ConditionTemplate
from world.traits.models import ResultChart, ResultChartOutcome

logger = logging.getLogger(__name__)

HARDCODED_EXCLUDED_APPS = frozenset(
    {
        "sessions",
        "contenttypes",
        "django_migrations",
        "admin",
        "server",
        "scripts",
        "comms",
        "help",
        "typeclasses",
    }
)

_MODEL_KEY_PARTS = 2  # "app_label.model_name"


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class ModelAnalysis:
    """Analysis results for a single model in the fixture."""

    app_label: str
    model_name: str
    verbose_name: str
    has_natural_key: bool
    # Record counts
    in_file: int = 0
    in_db: int = 0
    new_count: int = 0  # In file but not in DB
    changed_count: int = 0  # In file and DB, fields differ
    unchanged_count: int = 0  # In file and DB, fields match
    local_only_count: int = 0  # In DB but not in file
    # Warnings
    warnings: list[str] = field(default_factory=list)
    # Detailed record info for UI
    changed_records: list[dict[str, Any]] = field(default_factory=list)
    local_only_records: list[str] = field(default_factory=list)
    # Is this from an instance data app?
    is_instance_data: bool = False
    # Does a record give a link only as a row number? The import refuses such a record.
    has_link_by_number: bool = False

    @property
    def add_by_default(self) -> bool:
        """Whether the preview preselects adding this model's rows.

        Rows without a natural key cannot be told from the ones already stored, so they are
        suggested only for an empty table.
        """
        if self.is_instance_data or self.has_link_by_number:
            return False
        if self.in_db and not self.has_natural_key:
            return False
        return self.new_count > 0


@dataclass
class FixtureAnalysis:
    """Complete analysis of a fixture file."""

    models: list[ModelAnalysis] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    total_records: int = 0
    total_models: int = 0
    # (app_label, model_name) pairs in dependency order
    dependency_order: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class ModelImportResult:
    """Results for a single model's import."""

    app_label: str
    model_name: str
    action: str  # ImportAction value
    created: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)


@dataclass
class ImportResult:
    """Complete results of an import operation."""

    success: bool = True
    models: list[ModelImportResult] = field(default_factory=list)
    error_message: str = ""
    total_created: int = 0


# ---------------------------------------------------------------------------
# Natural key helpers
# ---------------------------------------------------------------------------


def _extract_natural_key_from_fields(
    model_class: type[models.Model],
    fields_dict: dict[str, Any],
) -> tuple[Any, ...] | None:
    """Extract the flat natural key tuple from a fixture record's fields dict.

    For regular fields the value is taken directly. For FK fields whose related
    model also has a NaturalKeyConfig the value is already stored as a list
    (the related model's natural key) in the fixture. We flatten these into
    one continuous tuple so it can be passed to ``get_by_natural_key()``.

    Returns ``None`` if the model has no ``NaturalKeyConfig`` or a required
    field is missing from *fields_dict*.
    """
    if not hasattr(model_class, "NaturalKeyConfig"):
        return None

    config = model_class.NaturalKeyConfig
    key_parts: list[Any] = []

    for field_name in config.fields:
        if field_name not in fields_dict:
            return None
        _append_nk_part(model_class, field_name, fields_dict[field_name], key_parts)

    return tuple(key_parts)


def _append_nk_part(
    model_class: type[models.Model],
    field_name: str,
    value: Any,
    key_parts: list[Any],
) -> None:
    """Append a single natural key field's contribution to *key_parts*."""
    model_field = model_class._meta.get_field(field_name)  # noqa: SLF001

    if not isinstance(model_field, ForeignKey):
        key_parts.append(value)
        return

    related_model = model_field.related_model

    # Self-referential FK: keep as single nested value (None or list)
    if related_model is model_class:
        key_parts.append(value)
        return

    if not hasattr(related_model, "NaturalKeyConfig"):
        key_parts.append(value)
        return

    # Regular FK with natural key support — value is a list or None
    if value is None:
        num_args = count_natural_key_args(related_model)
        key_parts.extend([None] * num_args)
    elif isinstance(value, list):
        key_parts.extend(value)
    else:
        # Scalar PK reference — shouldn't happen with
        # use_natural_foreign_keys but handle gracefully.
        key_parts.append(value)


def _has_natural_key(model_class: type[models.Model]) -> bool:
    """Return True if a file can name a row of *model_class* by its natural key."""
    return issubclass(model_class, NaturalKeyMixin) and model_class.identity_fields() is not None


def _is_settings_table(model_class: type[models.Model]) -> bool:
    """Whether the model's natural key is its primary key: a table of one settings row."""
    return hasattr(model_class, "NaturalKeyConfig") and not _has_natural_key(model_class)


def _link_given_by_number(model_class: type[models.Model], fields: dict[str, Any]) -> str | None:
    """Name the first link that *fields* gives only as a row number, or ``None``.

    The number comes from another database, or from a row the file adds under a new number,
    so here it may belong to an unrelated row.
    """
    meta = model_class._meta  # noqa: SLF001
    for link in (*meta.fields, *meta.many_to_many):
        if not link.is_relation:
            continue
        if link.primary_key and link.name not in fields:
            return link.name
        target_key = link.related_model._meta.pk  # noqa: SLF001
        if not (isinstance(target_key, models.AutoField) or target_key.is_relation):
            continue
        given = fields.get(link.name)
        named = given if link.many_to_many else [given]
        if any(value is not None and not isinstance(value, list) for value in named or ()):
            return link.name
    return None


# ---------------------------------------------------------------------------
# Field comparison helpers
# ---------------------------------------------------------------------------


def _compare_fields(
    model_class: type[models.Model],
    existing: models.Model,
    fixture_fields: dict[str, Any],
) -> list[dict[str, Any]]:
    """Compare fixture fields against an existing DB record.

    Returns a list of dicts describing each changed field::

        [{"field": "description", "old": "...", "new": "..."}]

    FK fields are compared by natural key when available; otherwise by PK.
    M2M fields are skipped (they are handled separately during import).
    """
    changes: list[dict[str, Any]] = []

    for model_field in model_class._meta.get_fields():  # noqa: SLF001
        if not _is_comparable_field(model_field, fixture_fields):
            continue
        diff = _compare_single_field(model_field, existing, fixture_fields)
        if diff is not None:
            changes.append(diff)

    return changes


def _is_comparable_field(
    model_field: models.Field,
    fixture_fields: dict[str, Any],
) -> bool:
    """Return True if this field should be included in comparison."""
    if not hasattr(model_field, "attname"):
        return False
    if isinstance(model_field, models.ManyToManyField):
        return False
    if model_field.primary_key:
        return False
    return model_field.name in fixture_fields


def _compare_single_field(
    model_field: models.Field,
    existing: models.Model,
    fixture_fields: dict[str, Any],
) -> dict[str, Any] | None:
    """Compare one field; return a change dict or None if identical."""
    field_name = model_field.name
    fixture_value = fixture_fields[field_name]

    if isinstance(model_field, ForeignKey):
        return _compare_fk_field(model_field, existing, fixture_value)

    existing_value = getattr(existing, field_name, None)
    if existing_value != fixture_value:
        return {"field": field_name, "old": existing_value, "new": fixture_value}
    return None


def _compare_fk_field(
    model_field: ForeignKey,
    existing: models.Model,
    fixture_value: Any,
) -> dict[str, Any] | None:
    """Compare a FK field; return a change dict or None if identical."""
    field_name = model_field.name
    related_model = model_field.related_model
    existing_related = getattr(existing, field_name, None)

    if hasattr(related_model, "NaturalKeyConfig") and isinstance(fixture_value, list):
        existing_nk = list(existing_related.natural_key()) if existing_related else None
        if fixture_value != existing_nk:
            return {"field": field_name, "old": existing_nk, "new": fixture_value}
    else:
        existing_fk_id = getattr(existing, model_field.attname, None)
        if fixture_value != existing_fk_id:
            return {"field": field_name, "old": existing_fk_id, "new": fixture_value}
    return None


# ---------------------------------------------------------------------------
# Dependency ordering
# ---------------------------------------------------------------------------


def _get_dependency_order(
    model_keys: set[tuple[str, str]],
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Return topological sort of *model_keys* and any cycle nodes.

    Uses Kahn's algorithm. Models whose FK targets are also in the import set
    are placed after their dependencies. Models with no dependencies (or whose
    dependencies are outside the import set) come first.

    Returns (ordered_keys, cycle_nodes) where cycle_nodes are models involved
    in FK dependency cycles (appended at end of ordered_keys).
    """
    in_degree: dict[tuple[str, str], int] = dict.fromkeys(model_keys, 0)
    dependents: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)

    for app_label, model_name in model_keys:
        _build_edges(app_label, model_name, model_keys, in_degree, dependents)

    order, cycle_nodes = _kahns_sort(in_degree, dependents, model_keys)
    return order, cycle_nodes


def _build_edges(
    app_label: str,
    model_name: str,
    model_keys: set[tuple[str, str]],
    in_degree: dict[tuple[str, str], int],
    dependents: dict[tuple[str, str], list[tuple[str, str]]],
) -> None:
    """Populate *in_degree* and *dependents* for one model's FK edges."""
    try:
        # resolve_model_by_name (not apps.get_model) so a pre-#2906 backup's
        # stale domain-style label (e.g. "magic.technique") still resolves --
        # see the module-level note in execute_import().
        model_class = resolve_model_by_name(f"{app_label}.{model_name}")
    except LookupError:
        return

    for model_field in model_class._meta.get_fields():  # noqa: SLF001
        if not isinstance(model_field, ForeignKey):
            continue
        related = model_field.related_model
        rel_key = (
            related._meta.app_label,  # noqa: SLF001
            related._meta.model_name,  # noqa: SLF001
        )
        if rel_key == (app_label, model_name):
            continue  # skip self-referential FKs
        if rel_key in model_keys:
            in_degree[(app_label, model_name)] += 1
            dependents[rel_key].append((app_label, model_name))


def _kahns_sort(
    in_degree: dict[tuple[str, str], int],
    dependents: dict[tuple[str, str], list[tuple[str, str]]],
    model_keys: set[tuple[str, str]],
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Execute Kahn's algorithm; return (sorted, cycle_nodes)."""
    queue: deque[tuple[str, str]] = deque(sorted(k for k, deg in in_degree.items() if deg == 0))
    result: list[tuple[str, str]] = []

    while queue:
        node = queue.popleft()
        result.append(node)
        for dependent in sorted(dependents[node]):
            in_degree[dependent] -= 1
            if in_degree[dependent] == 0:
                queue.append(dependent)

    # Remaining nodes indicate dependency cycles
    remaining = sorted(k for k in model_keys if k not in set(result))
    result.extend(remaining)
    return result, remaining


# ---------------------------------------------------------------------------
# Analysis helpers (called from analyze_fixture)
# ---------------------------------------------------------------------------


def _parse_fixture_json(fixture_data: str) -> list | None:
    """Parse raw JSON; return the list of records or None on error."""
    try:
        data = json.loads(fixture_data)
    except (json.JSONDecodeError, TypeError):
        return None
    if isinstance(data, list):
        return data
    return None


def _group_fixture_records(
    records: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Group raw fixture records by their ``model`` key."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        model_key = record.get("model")
        if model_key:
            grouped[model_key].append(record)
    return grouped


def _analyze_model(
    model_key: str,
    model_records: list[dict[str, Any]],
    analysis: FixtureAnalysis,
) -> ModelAnalysis | None:
    """Analyse a single model's records against the DB.

    Returns a :class:`ModelAnalysis` or ``None`` if the model key is invalid.
    Appends warnings to *analysis.warnings* when the model can't be resolved.
    """
    parts = model_key.split(".")
    if len(parts) != _MODEL_KEY_PARTS:
        analysis.warnings.append(f"Invalid model key: {model_key}")
        return None

    app_label, model_name = parts

    try:
        # resolve_model_by_name (not apps.get_model) so a pre-#2906 backup's
        # stale domain-style label (e.g. "magic.technique") still resolves.
        # ma.app_label/ma.model_name below stay the RAW parsed values (not the
        # resolved model's real label) -- the template round-trips them back
        # into model_actions keys in execute_import(), which must match the
        # fixture's original "model" strings exactly.
        model_class = resolve_model_by_name(model_key)
    except LookupError:
        analysis.warnings.append(f"Model not found: {model_key}")
        return None

    has_nk = _has_natural_key(model_class)
    verbose = str(model_class._meta.verbose_name_plural).title()  # noqa: SLF001

    ma = ModelAnalysis(
        app_label=app_label,
        model_name=model_name,
        verbose_name=verbose,
        has_natural_key=has_nk,
        in_file=len(model_records),
    )

    if app_label in HARDCODED_EXCLUDED_APPS:
        ma.is_instance_data = True
        ma.warnings.append(f"App '{app_label}' is in the hardcoded exclusion list.")

    for record in model_records:
        link = _link_given_by_number(model_class, record.get("fields", {}))
        if link is not None:
            ma.has_link_by_number = True
            ma.warnings.append(
                f"The file gives {link} only as a row number, which may be another row here. "
                "These rows cannot be added."
            )
            break

    try:
        ma.in_db = model_class.objects.count()
    except Exception:
        logger.exception("analyze_fixture: count() failed for %s", model_class.__name__)
        ma.warnings.append("Could not query existing records.")
        return ma

    if not has_nk:
        ma.warnings.append(
            "Model has no natural key, so this page cannot tell which rows exist already. "
            "Adding puts in every row of the file, and stops if one clashes."
        )
        ma.new_count = ma.in_file
        return ma

    _analyze_records_with_nk(model_class, model_records, ma)
    return ma


def _analyze_records_with_nk(
    model_class: type[models.Model],
    model_records: list[dict[str, Any]],
    ma: ModelAnalysis,
) -> None:
    """Per-record comparison using natural keys; mutates *ma* in place."""
    seen_nk_strs: set[str] = set()

    for record in model_records:
        fixture_fields = record.get("fields", {})
        nk = _extract_natural_key_from_fields(model_class, fixture_fields)
        if nk is None:
            ma.warnings.append(
                "Could not extract natural key from a record \u2014 missing fields in fixture data."
            )
            ma.new_count += 1
            continue

        nk_str = str(nk)
        seen_nk_strs.add(nk_str)
        _classify_record(model_class, nk, nk_str, fixture_fields, ma)

    _find_local_only_records(model_class, seen_nk_strs, ma)


def _classify_record(
    model_class: type[models.Model],
    nk: tuple[Any, ...],
    nk_str: str,
    fixture_fields: dict[str, Any],
    ma: ModelAnalysis,
) -> None:
    """Classify a single fixture record as new / changed / unchanged."""
    try:
        existing = model_class.objects.get_by_natural_key(*nk)
    except model_class.DoesNotExist:
        ma.new_count += 1
        return
    except Exception as exc:
        logger.exception("analyze_fixture: natural-key lookup failed for %s", nk)
        ma.warnings.append(f"Error looking up {nk}: {exc}")
        ma.new_count += 1
        return

    changes = _compare_fields(model_class, existing, fixture_fields)
    if changes:
        ma.changed_count += 1
        ma.changed_records.append({"natural_key": nk_str, "changes": changes})
    else:
        ma.unchanged_count += 1


def _find_local_only_records(
    model_class: type[models.Model],
    seen_nk_strs: set[str],
    ma: ModelAnalysis,
) -> None:
    """Find DB records not present in the fixture; mutates *ma* in place."""
    try:
        for obj in model_class.objects.all().iterator():
            obj_nk_str = str(obj.natural_key())
            if obj_nk_str not in seen_nk_strs:
                ma.local_only_count += 1
                ma.local_only_records.append(obj_nk_str)
    except Exception as exc:
        logger.exception(
            "analyze_fixture: local-only enumeration failed for %s", model_class.__name__
        )
        ma.warnings.append(f"Could not enumerate local-only records: {exc}")


# ---------------------------------------------------------------------------
# Public API -- analyze
# ---------------------------------------------------------------------------


def analyze_fixture(fixture_data: str) -> FixtureAnalysis:
    """Dry-run analysis comparing fixture JSON against the current database.

    Parses the raw JSON (not Django's deserializer) to compare records
    field-by-field. Returns a :class:`FixtureAnalysis` summarising new,
    changed, unchanged, and local-only records for every model present in
    the fixture.
    """
    analysis = FixtureAnalysis()

    records = _parse_fixture_json(fixture_data)
    if records is None:
        analysis.warnings.append("Invalid JSON or not a JSON array.")
        return analysis

    grouped = _group_fixture_records(records)
    analysis.total_records = len(records)

    model_keys_set: set[tuple[str, str]] = set()

    for model_key, model_records in sorted(grouped.items()):
        ma = _analyze_model(model_key, model_records, analysis)
        if ma is not None:
            analysis.models.append(ma)
            model_keys_set.add((ma.app_label, ma.model_name))

    analysis.total_models = len(analysis.models)
    dep_order, cycle_nodes = _get_dependency_order(model_keys_set)
    analysis.dependency_order = dep_order
    if cycle_nodes:
        cycle_names = [f"{a}.{m}" for a, m in cycle_nodes]
        analysis.warnings.append(
            f"Circular FK dependencies detected: {', '.join(cycle_names)}. "
            "These models may fail to import correctly."
        )
    return analysis


# ---------------------------------------------------------------------------
# Import execution helpers
# ---------------------------------------------------------------------------


def _ordered_model_keys_from_raw(
    grouped_raw: dict[str, list[dict[str, Any]]],
) -> list[str]:
    """Return grouped raw-JSON keys in FK-dependency order."""
    return _order_keys_by_deps(grouped_raw.keys())


def _order_keys_by_deps(keys: Any) -> list[str]:
    """Return dotted model keys in FK-dependency order."""
    model_keys_set: set[tuple[str, str]] = set()
    all_keys = list(keys)
    for key in all_keys:
        parts = key.split(".")
        if len(parts) == _MODEL_KEY_PARTS:
            model_keys_set.add((parts[0], parts[1]))

    dep_order, _cycle_nodes = _get_dependency_order(model_keys_set)

    ordered: list[str] = []
    ordered_set: set[str] = set()
    for app_label, model_name in dep_order:
        k = f"{app_label}.{model_name}"
        if k in all_keys:
            ordered.append(k)
            ordered_set.add(k)

    # Append any stragglers not captured (shouldn't happen)
    ordered.extend(key for key in all_keys if key not in ordered_set)
    return ordered


def _row_exists(model_class: type[models.Model], fields: dict[str, Any]) -> bool:
    """Whether the database is known to hold the row that *fields* describes.

    Any row of a settings table is the one it describes. Of any other model without a
    natural key, nothing is known.
    """
    if _is_settings_table(model_class):
        return model_class.objects.exists()
    if not _has_natural_key(model_class):
        return False
    natural_key = _extract_natural_key_from_fields(model_class, fields)
    if natural_key is None:
        msg = "a field of its natural key is missing"
        raise ValueError(msg)
    try:
        model_class.objects.get_by_natural_key(*natural_key)
    except model_class.DoesNotExist:
        return False
    return True


def _deserialize_new_row(model_class: type[models.Model], record: dict[str, Any]) -> Any:
    """Build the unsaved row that *record* describes.

    An automatic row number in the file is dropped, and a link given by one is refused. A
    settings row keeps its number, by which the game looks it up.
    """
    key = model_class._meta.pk  # noqa: SLF001
    fields = dict(record.get("fields", {}))
    link = _link_given_by_number(model_class, fields)
    if link is not None:
        msg = f"{link} is given only as a row number, which may be another row here"
        raise ValueError(msg)
    # The resolved label, because a pre-#2906 backup names the model by a stale one.
    row = {"model": model_class._meta.label_lower, "fields": fields}  # noqa: SLF001
    if isinstance(key, models.AutoField) and not _is_settings_table(model_class):
        fields.pop(key.name, None)
    elif key.name not in fields:
        row["pk"] = record.get("pk")
    [built] = serializers.deserialize("json", json.dumps([row]))
    return built


def _add_new_rows(model_key: str, records: list[dict[str, Any]], mr: ModelImportResult) -> None:
    """Add each record the database does not hold yet; stop at the first that fails.

    The look-up comes before the row is built, because building one under the primary key of
    a stored row can put the file's values into the identity map as that row.
    """
    try:
        model_class = resolve_model_by_name(model_key)
        for record in records:
            if _row_exists(model_class, record.get("fields", {})):
                mr.skipped += 1
                continue
            save_deserialized(_deserialize_new_row(model_class, record))
            mr.created += 1
    except Exception as exc:
        number = mr.created + mr.skipped + 1
        logger.exception("Import stopped at %s record %s", model_key, number)
        mr.errors.append(f"{model_key}, record {number}: {exc}")


def save_deserialized(obj: Any) -> None:
    """Insert a deserialized record, then clear the caches its model's ``save()`` clears.

    ``DeserializedObject.save()`` writes through ``Model.save_base`` and so runs no model
    ``save()`` override. ``force_insert`` makes the database refuse a row that exists, where
    a plain save would write over it.
    """
    obj.save(force_insert=True)
    instance = obj.object
    # So that the next record, and every later reader, finds this row by its natural key. Again
    # on commit, because another request can fill the index before this row is visible to it.
    flush_natural_key_indexes()
    transaction.on_commit(flush_natural_key_indexes)
    forget_table_reads(type(instance))
    pop_parent_lists_of([instance])
    if isinstance(instance, RelatedCacheClearingMixin):
        instance.clear_related_caches()
    if isinstance(instance, ResultChart | ResultChartOutcome):
        ResultChart.clear_cache()


# ---------------------------------------------------------------------------
# Public API -- execute import
# ---------------------------------------------------------------------------


#: The row lists cached on an owner, by owner model (ADR-5373-D).
_OWNER_ROW_LISTS: tuple[tuple[type, tuple[str, ...]], ...] = (
    (
        CheckType,
        (
            "cached_trait_rows",
            "cached_specialization_rows",
            "cached_capability_rows",
            "cached_aspect_rows",
        ),
    ),
    (ResultChart, ("cached_outcome_rows",)),
    (
        ConditionTemplate,
        ("cached_stages", "cached_check_modifiers", "cached_damage_dealt_modifiers"),
    ),
    (ConditionStage, ("cached_check_modifiers", "cached_damage_dealt_modifiers")),
)


def _forget_rolled_back_rows() -> None:
    """Drop every cached row, row list and natural key that an import read before it rolled back.

    The lists are popped by hand, as ``core.row_caches.forget_rows_after_rollback`` does and
    for its reason.
    """
    for model, names in _OWNER_ROW_LISTS:
        for instance in model.get_all_cached_instances():
            for name in names:
                instance.__dict__.pop(name, None)
    ResultChart.clear_cache()
    flush_natural_key_indexes()
    forget_rows_after_rollback()


def execute_import(
    fixture_data: str,
    model_actions: dict[str, str],
) -> ImportResult:
    """Add the new rows of a fixture, all of them or none.

    *model_actions* maps ``"app_label.model_name"`` to an :class:`ImportAction`. A model it
    does not name is skipped, and any other value stops the import.

    Models are handled in dependency order, so that a parent exists before a row that names
    it is built. The first error rolls everything back.
    """
    result = ImportResult()

    # Parse JSON first without Django deserialization (which resolves FKs)
    records = _parse_fixture_json(fixture_data)
    if records is None:
        result.success = False
        result.error_message = "Failed to deserialize fixture: invalid JSON"
        return result

    grouped_raw = _group_fixture_records(records)

    try:
        with transaction.atomic():
            for model_key in _ordered_model_keys_from_raw(grouped_raw):
                app_label, model_name = model_key.split(".")
                action = model_actions.get(model_key, ImportAction.SKIP)
                mr = ModelImportResult(app_label=app_label, model_name=model_name, action=action)
                result.models.append(mr)
                if action == ImportAction.SKIP:
                    mr.skipped = len(grouped_raw[model_key])
                elif action == ImportAction.ADD:
                    _add_new_rows(model_key, grouped_raw[model_key], mr)
                else:
                    mr.errors.append(f"{model_key}: an upload cannot {action} rows")
                if mr.errors:
                    raise RuntimeError(mr.errors[0])
                result.total_created += mr.created
    except Exception as exc:
        result.success = False
        result.error_message = f"Import failed (rolled back): {exc}"
        logger.exception("Import transaction failed")
        _forget_rolled_back_rows()

    return result
