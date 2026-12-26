"""Add the placeholder first missions and the two placeholder rooms they lead to (#5747).

A one-time exception to "no content rows from a migration" (ADR-5747): the owner agreed to it
for this last round of placeholders, on the condition that every row is plainly marked. So
``_add`` refuses any words that do not start with ``[PLACEHOLDER]``, and the refusal rolls the
whole migration back.

It adds rows and fills blanks, and never changes or removes something staff wrote:

- two missions: home, using the room, the Academy; then learning the anima ritual;
- a home room and a Shroudwatch Academy room, joined to the room new characters start in;
- the anima ritual teacher's place in that Academy, and the offer of the second mission;
- the first mission as the prelude of each Beginning that has none.

The home is one room everybody shares. It makes nobody a tenant and moves nobody's start,
because where a new character lives is still being designed.

A database without the starting room, such as a new or a test one, gets nothing. Running it
again finds the rows it made and adds nothing. The reverse does nothing: staff may have
written over the rows by then.
"""

# seed-data-ok: a one-time exception the owner agreed to, for marked placeholders (ADR-5747).
from datetime import timedelta

from django.db import migrations
from django.utils import timezone

MARK = "[PLACEHOLDER]"
STARTING_ROOM = "arx/fallback-starting-room"
FIRST_MISSION = f"{MARK} first steps: home, then the Academy"
RITUAL_MISSION = f"{MARK} first steps: learn the anima ritual"
HOME = f"{MARK} starting housing"
ACADEMY = f"{MARK} Shroudwatch Academy"
ROOM_LOCKS = (
    "control:perm(Developer);examine:perm(Builder);view:all();edit:perm(Admin);"
    "delete:perm(Admin);get:false();drop:holds();call:true();tell:perm(Admin);"
    "puppet:false();teleport:false();teleport_here:true()"
)
EXIT_LOCKS = f"{ROOM_LOCKS.replace('teleport_here:true()', 'teleport_here:false()')};traverse:all()"


def _add(model, lookup, words=None, **values):
    """The row ``lookup`` finds, or a new one. Every text in ``words`` must carry the mark."""
    words = words or {}
    for column, text in words.items():
        if not text.startswith(MARK):
            msg = f"{model.__name__}.{column} would be written without {MARK}: {text!r}"
            raise ValueError(msg)
    return model.objects.filter(**lookup).first() or model.objects.create(
        **{**lookup, **values, **words}
    )


def _add_room(apps, start, name):
    ObjectDB = apps.get_model("objects", "ObjectDB")
    RoomProfile = apps.get_model("arxii", "RoomProfile")
    ObjectDisplayData = apps.get_model("arxii", "ObjectDisplayData")
    room = _add(
        ObjectDB,
        {"db_key": name, "db_typeclass_path": "typeclasses.rooms.Room"},
        {"db_key": name},
        db_lock_storage=ROOM_LOCKS,
    )
    _add(ObjectDisplayData, {"object": room}, {"permanent_description": MARK})
    return _add(
        RoomProfile,
        {"objectdb": room},
        area=start.area,
        origin="authored",
        published_at=timezone.now(),
    )


def _add_exit(apps, source, destination, word):
    ObjectDB = apps.get_model("objects", "ObjectDB")
    Tag = apps.get_model("typeclasses", "Tag")
    door = _add(
        ObjectDB,
        {
            "db_typeclass_path": "typeclasses.exits.Exit",
            "db_location_id": source.pk,
            "db_destination_id": destination.pk,
        },
        {"db_key": f"{MARK} {word}"},
        db_lock_storage=EXIT_LOCKS,
    )
    alias = _add(
        Tag,
        {"db_key": word, "db_category": None, "db_model": "objectdb", "db_tagtype": "alias"},
    )
    door.db_tags.add(alias)


def _add_mission(apps, name, steps, **template):
    """The mission ``name``, one choice a step. ``steps`` is (key, choice columns, rooms)."""
    MissionTemplate = apps.get_model("arxii", "MissionTemplate")
    MissionNode = apps.get_model("arxii", "MissionNode")
    MissionOption = apps.get_model("arxii", "MissionOption")
    MissionOptionRoute = apps.get_model("arxii", "MissionOptionRoute")
    mission = _add(
        MissionTemplate,
        {"name": name},
        {"name": name, "summary": MARK, "epilogue": MARK},
        level_band_min=1,
        level_band_max=3,
        risk_tier=1,
        arc_scope="global",
        cooldown=timedelta(0),
        visibility="restricted",
        **template,
    )
    nodes = []
    for index, (key, _choice, rooms) in enumerate(steps):
        lookup = {"template": mission, "key": key}
        existed = MissionNode.objects.filter(**lookup).exists()
        node = _add(
            MissionNode,
            lookup,
            {"flavor_text": MARK},
            is_entry=index == 0,
            conflict_mode="group_vote",
            location_mode="rooms" if rooms else "anywhere",
        )
        # A step made earlier with no rooms is live nowhere; one with rooms is staff's.
        if rooms and not (existed and node.locations.exists()):
            node.locations.set(rooms)
        nodes.append(node)
    for index, (key, choice, _rooms) in enumerate(steps):
        option = _add(
            MissionOption,
            {"node": nodes[index], "key": key},
            {"authored_ic_framing": MARK},
            order=1,
            source_kind="authored",
            **choice,
        )
        _add(
            MissionOptionRoute,
            {"option": option},
            {"outcome_text": MARK},
            target_node=nodes[index + 1] if index + 1 < len(nodes) else None,
        )
    return mission


def _add_teacher_and_offer(apps, academy, first_mission):
    """Place the teacher the game already has, offering the second mission after the first."""
    NPCServiceOffer = apps.get_model("arxii", "NPCServiceOffer")
    lesson = NPCServiceOffer.objects.filter(kind="anima_ritual").order_by("pk").first()
    if lesson is None:
        return
    ritual_mission = _add_mission(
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
            "params": {"template_id": first_mission.pk},
        },
    )
    # Without a name of its own the teacher is given a random one the first time someone
    # speaks to them, and the mark would be lost.
    if not lesson.role.functionaries.exists():
        _add(
            apps.get_model("arxii", "Functionary"),
            {"role": lesson.role, "room": academy},
            {"name_override": f"{MARK} anima ritual teacher"},
        )
    label = f"{MARK} take the ritual mission"
    offer = _add(
        NPCServiceOffer,
        {"role": lesson.role, "label": label},
        {"label": label},
        kind="mission",
        draw_mode="menu",
    )
    _add(
        apps.get_model("arxii", "MissionOfferDetails"),
        {"offer": offer},
        role=lesson.role,
        mission_template=ritual_mission,
        role_cooldown_duration=timedelta(0),
    )


def add_placeholder_first_steps(apps, schema_editor):
    RoomProfile = apps.get_model("arxii", "RoomProfile")
    Beginnings = apps.get_model("arxii", "Beginnings")
    start = RoomProfile.objects.filter(fixture_key=STARTING_ROOM).first()
    if start is None:
        return
    home = _add_room(apps, start, HOME)
    academy = _add_room(apps, start, ACADEMY)
    for room, word in ((home, "home"), (academy, "academy")):
        _add_exit(apps, start, room, word)
        _add_exit(apps, room, start, "out")
    first_mission = _add_mission(
        apps,
        FIRST_MISSION,
        [
            ("go-home", {"option_kind": "branch"}, (home,)),
            ("use-your-room", {"option_kind": "branch"}, (home,)),
            ("go-to-the-academy", {"option_kind": "branch"}, (academy,)),
        ],
    )
    _add_teacher_and_offer(apps, academy, first_mission)
    Beginnings.objects.filter(prelude_mission=None).update(prelude_mission=first_mission)


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0226_pendingsuddenharm_source_sheet"),
        ("objects", "0013_defaultobject_alter_objectdb_id_defaultcharacter_and_more"),
        ("typeclasses", "0017_use_index_instead_of_index_together_in_tags"),
    ]

    operations = [
        migrations.RunPython(add_placeholder_first_steps, migrations.RunPython.noop),
    ]
