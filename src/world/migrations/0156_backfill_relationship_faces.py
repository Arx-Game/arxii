"""Put every existing tie between the two characters' own faces (#5403).

Data only. Each side takes the PRIMARY persona of its holder and of the character it was
about, and keeps that face's name. Ties toward a companion get the holder's face alone.
"""

from django.db import migrations

BATCH = 500


def backfill_faces(apps, schema_editor):
    persona_model = apps.get_model("arxii", "Persona")
    side_model = apps.get_model("arxii", "CharacterRelationship")
    own = {
        sheet_id: (pk, name)
        for sheet_id, pk, name in persona_model.objects.filter(persona_type="primary").values_list(
            "character_sheet_id", "pk", "name"
        )
    }
    changed = []
    for side in side_model.objects.filter(source_persona__isnull=True).order_by("pk").iterator():
        side.source_persona_id, side.source_face_name = own.get(side.source_id, (None, ""))
        side.target_persona_id, side.target_face_name = own.get(side.target_id, (None, ""))
        changed.append(side)
    side_model.objects.bulk_update(
        changed,
        ["source_persona", "source_face_name", "target_persona", "target_face_name"],
        batch_size=BATCH,
    )


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0155_relationship_faces"),
    ]

    operations = [
        # Reversing drops the new columns in 0155, so there is nothing to undo here.
        migrations.RunPython(backfill_faces, migrations.RunPython.noop),
    ]
