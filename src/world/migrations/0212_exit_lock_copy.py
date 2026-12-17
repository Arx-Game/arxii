"""Carry each locked exit's lock onto its profile (#5350).

Data only. Migration 0205 added ``ExitProfile.is_locked`` and ``lock_level``. A lock used to be
an Evennia Attribute named ``locked`` on the exit (``exit.db.locked = True``). This sets
``is_locked`` on the profile of every exit whose ``locked`` Attribute is true, making the profile
when the exit has none. The old locks had no level, so every one carries the column's default
of 1: the level is a constant, not data to copy.

ADR-0237 disposition: *restructure*. Every locked exit is carried across and the Attribute is
left untouched; the release running while this migration lands still reads it, and a later
migration deletes it once only the new release is live. A lock is play state set by a room's
owner or tenant, never authored prose. Production's count of locked exits is not readable from
the Postgres-less ops access, so the copy is written to be harmless on any count, including none.

It reads only Attributes named ``locked`` with no category, on objects that have a destination
(exits), and it only ever turns ``is_locked`` on, so running it again changes nothing. Nothing
about lock strings (the ``locks`` field) is touched. The reverse does nothing: the Attributes
are still there, and reversing 0205 drops the columns.
"""

# seed-data-ok: carries each exit's existing lock into its new column; no content is seeded.
from django.db import migrations

LOCK_ATTRIBUTE = "locked"


def copy_locks_to_profiles(apps, schema_editor):
    attribute = apps.get_model("typeclasses", "Attribute")
    objectdb = apps.get_model("objects", "ObjectDB")
    exit_profile = apps.get_model("arxii", "ExitProfile")

    true_attributes = [
        each.pk
        for each in attribute.objects.filter(
            db_key=LOCK_ATTRIBUTE, db_category__isnull=True, db_attrtype__isnull=True
        )
        if each.db_value
    ]
    exits = objectdb.objects.filter(
        db_attributes__in=true_attributes, db_destination__isnull=False
    ).distinct()
    for exit_id in exits.values_list("pk", flat=True):
        profile, made = exit_profile.objects.get_or_create(
            objectdb_id=exit_id, defaults={"is_locked": True}
        )
        if not made and not profile.is_locked:
            profile.is_locked = True
            profile.save(update_fields=["is_locked"])


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0211_exit_lock_columns"),
        ("objects", "0013_defaultobject_alter_objectdb_id_defaultcharacter_and_more"),
        ("typeclasses", "0017_use_index_instead_of_index_together_in_tags"),
    ]

    operations = [
        migrations.RunPython(copy_locks_to_profiles, migrations.RunPython.noop),
    ]
