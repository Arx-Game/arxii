"""Put both sides of every existing trade on their character's own face (#5403).

Data only. Each side named a character; it now also names that character's PRIMARY persona
and keeps its name. Which face a past side traded as was not recorded.
"""

from django.db import migrations

BATCH = 500
FIELDS = (
    "initiator_persona",
    "initiator_face_name",
    "counterparty_persona",
    "counterparty_face_name",
)


def backfill_faces(apps, schema_editor):
    persona_model = apps.get_model("arxii", "Persona")
    session_model = apps.get_model("arxii", "TradeSession")
    own = {
        sheet_id: (pk, name)
        for sheet_id, pk, name in persona_model.objects.filter(persona_type="primary").values_list(
            "character_sheet_id", "pk", "name"
        )
    }
    waiting = list(session_model.objects.filter(initiator_face_name="").order_by("pk"))
    for row in waiting:
        row.initiator_persona_id, row.initiator_face_name = own.get(
            row.initiator_sheet_id, (None, "")
        )
        row.counterparty_persona_id, row.counterparty_face_name = own.get(
            row.counterparty_sheet_id, (None, "")
        )
    session_model.objects.bulk_update(waiting, FIELDS, batch_size=BATCH)


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0165_trade_faces"),
    ]

    operations = [
        # Reversing drops the new columns in 0165, so there is nothing to undo here.
        migrations.RunPython(backfill_faces, migrations.RunPython.noop),
    ]
