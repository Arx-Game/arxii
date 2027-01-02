"""A name without its accents, as a function, and the indexes that find one (#6285)."""

from pathlib import Path

from django.db import migrations

_SQL_DIR = Path(__file__).resolve().parent.parent / "scenes" / "sql"


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0270_gate_cost_and_hub"),
        ("objects", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(
            sql=(_SQL_DIR / "plain_names_forward.sql").read_text(),
            reverse_sql=(_SQL_DIR / "plain_names_reverse.sql").read_text(),
        ),
    ]
