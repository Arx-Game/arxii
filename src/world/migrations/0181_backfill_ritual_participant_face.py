"""Put open ritual invitations on the face each participant shows now (#5403).

Data only. An open session is listed under the face worn at the time of reading, so the face
worn when this runs is what every participant already reads; the primary face would name a
character who is masked at deploy. A session lasts at most a day.
"""

from django.db import migrations

BATCH = 500


def backfill_faces(apps, schema_editor):
    persona_model = apps.get_model("arxii", "Persona")
    sheet_model = apps.get_model("arxii", "CharacterSheet")
    participant_model = apps.get_model("arxii", "RitualSessionParticipant")
    waiting = list(participant_model.objects.filter(persona__isnull=True).order_by("pk"))
    if not waiting:
        return
    sheet_ids = {row.character_sheet_id for row in waiting}
    faces = dict(
        persona_model.objects.filter(
            persona_type="primary", character_sheet_id__in=sheet_ids
        ).values_list("character_sheet_id", "pk")
    )
    faces.update(
        sheet_model.objects.filter(pk__in=sheet_ids, active_persona__isnull=False).values_list(
            "pk", "active_persona_id"
        )
    )
    names = dict(persona_model.objects.filter(pk__in=faces.values()).values_list("pk", "name"))
    for row in waiting:
        face_id = faces.get(row.character_sheet_id)
        row.persona_id = face_id
        row.face_name = names.get(face_id, "")
    participant_model.objects.bulk_update(waiting, ["persona", "face_name"], batch_size=BATCH)


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0180_ritual_participant_face"),
    ]

    operations = [
        # Reversing drops the new columns in 0180, so there is nothing to undo here.
        migrations.RunPython(backfill_faces, migrations.RunPython.noop),
    ]
