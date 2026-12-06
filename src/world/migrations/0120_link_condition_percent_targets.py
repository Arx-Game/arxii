"""Link each condition percent target to the condition it was named after (#5381).

Until now a target in one of the three condition percent categories found its condition
by sharing its name, case-insensitively. 0109 added ``ModifierTarget.target_condition``;
this fills it for the targets that already exist, so the readers can drop the name match.

Data only (ADR-0237: restructure, the link carries what the name used to say). It writes
one column on rows that already exist and creates nothing. Idempotent: only a target with
no link is touched. A target is left unlinked, for staff to link in the admin, when no
condition has its name, when two conditions share that name apart from case, or when
another target in the same category already holds that condition (the unique constraint
0109 added). The Required content page lists every unlinked target.

The reverse does nothing: the names it read are untouched, and 0109's reverse drops the
column.
"""

from django.db import migrations

CONDITION_PERCENT_CATEGORY_NAMES = (
    "condition_control_percent",
    "condition_intensity_percent",
    "condition_penalty_percent",
)


def link_targets_to_conditions(apps, schema_editor):
    ModifierTarget = apps.get_model("arxii", "ModifierTarget")
    ConditionTemplate = apps.get_model("arxii", "ConditionTemplate")

    condition_by_name: dict[str, int] = {}
    shared_names: set[str] = set()
    for condition_id, name in ConditionTemplate.objects.values_list("pk", "name"):
        key = name.lower()
        if key in condition_by_name:
            shared_names.add(key)
        condition_by_name[key] = condition_id

    targets = ModifierTarget.objects.filter(
        category__name__in=CONDITION_PERCENT_CATEGORY_NAMES
    ).order_by("pk")
    taken = {
        (category_id, condition_id)
        for category_id, condition_id in targets.filter(target_condition__isnull=False).values_list(
            "category_id", "target_condition_id"
        )
    }
    for target in list(targets.filter(target_condition__isnull=True)):
        key = target.name.lower()
        condition_id = condition_by_name.get(key)
        if condition_id is None or key in shared_names:
            continue
        if (target.category_id, condition_id) in taken:
            continue
        target.target_condition_id = condition_id
        # One column of one row: nothing else on the target is rewritten.
        target.save(update_fields=["target_condition"])
        taken.add((target.category_id, condition_id))


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0119_modifier_target_condition"),
    ]

    operations = [
        migrations.RunPython(link_targets_to_conditions, migrations.RunPython.noop),
    ]
