"""The part of the first steps staff do by hand, done for the end-to-end walk's own database.

The "First steps missions" default rows are stubs that wait on the grid. This finishes them
the way staff would: two published stub rooms with exits to the starting room, the ritual
teacher placed in the second, and the first mission's steps tied to those rooms. The area's
Beginnings start in the first room, as its tenants, with the mission as their prelude. Every
text is ``[PLACEHOLDER]``.

The housing is one room that every new character shares. A room for each character is not
built, and the walk reports that.

Only ``frontend/e2e/new-player-walk.spec.ts`` uses it, on a throwaway database. It refuses any
database that is not named for one, because it puts rooms on the grid.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.db import connection, transaction
from django.utils import timezone

from evennia_extensions.models import RoomProfile
from world.areas.constants import AreaLevel, GridOrigin
from world.areas.grid_services import create_exit_pair, create_room
from world.areas.models import Area
from world.character_creation.models import Beginnings, StartingArea
from world.missions.models import MissionNode, MissionTemplate
from world.npc_services.constants import OfferKind
from world.npc_services.functionaries import place_functionary
from world.npc_services.models import NPCServiceOffer
from world.seeds.default_rows import create_missing_default_rows
from world.seeds.default_rows.first_steps_rows import (
    FIRST_MISSION,
    FIRST_MISSION_STEPS,
    GROUP,
    STUB,
)

HOME_ROOM = f"{STUB} starting housing"
ACADEMY_ROOM = f"{STUB} Shroudwatch Academy"
_THROWAWAY_PREFIXES = ("rt_", "npwalk_", "test_")


@dataclass(frozen=True)
class WalkWorld:
    """The rooms the walk visits."""

    home: RoomProfile
    academy: RoomProfile


def _refuse_a_real_database() -> None:
    name = str(connection.settings_dict["NAME"])
    if not name.startswith(_THROWAWAY_PREFIXES):
        msg = f"The walk's rooms go in a throwaway database, not {name}."
        raise RuntimeError(msg)


def _stub_room(name: str, start: RoomProfile, way_in: str, way_out: str) -> RoomProfile:
    existing = RoomProfile.objects.filter(objectdb__db_key=name).first()
    if existing is not None:
        return existing
    area, _ = Area.objects.get_or_create(name=name, defaults={"level": AreaLevel.BUILDING})
    room = create_room(area=area, name=name, description=STUB, origin=GridOrigin.AUTHORED)
    room.published_at = timezone.now()
    room.save(update_fields=["published_at"])
    create_exit_pair(
        name=way_in,
        aliases=(),
        reverse_name=way_out,
        reverse_aliases=(),
        room_a=start.objectdb,
        room_b=room.objectdb,
    )
    return room


@transaction.atomic
def seed_first_steps_walk(starting_area: str) -> WalkWorld:
    """Finish the first steps for characters who start in ``starting_area``. Safe to repeat."""
    _refuse_a_real_database()
    create_missing_default_rows({GROUP, "Anima ritual teacher"})
    area = StartingArea.objects.get(name=starting_area)
    start = area.default_starting_room
    if start is None:
        msg = f"{starting_area} has no starting room."
        raise RuntimeError(msg)
    world = WalkWorld(
        home=_stub_room(HOME_ROOM, start, "home", "out"),
        academy=_stub_room(ACADEMY_ROOM, start, "academy", "city"),
    )
    teacher = NPCServiceOffer.objects.filter(kind=OfferKind.ANIMA_RITUAL).order_by("pk")[0].role
    place_functionary(role=teacher, room=world.academy)
    mission = MissionTemplate.objects.get(name=FIRST_MISSION)
    rooms = dict(zip(FIRST_MISSION_STEPS, (world.home, world.home, world.academy), strict=True))
    for node in MissionNode.objects.filter(template=mission):
        node.locations.set([rooms[node.key]])
    area.grants_residence_tenancy = True
    area.save(update_fields=["grants_residence_tenancy"])
    for beginning in Beginnings.objects.filter(starting_area=area):
        beginning.prelude_mission = mission
        beginning.starting_room_override = world.home
        beginning.save(update_fields=["prelude_mission", "starting_room_override"])
    return world


def seed_walk_staff(username: str, password: str) -> None:
    """Make the verified superuser who invites, reviews and approves in the walk."""
    from allauth.account.models import EmailAddress  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415
    from evennia.utils import create  # noqa: PLC0415

    _refuse_a_real_database()
    email = f"{username}@example.com"
    staff = AccountDB.objects.filter(username=username).first()
    if staff is None:
        staff = create.create_account(username, email, password)
    staff.is_staff = staff.is_superuser = True
    staff.save()
    EmailAddress.objects.update_or_create(
        user=staff, email=email, defaults={"verified": True, "primary": True}
    )
