"""What a pose is typed with beside its text (#5124, #5177, #5308, #5327, #5350).

A pose carries at most one attachment, each its own input, typed ``<what>:<second>``:

    pose/reflect <deed number, resonance or mire:Sinner>:<choice>=<text>
    pose/entreat <sineater>:<units>=<text>
    pose/sineat <sinner>:<units>=<text>
    pose/reach <resonance>[:<act number>]=<text>

Each input's ``wire`` writes the bound pair under the keys ``PoseAction`` reads, which are the
keys the web composer sends, so the action has one body for both.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.inputs.kinds import PairValue
from actions.inputs.shapes import NamedRow, Shape
from world.magic.constants import SineatingPoseRole
from world.magic.exceptions import ReflectionError
from world.magic.models import Resonance, ResonanceGrant
from world.magic.services.reflection import BURDEN_PREFIX, resolve_reflection_target
from world.magic.types.reflection import ReflectionTarget

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


def _every_resonance(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    """Any resonance, held or not: a pose may reach for one the poser does not hold."""
    return Resonance.objects.all()


REACH_RESONANCE = NamedRow(Resonance, _every_resonance)


@dataclass(frozen=True)
class ReflectionSubject(Shape):
    """What a pose reflects on: a deed of the poser's by the number ``reflect`` lists, a
    resonance by its name, or ``mire:<Sinner>`` for the Mire carried for a Sinner.

    It finds the row the words name and nothing more. Whether the deed can still be reflected
    on, or the resonance is the one unsettling her, is the service's rule, checked by the pose
    before anything posts, so each refusal keeps its own line. The web sends the target under
    the ``reflect_*`` keys, never through this input.
    """

    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        return isinstance(value, ReflectionTarget)

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        sheet = actor.character_sheet
        typed = text.strip().lstrip("#")
        if sheet is None or not typed:
            return []
        if typed.lower().startswith(BURDEN_PREFIX):
            try:
                return [resolve_reflection_target(sheet, typed)]
            except ReflectionError:
                return []
        if typed.isascii() and typed.isdigit():
            grant = ResonanceGrant.objects.filter(pk=int(typed), character_sheet=sheet).first()
            return [] if grant is None else [ReflectionTarget(grant=grant)]
        resonance = Resonance.objects.filter(name__iexact=typed).first()
        return [] if resonance is None else [ReflectionTarget(resonance=resonance)]

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        return None


def reach_wire(value: PairValue) -> dict[str, Any]:
    """A reach (the resonance, held or not) and, with a number after it, the act it marks."""
    wired: dict[str, Any] = {"reach_resonance_id": value.first.pk}
    if value.second is not None:
        wired["reach_act_id"] = value.second
    return wired


def reflection_wire(value: PairValue) -> dict[str, Any]:
    """A reflection: the choice and whichever of the grant, tether or resonance it is on."""
    target: ReflectionTarget = value.first
    wired: dict[str, Any] = {"reflect_choice": str(value.second.value)}
    if target.grant is not None:
        wired["reflect_grant_id"] = target.grant.pk
    elif target.tether is not None:
        wired["reflect_tether_id"] = target.tether.pk
    elif target.resonance is not None:
        wired["reflect_resonance_id"] = target.resonance.pk
    return wired


def _sineating_wire(role: str, value: PairValue) -> dict[str, Any]:
    sheet = value.first.character.character_sheet
    return {
        "sineating_role": role,
        "sineating_partner_id": None if sheet is None else sheet.pk,
        "sineating_units": value.second,
    }


def entreat_wire(value: PairValue) -> dict[str, Any]:
    """A plea to the Sineater named, for that many units."""
    return _sineating_wire(SineatingPoseRole.ENTREAT, value)


def sineat_wire(value: PairValue) -> dict[str, Any]:
    """The ritual for the Sinner named, taking on that many units."""
    return _sineating_wire(SineatingPoseRole.PERFORM, value)
