"""Ship commission/upgrade/repair/status Actions (#1832 Task 8).

Thin REGISTRY wrappers over ``world.ships.services`` — the ``action.run()``
seam shared by telnet and the web dispatcher. ``CommissionShipAction`` opens
a brand-new ship's construction project (no existing ship to own yet, so it
only requires an active character). ``UpgradeShipAction``/``RepairShipAction``
are gated by ``IsShipOwnerPrerequisite`` — persistent investment in a ship
only the owner (persona or a member of the owning covenant) may authorize.
``ShipStatusAction`` is a read-only report, ungated.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.constants import ActionCategory
from actions.definitions.state_refusals import cannot_now
from actions.errors import RefusalReason
from actions.inputs.kinds import Choice, InputKind, Number, Record, Text
from actions.inputs.shapes import NamedRow
from actions.prerequisites import (
    HasCharacterSheetPrerequisite,
    IsShipOwnerPrerequisite,
    Prerequisite,
)
from actions.types import ActionResult, TargetType
from world.covenants.models import Covenant
from world.ships.constants import ShipStat
from world.ships.models import ShipDetails, ShipType

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB

    from world.scenes.models import Persona


def _every_ship_type(_actor: ObjectDB) -> QuerySet[ShipType]:  # noqa: OBJECTDB_PARAM - a scope
    return ShipType.objects.all()


def _every_covenant(_actor: ObjectDB) -> QuerySet[Covenant]:  # noqa: OBJECTDB_PARAM - a scope
    return Covenant.objects.all()


def _deck_ids_held_by(persona: Persona) -> list[int]:
    """The room profiles the persona, or a covenant she is a current member of, holds the deed to.

    ``IsShipOwnerPrerequisite`` asks ``is_owner`` of the ship's deck, and a deed on the deck
    itself counts there as much as one on the ship's area, so the ships she may name answer to
    the same deeds (the area deeds are read by ``_covenant_owned_ship_ids``).
    """
    from django.db.models import Q  # noqa: PLC0415

    from world.locations.constants import LocationParentType  # noqa: PLC0415
    from world.locations.models import LocationOwnership  # noqa: PLC0415
    from world.locations.services import _persona_organization_ids  # noqa: PLC0415

    org_ids = _persona_organization_ids(persona)
    held = Q(holder_persona=persona) | Q(holder_organization_id__in=org_ids)
    return list(
        LocationOwnership.objects.filter(
            held,
            parent_type=LocationParentType.ROOM,
            ended_at__isnull=True,
        ).values_list("room_profile_id", flat=True)
    )


def _ships_of(actor: ObjectDB) -> QuerySet[ShipDetails]:  # noqa: OBJECTDB_PARAM - the actor
    """The ships the actor may name: the ones she or her covenant owns, and the one she is on."""
    from django.db.models import Q  # noqa: PLC0415

    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415
    from world.ships.views import _covenant_owned_ship_ids  # noqa: PLC0415

    sheet = actor.character_sheet
    persona = None if sheet is None else active_persona_for_sheet(sheet)
    here = Q(building__entry_room__objectdb=actor.location) if actor.location else Q(pk__in=[])
    if persona is None:
        return ShipDetails.objects.filter(here).select_related("building__area")
    mine = (
        Q(building__owner_persona=persona)
        | Q(pk__in=_covenant_owned_ship_ids(persona))
        | Q(building__entry_room_id__in=_deck_ids_held_by(persona))
    )
    return ShipDetails.objects.filter(mine | here).select_related("building__area").distinct()


# A ship type or covenant, by its name (any case, else the start of one) or its number.
SHIP_TYPE = NamedRow(ShipType, _every_ship_type)
SHIP_COVENANT = NamedRow(Covenant, _every_covenant)
# A ship she owns or is aboard, by the name of its area or its number.
OWN_SHIP = NamedRow(ShipDetails, _ships_of, name_field="building.area.name")


def _resolve_ship(actor: ObjectDB, kwargs: dict[str, Any]) -> ShipDetails | None:
    """The action's target ship: the bound ``ship`` (a ``ShipDetails``), else the ship whose
    room the actor stands in. Mirrors ``IsShipOwnerPrerequisite``'s resolution so the same ship
    is gated and acted upon.
    """
    ship = kwargs.get("ship")
    if ship is not None:
        return ship
    room = actor.location
    if room is None:
        return None
    return (
        ShipDetails.objects.filter(building__entry_room__objectdb=room)
        .select_related("building__entry_room")
        .first()
    )


@dataclass
class CommissionShipAction(Action):
    """Commission a new ship: opens a ``SHIP_CONSTRUCTION`` Project.

    Kwargs: ``ship`` (a ``ShipType``; the web sends ``ship_type_id``), ``name``, optional
    ``covenant`` (the eventual deed-holder — see ``world.ships.services.start_ship_construction``).
    """

    key: str = "commission_ship"
    name: str = "Commission Ship"
    icon: str = "anchor"
    category: str = "ships"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "ship": Record(SHIP_TYPE, id_keys=("ship_type_id",)),
        "covenant": Record(SHIP_COVENANT, optional=True),
        "name": Text(),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: Any = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415
        from world.ships.services import start_ship_construction  # noqa: PLC0415

        ship_type = kwargs["ship"]
        name = kwargs["name"].strip()
        persona = active_persona_for_sheet(actor.sheet_data)
        project = start_ship_construction(
            persona=persona,
            ship_type=ship_type,
            name=name,
            covenant=kwargs.get("covenant"),
        )
        return ActionResult(
            success=True,
            message=f"Construction of '{name}' commissioned (project #{project.pk}).",
            data={"project_id": project.pk},
        )


@dataclass
class UpgradeShipAction(Action):
    """Raise a persistent ship stat — handling/armament (``SHIP_UPGRADE``) or
    hull (``FORTIFICATION_UPGRADE``, via ``start_ship_hull_upgrade``).

    Kwargs: ``ship`` (a ``ShipDetails``; see ``_resolve_ship`` for the actor-location
    fallback), ``stat`` (a ``ShipStat``), ``level``.
    """

    key: str = "upgrade_ship"
    name: str = "Upgrade Ship"
    icon: str = "wrench"
    category: str = "ships"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "ship": Record(OWN_SHIP, optional=True),
        "stat": Choice(ShipStat),
        "level": Number(minimum=0),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [IsShipOwnerPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: Any = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415
        from world.ships.exceptions import ShipError  # noqa: PLC0415
        from world.ships.services import (  # noqa: PLC0415
            start_ship_hull_upgrade,
            start_ship_upgrade,
        )

        ship = _resolve_ship(actor, kwargs)
        if ship is None:
            return cannot_now(RefusalReason.NO_SHIP)
        stat = kwargs["stat"]
        target_level = kwargs["level"]
        persona = active_persona_for_sheet(actor.sheet_data)
        try:
            if stat == ShipStat.HULL:
                project = start_ship_hull_upgrade(
                    persona=persona, ship=ship, target_level=target_level
                )
            else:
                project = start_ship_upgrade(
                    persona=persona, ship=ship, stat=stat.value, target_level=target_level
                )
        except ShipError as exc:
            return ActionResult(success=False, message=exc.user_message)
        except ValueError:
            return ActionResult(success=False, message="You cannot make that upgrade.")
        return ActionResult(
            success=True,
            message=f"{stat.label} upgrade to level {target_level} begins (project #{project.pk}).",
            data={"project_id": project.pk},
        )


@dataclass
class RepairShipAction(Action):
    """Open a ``SHIP_REPAIR`` Project clearing the ship's ``needs_repair`` flag.

    Kwargs: ``ship`` (a ``ShipDetails``; see ``_resolve_ship`` for the actor-location
    fallback).
    """

    key: str = "repair_ship"
    name: str = "Repair Ship"
    icon: str = "hammer"
    category: str = "ships"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"ship": Record(OWN_SHIP, optional=True)}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [IsShipOwnerPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: Any = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415
        from world.ships.services import start_ship_repair  # noqa: PLC0415

        ship = _resolve_ship(actor, kwargs)
        if ship is None:
            return cannot_now(RefusalReason.NO_SHIP)
        persona = active_persona_for_sheet(actor.sheet_data)
        project = start_ship_repair(persona=persona, ship=ship)
        return ActionResult(
            success=True,
            message=f"Repairs begin (project #{project.pk}).",
            data={"project_id": project.pk},
        )


@dataclass
class ShipStatusAction(Action):
    """Read-only report: a ship's effective stats and repair state.

    Kwargs: ``ship`` (a ``ShipDetails``; see ``_resolve_ship`` for the actor-location
    fallback).
    """

    key: str = "ship_status"
    name: str = "Ship Status"
    icon: str = "compass"
    category: str = "ships"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"ship": Record(OWN_SHIP, optional=True)}

    def execute(
        self,
        actor: ObjectDB,
        context: Any = None,
        **kwargs: Any,
    ) -> ActionResult:
        ship = _resolve_ship(actor, kwargs)
        if ship is None:
            return cannot_now(RefusalReason.NO_SHIP)
        data = {
            "ship_id": ship.pk,
            "effective_handling": ship.effective_handling(),
            "effective_armament": ship.effective_armament(),
            "effective_hull": ship.effective_hull(),
            "needs_repair": ship.needs_repair,
        }
        status = " (needs repair)" if ship.needs_repair else ""
        message = (
            f"{ship}: hull {data['effective_hull']}, handling {data['effective_handling']}, "
            f"armament {data['effective_armament']}{status}."
        )
        return ActionResult(success=True, message=message, data=data)
