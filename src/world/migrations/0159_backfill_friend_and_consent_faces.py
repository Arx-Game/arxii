"""Put every existing friend and consent list row on the character's own face (#5403).

Data only. Each row named a character; it now also names that character's PRIMARY persona,
and keeps that face's name. A web pick from the public roster named exactly that face; a row
typed against a mask can no longer be told apart and takes the primary face too.
"""

from django.db import migrations

BATCH = 500

#: (model, the tenure column the row names, the face column, the face name column)
ROWS = (
    ("Friendship", "friend_tenure", "friend_persona", "friend_face_name"),
    ("SocialConsentWhitelist", "allowed_tenure", "allowed_persona", "allowed_face_name"),
    ("SocialConsentBlacklist", "blocked_tenure", "blocked_persona", "blocked_face_name"),
)


def backfill_faces(apps, schema_editor):
    persona_model = apps.get_model("arxii", "Persona")
    tenure_model = apps.get_model("arxii", "RosterTenure")
    own = {
        sheet_id: (pk, name)
        for sheet_id, pk, name in persona_model.objects.filter(persona_type="primary").values_list(
            "character_sheet_id", "pk", "name"
        )
    }
    sheet_of = dict(tenure_model.objects.values_list("pk", "roster_entry__character_sheet_id"))
    for model_name, tenure_field, face_field, name_field in ROWS:
        model = apps.get_model("arxii", model_name)
        changed = []
        for row in model.objects.filter(**{f"{face_field}__isnull": True}).order_by("pk"):
            sheet_id = sheet_of.get(getattr(row, f"{tenure_field}_id"))
            face_id, name = own.get(sheet_id, (None, ""))
            setattr(row, f"{face_field}_id", face_id)
            setattr(row, name_field, name)
            changed.append(row)
        model.objects.bulk_update(changed, [face_field, name_field], batch_size=BATCH)


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0158_friend_and_consent_faces"),
    ]

    operations = [
        # Reversing drops the new columns in 0158, so there is nothing to undo here.
        migrations.RunPython(backfill_faces, migrations.RunPython.noop),
    ]
