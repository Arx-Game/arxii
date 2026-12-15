"""Gang turf actions (#2862): the player face of the turf war.

`start_gang_turf` finally wires the orphaned `start_gang_turf_project`
machinery (#2418): a leader-rank member of a criminal org opens the
TIERED_PERIOD project whose graded completion pushes `Turf`
grip, and missions feed the same project through PROJECT reward lines.
`ListTurfAction` is the read that makes the system legible from inside the fiction:
standing on a corner says whose corner it is.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.definitions.state_refusals import cannot_now
from actions.errors import RefusalReason
from actions.inputs.kinds import IdUnder, InputKind, Record
from actions.inputs.shapes import NamedRow
from actions.types import ActionResult, TargetType
from world.societies.models import Organization

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.areas.models import Area

# Grip bands, purely descriptive (#2862: no mechanical meaning of their own).
_GRIP_BANDS = (
    (0, "barely a foothold"),
    (25, "a loose hold"),
    (50, "a firm grip"),
    (75, "an iron grip"),
)


def _all_crews(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    return Organization.objects.all()


#: A crew to push for, by name or number.
ANY_CREW = NamedRow(Organization, _all_crews)


def _area_of(actor: ObjectDB) -> Area | None:  # noqa: OBJECTDB_PARAM - the acting character
    """The neighborhood the actor stands in, or None."""
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    room = actor.location
    if room is None:
        return None
    try:
        profile = room.room_profile
    except (AttributeError, ObjectDoesNotExist):
        return None
    return profile.area if profile is not None else None


def _grip_phrase(grip: int) -> str:
    phrase = _GRIP_BANDS[0][1]
    for floor, label in _GRIP_BANDS:
        if grip >= floor:
            phrase = label
    return phrase


@dataclass
class ListTurfAction(Action):
    """Say who runs the ground under you: every rung over this spot, corner first (#4060)."""

    key: str = "list_turf"
    name: str = "Turf Here"
    icon: str = "map"
    category: str = "crime"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        from world.societies.models import Turf  # noqa: PLC0415

        area = _area_of(actor)
        if area is None:
            return ActionResult(
                success=True, message="You are nowhere that anyone would fight over."
            )
        rungs: list[Turf] = []
        try:
            profile = actor.location.room_profile
        except (AttributeError, ObjectDoesNotExist):
            profile = None
        if profile is not None:
            corner = Turf.objects.filter(room_profile=profile).select_related("controlling_org")
            rungs.extend(corner)
        node = area
        while node is not None:
            rungs.extend(Turf.objects.filter(area=node).select_related("controlling_org", "area"))
            node = node.parent
        held = [turf for turf in rungs if turf.controlling_org is not None]
        if not held:
            return ActionResult(
                success=True, message=f"|w{area.name}|n is contested ground — nobody runs it."
            )
        lines = [
            f"|w{turf.site_name}|n is run by |c{turf.controlling_org.name}|n "
            f"({_grip_phrase(turf.grip)})."
            for turf in held
        ]
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class StartGangTurfAction(Action):
    """Open a turf push project for your gang against the neighborhood you stand in (#2862).

    Inputs: ``crew`` (the organization), found by name or number; the web sends its number as
    ``organization_id``. The contested neighborhood is the one the actor stands in.
    Leadership-gated by the service (leader-rank active membership).
    """

    key: str = "start_gang_turf"
    name: str = "Push Turf"
    icon: str = "swords"
    category: str = "crime"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "crew": Record(ANY_CREW, kwarg_for_web="organization_id", wire=IdUnder("organization_id")),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415
        from world.societies.gang_turf import start_gang_turf_project  # noqa: PLC0415

        sheet = actor.character_sheet
        persona = active_persona_for_sheet(sheet) if sheet is not None else None
        if persona is None:
            return ActionResult(success=False, message="You need a persona to push turf.")
        organization = kwargs["crew"]
        area = _area_of(actor)
        if area is None:
            return cannot_now(RefusalReason.NO_AREA)
        try:
            project = start_gang_turf_project(
                organization=organization,
                owner_persona=persona,
                target_area=area,
            )
        except ValueError as exc:
            return ActionResult(success=False, message=str(exc))
        return ActionResult(
            success=True,
            message=(
                f"The push into {area.name} begins — feed the project and the corners change hands."
            ),
            data={"project_id": project.pk},
        )
