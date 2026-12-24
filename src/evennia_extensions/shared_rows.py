"""The rows of a many-to-many field, kept on every row that lists them (#5789).

Django's own ``prefetch_related`` cannot fill such a list here. It loads the rows of all
parents with one question, writes the parent's number on each row, and sorts the rows by that
number afterwards. The identity map gives two parents that share a row the same Python object,
so the second number replaces the first: one parent shows the row twice and the other not at
all. ``SharedRows`` asks the same question and reads each number before the next row comes in.

A model names its list once, and a queryset or a reader uses that name::

    class LegendEntry(ArxSharedMemoryModel):
        archetypes = models.ManyToManyField("arxii.PhilosophicalArchetype")
        cached_archetypes = SharedRows("archetypes")

    LegendEntry.objects.prefetch_related(shared_rows("cached_archetypes"))
    Vacancy.objects.prefetch_related(shared_rows("kin_pool__cached_parents"))

A list is dropped by whatever changes it, and no writer has to call anything:

* ``set()``, ``add()``, ``remove()`` and ``clear()``, from either side of the relation, which is
  also how a form and the admin save it. ``drop_lists_on_edit`` wires that in at startup.
* The deletion of a row in it (``core.deletion``). A row that goes with an Evennia object, such as
  a room, is left out on the next read instead (``PrunedCachedProperty``).

A new value on a listed row shows at once, since the row is shared. A change of the field the rows
are ordered by does not move them in a list that was read before.

Each drop is a ``pop_cached_rows``, so it holds after a commit and after a rollback. Rows of an
explicit ``through`` model can be written without the relation: such a model names the list in
``parent_cached_rows`` (``PopsParentRowsMixin``).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from functools import cache
from typing import Any

from django.apps import apps
from django.db.models import Model, Prefetch, QuerySet
from django.db.models.constants import LOOKUP_SEP
from evennia.utils.idmapper.models import SharedMemoryModel

from evennia_extensions.cached_property import PrunedCachedProperty, pop_cached_rows


class SharedRows(PrunedCachedProperty):
    """The kept list of the many-to-many relation ``relation``, in the rows' own order.

    ``select_related`` names keys of the listed rows to load with them. Name no key that play
    moves. The list holds every row; a reader that wants some of them filters it.
    """

    def __init__(self, relation: str, *, select_related: tuple[str, ...] = ()) -> None:
        super().__init__(self._read_one)
        self.relation = relation
        self.select_related = select_related

    def _read_one(self, owner: Model) -> list[Model]:
        rows = self.get_prefetch_querysets([owner])[0]
        # ``__get__`` stores the count itself. One left behind would age the next list set here.
        owner.__dict__.pop(self._asked_name(), None)
        return rows

    def _asked_name(self) -> str:
        return f"{self.name}__asked"

    def __set__(self, owner: Model, rows: list[Model]) -> None:
        super().__set__(owner, rows)
        kept = owner.__dict__
        kept[self._stamp_name()] = kept.pop(self._asked_name(), kept[self._stamp_name()])

    def is_cached(self, owner: Model) -> bool:
        """Whether ``owner`` has a list that nothing has dropped. Django's prefetch asks."""
        kept = owner.__dict__
        return self.name in kept and kept.get(self._stamp_name(), 0) == self._pops(owner)

    def get_prefetch_querysets(
        self, owners: list[Any], querysets: list[QuerySet] | None = None
    ) -> tuple[Any, ...]:
        """Django's prefetch protocol: the rows of ``owners``, and which owner each is for."""
        if querysets:
            msg = f"{self.name} is kept for every reader, so a prefetch cannot narrow it."
            raise ValueError(msg)
        # An edit that lands while the question runs must still count as later than the answer.
        for owner in owners:
            owner.__dict__[self._asked_name()] = self._pops(owner)
        manager = getattr(owners[0], self.relation)
        rows = manager.model._default_manager.all()  # noqa: SLF001 - as Django's prefetch does
        if self.select_related:
            rows = rows.select_related(*self.select_related)
        queryset, owner_of, key_of, *_ = manager.get_prefetch_querysets(owners, [rows])
        # One row at a time: the next row may be the same object, with another owner on it.
        pairs = [
            (owner_of(row), row)
            for row in queryset._iterable_class(queryset)  # noqa: SLF001 - what a queryset iterates
        ]
        listed = [row for _, row in pairs]
        # Django asks for the owner of each row once, in the order of the list.
        owner_keys = iter([owner_key for owner_key, _ in pairs])
        return listed, lambda _row: next(owner_keys), key_of, False, self.name, False


def shared_rows(path: str) -> Prefetch:
    """The prefetch that fills a ``SharedRows`` list, named by its path from the queryset."""
    name = path.rpartition(LOOKUP_SEP)[2]
    return Prefetch(path, to_attr=name)  # noqa: PREFETCH_TO_ATTR - a SharedRows list, see above


@cache
def _kept_lists() -> tuple[tuple[type[Model], SharedRows], ...]:
    """Every ``SharedRows`` list, with the model that keeps it."""
    return tuple(
        (model, value)
        for model in apps.get_models()
        for value in vars(model).values()
        if isinstance(value, SharedRows)
    )


def drop_lists_on_edit() -> None:
    """Make each edit of a relation drop the lists kept of it. Called once, at startup.

    Both ends of a many-to-many relation hand out a manager of their own. Each gets a subclass
    that knows which owners an edit touched.
    """
    for owner, kept in _kept_lists():
        near = getattr(owner, kept.relation)
        near.related_manager_cls = _dropping_manager(
            near.related_manager_cls, owner, kept.name, from_owner=True
        )
        field = near.field
        if near.reverse:
            far = getattr(field.model, field.name)
        else:
            # A hidden relation (``related_name="+"``) and a symmetrical one have no far end.
            far_name = field.remote_field.get_accessor_name() or ""
            far = getattr(field.remote_field.model, far_name, None)
        if far is not None:
            far.related_manager_cls = _dropping_manager(
                far.related_manager_cls, owner, kept.name, from_owner=False
            )


def _dropping_manager(base: type, owner: type[Model], name: str, *, from_owner: bool) -> type:
    """``base``, the manager of one end of a relation, dropping ``owner``'s list ``name``.

    ``from_owner`` tells whether the manager belongs to the row that keeps the list, or to a row
    in it. A symmetrical relation is both: an edit writes the link in both directions.
    """

    class DroppingManager(base):
        def _drop(self, others: Iterable[Any]) -> None:
            touched = [self.instance.pk] if from_owner else []
            if not from_owner or self.symmetrical:
                touched += [other.pk if isinstance(other, Model) else other for other in others]
            for pk in touched:
                pop_cached_rows(owner, pk, name)

        def add(self, *objs, through_defaults=None):
            super().add(*objs, through_defaults=through_defaults)
            self._drop(objs)

        def remove(self, *objs):
            super().remove(*objs)
            self._drop(objs)

        def clear(self):
            drops_far_rows = not from_owner or self.symmetrical
            linked = list(self.values_list("pk", flat=True)) if drops_far_rows else []
            super().clear()
            self._drop(linked)

    return DroppingManager


def owners_listing(rows_by_model: Mapping[type, Iterable[Model]]) -> list[tuple[type, Any, str]]:
    """The owner, by model and pk, and the name of each kept list that holds one of these rows.

    Only a list somebody has read can hold a row, so this looks in memory and asks nothing.
    """
    found: list[tuple[type, Any, str]] = []
    for owner, kept in _kept_lists():
        listed = getattr(owner, kept.relation)
        target = listed.field.model if listed.reverse else listed.field.remote_field.model
        pks = {row.pk for row in rows_by_model.get(target, ())}
        if not pks or not issubclass(owner, SharedMemoryModel):
            continue
        found += [
            (owner, holder.pk, kept.name)
            for holder in owner.get_all_cached_instances()
            if any(row.pk in pks for row in holder.__dict__.get(kept.name, ()))
        ]
    return found
