"""Put every journal entry written about a character on that character's own face (#5403).

Data only. Each entry named a character; it now also names their PRIMARY persona and keeps
that face's name. An entry written with a mask in mind can no longer be told apart and takes
the primary face too.
"""

from django.db import migrations

BATCH = 500


def backfill_faces(apps, schema_editor):
    persona_model = apps.get_model("arxii", "Persona")
    entry_model = apps.get_model("arxii", "JournalEntry")
    own = {
        sheet_id: (pk, name)
        for sheet_id, pk, name in persona_model.objects.filter(persona_type="primary").values_list(
            "character_sheet_id", "pk", "name"
        )
    }
    changed = []
    waiting = entry_model.objects.filter(about__isnull=False, about_persona__isnull=True)
    for row in waiting.order_by("pk"):
        row.about_persona_id, row.about_face_name = own.get(row.about_id, (None, ""))
        changed.append(row)
    entry_model.objects.bulk_update(changed, ["about_persona", "about_face_name"], batch_size=BATCH)


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0164_journal_about_face"),
    ]

    operations = [
        # Reversing drops the new columns in 0164, so there is nothing to undo here.
        migrations.RunPython(backfill_faces, migrations.RunPython.noop),
    ]
