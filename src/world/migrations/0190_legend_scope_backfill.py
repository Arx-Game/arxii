"""Carry existing play and authored rows across the #4599 Legend rework.

Data only (the schema arrived in 0189): the old three-step reach (table, regional,
world) becomes the seven-step one, each stake takes the reach of its story (or Personal
for a personal-jeopardy stake), GM level caps get their widest-scope step, and every
deed records the value it was minted at so the double-value honor cap has something to
measure from.
"""

from django.db import migrations
from django.db.models import F, IntegerField, OuterRef, Subquery, Sum
from django.db.models.functions import Coalesce, Greatest

#: Widest scope each GM level may tell (placeholders; staff retune in the admin).
GM_LEVEL_SCOPES = {
    "starting": "local",
    "junior": "city",
    "gm": "regional",
    "experienced": "nation",
    "senior": "world",
}


def backfill(apps, schema_editor):
    Story = apps.get_model("arxii", "Story")
    CanonReview = apps.get_model("arxii", "CanonReview")
    Stake = apps.get_model("arxii", "Stake")
    GMLevelCap = apps.get_model("arxii", "GMLevelCap")
    LegendEntry = apps.get_model("arxii", "LegendEntry")
    LegendHonor = apps.get_model("arxii", "LegendHonor")
    LegendEvent = apps.get_model("arxii", "LegendEvent")

    # A table-scale story is now a Local one.
    Story.objects.filter(impact_tier="table").update(impact_tier="local")
    CanonReview.objects.filter(tier="table").update(tier="local")

    # A stake takes its story's reach (Local by default); jeopardy of the characters' own
    # lives is Personal.
    for tier in ("regional", "world"):
        Stake.objects.filter(beat__episode__chapter__story__impact_tier=tier).exclude(
            subject_kind="personal_jeopardy"
        ).update(scope=tier)
    Stake.objects.filter(subject_kind="personal_jeopardy").update(scope="personal")

    for level, scope in GM_LEVEL_SCOPES.items():
        GMLevelCap.objects.filter(level=level).update(max_impact_tier=scope)

    # The value a deed was minted at: what it holds now, less what honors added; a deed an
    # honor established takes its event's value.
    added = (
        LegendHonor.objects.filter(deed=OuterRef("pk"))
        .order_by()
        .values("deed")
        .annotate(total=Sum("value_added"))
        .values("total")
    )
    LegendEntry.objects.update(
        original_base_value=Greatest(
            F("base_value") - Coalesce(Subquery(added, output_field=IntegerField()), 0), 0
        )
    )
    # An honor-established deed whose event was deleted keeps what it holds as its original.
    LegendEntry.objects.filter(honors__established_deed=True, event__isnull=True).update(
        original_base_value=F("base_value")
    )
    event_value = LegendEvent.objects.filter(pk=OuterRef("event_id")).values("base_value")
    LegendEntry.objects.filter(
        honors__established_deed=True, event__isnull=False, event__base_value__gt=0
    ).update(original_base_value=Subquery(event_value))


class Migration(migrations.Migration):
    dependencies = [("arxii", "0189_legend_sizes_and_scope")]

    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
