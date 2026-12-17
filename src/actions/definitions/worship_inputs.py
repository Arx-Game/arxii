"""What the worship commands are typed with (#3779, #4333, #5350).

``ACTIVE_BEING`` finds a being a character may be prayed to, pledged to or sacrificed to, by
name or number; ``OfferedPledge`` finds one of the pledges a being offers, once the being is
bound.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.inputs.shapes import NamedRow, Shape, best_named
from actions.kwarg_parsing import id_kwarg
from world.worship.models import Pledge, WorshippedBeing

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


def active_beings(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    """The beings that are worshipped now."""
    return WorshippedBeing.objects.filter(is_active=True)


ACTIVE_BEING = NamedRow(WorshippedBeing, active_beings)


@dataclass(frozen=True)
class OfferedPledge(Shape):
    """A pledge a being offers. Typed, it is named among the pledges of the bound ``being``;
    the web sends the pledge's number, and no being, so a number is taken whichever being
    offers it."""

    @property
    def reads(self) -> tuple[str, ...]:
        return ("being",)

    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        being = bound.get("being")
        return (
            isinstance(value, Pledge)
            and value.pk is not None
            and value.is_active
            and (being is None or value.being_id == being.pk)
        )

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        being = bound.get("being")
        if being is None or not text.strip():
            return []
        rows = Pledge.objects.filter(being=being, is_active=True).select_related("being")
        return best_named(text, rows, lambda row: [row.name])

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        pledge_id = id_kwarg(raw_id)
        if pledge_id is None:
            return None
        return Pledge.objects.filter(pk=pledge_id).select_related("being").first()
