"""Django's own prefetched lists on shared rows, dropped when a row in them is written (#5771).

``prefetch_related("stalls")`` keeps the list it read in ``square._prefetched_objects_cache``.
Django expects ``square`` to die with the request. The identity map keeps it for the life of
the process, so the list stayed as it was first read until the server restarted. The parent's
side of a one-to-one, kept in ``square._state.fields_cache``, went stale in the same way.

For a many-to-many Django also notes on each row which owner it read the row for. Two owners
that share a tag share one Python object, so the second note replaced the first, and only one of
them showed the tag (#5789). ``keep_owners_apart``, called once at start-up, takes the note
while the row is read, and makes an edit of a join table reach the lists on both ends.

Every ``ArxSharedMemoryModel`` is a ``KeepsPrefetchedLists``: its save and its delete drop what
the row's parents keep of it, so a list follows its rows with no line in any view. Below, "a
kept relation" is such a list or such a side of a one-to-one. How it stays right:

* **Every copy.** All copies of one parent share one ``_Drops`` record, so a drop also reaches
  a copy the identity map no longer holds. The record dies with the last copy.
* **Threads.** A read takes a number before its query and a drop takes one too, from one
  counter. A relation whose number is lower than the last drop's is read again, so a read that
  overlapped a write leaves nothing old behind (#5370).
* **Transactions.** A write inside a transaction drops at once and again on commit, since
  another connection may have read the old rows in between. When the write is rolled back the
  relations are dropped too, because a read since may hold rows the database never kept (#5642).

Not reached: raw SQL; an ``update_with_reason`` or a ``parent.rows.add(row)`` that moves a
foreign key; rows of a plain ``models.Model`` that does not name ``KeepsPrefetchedLists``; a
rollback by hand to a ``transaction.savepoint()``, until the transaction ends; a writer's own row
in a list that another thread read during the write, also until it ends; a ``select_related`` of
a one-to-one that overlaps a write to it; the delete of a room, a character or an account, for
the automatic many-to-many tables that name it; and a list that ``to_attr`` or a
``cached_property`` keeps (``PrunedCachedProperty`` is for those).
"""

from __future__ import annotations

from collections.abc import Iterable
from functools import cache
from itertools import count
from operator import attrgetter
import sys
from threading import RLock, get_ident, local
from typing import Any, NamedTuple
from weakref import WeakValueDictionary

from django.apps import apps
from django.db import models, transaction
from django.db.models import ManyToManyField
from django.db.models.fields.related_descriptors import ManyToManyDescriptor
from django.db.models.query import prefetch_related_objects
from evennia.utils.idmapper.models import SharedMemoryModel

from evennia_extensions.cached_property import CommitHook, pop_cached_rows

_LISTS = "_prefetched_objects_cache"
_OUR_APP = "arxii"

#: Every read of a relation and every drop of one takes the next number, on any thread.
_TICKS = count(1)

#: Held while the records below change, never while the database is asked.
_LOCK = RLock()

#: One row: its concrete model and its pk.
type _Row = tuple[type, Any]

#: One relation that a row keeps: the row, and the name Django keeps it under.
type _Kept = tuple[_Row, str]


class _Drops:
    """When each kept relation of one row was last dropped, by name."""

    def __init__(self, row: _Row) -> None:
        self.row = row
        self.at: dict[str, int] = {}


#: The ``_Drops`` of every row that keeps relations on at least one copy.
_DROPS: WeakValueDictionary[_Row, _Drops] = WeakValueDictionary()


class _Dated(dict):
    """What one copy of a row keeps, by name, each with the number of its read."""

    def __init__(self, row: _Row) -> None:
        super().__init__()
        with _LOCK:
            self._drops = _DROPS.setdefault(row, _Drops(row))
        self._read_at: dict[str, int] = {}

    def _is_current(self, name: Any) -> bool:
        """Whether ``name`` was read after its last drop, a rollback included.

        Asked first of all, also of a name that is not here: a rollback noticed only after a
        read took its number would look later than the read, and good rows would go.
        """
        _notice_rollback((self._drops.row, name))
        return self._read_at.get(name, 0) > self._drops.at.get(name, 0)

    def _store(self, name: Any, value: Any, read_at: int | None = None) -> None:
        with _LOCK:
            read_at = read_at or next(_TICKS)
            if read_at >= self._read_at.get(name, 0):
                super().__setitem__(name, value)
                self._read_at[name] = read_at


class _Asked(local):
    """When this thread last asked for each list, by the list's name.

    Django asks every parent, runs one query, and hands each parent its rows, so the latest
    ask for a name came before the query whose rows arrive next.
    """

    def __init__(self) -> None:
        super().__init__()
        self.at: dict[Any, int] = {}


_ASKED = _Asked()


class PrefetchedLists(_Dated):
    """One copy of a row's prefetched lists, which holds only what is still right.

    A list that was dropped, or that holds a deleted row (its pk is None then), counts as
    absent, so Django asks the database again. It stays in the dictionary until then: Django
    looks at a list with ``get`` right after ``in``, and another thread may drop it in between.
    So ``pop`` and ``start_over`` leave the old list there too, and only forget when it was read.
    """

    def __reduce__(self) -> tuple[Any, ...]:
        # A deep copy or a pickle starts with no lists, as a copied queryset has no rows.
        return PrefetchedLists, (self._drops.row,)

    def start_over(self, lists: dict[str, Any]) -> None:
        with _LOCK:
            self._read_at.clear()
            for name, rows in list(lists.items()):
                self._store(name, rows)

    def pop(self, name: Any, default: Any = None) -> Any:
        """How Django's managers and our views drop a list. Nobody reads the answer."""
        with _LOCK:
            self._read_at.pop(name, None)
        return default

    def _is_fresh(self, name: Any) -> bool:
        if not self._is_current(name) or (rows := super().get(name)) is None:
            return False
        # One look at each row, on every read of the list, so by the quickest way there is.
        first = next(iter(rows), None)
        if first is None:
            return True
        return None not in map(attrgetter(first._meta.pk.attname), rows)  # noqa: SLF001

    def __contains__(self, name: object) -> bool:
        # Django asks this of every parent right before its query (``get_prefetcher``).
        if self._is_fresh(name):
            return True
        # When every parent had its list, the walk itself asks again, to go on to the next level.
        # A list dropped since that first look still serves this walk, and no later reader.
        if sys._getframe(1).f_code is prefetch_related_objects.__code__:  # noqa: SLF001
            return super().__contains__(name)
        _ASKED.at[name] = next(_TICKS)
        return False

    def get(self, name: Any, default: Any = None) -> Any:
        """The rows the walk goes on with, without one deleted since it first looked."""
        rows = super().get(name)
        return default if rows is None else [row for row in rows if row.pk is not None]

    def __getitem__(self, name: str) -> Any:
        if not self._is_fresh(name):
            raise KeyError(name)
        return super().__getitem__(name)

    def __setitem__(self, name: str, rows: Any) -> None:
        with _LOCK:
            self._store(name, rows, asked := _ASKED.at.get(name))
            # Django writes the rows of a read into the list already kept. After an older read
            # that list holds old rows, so the next reader has to read again.
            if asked and asked < self._read_at[name] and rows is super().get(name):
                self._read_at[name] = 0


class _Singles(_Dated):
    """A row's ``fields_cache``, where its own sides of one-to-ones hold only what is right.

    The rows its own foreign keys point at are kept here too, and are passed through. A child
    that is not saved, or is deleted, counts as absent: Django puts a new child here when it is
    made, before the database has accepted it.
    """

    def __init__(self, row: _Row, kept: dict[str, Any]) -> None:
        super().__init__(row)
        self._names = _single_names(row[0])
        self._asked: dict[tuple[int, Any], int] = {}
        for name, value in list(kept.items()):  # another thread may be adding to it
            self[name] = value

    def _is_absent(self, name: Any) -> bool:
        """Whether ``name`` is a one-to-one that has to be read. Notes when it was asked for."""
        if name not in self._names:
            return False
        if self._is_current(name) and super().__contains__(name):
            child = self.get(name)
            if child is None or not (child.pk is None or child._state.adding):  # noqa: SLF001
                return False
        self._asked[get_ident(), name] = next(_TICKS)
        return True

    def __contains__(self, name: object) -> bool:
        return not self._is_absent(name) and super().__contains__(name)

    def __getitem__(self, name: str) -> Any:
        if self._is_absent(name):
            raise KeyError(name)
        return super().__getitem__(name)

    def __setitem__(self, name: str, value: Any) -> None:
        if name in self._names:
            self._store(name, value, self._asked.pop((get_ident(), name), None))
        else:
            super().__setitem__(name, value)

    def copy(self) -> dict[str, Any]:
        """What Django copies with a row: only what is still right, in a plain dictionary."""
        return {name: self.get(name) for name in list(self) if name in self}


@cache
def _single_names(model: type) -> frozenset[str]:
    """The names of the one-to-ones that point at ``model``."""
    return frozenset(
        rel.cache_name
        for rel in model._meta.related_objects  # type: ignore[attr-defined]  # noqa: SLF001
        if rel.one_to_one
    )


def _date_singles(row: Any) -> None:
    """Have ``row`` keep its sides of one-to-ones in a ``_Singles``, when it has any."""
    model, state = row._meta.concrete_model, row._state  # noqa: SLF001
    if _single_names(model) and not isinstance(state.fields_cache, _Singles):
        state.fields_cache = _Singles((model, row.pk), state.fields_cache)


class KeepsPrefetchedLists(models.Model):
    """A model whose prefetched lists follow the writes to the rows in them, on both ends: a
    parent keeps its lists here, and a row tells its parents when it is written or deleted.

    ``ArxSharedMemoryModel`` has this. A model that is not shared itself names it where its
    parents are (``ConditionOrStageEffect``). It is an abstract model, and not a plain class,
    so that Django leaves it out of the ``bases`` in a migration.
    """

    #: The parents this row pointed at when it was loaded or last written, so that a row that
    #: moves leaves the lists of the parent it was with. None on a row that was never saved.
    _keys_saved: tuple[Any, ...] | None = None

    class Meta:
        abstract = True

    @property
    def _prefetched_objects_cache(self) -> PrefetchedLists:
        """Where Django's ``prefetch_related`` keeps what it read."""
        try:
            return self.__dict__[_LISTS]
        except KeyError:
            raise AttributeError(_LISTS) from None

    @_prefetched_objects_cache.setter
    def _prefetched_objects_cache(self, lists: dict[str, Any]) -> None:
        # Changed in place, so a thread that is about to put a list in still finds it.
        kept = self.__dict__.get(_LISTS)
        if kept is None:
            if self.pk is None:
                return  # a row that is not saved has no lists, and no pk to know them by
            row = (self._meta.concrete_model, self.pk)
            kept = self.__dict__.setdefault(_LISTS, PrefetchedLists(row))
        kept.start_over(lists)

    @classmethod
    def from_db(cls, *args: Any, **kwargs: Any) -> Any:
        row = super().from_db(*args, **kwargs)
        if row._keys_saved is None:  # noqa: SLF001 - else the identity map had it already
            row._keys_saved = keys_of(row)  # noqa: SLF001
            _date_singles(row)
        return row

    def save(self, *args: Any, **kwargs: Any) -> None:
        super().save(*args, **kwargs)
        if self.pk is not None:
            _date_singles(self)
            rows_written([self])

    @classmethod
    def flush_cached_instance(cls, instance: Any, force: bool = True) -> None:
        """Evennia calls this right before each row's delete, cascades included."""
        if issubclass(cls, SharedMemoryModel):
            super().flush_cached_instance(instance, force=force)  # type: ignore[misc]
        rows_going([instance])


def put_back_relations(row: Any, kept: dict[str, Any]) -> None:
    """Give ``row`` the related rows it had when ``kept`` was taken, for a refused write.

    The other sides of one-to-ones are left out, and so are read again: another row's write
    may have changed them since.
    """
    relations = row._state.fields_cache  # noqa: SLF001
    relations.clear()
    for name in kept.keys() - _single_names(row._meta.concrete_model):  # noqa: SLF001
        relations[name] = kept[name]


class _Lister(NamedTuple):
    """One foreign key of a model, and what the parent it points at keeps of its rows."""

    field: Any
    parent: Any
    lists: tuple[str, ...]
    single: str | None  # the parent's side of a one-to-one, kept in ``_state.fields_cache``
    joins: bool  # the key of an automatic join table

    def row(self, pk: Any) -> _Row:
        # A key can be assigned as text ("5"), and the parent is known by the number.
        return self.parent, pk if type(pk) is int else self.field.target_field.to_python(pk)


@cache
def _many_to_many_names() -> dict[type, dict[str, str]]:
    """For each join table: the list that the parent of each of its two keys keeps."""
    names: dict[type, dict[str, str]] = {}
    for model in apps.get_models():
        for field in model._meta.local_many_to_many:  # noqa: SLF001
            rel = field.remote_field
            names[rel.through] = {
                field.m2m_field_name(): field.name,
                field.m2m_reverse_field_name(): (
                    field.name if rel.symmetrical else field.related_query_name()
                ),
            }
    return names


@cache
def _listers(model: type) -> tuple[_Lister, ...]:
    meta = model._meta.concrete_model._meta  # noqa: SLF001
    far_lists = _many_to_many_names().get(meta.model, {})
    found = []
    for field in meta.concrete_fields:
        rel = field.remote_field
        if not rel or not issubclass(rel.model, SharedMemoryModel):
            continue
        lists = {far_lists[field.name]} if field.name in far_lists else set()
        if not rel.hidden and not field.one_to_one:
            lists.add(rel.cache_name)
        single = rel.cache_name if field.one_to_one and not rel.hidden else None
        if lists or single:
            parent = rel.model._meta.concrete_model  # noqa: SLF001
            found.append(_Lister(field, parent, tuple(lists), single, bool(meta.auto_created)))
    return tuple(found)


def keys_of(row: Any) -> tuple[Any, ...]:
    """The parents ``row`` points at now, one for each of its listers."""
    held = row.__dict__
    return tuple([held.get(lister.field.attname) for lister in _listers(type(row))])


def rows_written(rows: Iterable[Any]) -> None:
    """Drop the lists ``rows`` are in now and the ones they were in before this write.

    The key in memory counts, also one that ``update_fields`` left out: Django sorts the rows
    of a prefetch by that key.
    """
    stale = _Stale()
    for row in rows:
        listers = _listers(type(row))
        before, now = row._keys_saved or (None,) * len(listers), keys_of(row)  # noqa: SLF001
        row._keys_saved = now  # noqa: SLF001
        for lister, old, new in zip(listers, before, now, strict=True):
            stale.add(lister, new, row, moved=old != new)
            if old != new:
                stale.add(lister, old, None, moved=True)
    stale.drop()


def rows_going(rows: Iterable[Any]) -> None:
    """Drop what the parents keep of rows that a delete is about to remove."""
    stale = _Stale()
    for row in rows:
        listers = _listers(type(row))
        now = keys_of(row)
        for keys in {now, row._keys_saved or now}:  # noqa: SLF001
            for lister, pk in zip(listers, keys, strict=True):
                stale.add(lister, pk, None, moved=True)
    stale.drop()


def forget_parents(row: Any, keys: tuple[Any, ...]) -> None:
    """Drop what the parents in ``keys``, and the ones ``row`` points at now, keep of it."""
    stale = _Stale()
    for lister, *pks in zip(_listers(type(row)), keys, keys_of(row), strict=True):
        for pk in pks:
            stale.add(lister, pk, None, moved=True)
    stale.drop()


class _Stale:
    """The kept relations that one write makes stale."""

    def __init__(self) -> None:
        self.kept: dict[_Kept, None] = {}  # a set that keeps its order
        self.right: list[tuple[Any, str, Any]] = []
        self.linked: dict[_Row, None] = {}  # the rows whose many-to-many links changed

    def add(self, lister: _Lister, pk: Any, child: Any, *, moved: bool) -> None:
        """The parent ``pk`` is affected, and its side of a one-to-one is now ``child``."""
        if pk is None:
            return
        parent = lister.row(pk)
        for name in lister.lists:
            self.kept[parent, name] = None
        if lister.joins:
            self.linked[parent] = None
        if lister.single is None:
            return
        shared = lister.parent.get_cached_instance(parent[1])
        singles = shared._state.fields_cache if shared is not None else {}  # noqa: SLF001
        shown = singles.get(lister.single, child) if child is not None else None
        if moved or shown is not child:
            self.kept[parent, lister.single] = None
            if child is not None and shown is child and lister.single in singles:
                self.right.append((shared, lister.single, child))

    def drop(self) -> None:
        """Drop them now and, inside a transaction, once more when it ends."""
        for row in self.linked:
            _forget_kept_lists(row)
        if not self.kept:
            return
        with _LOCK:
            if transaction.get_connection().in_atomic_block:
                _open_write().add(self.kept)
            for kept in self.kept:
                _drop_now(kept)
            for shared, name, child in self.right:
                shared._state.fields_cache[name] = child  # noqa: SLF001 - this is the new one


def _forget_kept_lists(row: _Row) -> None:
    """Drop every ``PrunedCachedProperty`` of a row at one end of a many-to-many: none of them
    says which relation it was read from."""
    from core.row_caches import row_list_names  # noqa: PLC0415 - it imports this module

    model, pk = row
    for name in row_list_names(model):
        pop_cached_rows(model, pk, name)


def _drop_now(kept: _Kept) -> None:
    row, name = kept
    if not issubclass(row[0], KeepsPrefetchedLists):
        _date_evennia_row(row)
    drops = _DROPS.get(row)
    if drops is not None:
        drops.at[name] = next(_TICKS)


def _date_evennia_row(row: _Row) -> None:
    """An object or an account is Evennia's own model, and is made ready here, when a row that
    points at it is first written."""
    model, pk = row
    shared = model.get_cached_instance(pk)  # type: ignore[attr-defined]
    if shared is None:
        return
    _date_singles(shared)
    lists = shared.__dict__.get(_LISTS)
    if lists is not None and not isinstance(lists, PrefetchedLists):
        shared.__dict__[_LISTS] = dated = PrefetchedLists(row)
        dated.start_over(lists)


class _Write(CommitHook):
    """The writes of one transaction, or of one savepoint in it, and what they dropped.

    One commit hook serves them all. It drops the same relations again, on commit or, when a
    read notices that the hook is gone, after a rollback.
    """

    def __init__(self) -> None:
        self.dropped: dict[_Kept, None] = {}
        super().__init__()

    def ended(self) -> bool:
        return self._ran or self.undone()

    def add(self, dropped: Iterable[_Kept]) -> None:
        for kept in dropped:
            self.dropped[kept] = None
            _WRITES.setdefault(kept, {})[self] = None

    def run(self) -> None:
        with _LOCK:
            dropped, self.dropped = self.dropped, {}
            for kept in dropped:
                writes = _WRITES.get(kept, {})
                writes.pop(self, None)
                if not writes:
                    _WRITES.pop(kept, None)
                _drop_now(kept)


#: The writes that have not ended, by what each one dropped, oldest first.
_WRITES: dict[_Kept, dict[_Write, None]] = {}


class _ThisThread(local):
    """The writes of this thread that have not ended, outermost first."""

    def __init__(self) -> None:
        super().__init__()
        self.writes: list[_Write] = []


_THIS_THREAD = _ThisThread()


def _open_write() -> _Write:
    """The ``_Write`` of the transaction or savepoint this thread is in."""
    writes = _THIS_THREAD.writes
    while writes and writes[-1].ended():
        writes.pop().run()
    if not writes or not writes[-1].covers_now():
        writes.append(_Write())
    return writes[-1]


def _notice_rollback(kept: _Kept) -> None:
    """Drop what a write to this relation dropped once more when it has been rolled back."""
    if kept not in _WRITES:
        return
    with _LOCK:
        for write in list(_WRITES.get(kept, ())):
            if write.undone():
                write.run()


class _OwnerNote:
    """Where Django notes, on a row it reads for a many-to-many, which owner it is for.

    It stands on the model in the place of that note, and keeps it for this thread only. Two
    threads that read one shared row at the same moment then never see each other's.
    """

    def __init__(self) -> None:
        self._this_thread = local()

    def __get__(self, row: Any, model: type | None = None) -> Any:
        return self if row is None else self._this_thread.owner

    def __set__(self, row: Any, owner: Any) -> None:
        self._this_thread.owner = owner


def _owners_apart(manager_class: Any) -> type:
    """A many-to-many manager that takes each row's owner as the row is read."""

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
            # Django asks for the owners once all rows are read, once each and in their order.
            in_order = iter(owners)
            return queryset, lambda _row: next(in_order), *rest

    return SharedRowManager


def _install_relation_owner_managers(field: ManyToManyField) -> None:
    """Install cache-aware managers at both ends of a many-to-many field."""
    from core.managers import ArxSharedMemoryQuerySet  # noqa: PLC0415 - it imports this module

    rel = field.remote_field
    through = rel.through
    if through._meta.auto_created:  # noqa: SLF001
        through._keys_saved = None  # noqa: SLF001
        for manager in (*through._meta.local_managers, *through._meta.managers):  # noqa: SLF001
            manager._queryset_class = ArxSharedMemoryQuerySet  # noqa: SLF001
    for owner, name, far, key in (
        (field.model, field.name, rel.model, field.m2m_field_name()),
        (rel.model, rel.accessor_name, field.model, field.m2m_reverse_field_name()),
    ):
        note = f"_prefetch_related_val_{through._meta.get_field(key).attname}"  # noqa: SLF001
        if note not in vars(far):
            setattr(far, note, _OwnerNote())
        descriptor = vars(owner).get(name)
        if isinstance(descriptor, ManyToManyDescriptor):
            descriptor.related_manager_cls = _owners_apart(descriptor.related_manager_cls)


def keep_owners_apart() -> None:
    """Give every many-to-many of our models a manager that keeps the owners apart.

    An automatic join table gets our queryset too, so a link that is added or removed, from
    either end, tells the lists on both (``core.row_caches``, ``core.deletion``).
    """
    for model in apps.get_models():
        if model._meta.app_label != _OUR_APP:  # noqa: SLF001
            continue
        for field in model._meta.local_many_to_many:  # noqa: SLF001
            _install_relation_owner_managers(field)
