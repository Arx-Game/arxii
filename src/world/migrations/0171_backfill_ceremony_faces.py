"""Put every existing honoree and coronation on the character's own face (#5403).

Data only. Each row named a character; it now also names that character's PRIMARY persona
and keeps its name. Which face a past rite meant was not recorded.
"""

from django.db import migrations

BATCH = 500


def backfill_faces(apps, schema_editor):
    persona_model = apps.get_model("arxii", "Persona")
    own = {
        sheet_id: (pk, name)
        for sheet_id, pk, name in persona_model.objects.filter(persona_type="primary").values_list(
            "character_sheet_id", "pk", "name"
        )
    }
    for model_name in ("CeremonyHonoree", "Coronation"):
        model = apps.get_model("arxii", model_name)
        waiting = list(model.objects.filter(honoree_persona__isnull=True).order_by("pk"))
        for row in waiting:
            row.honoree_persona_id, row.honoree_face_name = own.get(
                row.honoree_sheet_id, (None, "")
            )
        model.objects.bulk_update(
            waiting, ["honoree_persona", "honoree_face_name"], batch_size=BATCH
        )


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0170_ceremony_faces"),
    ]

    operations = [
        # Reversing drops the new columns in 0170, so there is nothing to undo here.
        migrations.RunPython(backfill_faces, migrations.RunPython.noop),
    ]
