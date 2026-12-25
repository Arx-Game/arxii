"""Indexes for names typed in any capitals, words inside a name, and a place's poses (#5802)."""

from pathlib import Path

from django.db import migrations

_WORLD_DIR = Path(__file__).resolve().parent.parent


def _read_sql(subpackage: str, filename: str) -> str:
    return (_WORLD_DIR / subpackage / "sql" / filename).read_text()


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0228_tutorial_missions_follow_each_other"),
        ("account", "0001_initial"),
        ("accounts", "0001_initial"),
        ("objects", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(
            sql=_read_sql("scenes", "lookup_indexes_forward.sql"),
            reverse_sql=_read_sql("scenes", "lookup_indexes_reverse.sql"),
        ),
    ]
