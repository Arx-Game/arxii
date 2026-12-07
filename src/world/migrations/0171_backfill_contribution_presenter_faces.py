"""Put past story contributions and fashion presentations on the primary face (#5403).

Data only. Both rows named a character; which face was worn was not recorded, and the
primary persona is the one they were already credited to.
"""

from django.db import migrations

BATCH = 500

#: (model, the character column the row names, the face column)
ROWS = (
    ("AggregateBeatContribution", "character_sheet_id", "persona"),
    ("FashionPresentation", "presenter_id", "presenter_persona"),
)


def backfill_faces(apps, schema_editor):
    persona_model = apps.get_model("arxii", "Persona")
    own = dict(
        persona_model.objects.filter(persona_type="primary").values_list("character_sheet_id", "pk")
    )
    for model_name, sheet_field, face_field in ROWS:
        model = apps.get_model("arxii", model_name)
        waiting = list(model.objects.filter(**{f"{face_field}__isnull": True}).order_by("pk"))
        for row in waiting:
            setattr(row, f"{face_field}_id", own.get(getattr(row, sheet_field)))
        model.objects.bulk_update(waiting, [face_field], batch_size=BATCH)


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0170_contribution_and_presenter_faces"),
    ]

    operations = [
        # Reversing drops the new columns in 0170, so there is nothing to undo here.
        migrations.RunPython(backfill_faces, migrations.RunPython.noop),
    ]
