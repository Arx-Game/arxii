"""Shapes for rows a player names by their number alone (#5350)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.inputs.shapes import Shape
from actions.kwarg_parsing import id_kwarg

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


@dataclass(frozen=True)
class RowByNumber(Shape):
    """A row of one model named by its number alone: a pact, a vow, a union is told apart by
    its number in ``pact list``, so no typed name finds one. ``scope`` reads the rows this actor
    may name. The value is the row; the web sends its number under ``<name>_id``."""

    model: type[Any]
    scope: Any

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return (
            isinstance(value, self.model)
            and value.pk is not None
            and self.scope(actor).filter(pk=value.pk).exists()
        )

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        typed = text.strip().lstrip("#")
        if not (typed.isascii() and typed.isdigit()):
            return []
        row = self.scope(actor).filter(pk=int(typed)).first()
        return [] if row is None else [row]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return list(self.scope(actor))

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        row_id = id_kwarg(raw_id)
        return None if row_id is None else self.scope(actor).filter(pk=row_id).first()
