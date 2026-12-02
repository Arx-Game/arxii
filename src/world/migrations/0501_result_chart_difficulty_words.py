"""Give result charts that still carry the seed's placeholder name their difficulty word (#5373).

Data-only. A chart is renamed only while its name is still the exact placeholder the old
seed wrote; a chart staff renamed is left alone, and chart -8 already reads "Impossible".
The names are copied here, never imported: a migration is frozen. Nothing is dropped.
"""

from django.db import migrations

#: ``(rank_difference, old placeholder name, new difficulty word)``. The old names are what
#: the former seed wrote: ``f"Difficulty {rank_difference:+d}"``, so zero reads "Difficulty +0",
#: and "Failure -7" for the seventh chart below zero.
CHART_DIFFICULTY_WORDS = (
    (6, "Difficulty +6", "Trivial"),
    (5, "Difficulty +5", "Trivial"),
    (4, "Difficulty +4", "Easy"),
    (3, "Difficulty +3", "Easy"),
    (2, "Difficulty +2", "Normal"),
    (1, "Difficulty +1", "Normal"),
    (0, "Difficulty +0", "Hard"),
    (-1, "Difficulty -1", "Hard"),
    (-2, "Difficulty -2", "Daunting"),
    (-3, "Difficulty -3", "Daunting"),
    (-4, "Difficulty -4", "Daunting"),
    (-5, "Difficulty -5", "Harrowing"),
    (-6, "Difficulty -6", "Harrowing"),
    (-7, "Failure -7", "Impossible"),
)


def forwards(apps, schema_editor) -> None:
    """Rename each chart that still has its placeholder name."""
    ResultChart = apps.get_model("arxii", "ResultChart")
    for rank_difference, old_name, new_name in CHART_DIFFICULTY_WORDS:
        ResultChart.objects.filter(rank_difference=rank_difference, name=old_name).update(
            name=new_name
        )


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0500_condition_discovery_and_roll_record_fields"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
