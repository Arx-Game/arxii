"""Put every existing nomination on the face its cited piece was written under (#5403).

Data only. A cited pose still names its persona, so the row takes that face. A journal entry,
and a pose that has since been deleted, takes the nominee's PRIMARY persona.
"""

from django.db import migrations

BATCH = 500
POSE = "interaction"


def backfill_faces(apps, schema_editor):
    persona_model = apps.get_model("arxii", "Persona")
    nomination_model = apps.get_model("arxii", "Nomination")
    interaction_model = apps.get_model("arxii", "Interaction")
    waiting = list(nomination_model.objects.filter(nominee_persona__isnull=True).order_by("pk"))
    pose_ids = [row.target_id for row in waiting if row.target_type == POSE]
    posed_by = dict(
        interaction_model.objects.filter(pk__in=pose_ids).values_list("pk", "persona_id")
    )
    own = dict(
        persona_model.objects.filter(persona_type="primary").values_list("character_sheet_id", "pk")
    )
    face_ids = {*posed_by.values(), *own.values()}
    names = dict(persona_model.objects.filter(pk__in=face_ids).values_list("pk", "name"))
    for row in waiting:
        shown = posed_by.get(row.target_id) if row.target_type == POSE else None
        row.nominee_persona_id = shown or own.get(row.nominee_id)
        row.nominee_face_name = names.get(row.nominee_persona_id, "")
    nomination_model.objects.bulk_update(
        waiting, ["nominee_persona", "nominee_face_name"], batch_size=BATCH
    )


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0166_nomination_face"),
    ]

    operations = [
        # Reversing drops the new columns in 0166, so there is nothing to undo here.
        migrations.RunPython(backfill_faces, migrations.RunPython.noop),
    ]
