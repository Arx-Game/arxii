"""Shapes for the checks a scene names (#5350)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.inputs.shapes import Shape
from actions.kwarg_parsing import id_kwarg

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB

    from world.checks.models import CheckType


@dataclass(frozen=True)
class CatalogCheck(Shape):
    """An authored catalog check, by its number or its name. A player's own list also holds the
    magic check made for her; a GM's call (``own`` False) holds the staff catalog only. The value
    is the ``CheckType``."""

    own: bool = True

    def _rows(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ) -> QuerySet[CheckType]:
        from world.checks.catalog_invocation import catalog_queryset  # noqa: PLC0415

        return catalog_queryset(owner_sheet=actor.character_sheet if self.own else None)

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        pk = value.pk if hasattr(value, "pk") else None
        return pk is not None and self._rows(actor).filter(pk=pk).exists()

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        typed = text.strip()
        if typed.isascii() and typed.isdigit():
            return list(self._rows(actor).filter(pk=int(typed))[:1])
        if not typed:
            return []
        return list(self._rows(actor).filter(name__iexact=typed)[:2])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return list(self._rows(actor))

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        pk = id_kwarg(raw_id)
        return None if pk is None else self._rows(actor).filter(pk=pk).first()
