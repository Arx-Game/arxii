"""Move gear conditions' raising capability rows onto item grants (#4445, ADR-4445).

Data only. Before #4445 a magical item gave a capability by putting a condition on its
wearer, and the condition raised the capability (``ConditionCapabilityEffect`` with a value
above zero). Now an item gives a capability through its ``ItemCapabilityGrant``, tied to
that condition (``while_condition``), and a gear condition may only lower one.

ADR-0237 disposition: restructure. Each raising row on a condition some item puts on its
wearer (an ``ItemWornCondition`` row) becomes one grant per such item, at the same
capability and value, tied to the condition; the row is then deleted. Lowering rows stay on
the condition. A raising row on a stage of a gear condition has no grant to move to (a grant
has no stage) and is left where it is, unchanged, so nothing is lost. The pre-merge check
against the production dump of 2026-12-10 found no ``ItemWornCondition`` rows at all, so in
production this moves nothing.

Reversing moves each magical grant's value back onto its condition, where the condition has
no row for that capability, and deletes the grant.
"""

# seed-data-ok: backfill of existing gear capability rows (ADR-0237 restructure), not seed content

from django.db import migrations


def move_onto_grants(apps, schema_editor):
    worn_model = apps.get_model("arxii", "ItemWornCondition")
    effect_model = apps.get_model("arxii", "ConditionCapabilityEffect")
    grant_model = apps.get_model("arxii", "ItemCapabilityGrant")
    worn = list(worn_model.objects.order_by("pk").values_list("item_instance_id", "condition_id"))
    if not worn:
        return
    effects = list(
        effect_model.objects.filter(
            condition_id__in={condition_id for _item, condition_id in worn}, value__gt=0
        ).order_by("pk")
    )
    if not effects:
        return
    by_condition: dict[int, list] = {}
    for effect in effects:
        by_condition.setdefault(effect.condition_id, []).append(effect)
    for item_id, condition_id in worn:
        for effect in by_condition.get(condition_id, []):
            grant_model.objects.get_or_create(
                item_instance_id=item_id,
                capability_id=effect.capability_id,
                while_condition_id=condition_id,
                defaults={"value": effect.value},
            )
    effect_model.objects.filter(pk__in=[effect.pk for effect in effects]).delete()


def move_back(apps, schema_editor):
    effect_model = apps.get_model("arxii", "ConditionCapabilityEffect")
    grant_model = apps.get_model("arxii", "ItemCapabilityGrant")
    grants = list(grant_model.objects.filter(while_condition__isnull=False).order_by("pk"))
    best: dict[tuple[int, int], int] = {}
    for grant in grants:
        key = (grant.while_condition_id, grant.capability_id)
        best[key] = max(best.get(key, 0), grant.value)
    for (condition_id, capability_id), value in best.items():
        # A row staff added since (a lowering one) keeps its value.
        effect_model.objects.get_or_create(
            condition_id=condition_id,
            stage_id=None,
            capability_id=capability_id,
            defaults={"value": value},
        )
    grant_model.objects.filter(pk__in=[grant.pk for grant in grants]).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0183_item_capability_grants"),
    ]

    operations = [
        migrations.RunPython(move_onto_grants, move_back),
    ]
