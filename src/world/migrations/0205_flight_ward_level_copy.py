"""Carry the anti-air ward flag into its level (#5350).

Data only. Migration 0201 added ``PositionEdge.flight_ward_level``; this sets it to 1 on every
edge whose ``blocks_flight`` flag is on, so an anti-air ward keeps stopping an ordinary flier
(a flier must out-level the ward to pass) once the flag is dropped.

ADR-0237 disposition: *restructure*. Every warded edge is carried across and the old column is
left untouched (a later migration drops it). A ``PositionEdge`` row is play state or a
staff-authored map edge, never authored prose: a ward is conjured by a spell (a conjured wall
with a duration) or staff set it on a room's tactical map. Production's count of warded rows is
not readable from the Postgres-less ops access, so the copy is written to be harmless on any
count, including none.

It writes only where nothing staff set would be overwritten: an edge already holding a ward
level is left alone, so running it again, or after staff set a level, changes nothing. The
reverse switches ``blocks_flight`` on wherever a ward level is above 0 and off elsewhere.
"""

# seed-data-ok: carries each edge's existing ward flag into its new level column; it writes only
# rows whose new column is still at the column default.
from django.db import migrations


def copy_flag_to_level(apps, schema_editor):
    edge = apps.get_model("arxii", "PositionEdge")
    edge.objects.filter(blocks_flight=True, flight_ward_level=0).update(flight_ward_level=1)


def restore_flag_from_level(apps, schema_editor):
    edge = apps.get_model("arxii", "PositionEdge")
    edge.objects.filter(flight_ward_level__gt=0).update(blocks_flight=True)
    edge.objects.filter(flight_ward_level=0).update(blocks_flight=False)


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0204_senses_lighting_ward_expand"),
    ]

    operations = [
        migrations.RunPython(copy_flag_to_level, restore_flag_from_level),
    ]
