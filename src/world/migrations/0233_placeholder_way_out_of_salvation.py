"""Add a placeholder first mission for characters who start in Salvation (ADR-5747).

The second use of that exception, asked for by the owner on 2026-12-25. It is built
with the functions of 0227, so every text it writes starts with ``[PLACEHOLDER]`` or the whole
migration rolls back. It adds:

- three rooms in the area "Salvation", joined both ways, and a way out of the third into the
  placeholder Shroudwatch Academy. Nothing leads back in;
- a mission with one step a room. Each step can also be taken at the Academy, so a character
  who walked out without it can still finish it;
- the lesson mission of 0227 once more, offered by the same teacher to whoever finished this
  one. The lesson mission 0227 made asks for its own first mission, and its rule stays as it is.

Then, for each Beginning of the starting area "Salvation" except "The Blessed", it fills a
blank starting room with the first of the three, and puts the new mission in place of the first
mission of 0227 where the Beginning still has that one.

A database without the starting area, the Academy or 0227's first mission gets nothing. Running
it again finds the rows it made. The reverse does nothing: staff may have written over them.
"""

# seed-data-ok: the owner extended the ADR-5747 exception to this second set of placeholders.
from datetime import timedelta
from importlib import import_module
from itertools import pairwise
from types import SimpleNamespace

from django.db import migrations
from django.db.models import Q

# The functions 0227 made its rows with, so that one place holds the mark's refusal.
first_steps = import_module("world.migrations.0227_placeholder_first_steps")
_add = first_steps._add  # noqa: SLF001 - see above, and the three below
_add_exit = first_steps._add_exit  # noqa: SLF001
_add_mission = first_steps._add_mission  # noqa: SLF001
_add_room = first_steps._add_room  # noqa: SLF001

MARK = first_steps.MARK
CITY = "Salvation"
STARTS_ELSEWHERE = "The Blessed"
MISSION = f"{MARK} first steps: out of {CITY}, then the Academy"
RITUAL_MISSION = f"{first_steps.RITUAL_MISSION}, after {CITY}"
RITUAL_LABEL = f"{MARK} take the ritual mission, after {CITY}"
BUILDING_LEVEL = 10


def _city_area(apps, starting_area):
    """The area named for the city on the grid, the smallest that is not one building.

    None when staff have not made it: the rooms then stand in no area.
    """
    Area = apps.get_model("arxii", "Area")
    return (
        Area.objects.filter(
            Q(realm=starting_area.realm_id) | Q(realm=None),
            name=CITY,
            level__gt=BUILDING_LEVEL,
        )
        .order_by("level", "pk")
        .first()
    )


def _offer_the_lesson_after(apps, mission):
    """The teacher 0227 placed offers the lesson mission to whoever finished ``mission``."""
    NPCServiceOffer = apps.get_model("arxii", "NPCServiceOffer")
    lesson = NPCServiceOffer.objects.filter(kind="anima_ritual").order_by("pk").first()
    if lesson is None:
        return
    offer = _add(
        NPCServiceOffer,
        {"role": lesson.role, "label": RITUAL_LABEL},
        {"label": RITUAL_LABEL},
        kind="mission",
        draw_mode="menu",
    )
    _add(
        apps.get_model("arxii", "MissionOfferDetails"),
        {"offer": offer},
        role=lesson.role,
        mission_template=_add_mission(
            apps,
            RITUAL_MISSION,
            [
                (
                    "learn-the-ritual",
                    {"option_kind": "external_act", "required_act": "anima_ritual_learned"},
                    (),
                )
            ],
            availability_rule={
                "leaf": "has_completed_mission",
                "params": {"template_id": mission.pk},
            },
        ),
        role_cooldown_duration=timedelta(0),
    )


def add_way_out_of_salvation(apps, schema_editor):
    Beginnings = apps.get_model("arxii", "Beginnings")
    MissionTemplate = apps.get_model("arxii", "MissionTemplate")
    RoomProfile = apps.get_model("arxii", "RoomProfile")
    StartingArea = apps.get_model("arxii", "StartingArea")
    starting_area = StartingArea.objects.filter(name=CITY).first()
    academy = RoomProfile.objects.filter(
        objectdb__db_key=first_steps.ACADEMY, objectdb__db_typeclass_path="typeclasses.rooms.Room"
    ).first()
    old_mission = MissionTemplate.objects.filter(name=first_steps.FIRST_MISSION).first()
    if starting_area is None or academy is None or old_mission is None:
        return
    # ``_add_room`` reads only the area of the room it is given.
    beside = SimpleNamespace(area=_city_area(apps, starting_area))
    rooms = [_add_room(apps, beside, f"{MARK} {CITY}, room {number}") for number in (1, 2, 3)]
    for nearer, further in pairwise(rooms):
        _add_exit(apps, nearer, further, "onward")
        _add_exit(apps, further, nearer, "back")
    _add_exit(apps, rooms[-1], academy, "academy")
    mission = _add_mission(
        apps,
        MISSION,
        [
            (f"room-{number}", {"option_kind": "branch"}, (room, academy))
            for number, room in enumerate(rooms, start=1)
        ],
    )
    _offer_the_lesson_after(apps, mission)
    starts_here = Beginnings.objects.filter(starting_area=starting_area).exclude(
        name=STARTS_ELSEWHERE
    )
    starts_here.filter(starting_room_override=None).update(starting_room_override=rooms[0])
    starts_here.filter(prelude_mission=old_mission).update(prelude_mission=mission)


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0232_remove_startingarea_grants_residence_tenancy"),
    ]

    operations = [
        migrations.RunPython(add_way_out_of_salvation, migrations.RunPython.noop),
    ]
