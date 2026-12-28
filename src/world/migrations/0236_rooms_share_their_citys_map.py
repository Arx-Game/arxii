"""Number the rooms already made on their city's map instead of their own area's (#6002).

Data only. ``grid_x``/``grid_y`` place a room on the drawing and never decide where a
character can walk; names, text, exits and floors are not touched. A building's rooms keep
their squares. A city whose exits already agree with its squares is left as it is.
"""

from collections import defaultdict

from django.db import migrations

from world.areas.map_layout import MapRoom, MapWay, lay_out

BUILDING = 10
BARONY = 40
STEPS = {
    "north": (0, 1),
    "south": (0, -1),
    "east": (1, 0),
    "west": (-1, 0),
    "northeast": (1, 1),
    "northwest": (-1, 1),
    "southeast": (1, -1),
    "southwest": (-1, -1),
    "up": (0, 0),
    "down": (0, 0),
}


def _city_of(area_id, areas):
    """The highest area above this one that is no larger than a barony."""
    seen = {area_id}
    parent = areas[area_id][1]
    while parent in areas and areas[parent][0] <= BARONY and parent not in seen:
        area_id = parent
        seen.add(area_id)
        parent = areas[area_id][1]
    return area_id


def share_city_maps(apps, schema_editor):
    area_model = apps.get_model("arxii", "Area")
    room_model = apps.get_model("arxii", "RoomProfile")
    object_model = apps.get_model("objects", "ObjectDB")

    areas = {
        pk: (level, parent)
        for pk, level, parent in area_model.objects.values_list("pk", "level", "parent_id")
    }
    cities = defaultdict(list)
    before = {}
    rooms = room_model.objects.filter(area__level__gt=BUILDING, area__level__lte=BARONY)
    for pk, area_id, x, y, floor in rooms.values_list("pk", "area_id", "grid_x", "grid_y", "floor"):
        cities[_city_of(area_id, areas)].append(MapRoom(pk, area_id, x, y, floor))
        before[pk] = (x, y)
    moved = 0
    for city_rooms in cities.values():
        ids = {room.pk for room in city_rooms}
        ways = [
            MapWay(start, end, *STEPS[name.strip().lower()])
            for start, end, name in object_model.objects.filter(
                db_typeclass_path="typeclasses.exits.Exit",
                db_location_id__in=ids,
                db_destination_id__in=ids,
            ).values_list("db_location_id", "db_destination_id", "db_key")
            if name.strip().lower() in STEPS
        ]
        for pk, square in lay_out(city_rooms, ways).items():
            if square != before[pk]:
                room_model.objects.filter(pk=pk).update(grid_x=square[0], grid_y=square[1])
                moved += 1
    if moved:
        print(f" {moved} rooms placed on their city's map", end="")


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0235_house_and_map_colors"),
        ("objects", "0013_defaultobject_alter_objectdb_id_defaultcharacter_and_more"),
    ]

    operations = [migrations.RunPython(share_city_maps, migrations.RunPython.noop)]
