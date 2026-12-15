"""Motif style-binding actions — bind/unbind/list (#2030).

Three REGISTRY actions share the ``motif`` namespace. Both telnet
(``commands/motif.py``) and the web (``MotifStyleViewSet``) converge on
``action.run()`` with already-resolved ``style``/``resonance`` objects,
delegating to ``world/magic/services/motif_style.py``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.inputs.kinds import InputKind, Record
from actions.inputs.shapes import NamedRow
from actions.types import ActionResult, TargetType
from world.items.models import Style
from world.magic.exceptions import (
    StyleBindingCapExceeded,
    StyleNotBound,
    StyleResonanceUnclaimed,
)
from world.magic.models import Resonance

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


def _all_styles(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    return Style.objects.all()


def _all_resonances(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    return Resonance.objects.all()


# A style or a resonance of the catalog, by its name (any case, else the start of one) or its
# number. Whether the actor has claimed the resonance is the service's rule.
STYLE_ROW = NamedRow(Style, _all_styles)
RESONANCE_ROW = NamedRow(Resonance, _all_resonances)

_BIND_EXCEPTIONS = (StyleResonanceUnclaimed, StyleBindingCapExceeded)
_MSG_NO_ACTIVE_CHARACTER = "No active character."


@dataclass
class MotifStyleActionBase(Action):
    """Shared base for the three motif style-binding verbs."""

    key: str = ""
    name: str = ""
    icon: str = ""
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    def _sheet(self, actor: ObjectDB) -> Any:
        try:
            return actor.sheet_data
        except AttributeError:
            return None

    @staticmethod
    def _fail(message: str) -> ActionResult:
        return ActionResult(success=False, message=message)


@dataclass
class BindMotifStyleAction(MotifStyleActionBase):
    """Bind a Style to one of the actor's claimed resonances.

    inputs: ``style`` (the web sends ``style_id``), ``resonance`` (``resonance_id``).
    """

    key: str = "bind_motif_style"
    name: str = "Bind Motif Style"
    icon: str = "sparkles"

    inputs: ClassVar[dict[str, InputKind]] = {
        "style": Record(STYLE_ROW),
        "resonance": Record(RESONANCE_ROW),
    }

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.magic.services.motif_style import bind_motif_style  # noqa: PLC0415

        sheet = self._sheet(actor)
        if sheet is None:
            return self._fail(_MSG_NO_ACTIVE_CHARACTER)
        style = kwargs["style"]
        resonance = kwargs["resonance"]
        try:
            binding = bind_motif_style(sheet, style, resonance)
        except _BIND_EXCEPTIONS as exc:
            return self._fail(exc.user_message)
        return ActionResult(
            success=True,
            message=f"'{style.name}' is now bound to your {resonance.name} resonance.",
            data={"binding_id": binding.pk, "style_id": style.pk, "resonance_id": resonance.pk},
        )


@dataclass
class UnbindMotifStyleAction(MotifStyleActionBase):
    """Remove the actor's binding of a Style. Input: ``style`` (the web sends ``style_id``)."""

    key: str = "unbind_motif_style"
    name: str = "Unbind Motif Style"
    icon: str = "x"

    inputs: ClassVar[dict[str, InputKind]] = {"style": Record(STYLE_ROW)}

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.magic.services.motif_style import unbind_motif_style  # noqa: PLC0415

        sheet = self._sheet(actor)
        if sheet is None:
            return self._fail(_MSG_NO_ACTIVE_CHARACTER)
        style = kwargs["style"]
        try:
            unbind_motif_style(sheet, style)
        except StyleNotBound as exc:
            return self._fail(exc.user_message)
        return ActionResult(
            success=True,
            message=f"'{style.name}' is no longer bound.",
            data={"style_id": style.pk},
        )


@dataclass
class ListMotifStylesAction(MotifStyleActionBase):
    """List the actor's style bindings and facet ties (#5021: one ``motif`` listing)."""

    key: str = "list_motif_styles"
    name: str = "List Motif Styles"
    icon: str = "list"

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.magic.services.motif_facet import motif_facet_bindings  # noqa: PLC0415
        from world.magic.services.motif_style import motif_style_bindings  # noqa: PLC0415

        sheet = self._sheet(actor)
        if sheet is None:
            return self._fail(_MSG_NO_ACTIVE_CHARACTER)
        bindings = motif_style_bindings(sheet)
        facets = motif_facet_bindings(sheet)
        data = {
            "bindings": [
                {
                    "style_id": b.style_id,
                    "style_name": b.style.name,
                    "audacity": b.style.get_audacity_display(),
                    "resonance_id": b.motif_resonance.resonance_id,
                    "resonance_name": b.motif_resonance.resonance.name,
                }
                for b in bindings
            ],
            "facet_bindings": [
                {
                    "facet_id": f.facet_id,
                    "facet_name": f.facet.name,
                    "resonance_id": f.motif_resonance.resonance_id,
                    "resonance_name": f.motif_resonance.resonance.name,
                }
                for f in facets
            ],
        }
        message = f"{_build_list_message(bindings)}\n{_build_facet_message(facets)}"
        return ActionResult(success=True, message=message, data=data)


def _build_list_message(bindings: list) -> str:
    """Compose the style half of the telnet listing for ``ListMotifStylesAction``."""
    if not bindings:
        return "You have no styles bound. Use 'motif bindstyle <style>=<resonance>'."
    lines = ["|wYour style bindings:|n"]
    lines.extend(
        f"  {b.style.name} ({b.style.get_audacity_display()}) → {b.motif_resonance.resonance.name}"
        for b in bindings
    )
    return "\n".join(lines)


def _build_facet_message(facets: list) -> str:
    """Compose the facet half of the telnet listing (#5021), grouped by resonance."""
    if not facets:
        return "You have no facets tied. Use 'motif bindfacet <facet>=<resonance>'."
    grouped: dict[str, list[str]] = {}
    for f in facets:
        grouped.setdefault(f.motif_resonance.resonance.name, []).append(f.facet.name)
    lines = ["|wYour facets:|n"]
    lines.extend(f"  {name}: {', '.join(names)}" for name, names in grouped.items())
    return "\n".join(lines)
