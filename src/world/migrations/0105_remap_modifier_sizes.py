"""Remap stored ModifierSize values onto the finer size ladder (#5424).

Data only. The ladder's value is now the nominal percent of a level, so the five old sizes
keep their meaning under new numbers: Minor 1 -> 12, Moderate 2 -> 25, Large 3 -> 50,
Exceptional 4 -> 75 (now Major) and Paramount 5 -> 100 (now Full). Every column that holds a
size is rewritten with one UPDATE per old value, so a row reads the same size word as before and
a size's fraction row (``ModifierSizeFraction``) keeps the number it had.

Nothing in production holds a new-ladder value when this runs, because the ladder ships in the
same release, so no row is moved twice. The sources (1-5) and targets (12, 25, 50, 75, 100) of a
single run do not overlap, so no unique constraint is crossed mid-update. This is not idempotent:
the new ladder has a Trace (1) and a Tiny (3), so a hand re-run after those exist would move them.
The reverse maps the five anchors back and refuses when a row holds any other size, because those
sizes have no old value.
"""

from django.db import migrations

# (model name, column) for every column that stores a ModifierSize value.
_SIZE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("ModifierSizeFraction", "size"),
    ("ModifierValue", "size"),
    ("ConditionInstance", "modifier_size"),
    ("ItemCheckModifier", "modifier_size"),
    ("DistinctionEffect", "modifier_size"),
    ("DistinctionEffectRankSize", "size"),
    ("ConsequenceOutcomeModifier", "size"),
    ("SceneCheckModifier", "modifier_size"),
    ("Technique", "strike_to_hit_size"),
    ("TechniqueAppliedCondition", "modifier_size"),
)

_OLD_TO_NEW: dict[int, int] = {1: 12, 2: 25, 3: 50, 4: 75, 5: 100}
_NEW_TO_OLD: dict[int, int] = {new: old for old, new in _OLD_TO_NEW.items()}


def _remap(apps, mapping: dict[int, int]) -> None:
    for model_name, column in _SIZE_COLUMNS:
        model = apps.get_model("arxii", model_name)
        for source, target in mapping.items():
            model.objects.filter(**{column: source}).update(**{column: target})


def remap_sizes_forward(apps, schema_editor) -> None:
    _remap(apps, _OLD_TO_NEW)


def remap_sizes_backward(apps, schema_editor) -> None:
    for model_name, column in _SIZE_COLUMNS:
        model = apps.get_model("arxii", model_name)
        stranded = (
            model.objects.filter(**{f"{column}__isnull": False})
            .exclude(**{f"{column}__in": list(_NEW_TO_OLD)})
            .exists()
        )
        if stranded:
            msg = (
                f"{model_name}.{column} holds a size finer than the five old sizes, "
                "which has no old value. Move those rows to Minor, Moderate, Large, "
                "Major or Full before reversing."
            )
            raise RuntimeError(msg)
    _remap(apps, _NEW_TO_OLD)


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0104_level_ladder_schema"),
    ]

    operations = [
        migrations.RunPython(remap_sizes_forward, remap_sizes_backward),
    ]
