"""Motif facet-binding actions: bind and unbind (#5021).

Two REGISTRY actions in the ``motif`` namespace beside the style-binding ones
(``motif_style.py``). Telnet (``commands/motif.py``) and the web (``MotifStyleViewSet``)
both converge on ``action.run()`` with already-resolved ``facet``/``resonance`` objects,
delegating to ``world/magic/services/motif_facet.py``. The listing is shared:
``ListMotifStylesAction`` lists styles and facets together.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.definitions.motif_style import (
    _MSG_NO_ACTIVE_CHARACTER,
    RESONANCE_ROW,
    MotifStyleActionBase,
)
from actions.inputs.kinds import InputKind, Record
from actions.inputs.shapes import Shape
from actions.kwarg_parsing import id_kwarg
from actions.types import ActionResult
from world.magic.exceptions import (
    FacetBindingCapExceeded,
    FacetNeededByFlourish,
    FacetNotBound,
    StyleResonanceUnclaimed,
)
from world.magic.models import Facet

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


@dataclass(frozen=True)
class FacetNamed(Shape):
    """A facet of the catalog, by the spelling ``find_facet`` already resolves: its own name or
    one of its aliases, so "Wolves" reaches Wolf. The value is the ``Facet``; the web sends its
    number under ``<name>_id``."""

    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        return isinstance(value, Facet) and value.pk is not None

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        from world.magic.services.facets import find_facet  # noqa: PLC0415

        found = find_facet(text)
        return [] if found is None else [found]

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        facet_id = id_kwarg(raw_id)
        return None if facet_id is None else Facet.objects.filter(pk=facet_id).first()


_FACET_INPUTS: dict[str, InputKind] = {
    "facet": Record(FacetNamed()),
    "resonance": Record(RESONANCE_ROW),
}


@dataclass
class BindMotifFacetAction(MotifStyleActionBase):
    """Tie a Facet to one of the actor's claimed resonances.

    inputs: ``facet`` (the web sends ``facet_id``), ``resonance`` (``resonance_id``).
    """

    key: str = "bind_motif_facet"
    name: str = "Bind Motif Facet"
    icon: str = "sparkles"

    inputs: ClassVar[dict[str, InputKind]] = _FACET_INPUTS

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.magic.services.motif_facet import bind_motif_facet  # noqa: PLC0415

        sheet = self._sheet(actor)
        if sheet is None:
            return self._fail(_MSG_NO_ACTIVE_CHARACTER)
        facet = kwargs["facet"]
        resonance = kwargs["resonance"]
        try:
            binding = bind_motif_facet(sheet, facet, resonance)
        except (StyleResonanceUnclaimed, FacetBindingCapExceeded) as exc:
            return self._fail(exc.user_message)
        return ActionResult(
            success=True,
            message=f"{facet.name} is now tied to your {resonance.name} resonance.",
            data={"binding_id": binding.pk, "facet_id": facet.pk, "resonance_id": resonance.pk},
        )


@dataclass
class UnbindMotifFacetAction(MotifStyleActionBase):
    """Remove the actor's tie of a Facet to a resonance.

    inputs: ``facet`` (the web sends ``facet_id``), ``resonance`` (``resonance_id``).
    """

    key: str = "unbind_motif_facet"
    name: str = "Unbind Motif Facet"
    icon: str = "x"

    inputs: ClassVar[dict[str, InputKind]] = _FACET_INPUTS

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.magic.services.motif_facet import unbind_motif_facet  # noqa: PLC0415

        sheet = self._sheet(actor)
        if sheet is None:
            return self._fail(_MSG_NO_ACTIVE_CHARACTER)
        facet = kwargs["facet"]
        resonance = kwargs["resonance"]
        try:
            unbind_motif_facet(sheet, facet, resonance)
        except (FacetNotBound, FacetNeededByFlourish) as exc:
            return self._fail(exc.user_message)
        return ActionResult(
            success=True,
            message=f"{facet.name} is no longer tied to your {resonance.name} resonance.",
            data={"facet_id": facet.pk, "resonance_id": resonance.pk},
        )
