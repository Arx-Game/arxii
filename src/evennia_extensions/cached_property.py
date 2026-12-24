"""A cached_property that stays correct as a Prefetch(..., to_attr) target.

Django's own ``Prefetch`` with a ``to_attr`` decides whether to run a prefetch
by checking whether the instance already has that attribute — for a genuine
``cached_property`` target that check is ``X in instance.__dict__`` (correct:
empty on a fresh instance), for anything else it falls back to
``hasattr(instance, X)`` (unsafe: a getter that never raises makes this
always True, so the batched query never runs at all). See #3816 for the full
trace against ``django/db/models/query.py::get_prefetcher``.

``PrunedCachedProperty`` is plain ``cached_property`` plus one addition: it
re-filters any row whose ``pk`` has gone falsey out of the cached list on
EVERY read, not just the first. This guards a ``Collector.delete()``, a
cascade, or a ``queryset.delete()`` — all of which bypass ``Model.delete()``
and so bypass ``RelatedCacheClearingMixin``/``related_cache_fields`` too,
leaving a "zombie" row (shared under the identity map) sitting in an
already-cached list forever otherwise.

This class only fixes two things: correct freshness detection on a cold
instance (so the batched prefetch actually runs at all) and self-healing
against pk-nulled zombie rows on every read. It does NOT by itself keep the
cached list fresh across writes made elsewhere in the same request or
process — that stays the paired, explicit responsibility of
``related_cache_fields``/``RelatedCacheClearingMixin``, or direct mutation of
the cached list at each write site. See ADR-0298 for the fuller rationale
and how this narrows ADR-0263/ADR-0278.

It must be a DATA descriptor (define ``__set__``) so ``__get__`` runs on
every access — a plain ``cached_property`` is a non-data descriptor, and once
it has populated ``instance.__dict__``, Python's normal attribute lookup
finds that entry directly and never calls ``__get__`` again. ``__delete__``
is defined for the same reason ``cached_property`` supports ``del`` as its
own invalidation idiom: without it, a data descriptor with no ``__delete__``
rejects deletion outright instead of falling through to attribute-not-found.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from threading import Lock
from typing import Any, ClassVar

from django.db import transaction
from django.db.models import Model
from django.utils.functional import cached_property

#: How many times each parent list has been popped, by (concrete model, pk, list name).
#: A list remembers the count it was read at, so a pop reaches every copy of the parent,
#: not only the one the identity map holds: a copy held across an identity-map flush, or a
#: deep copy, reads again too (#5403). The count is kept for the life of the process, one
#: int per parent row a write has touched.
_POP_COUNTS: dict[tuple[Any, Any, str], int] = {}


#: The pops made in a transaction that has not ended, by the same key, oldest first. Web
#: requests write from several threads, so a list is only ever replaced, under the lock.
_PENDING_POPS: dict[tuple[Any, Any, str], list[_PendingPop]] = {}
_PENDING_LOCK = Lock()


class _PendingPop:
    """One pop made inside a transaction that has not ended yet.

    It is the transaction's commit hook, which pops the list again. When the transaction, or
    the savepoint the write was in, rolls back instead, Django drops the hook without running
    it. ``undone`` sees that the hook is gone, so a list read between the write and the
    rollback is read again and never keeps what the rollback took back (#5642).
    """

    def __init__(self, key: tuple[Any, Any, str], pop_again: Callable[[], None]) -> None:
        self._key = key
        self._pop_again = pop_again
        self._ran = False
        self._connection = transaction.get_connection()
        transaction.on_commit(self)
        # A rollback cuts hooks off the end of the list, so a hook that is still waiting is
        # still at the place it was added at.
        self._place = len(self._connection.run_on_commit) - 1

    def __call__(self) -> None:
        self._ran = True
        _drop_pending(self._key, lambda pop: pop is self)
        self._pop_again()

    def undone(self) -> bool:
        """Whether the write this pop was for has been rolled back."""
        if self._ran:
            return False
        hooks = self._connection.run_on_commit
        return self._place >= len(hooks) or hooks[self._place][1] is not self


def _drop_pending(key: tuple[Any, Any, str], ended: Callable[[_PendingPop], bool]) -> None:
    """Forget the pops of ``key`` whose write has ended, one way or the other."""
    with _PENDING_LOCK:
        left = [pop for pop in _PENDING_POPS.get(key, ()) if not ended(pop)]
        if left:
            _PENDING_POPS[key] = left
        else:
            _PENDING_POPS.pop(key, None)


def _count_undone_pops(key: tuple[Any, Any, str]) -> None:
    """Count one more pop when a write that popped this list has been rolled back."""
    if not any(pop.undone() for pop in _PENDING_POPS.get(key, ())):
        return
    _drop_pending(key, _PendingPop.undone)
    _POP_COUNTS[key] = _POP_COUNTS.get(key, 0) + 1


def _list_key(model: type, pk: Any, name: str) -> tuple[Any, Any, str]:
    return (model._meta.concrete_model, pk, name)  # type: ignore[attr-defined]  # noqa: SLF001


def _pop_count(model: type, pk: Any, name: str) -> int:
    key = _list_key(model, pk, name)
    _count_undone_pops(key)
    return _POP_COUNTS.get(key, 0)


def _count_a_pop(model: type, pk: Any, name: str) -> None:
    key = _list_key(model, pk, name)
    _POP_COUNTS[key] = _POP_COUNTS.get(key, 0) + 1


class PoppedCachedProperty(cached_property):
    """A cached_property a child row's write drops through ``pop_cached_rows``.

    The value is worked out again after any pop of its name for its parent, on whichever copy
    of the parent it lives (``_POP_COUNTS``), and after the write behind such a pop is rolled
    back (``_PendingPop``). Used as it is for a handler that holds rows (an object's
    ``conditions``); a plain list of rows is a ``PrunedCachedProperty``.
    """

    def _stamp_name(self) -> str:
        return f"{self.name}__pops"

    def _pops(self, instance: Any) -> int:
        if not isinstance(instance, Model) or instance.pk is None:
            return 0
        return _pop_count(type(instance), instance.pk, self.name)

    def __set__(self, instance, value) -> None:
        instance.__dict__[self.name] = value
        instance.__dict__[self._stamp_name()] = self._pops(instance)

    def __delete__(self, instance) -> None:
        instance.__dict__.pop(self.name, None)

    def __get__(self, instance, cls=None):
        if instance is None:
            return self
        pops = self._pops(instance)
        stamp = self._stamp_name()
        dropped = instance.__dict__.get(stamp, 0) != pops
        # A deleted row somebody still holds has no key to read by: it keeps what it had.
        if self.name not in instance.__dict__ or (dropped and instance.pk is not None):
            instance.__dict__[self.name] = self.func(instance)
            instance.__dict__[stamp] = pops
        return instance.__dict__[self.name]


class PrunedCachedProperty(PoppedCachedProperty):
    """A ``PoppedCachedProperty`` for a list of rows, self-healing against nulled pks."""

    def __get__(self, instance, cls=None):
        if instance is None:
            return self
        rows = super().__get__(instance, cls)
        if not all(row.pk for row in rows):
            rows = instance.__dict__[self.name] = [row for row in rows if row.pk]
        return rows


def fill_cold_lists(
    owners: Iterable[Any], name: str, load: Callable[[list[int]], Iterable[tuple[int, Any]]]
) -> None:
    """Fill the kept list ``name`` of every owner that has none yet, in one query.

    For a reader that asks about many owners at once. ``load`` takes the cold owners' pks and
    yields ``(owner pk, row)`` pairs. An owner with a list keeps it; a list a write dropped is
    read again, alone, on its next use.
    """
    cold = {owner.pk: owner for owner in owners if name not in owner.__dict__}
    if not cold:
        return
    found: dict[int, list[Any]] = {pk: [] for pk in cold}
    for owner_pk, row in load(list(cold)):
        found[owner_pk].append(row)
    for pk, owner in cold.items():
        setattr(owner, name, found[pk])


def pop_cached_rows(model: type, pk: int | None, name: str) -> None:
    """Drop the row list cached as *name* on *model*'s row *pk*, on every copy of it.

    The write-side half of a ``PrunedCachedProperty`` (ADR-0298): a child row's
    ``save()``/``delete()`` calls this for its parent so the next read reloads. It
    pops one name only, never a blanket cached-property clear, and asks the identity
    map rather than the database, so a parent nobody has loaded costs no query. It also
    counts the pop, so a ``PrunedCachedProperty`` on a copy the identity map no longer
    holds reads again too.
    """
    if pk is None:
        return
    _count_a_pop(model, pk, name)
    parent = model.get_cached_instance(pk)
    if parent is not None:
        parent.__dict__.pop(name, None)
    # A read between this pop and the write's commit would keep rows from before the
    # write, so inside a transaction the name is popped again on commit, as
    # ``RelatedCacheClearingMixin`` does. A rollback instead is seen by the next read.
    if transaction.get_connection().in_atomic_block:
        key = _list_key(model, pk, name)
        _count_undone_pops(key)
        pop = _PendingPop(key, lambda: _pop_again(model, pk, name))
        with _PENDING_LOCK:
            _PENDING_POPS[key] = [*_PENDING_POPS.get(key, ()), pop]


def _pop_again(model: type, pk: Any, name: str) -> None:
    _count_a_pop(model, pk, name)
    parent = model.get_cached_instance(pk)
    if parent is not None:
        parent.__dict__.pop(name, None)


def pop_parent_list(model: type, entry: tuple[Any, ...], pk: Any) -> None:
    """Pop one ``parent_cached_rows`` entry of ``model`` on the parent with ``pk``."""
    field, name, *elsewhere = entry
    if elsewhere:
        parent_model = elsewhere[0]
    else:
        parent_model = model._meta.get_field(field).remote_field.model  # type: ignore[attr-defined]  # noqa: SLF001
    pop_cached_rows(parent_model, pk, name)


class PopsParentRowsMixin:
    """The write side of a parent's ``PrunedCachedProperty`` row lists (#5403).

    A child model names, in ``parent_cached_rows``, each foreign key whose parent keeps a
    list of rows it is in, with the name of that list: ``[("persona", "cached_details_box")]``.
    ``save()`` pops the list on the parent the row points at now and, when the key was
    moved, on the parent it pointed at before; ``delete()`` pops it on the parent. Each pop
    is ``pop_cached_rows``: one name, through the identity map, so a parent nobody loaded
    costs nothing. A queryset or cascade delete skips ``delete()``; the identity-map
    collector pops the same lists for each row it deletes (``core.deletion``). A queryset
    ``update_with_reason``, ``update_held_with_reason``, ``bulk_update_with_reason`` or
    ``bulk_create`` pops them too
    (``core.managers``), as does an admin data import (``core.row_caches``).

    A third item names the model the list lives on when it is not the key's own target, for
    a key whose value is also that model's pk: ``("character", "equipped_items", ObjectDB)``
    for a sheet key and a handler kept on the character object.
    """

    parent_cached_rows: ClassVar[list[tuple[Any, ...]]] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._parent_row_ids = self._current_parent_ids()

    def _current_parent_ids(self) -> dict[str, Any]:
        return {
            entry[0]: self.__dict__.get(self._meta.get_field(entry[0]).attname)  # type: ignore[attr-defined]
            for entry in self.parent_cached_rows
        }

    def _pop_parent_rows(self, ids: dict[str, Any]) -> None:
        for entry in self.parent_cached_rows:
            pop_parent_list(type(self), entry, ids.get(entry[0]))

    def pop_parent_lists_after_write(self) -> None:
        """Pop the lists of the parents the row points at now and, where a key moved, of
        the parent it pointed at before, then remember where it points now.

        ``save()`` calls this; so does every write that skips ``save()``
        (``core.row_caches.pop_parent_lists_of``).
        """
        before, now = self._parent_row_ids, self._current_parent_ids()
        self._pop_parent_rows(now)
        moved = {field: pk for field, pk in before.items() if pk != now.get(field)}
        if moved:
            self._pop_parent_rows(moved)
        self._parent_row_ids = now

    def save(self, *args: Any, **kwargs: Any) -> None:
        super().save(*args, **kwargs)  # type: ignore[misc]
        self.pop_parent_lists_after_write()

    def delete(self, *args: Any, **kwargs: Any) -> Any:
        ids = self._current_parent_ids()
        result = super().delete(*args, **kwargs)  # type: ignore[misc]
        self._pop_parent_rows(ids)
        return result
