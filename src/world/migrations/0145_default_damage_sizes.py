"""Give every damage row that had a budget a default damage size (#5424, ADR-5424-B).

Data only. The next migration drops the damage budget (``base_damage``,
``damage_intensity_multiplier``, ``damage_per_extra_sl``) from the six damage profile tables.
The reader now deals damage from the row's ``damage_size`` alone, so a row with a budget and no
size would deal no damage once the budget is gone. Production held about 67 technique damage
rows in that state. This migration sets ``damage_size`` to Large (50, ``ModifierSize.LARGE``)
on each row where the size is empty and any budget column is above zero. Every row gets the
same size: the differences between the old budgets (the last dump checked held four distinct
tunings) are not carried over, so staff retune each size afterward. A row that already has a
size is untouched, and so is a row with no budget.

The literal 50 is copied from ``ModifierSize.LARGE`` so the migration does not change when the
enum does. Not reversible: the reverse does nothing, because a size this wrote cannot be told
apart from one staff set.
"""

from django.db import migrations
from django.db.models import Q

_LARGE = 50

_PROFILE_MODELS = (
    "TechniqueDamageProfile",
    "TechniqueDraftDamageProfile",
    "TechniqueVariantDamageProfile",
    "ThreadPerkDamageProfile",
    "MiracleDamageProfile",
    "VowAddedEffectDamageProfile",
)


def default_damage_sizes(apps, schema_editor):
    has_budget = (
        Q(base_damage__gt=0) | Q(damage_intensity_multiplier__gt=0) | Q(damage_per_extra_sl__gt=0)
    )
    # The migration check report prints what a data migration prints (#5125).
    print()
    for model_name in _PROFILE_MODELS:
        model = apps.get_model("arxii", model_name)
        sized = (
            model.objects.filter(damage_size__isnull=True)
            .filter(has_budget)
            .update(damage_size=_LARGE)
        )
        unsized = model.objects.filter(damage_size__isnull=True)
        left_with_budget = unsized.filter(has_budget).count()
        total = model.objects.count()
        no_size = unsized.count()
        print(
            f"    {model_name}: {total} rows, {sized} set to Large, "
            f"{total - no_size - sized} already sized, "
            f"{no_size - left_with_budget} with no size and no budget, "
            f"{left_with_budget} with a budget and no size"
        )


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0144_add_damage_size_columns"),
    ]

    operations = [
        migrations.RunPython(default_damage_sizes, migrations.RunPython.noop),
    ]
