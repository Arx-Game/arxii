"""Django's own prefetched lists on shared rows: right for each owner, and dropped on a write.

``prefetch_related("stalls")`` keeps the list it read in ``square._prefetched_objects_cache``,
and a square is one shared object for the life of the process. Django expects that object to
die with the request, so nothing ever dropped the list when a stall was written (#5771). It
also notes on each listed row which owner the row was read for, and a row two owners share is
one object that can hold one note, so the second owner took the row from the first (#5789).

``ArxSharedMemoryModel`` calls ``row_written`` and ``rows_going``, so a list follows its rows
with no line in any view. ``keep_owners_apart`` runs once, at start-up. Not reached: raw SQL,
an ``update_with_reason`` that moves a foreign key (the rows in memory keep the old key too),
and a list a ``to_attr`` or a ``cached_property`` keeps (``PrunedCachedProperty`` is for those).
"""

from __future__ import annotations

from collections.abc import Iterable
from functools import cache
from itertools import count
from threading import get_ident
from typing import Any, NamedTuple

from django.apps import apps
from django.db import models, transaction
from django.db.models.fields.related_descriptors import ManyToManyDescriptor

from evennia_extensions.cached_property import _PendingPop

_LISTS = "_prefetched_objects_cache"
_TICKS = count(1)


class _Lister(NamedTuple):
    """One foreign key of a model, and the lists of the parent it points at."""

    attname: str
    parent: Any
    lists: tuple[str, ...]
    single: str | None  # a reverse one-to-one is kept in ``_state.fields_cache``, not as a list


class PrefetchedLists(dict):
    """A row's prefetched lists. One is asked for again when a row in it was deleted (its pk is
    then None, as in a ``PrunedCachedProperty``), and when it was read between a write and
    the rollback of that write (``_PendingPop``, #5642). One that was asked for before a drop
    and arrives after it is not kept (#5370)."""

    def __init__(self, lists: Any = ()) -> None:
        super().__init__(lists)
        self.pending: dict[str, list[_PendingPop]] = {}
        self._asked: dict[tuple[int, Any], int] = {}
        self._dropped: dict[str, int] = {}

    def __reduce__(self) -> tuple:
        # A copy of the parent starts with no lists: a ``_PendingPop`` holds the connection.
        return PrefetchedLists, ()

    def drop(self, name: str) -> None:
        self._dropped[name] = next(_TICKS)
        self.pop(name, None)

    def __setitem__(self, name: str, rows: Any) -> None:
        asked = self._asked.pop((get_ident(), name), None)
        if asked is None or asked > self._dropped.get(name, 0):
            super().__setitem__(name, rows)

    def _forget_if_wrong(self, name: Any) -> None:
        undone = any(write.undone() for write in self.pending.get(name, ()))
        if undone:
            del self.pending[name]
        rows = self.get(name)
        if undone or (rows is not None and not all(row.pk for row in rows)):
            self.pop(name, None)

    def __contains__(self, name: object) -> bool:
        # Django asks this of every parent right before its query (``get_prefetcher``).
        self._asked[get_ident(), name] = next(_TICKS)
        self._forget_if_wrong(name)
        return super().__contains__(name)

    def __getitem__(self, name: str) -> Any:
        self._forget_if_wrong(name)
        return super().__getitem__(name)


@cache
def _through_lists() -> dict[type, dict[str, str]]:
    """For the rows of a many-to-many: the list each of its two keys' parents keeps."""
    found: dict[type, dict[str, str]] = {}
    for model in apps.get_models():
        for field in model._meta.local_many_to_many:  # noqa: SLF001
            found[field.remote_field.through] = {
                field.m2m_field_name(): field.name,
                field.m2m_reverse_field_name(): field.related_query_name(),
            }
    return found


@cache
def _listers(model: type) -> tuple[_Lister, ...]:
    meta = model._meta.concrete_model._meta  # noqa: SLF001
    through = _through_lists().get(meta.model, {})
    found = []
    for field in meta.concrete_fields:
        rel = field.remote_field
        if not rel or not hasattr(rel.model, "get_cached_instance"):
            continue
        lists = {through[field.name]} if field.name in through else set()
        if not rel.hidden and not field.one_to_one:
            lists.add(rel.cache_name)
        single = rel.cache_name if field.one_to_one and not rel.hidden else None
        if lists or single:
            found.append(_Lister(field.attname, rel.model, tuple(lists), single))
    return tuple(found)


def keys_saved(row: Any) -> tuple[Any, ...]:
    """The parents ``row`` points at as the database has it, kept so a move finds the old one."""
    held = row.__dict__
    return tuple([held.get(lister.attname) for lister in _listers(type(row))])


def _drop(stale: Iterable[tuple[Any, Iterable[str], str | None]]) -> None:
    """Drop the named lists of each parent now and, inside a transaction, once it commits."""
    stale = [entry for entry in stale if entry[0] is not None]

    def drop() -> None:
        for parent, names, single in stale:
            kept = parent.__dict__.get(_LISTS)
            for name in names if kept is not None else ():
                kept.drop(name) if isinstance(kept, PrefetchedLists) else kept.pop(name, None)
            if single:
                parent._state.fields_cache.pop(single, None)  # noqa: SLF001

    drop()
    if stale and transaction.get_connection().in_atomic_block:
        write = _PendingPop((None, None, ""), drop)
        for parent, names, _single in stale:
            kept = parent.__dict__.get(_LISTS)
            if not isinstance(kept, PrefetchedLists):
                kept = parent.__dict__[_LISTS] = PrefetchedLists(kept or {})
            for name in names:
                kept.pending[name] = [
                    *(old for old in kept.pending.get(name, ()) if not old._ran),  # noqa: SLF001
                    write,
                ]


def _parent(lister: _Lister, pk: Any) -> Any:
    return None if pk is None else lister.parent.get_cached_instance(pk)


def row_written(row: Any, before: tuple[Any, ...]) -> tuple[Any, ...]:
    """Drop the lists ``row`` is in or was in. Returns its keys as they are saved now."""
    now = keys_saved(row)
    stale = []
    for lister, old, new in zip(_listers(type(row)), before, now, strict=True):
        if lister.lists:
            stale += [(_parent(lister, pk), lister.lists, None) for pk in {old, new}]
        elif old != new:
            stale.append((_parent(lister, old), (), lister.single))
        if lister.single and (parent := _parent(lister, new)) is not None:
            parent._state.fields_cache[lister.single] = row  # noqa: SLF001
    _drop(stale)
    return now


def rows_going(model: type, rows: Iterable[Any]) -> None:
    """Drop the lists of rows a delete removes."""
    _drop(
        (_parent(lister, getattr(row, lister.attname)), lister.lists, lister.single)
        for lister in _listers(model)
        for row in rows
    )


def _owners_apart(manager_class: type) -> type:
    """A many-to-many manager that notes each row's owner as the row is read, and whose edits
    reach the lists on both ends."""

    class SharedRowManager(manager_class):
        def get_prefetch_querysets(self, instances: Any, querysets: Any = None) -> tuple:
            queryset, owner_of, *rest = super().get_prefetch_querysets(instances, querysets)
            owners: list[Any] = []

            class Remembering(queryset._iterable_class):  # noqa: SLF001
                def __iter__(self) -> Any:
                    for row in super().__iter__():
                        owners.append(owner_of(row))
                        yield row

            queryset._iterable_class = Remembering  # noqa: SLF001
            remembered = iter(owners)
            return queryset, lambda _row: next(remembered), *rest

        def _edited(self, others: Iterable[Any]) -> None:
            from core.row_caches import forget_row_lists  # noqa: PLC0415

            far_name = _through_lists()[self.through][self.target_field_name]
            far = [
                other if isinstance(other, models.Model) else self.model.get_cached_instance(other)
                for other in others
            ]
            names = {self.prefetch_cache_name, far_name} if self.symmetrical else {far_name}
            _drop([(self.instance, {self.prefetch_cache_name}, None)])
            _drop((other, names, None) for other in far)
            for row in (self.instance, *filter(None, far)):
                forget_row_lists(row)

        def add(self, *objs: Any, **kwargs: Any) -> None:
            super().add(*objs, **kwargs)
            self._edited(objs)

        add.alters_data = True

        def remove(self, *objs: Any) -> None:
            super().remove(*objs)
            self._edited(objs)

        remove.alters_data = True

        def clear(self) -> None:
            super().clear()
            self._edited(self.model.get_all_cached_instances())

        clear.alters_data = True

    return SharedRowManager


def keep_owners_apart() -> None:
    """Give every many-to-many between shared rows a manager that keeps their owners apart."""
    for model in apps.get_models():
        for descriptor in list(vars(model).values()):
            if isinstance(descriptor, ManyToManyDescriptor) and hasattr(
                descriptor.rel.model, "get_cached_instance"
            ):
                descriptor.related_manager_cls = _owners_apart(descriptor.related_manager_cls)
