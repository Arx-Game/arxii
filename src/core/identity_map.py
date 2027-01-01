"""Putting identity-mapped rows back after a transaction that did not commit.

Every concrete model here is an idmapper ``SharedMemoryModel`` (ADR-0008): one pk is one
Python object for the life of the process. A rollback restores the table, never that
object, so a row written and then rolled back keeps the refused values in memory, and
``refresh_from_db()`` cannot undo it (its query goes through the identity map).

``CacheGuard`` keeps a row's column values and cached relations before anything changes
them and writes them back onto the same object when the transaction does not commit
(ADR-4626). The admin site takes one around every POST (``web.admin.authoring.identity_map``);
a game service whose writes can be rolled back by a later refusal takes one too (the
ritual perform's component consumption, the full Fall's conversion; #4735).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from django.db import transaction
from django.db.models import Model
from evennia.utils.idmapper.models import (
    SharedMemoryModel,
    SharedMemoryModelBase,
    flush_cache,
)

from core.natural_keys import flush_natural_key_indexes
from core.prefetched_lists import forget_parents, keys_of, put_back_relations

#: SharedMemoryModel.delete() marks the Python object deleted; a typeclassed row then
#: refuses its own attributes. A rolled-back delete must clear it.
_DELETED_FLAG = "_is_deleted"


def _the_one_copy(cls: SharedMemoryModelBase, *args: object, **kwargs: object) -> object:
    """``SharedMemoryModelBase.__call__``, except that the first copy to be kept is the only one.

    Evennia looks for the row in memory, builds it when it is not there, and then stores it.
    A second thread that looks before the first has stored builds a second copy, and the later
    one replaces the earlier. ``dict.setdefault`` is one step, so only one copy is kept, and
    both threads are given that one.
    """
    pk = cls._get_cache_key(args, kwargs)
    held = None if pk is None else cls.get_cached_instance(pk)
    if held is not None:
        return held
    built = super(SharedMemoryModelBase, cls).__call__(*args, **kwargs)
    if pk is None:
        return built
    kept = cls.__dbclass__.__instance_cache__.setdefault(built._get_pk_val(), built)  # noqa: SLF001
    if kept is built:
        cls.cache_instance(built, new=True)  # runs its at_init
    return kept


def keep_one_copy_of_each_row() -> None:
    """Make a row one object in memory also when two web requests load it at once (#6134).

    Two copies of a room each remembered another scene: what one player did there was saved
    without the scene, and nobody could read it. Called once, when the game starts.
    """
    SharedMemoryModelBase.__call__ = _the_one_copy


def _unlink_one_to_one_targets(row: Model, kept_relations: dict[str, object]) -> None:
    """Clear the reverse cache a form wrote onto a one-to-one target it picked.

    Assigning ``row.<o2o> = target`` also caches ``row`` as ``target``'s reverse
    accessor, on a shared row nobody kept. Before ``row`` gets its kept relations back,
    drop that back-pointer from any target it now caches but did not when kept.
    """
    cached = row._state.fields_cache  # noqa: SLF001
    for field in row._meta.concrete_fields:  # noqa: SLF001
        if not field.one_to_one or not field.is_cached(row):
            continue
        target = cached.get(field.cache_name)
        if target is None or target is kept_relations.get(field.cache_name):
            continue
        reverse = field.remote_field
        if reverse.is_cached(target) and reverse.get_cached_value(target) is row:
            reverse.delete_cached_value(target)


def copy_column_onto_held_rows(model: type[SharedMemoryModel], field: str) -> None:
    """Give every row of ``model`` this process holds the value the table now has.

    For a write made as one ``UPDATE`` with an ``F()`` expression, which changes the table
    and never the identity-mapped rows. Without this a reader sees the old value, and the
    next save writes it back over the new one (#5557, #5828).
    """
    held = {row.pk: row for row in model.get_all_cached_instances()}
    if not held:
        return
    for pk, value in model.objects.filter(pk__in=held).values_list("pk", field):
        setattr(held[pk], field, value)


@contextmanager
def bulk_load() -> Iterator[None]:
    """A transaction for a load of many tables; one that fails also leaves memory.

    Nobody can list the rows such a load made, as ``CacheGuard`` needs. Left in memory, they
    would be found by name on the next try and linked to, though the database has no such row.
    """
    committed = False
    try:
        with transaction.atomic():
            yield
        committed = True
    finally:
        if not committed:
            flush_cache()
            flush_natural_key_indexes()


class CacheGuard:
    """Puts identity-mapped rows back as they were when a POST does not commit.

    ``keep`` records a saved row's column values and its cached relations before
    anything changes them; ``restore`` writes those back onto the same Python
    objects, so every holder of the cached instance sees the committed state
    again. Keeping a row twice keeps the first (pre-change) state. A row kept while
    still unsaved is evicted by ``restore`` if a rolled-back save cached it since.
    ``restore`` can run more than once.
    """

    def __init__(self) -> None:
        self._kept: dict[int, tuple[Model, dict[str, object], dict[str, object]]] = {}
        self._unsaved: dict[int, Model] = {}
        self._cached_before: dict[type[SharedMemoryModel], set[object]] = {}

    def watch_created(self, *models: type[SharedMemoryModel]) -> None:
        """Note which pks of ``models`` the identity map holds now, so ``restore`` can
        evict the rows a rolled-back transaction created. Eviction, never a refetch."""
        for model in models:
            self._cached_before[model] = {row.pk for row in model.get_all_cached_instances()}

    def keep(self, *rows: Model | None) -> None:
        for row in rows:
            if row is None or id(row) in self._kept or id(row) in self._unsaved:
                continue
            if row._state.adding:  # noqa: SLF001
                self._unsaved[id(row)] = row
                continue
            values = {
                f.attname: row.__dict__[f.attname]
                for f in row._meta.concrete_fields  # noqa: SLF001
                if f.attname in row.__dict__
            }
            if _DELETED_FLAG in row.__dict__:
                values[_DELETED_FLAG] = row.__dict__[_DELETED_FLAG]
            self._kept[id(row)] = (row, values, dict(row._state.fields_cache))  # noqa: SLF001

    def restore(self) -> None:
        for row, values, relations in self._kept.values():
            _unlink_one_to_one_targets(row, relations)
            shown_with = keys_of(row)
            if _DELETED_FLAG not in values:
                row.__dict__.pop(_DELETED_FLAG, None)
            row.__dict__.update(values)
            put_back_relations(row, relations)
            if keys_of(row) != shown_with:
                # A page read meanwhile sorted the row under the parent it was moved to.
                forget_parents(row, shown_with)
        for row in self._unsaved.values():
            model = type(row)
            if (
                isinstance(row, SharedMemoryModel)
                and row.pk is not None
                and model.get_cached_instance(row.pk) is row
            ):
                model.flush_cached_instance(row, force=True)
        for model, before in self._cached_before.items():
            for row in model.get_all_cached_instances():
                if row.pk not in before:
                    model.flush_cached_instance(row, force=True)
