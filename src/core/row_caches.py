"""Clearing cached row lists after writes that skip a model's own ``save()`` (#5403).

A parent keeps the rows that point at it in a cached list (a ``PrunedCachedProperty``,
or a handler such as an object's ``conditions``), and a child model that is a
``PopsParentRowsMixin`` pops that list from its ``save()`` and ``delete()``. Three kinds
of write skip those methods, and each one calls a helper here, so no caller keeps its
own copy of the clearing:

* ``pop_parent_lists_of``: rows written without ``save()``, by ``bulk_create``,
  ``bulk_update_with_reason`` (``core.managers``) or an admin data import, which saves
  through ``Model.save_base``.
* ``forget_row_lists``: a many-to-many ``set()`` on a row, after which every row list the
  row itself keeps may be wrong (an admin data import's merge).
* ``forget_rows_after_rollback``: a block that rolled back. The rows it saved stay in the
  identity map with ids the database never kept, the rows it deleted were evicted with
  their ids nulled, and the lists filled inside it hold either. A failed admin data
  import and the combat simulator call it.
"""

from __future__ import annotations

from collections.abc import Iterable
from functools import cache
from typing import Any

from django.apps import apps
from evennia.utils.idmapper.models import SharedMemoryModel, flush_cache

from core.prefetched_lists import KeepsPrefetchedLists, rows_written
from core.table_cache import forget_all_table_reads
from evennia_extensions.cached_property import PopsParentRowsMixin, PrunedCachedProperty


def pop_parent_lists_of(objs: Iterable[Any]) -> None:
    """Pop each parent list these rows are in, and where a row's key moved, the list of
    the parent it left, for a write that called no ``save()``."""
    objs = list(objs)
    for obj in objs:
        if isinstance(obj, PopsParentRowsMixin):
            obj.pop_parent_lists_after_write()
    rows_written(
        obj
        for obj in objs
        if isinstance(obj, KeepsPrefetchedLists) or obj._meta.auto_created  # noqa: SLF001
    )


@cache
def row_list_names(model: type) -> tuple[str, ...]:
    """The ``PrunedCachedProperty`` names a model's instances keep."""
    return tuple(
        name
        for klass in model.__mro__
        for name, value in vars(klass).items()
        if isinstance(value, PrunedCachedProperty)
    )


def forget_row_lists(instance: Any) -> None:
    """Drop every row list ``instance`` keeps, so each is read again on its next use."""
    for name in row_list_names(type(instance)):
        delattr(instance, name)


@cache
def _parent_lists_by_model() -> dict[type, tuple[str, ...]]:
    """Every list a ``PopsParentRowsMixin`` child names, by the model the list lives on."""
    found: dict[type, set[str]] = {}
    for model in apps.get_models():
        if not issubclass(model, PopsParentRowsMixin):
            continue
        for field, name, *elsewhere in model.parent_cached_rows:
            parent = elsewhere[0] if elsewhere else model._meta.get_field(field).remote_field.model  # noqa: SLF001
            found.setdefault(parent, set()).add(name)
    return {model: tuple(sorted(names)) for model, names in found.items()}


def forget_rows_after_rollback() -> None:
    """Make every cached row and row list read the database again after a rollback.

    Each list is dropped first, on every instance the identity map holds, so a copy a
    caller still holds reads again too. They are popped by hand, which does not stop a read
    in progress on another connection (#5370), and need not: it never saw the rolled-back
    rows, so it holds the right ones. Then the identity map is flushed, which drops the
    rows the rolled-back block saved and lets the rows it deleted load again, and with it
    every whole-table ``cached_all()`` read; then the table reads go.
    """
    lists = _parent_lists_by_model()
    for model in apps.get_models():
        if not issubclass(model, SharedMemoryModel):
            continue
        names = row_list_names(model) + tuple(
            name
            for parent, parent_names in lists.items()
            if issubclass(model, parent)
            for name in parent_names
        )
        if not names:
            continue
        for instance in model.get_all_cached_instances():
            for name in names:
                instance.__dict__.pop(name, None)
    flush_cache()
    forget_all_table_reads()
