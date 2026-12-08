"""Project-level manager subclasses for SharedMemoryModel."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from django.db import models
from evennia.utils.idmapper.manager import SharedMemoryManager

from core.deletion import IdentityMapCollector
from core.row_caches import pop_parent_lists_of
from core.table_cache import forget_table_reads
from evennia_extensions.cached_property import PopsParentRowsMixin, pop_parent_list


class SharedMemoryWriteError(RuntimeError):
    """Raised when a queryset write would bypass the identity map."""

    def __init__(self, operation: str) -> None:
        super().__init__(
            f"QuerySet.{operation}() is disabled for ArxSharedMemoryModel because it "
            f"bypasses the identity map. Use {operation}_with_reason(reason=..., ...) "
            "for an intentional cache-bypassing write."
        )


class SharedMemoryWriteReasonError(ValueError):
    """Raised when an identity-map bypass has no stated reason."""

    def __init__(self) -> None:
        super().__init__("An explicit reason is required for an identity-map-bypassing write.")


_WRITE_BYPASS_REASON: ContextVar[str | None] = ContextVar(
    "shared_memory_write_reason", default=None
)


@contextmanager
def _allow_shared_memory_write(reason: str) -> Iterator[None]:
    """Temporarily allow one intentional cache-bypassing write operation."""
    _require_write_reason(reason)
    token = _WRITE_BYPASS_REASON.set(reason.strip())
    try:
        yield
    finally:
        _WRITE_BYPASS_REASON.reset(token)


class ArxSharedMemoryQuerySet(models.QuerySet):
    """QuerySet that requires an explicit reason for cache-bypassing writes."""

    def update(self, **kwargs: Any) -> int:
        """Reject a raw UPDATE that would leave cached instances stale."""
        if _WRITE_BYPASS_REASON.get() is None:
            operation = "update"
            raise SharedMemoryWriteError(operation)
        return super().update(**kwargs)

    def bulk_update(
        self, objs: Iterable[Any], fields: Iterable[str], batch_size: int | None = None
    ) -> int:
        """Reject a bulk UPDATE that would leave cached instances stale."""
        if _WRITE_BYPASS_REASON.get() is None:
            operation = "bulk_update"
            raise SharedMemoryWriteError(operation)
        return super().bulk_update(objs, fields, batch_size=batch_size)

    def delete(self) -> tuple[int, dict[str, int]]:
        """Django's ``QuerySet.delete()`` (5.2) with an ``IdentityMapCollector``,
        so the delete's ``SET_NULL`` updates reach cached referrers
        (``core.deletion``). Mirrors the original line for line otherwise."""
        self._not_support_combined_queries("delete")
        if self.query.is_sliced:
            msg = "Cannot use 'limit' or 'offset' with delete()."
            raise TypeError(msg)
        if self.query.distinct_fields:
            msg = "Cannot call delete() after .distinct(*fields)."
            raise TypeError(msg)
        if self._fields is not None:
            msg = "Cannot call delete() after .values() or .values_list()"
            raise TypeError(msg)
        del_query = self._chain()
        del_query._for_write = True  # noqa: SLF001 - mirrors QuerySet.delete
        del_query.query.select_for_update = False
        del_query.query.select_related = False
        del_query.query.clear_ordering(force=True)
        collector = IdentityMapCollector(using=del_query.db, origin=self)
        collector.collect(del_query)
        result = collector.delete()
        forget_table_reads(self.model)
        self._result_cache = None
        return result

    # Django's own flags on QuerySet.delete: never proxied onto a manager, so
    # there is no ``Model.objects.delete()``, and never called from a template.
    delete.alters_data = True
    delete.queryset_only = True

    def update_with_reason(self, *, reason: str, **kwargs: Any) -> int:
        """Perform an intentional raw UPDATE after requiring its reason."""
        # A row a parent keeps in a cached list is read again by that parent (#5403). The
        # rows are found again by pk after the write, since it may change what the
        # filter selects on (``filter(persona=a).update_with_reason(persona=b)``).
        pks = list(self.values_list("pk", flat=True)) if _has_parent_lists(self.model) else []
        parents = _parent_list_ids(self)
        with _allow_shared_memory_write(reason):
            updated = super().update(**kwargs)
        forget_table_reads(self.model)
        _pop_parent_lists(self.model, parents)
        if pks:
            moved_to = _parent_list_ids(self.model._base_manager.filter(pk__in=pks))  # noqa: SLF001
            _pop_parent_lists(self.model, moved_to)
        return updated

    def update_held_with_reason(self, rows: Iterable[Any], *, reason: str, **kwargs: Any) -> int:
        """``update_with_reason`` for rows the caller already holds, with no read to find
        the parents that list them. ``rows`` is every row the filter selects, and the write
        moves none of them to another parent."""
        with _allow_shared_memory_write(reason):
            updated = super().update(**kwargs)
        forget_table_reads(self.model)
        pop_parent_lists_of(rows)
        return updated

    def bulk_update_with_reason(
        self,
        objs: Iterable[Any],
        fields: Iterable[str],
        batch_size: int | None = None,
        *,
        reason: str,
    ) -> int:
        """Perform an intentional bulk UPDATE after requiring its reason."""
        objs = list(objs)
        with _allow_shared_memory_write(reason):
            updated = super().bulk_update(objs, fields, batch_size=batch_size)
        forget_table_reads(self.model)
        pop_parent_lists_of(objs)
        return updated

    def bulk_create(self, objs: Iterable[Any], *args: Any, **kwargs: Any) -> list[Any]:
        """Django's ``bulk_create``, which calls no ``save()``: drop the table's reads."""
        created = super().bulk_create(objs, *args, **kwargs)
        forget_table_reads(self.model)
        pop_parent_lists_of(created)
        # New rows that skipped ``save()`` are not in the identity map, so a whole-table
        # or singleton read that already ran must read the table again (#5403).
        manager = self.model._default_manager  # noqa: SLF001 - Django's manager API
        if isinstance(manager, CachedAllMixin):
            manager.flush_all_cache()
        if isinstance(manager, ArxSharedMemoryManager):
            manager.flush_singleton_cache()
        return created


def _has_parent_lists(model: type) -> bool:
    return issubclass(model, PopsParentRowsMixin) and bool(model.parent_cached_rows)


def _parent_list_ids(queryset: Any) -> dict[str, set[Any]]:
    """The parents whose cached lists hold the rows of ``queryset``, by foreign key. Empty,
    and no query, for a model no parent keeps a list of."""
    model = queryset.model
    if not _has_parent_lists(model):
        return {}
    fields = list(dict.fromkeys(entry[0] for entry in model.parent_cached_rows))
    attnames = [model._meta.get_field(field).attname for field in fields]  # noqa: SLF001
    found: dict[str, set[Any]] = {field: set() for field in fields}
    for row in queryset.values_list(*attnames):
        for field, value in zip(fields, row, strict=True):
            found[field].add(value)
    return found


def _pop_parent_lists(model: Any, parents: dict[str, set[Any]]) -> None:
    if not issubclass(model, PopsParentRowsMixin):
        return
    for entry in model.parent_cached_rows:
        for pk in parents.get(entry[0], ()):
            pop_parent_list(model, entry, pk)


def _require_write_reason(reason: str) -> None:
    """Require a non-empty explanation for bypassing the identity map."""
    if not isinstance(reason, str) or not reason.strip():
        raise SharedMemoryWriteReasonError


class GuardedSharedMemoryManager(SharedMemoryManager):
    """SharedMemoryManager whose querysets require explicit write escapes."""

    _queryset_class = ArxSharedMemoryQuerySet

    def update_with_reason(self, *, reason: str, **kwargs: Any) -> int:
        """Delegate the explicit raw-update escape to the guarded queryset."""
        return self.get_queryset().update_with_reason(reason=reason, **kwargs)

    def bulk_update_with_reason(
        self,
        objs: Iterable[Any],
        fields: Iterable[str],
        batch_size: int | None = None,
        *,
        reason: str,
    ) -> int:
        """Delegate the explicit bulk-update escape to the guarded queryset."""
        return self.get_queryset().bulk_update_with_reason(
            objs, fields, batch_size=batch_size, reason=reason
        )


class CachedAllMixin:
    """Adds a full-table, never-invalidated-in-production cache to a manager.

    ``cached_all()`` forces one full-table load (which populates the model's
    own SharedMemoryModel identity map, ``__instance_cache__``, as a side
    effect of iterating real instances) and remembers, per manager instance,
    the identity-map dict that load filled (``_all_loaded``). Every subsequent
    call reads back through that same identity map rather than keeping a
    second, separate cached list -- so an unrelated ``Model.objects.get(pk=X)``
    call elsewhere in the codebase also becomes a free hit once a catalog is
    warm (#1846). After an identity-map flush the next call loads the table
    again (#5352).

    Use on small, admin-authored catalog tables (property/terrain/weather
    modifier rows, intensity tiers, mishap pool tiers, etc.) where "cache the
    whole table forever" is correct -- NOT for tables holding many
    independent entities scoped to a parent (e.g. BattleUnit rows across many
    battles), where a full-table cache would mix unrelated parents together.
    See BattleStateCache (world/battles/state_cache.py) for that shape.
    """

    def cached_all(self, *related: str) -> list:
        """Return every row, querying the DB only on the very first call.

        ``related`` names relations to join into that first load (``select_related``
        paths), for a caller that walks them on every row: the whole table and what
        each row points at then arrive in one query, and the walks are free
        afterwards (#5352). A table an earlier call already loaded is not loaded
        again; its relations resolve through the identity map as they are walked.
        """
        dbclass = self.model.__dbclass__
        if self.__dict__.get("_all_loaded") is not dbclass.__instance_cache__:
            # Each row self-registers in __instance_cache__.
            list(self.select_related(*related) if related else self.all())
            # Remember the dict this load filled, not a bare flag: an identity-map
            # flush (Evennia's memory brake, ``flush_instance_cache``) swaps in a new
            # dict, and a flag that outlived it left every later call answering with
            # whatever rows had been loaded since. The flushed dict is held until this
            # manager's next call, which is a small price on a table kept whole anyway.
            self.__dict__["_all_loaded"] = dbclass.__instance_cache__
        return list(dbclass.__instance_cache__.values())

    def cached_exists(self) -> bool:
        """Whether the table holds any row, with no query once ``cached_all()`` has run.

        For the question every admin page asks of every one-row config table: may staff
        still add its row (#5352). A row created or deleted through the ORM in this
        process is seen at once, because a save registers it in the identity map and a
        delete removes it.
        """
        return bool(self.cached_all())

    def flush_all_cache(self) -> None:
        """Clear the stashed full-table-loaded flag on this manager instance.

        Called by ``core.testing.flush_test_caches`` between tests so each
        test starts with a fresh cached_all() cache (mirroring a fresh
        process).
        """
        self.__dict__.pop("_all_loaded", None)


class ArxSharedMemoryManager(CachedAllMixin, GuardedSharedMemoryManager):
    """SharedMemoryManager subclass adding a pk-discovering singleton cache
    (``cached_singleton()``) and a full-table cache (``cached_all()``, via
    ``CachedAllMixin``).

    ``.first()`` bypasses the SharedMemoryModel identity map because it isn't a
    pk lookup — every call issues ``SELECT ... LIMIT 1``. ``cached_singleton()``
    does ``.first()`` once, stashes the discovered pk on the manager *instance*,
    then serves ``.get(pk=stashed_pk)`` on subsequent calls — hitting the
    identity map (zero SQL after the first call).

    If the stashed pk becomes stale (row deleted + recreated),
    ``.get()`` raises ``DoesNotExist`` -> re-discovery via ``.first()``.

    Use on singleton config models (one row per table). Not for multi-row tables
    — use ``cached_all()`` for those instead.

    The pk is cached per-manager-instance (not per-class) so each model's
    ``objects`` manager has its own cache. ``flush_singleton_cache()`` clears
    the instance-level cache; the test teardown walker in ``core.testing``
    calls it on every ``ArxSharedMemoryManager`` instance.
    """

    _queryset_class = ArxSharedMemoryQuerySet

    def cached_singleton(self):
        """Return the singleton row, cached after the first call.

        Returns ``None`` when no row exists (matching ``.first()`` semantics).
        Callers that need lazy-creation or fail-loud behavior should handle
        ``None`` in their accessor function.
        """
        pk = self.__dict__.get("_singleton_pk")
        if pk is not None:
            try:
                return self.get(pk=pk)
            except self.model.DoesNotExist:
                self.__dict__.pop("_singleton_pk", None)
        dbclass = self.model.__dbclass__
        if self.__dict__.get("_singleton_absent") is dbclass.__instance_cache__:
            # The table was empty when last read. A row created since registers in the
            # identity map on save, so it is found here with no query (#5403).
            rows = [row for row in dbclass.__instance_cache__.values() if row.pk is not None]
            if not rows:
                return None
            instance = min(rows, key=lambda row: row.pk)
        else:
            instance = self.first()
        if instance is not None:
            self.__dict__.pop("_singleton_absent", None)
            self.__dict__["_singleton_pk"] = instance.pk
        else:
            # Remember the absence against this identity map, as ``cached_all`` remembers
            # its load: a config row a fresh database lacks is not read again on every
            # call (#5403). An identity-map flush swaps the dict and so asks again.
            self.__dict__["_singleton_absent"] = dbclass.__instance_cache__
        return instance

    def flush_singleton_cache(self) -> None:
        """Clear the stashed singleton pk on this manager instance.

        Called by ``core.testing.flush_test_caches`` between tests so each
        test starts with a fresh singleton cache (mirroring a fresh process).
        """
        self.__dict__.pop("_singleton_pk", None)
        self.__dict__.pop("_singleton_absent", None)
