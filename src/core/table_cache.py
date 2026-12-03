"""Process-level reads of small, whole, authored lookup tables.

``cached_table_rows`` loads a table's values once and serves them from memory until a
write to that table. It holds the values a query returned (tuples), never model
instances, so an unsaved edit on a shared instance is not served.

Writers that drop a table's reads, all through ``forget_table_reads``:

* ``save()`` and ``delete()`` of a row, which covers ``create``, ``get_or_create`` and
  ``update_or_create`` (``TableCachedModel``);
* ``QuerySet.delete()``, ``update_with_reason``, ``bulk_update_with_reason`` and
  ``bulk_create`` (``core.managers.ArxSharedMemoryQuerySet``).

A write inside a transaction drops the reads again on commit, so a read made from
another connection before the commit is not kept.

Not covered, as for the identity map itself: a write by another process, raw SQL,
Django's ``loaddata`` into a table that already has rows, and a transaction that rolls
back after a read inside it. The combat simulator and a failed admin data import roll
back and call ``forget_all_table_reads``. An empty result is never kept, so a table
filled after a first read is seen. A cached model must have no foreign key that cascades
into it.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable
from typing import Any

from django.db import transaction

from core.testing import register_test_cache_flusher

_READS: dict[type, dict[Hashable, tuple]] = {}


class NotTableCachedError(TypeError):
    """Raised when a model without ``TableCachedModel`` is read through the table cache."""

    def __init__(self, model: type) -> None:
        super().__init__(f"{model.__name__} does not drop its table reads when written.")


def forget_table_reads(model: type) -> None:
    """Drop every cached read of *model*'s table, now and again when a transaction commits."""
    owner = model._meta.concrete_model  # noqa: SLF001 - Django's model introspection API
    _READS.pop(owner, None)
    if not issubclass(owner, TableCachedModel):
        return
    if transaction.get_connection().in_atomic_block:
        transaction.on_commit(lambda: _READS.pop(owner, None))


def forget_all_table_reads() -> None:
    """Drop every cached read, for work that rolled rows back after they may have been read."""
    _READS.clear()


def cached_table_rows(model: type, key: Hashable, load: Callable[[], Iterable[Any]]) -> tuple:
    """The rows ``load`` returns for *model*, loaded once per *key* until the table is written."""
    if not issubclass(model, TableCachedModel):
        raise NotTableCachedError(model)
    reads = _READS.get(model)
    if reads is not None and key in reads:
        return reads[key]
    rows = tuple(load())
    if rows:
        _READS.setdefault(model, {})[key] = rows
    return rows


class TableCachedModel:
    """Mixin for a model read through ``cached_table_rows``: a row write drops the reads."""

    def save(self, *args: Any, **kwargs: Any) -> None:
        super().save(*args, **kwargs)
        forget_table_reads(type(self))

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        result = super().delete(*args, **kwargs)
        forget_table_reads(type(self))
        return result


register_test_cache_flusher(forget_all_table_reads)
