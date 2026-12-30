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
the cached list where only one player can write its rows (#6106). See ADR-0298
for the fuller rationale and how this narrows ADR-0263/ADR-0278.

It must be a DATA descriptor (define ``__set__``) so ``__get__`` runs on
every access — a plain ``cached_property`` is a non-data descriptor, and once
it has populated ``instance.__dict__``, Python's normal attribute lookup
finds that entry directly and never calls ``__get__`` again. ``__delete__``
is defined for the same reason ``cached_property`` supports ``del`` as its
own invalidation idiom: without it, a data descriptor with no ``__delete__``
rejects deletion outright instead of falling through to attribute-not-found.

A read can overlap a write (#5370): the web server answers requests on several threads,
and every thread shares one instance of a parent row. A read that asked the database
before a write, and has its rows only after the write dropped the list, must not put the
old rows back. So every read takes a number from ``_TICKS`` before its query, every drop
of a list takes one too, and ``PoppedCachedProperty.keep`` refuses rows whose number is
lower than the last drop's. Drop a list with ``del parent.name``, or with
``pop_cached_rows`` where only the parent's pk is at hand, and never with
``parent.__dict__.pop(name)``: that leaves no number, so a read in progress would put the
old rows back, and nothing drops them again when the write commits.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from itertools import count
import sys
from threading import RLock, local
from typing import Any, ClassVar

from django.db import transaction
from django.db.models import Model
from django.db.models.query import prefetch_one_level
from django.utils.functional import cached_property

#: One counter for the whole process. Every read of a list and every drop of one takes the
#: next number, so any two of them can be put in order whichever threads they ran on.
_TICKS = count(1)

#: Held while a list is kept or dropped, never while the database is asked.
_LOCK = RLock()

#: When each parent list was last popped, by (concrete model, pk, list name). A list
#: remembers when it was read, so a pop reaches every copy of the parent, not only the one
#: the identity map holds: a copy held across an identity-map flush, or a deep copy, reads
#: again too (#5403). Kept for the life of the process, one int per parent row a write has
#: touched.
_LAST_POPS: dict[tuple[Any, Any, str], int] = {}


#: The pops made in a transaction that has not ended, by the same key, oldest first.
_PENDING_POPS: dict[tuple[Any, Any, str], list[_PendingPop]] = {}


class _PrefetchStarts(local):
    """When this thread's latest prefetch onto each list began, by the list's name."""

    def __init__(self) -> None:
        super().__init__()
        self.by_name: dict[str, int] = {}


_PREFETCH_STARTS = _PrefetchStarts()


class CommitHook:
    """A transaction's commit hook that can also be asked whether the write was undone (#5642).

    When the transaction, or the savepoint the write was in, rolls back, Django drops the hook
    without running it. ``undone`` sees that the hook is gone. A subclass says in ``run`` what
    happens on commit. Make one only inside a transaction.
    """

    def __init__(self) -> None:
        self._ran = False
        self._connection = transaction.get_connection()
        transaction.on_commit(self)
        # A rollback cuts hooks off the end of the list, so a hook that is still waiting is
        # still at the place it was added at.
        self._place = len(self._connection.run_on_commit) - 1

    def __call__(self) -> None:
        self._ran = True
        self.run()

    def run(self) -> None:
        raise NotImplementedError

    def undone(self) -> bool:
        """Whether the write this hook was made for has been rolled back."""
        return not self._ran and self._waiting_in() is None

    def covers_now(self) -> bool:
        """Whether a write made now is committed, or undone, together with this hook."""
        savepoints = self._waiting_in()
        return (
            not self._ran
            and savepoints is not None
            and savepoints.issuperset(self._connection.savepoint_ids)
        )

    def _waiting_in(self) -> set[Any] | None:
        """The savepoints this hook was added in, or None when it no longer waits."""
        try:
            savepoints, hook, _robust = self._connection.run_on_commit[self._place]
        except IndexError:  # cut off by a rollback, or taken by a commit on another thread
            return None
        return savepoints if hook is self else None


class _PendingPop(CommitHook):
    """One pop made inside a transaction that has not ended yet, which pops again on commit.

    A list read between the write and a rollback is read again and never keeps what the
    rollback took back.
    """

    def __init__(self, key: tuple[Any, Any, str], pop_again: Callable[[], None]) -> None:
        self._key = key
        self._pop_again = pop_again
        super().__init__()

    def run(self) -> None:
        _drop_pending(self._key, lambda pop: pop is self)
        self._pop_again()


def _drop_pending(key: tuple[Any, Any, str], ended: Callable[[_PendingPop], bool]) -> None:
    """Forget the pops of ``key`` whose write has ended, one way or the other."""
    with _LOCK:
        left = [pop for pop in _PENDING_POPS.get(key, ()) if not ended(pop)]
        if left:
            _PENDING_POPS[key] = left
        else:
            _PENDING_POPS.pop(key, None)


def _notice_rollbacks(name: str) -> None:
    """Pop again every list called ``name`` whose write has been rolled back by now.

    For a read of many parents, before it takes its number: a rollback noticed only when the
    rows are kept would look later than the read, and good rows would be thrown away.
    """
    for key in list(_PENDING_POPS):
        if key[2] == name:
            _pop_undone(key)


def _pop_undone(key: tuple[Any, Any, str]) -> None:
    """Pop this list once more when a write that popped it has been rolled back."""
    if not any(pop.undone() for pop in _PENDING_POPS.get(key, ())):
        return
    with _LOCK:
        _drop_pending(key, _PendingPop.undone)
        _LAST_POPS[key] = next(_TICKS)


#: Stands for "nothing kept", since a kept value may be ``None``.
_ABSENT = object()


def _list_key(model: type, pk: Any, name: str) -> tuple[Any, Any, str]:
    return (model._meta.concrete_model, pk, name)  # type: ignore[attr-defined]  # noqa: SLF001


class PoppedCachedProperty(cached_property):
    """A cached_property a child row's write drops through ``pop_cached_rows``.

    The value is worked out again after any pop of its name for its parent, on whichever copy
    of the parent it lives (``_LAST_POPS``), and after the write behind such a pop is rolled
    back (``_PendingPop``). A value read before the latest drop is never kept (``keep``). Used
    as it is for a handler that holds rows (an object's ``conditions``); a plain list of rows
    is a ``PrunedCachedProperty``.
    """

    def __set_name__(self, owner: type, name: str) -> None:
        super().__set_name__(owner, name)
        #: Where the instance remembers when its value was read or, once dropped, dropped.
        self._stamp = f"{name}__read_at"

    def _last_pop(self, instance: Any) -> int:
        if not isinstance(instance, Model) or instance.pk is None:
            return 0
        key = _list_key(type(instance), instance.pk, self.name)
        _pop_undone(key)
        return _LAST_POPS.get(key, 0)

    def keep(self, instance: Any, value: Any, read_at: int | None = None) -> Any:
        """Keep ``value``, read from the database at ``read_at``, unless it is out of date.

        It is out of date when the list has been dropped, or a later value kept, since
        ``read_at``. With no ``read_at`` the value is the writer's own, made just now, and is
        always kept. Returns the value to use: the later one where there is one.
        """
        with _LOCK:
            kept = instance.__dict__
            last_pop = self._last_pop(instance)
            stamp = kept.get(self._stamp, 0)
            if read_at is None:
                read_at = next(_TICKS)
            if read_at >= max(last_pop, stamp):
                kept[self.name] = value
                kept[self._stamp] = read_at
            elif stamp >= last_pop:
                return kept.get(self.name, value)
            return value

    def __set__(self, instance, value) -> None:
        # Django's prefetch assigns rows it asked for a while ago; anyone else assigns a list
        # made just now. Only the caller tells the two apart: both assign a plain list.
        if sys._getframe(1).f_code is prefetch_one_level.__code__:  # noqa: SLF001
            self.keep(instance, value, _PREFETCH_STARTS.by_name.get(self.name, 0))
        else:
            self.keep(instance, value)

    def drop(self, instance: Any) -> None:
        """Forget this instance's value, and whatever a read already in progress brings.

        For ``clear_django_cached_properties``, whose caller clears again on commit. Anyone
        else writes ``del parent.name``, which also reaches every other copy of the parent
        and drops the value again when the write commits.
        """
        with _LOCK:
            instance.__dict__.pop(self.name, None)
            instance.__dict__[self._stamp] = next(_TICKS)

    def __delete__(self, instance) -> None:
        self.drop(instance)
        if isinstance(instance, Model):
            pop_cached_rows(type(instance), instance.pk, self.name)

    def __get__(self, instance, cls=None):
        if instance is None:
            # Django's prefetch looks the list up on the class right before its query, to see
            # that it is a cached_property (``get_prefetcher``), so this is when it began.
            _notice_rollbacks(self.name)
            _PREFETCH_STARTS.by_name[self.name] = next(_TICKS)
            return self
        value = instance.__dict__.get(self.name, _ABSENT)
        last_pop = self._last_pop(instance)
        if value is not _ABSENT and instance.__dict__.get(self._stamp, 0) >= last_pop:
            return value
        read_at = next(_TICKS)
        return self.keep(instance, self.func(instance), read_at)


class PrunedCachedProperty(PoppedCachedProperty):
    """A ``PoppedCachedProperty`` for a list of rows, self-healing against nulled pks."""

    def __get__(self, instance, cls=None):
        rows = super().__get__(instance, cls)
        if instance is None or all(row.pk for row in rows):
            return rows
        pruned = [row for row in rows if row.pk]
        with _LOCK:
            if instance.__dict__.get(self.name) is rows:
                instance.__dict__[self.name] = pruned
        return pruned


def fill_cold_lists(
    owners: Iterable[Any], name: str, load: Callable[[list[int]], Iterable[tuple[int, Any]]]
) -> None:
    """Fill the kept list ``name`` of every owner that has none yet, in one query.

    For a reader that asks about many owners at once. ``load`` takes the cold owners' pks and
    yields ``(owner pk, row)`` pairs. An owner with a list keeps it; a list a write dropped,
    before this or while ``load`` ran, is read again, alone, on its next use.
    """
    cold = {owner.pk: owner for owner in owners if name not in owner.__dict__}
    if not cold:
        return
    _notice_rollbacks(name)
    read_at = next(_TICKS)
    found: dict[int, list[Any]] = {pk: [] for pk in cold}
    for owner_pk, row in load(list(cold)):
        found[owner_pk].append(row)
    for pk, owner in cold.items():
        getattr(type(owner), name).keep(owner, found[pk], read_at)


def pop_cached_rows(model: type, pk: int | None, name: str) -> None:
    """Drop the row list cached as *name* on *model*'s row *pk*, on every copy of it.

    The write-side half of a ``PrunedCachedProperty`` (ADR-0298): a child row's
    ``save()``/``delete()`` calls this for its parent so the next read reloads. With the
    parent itself at hand, ``del parent.name`` does the same. It
    pops one name only, never a blanket cached-property clear, and asks the identity
    map rather than the database, so a parent nobody has loaded costs no query. It also
    remembers when it popped, so a ``PrunedCachedProperty`` on a copy the identity map no
    longer holds reads again too, and a read already in progress does not put the old rows
    back.
    """
    if pk is None:
        return
    _pop_now(model, pk, name)
    # A read between this pop and the write's commit would keep rows from before the
    # write, so inside a transaction the name is popped again on commit, as
    # ``RelatedCacheClearingMixin`` does. A rollback instead is seen by the next read.
    if transaction.get_connection().in_atomic_block:
        key = _list_key(model, pk, name)
        _pop_undone(key)
        pop = _PendingPop(key, lambda: _pop_now(model, pk, name))
        with _LOCK:
            _PENDING_POPS[key] = [*_PENDING_POPS.get(key, ()), pop]


def _pop_now(model: type, pk: Any, name: str) -> None:
    with _LOCK:
        _LAST_POPS[_list_key(model, pk, name)] = next(_TICKS)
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
