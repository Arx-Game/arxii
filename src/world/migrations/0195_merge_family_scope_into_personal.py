from django.db import migrations


def family_to_personal(apps, schema_editor):
    """Move every stored ``family`` scope to ``personal`` and drop the Family size row."""
    for model_name, field in (
        ("Story", "scope"),
        ("Stake", "scope"),
        ("MissionTemplate", "scope"),
        ("GMLevelCap", "max_impact_tier"),
        ("CanonReview", "tier"),
    ):
        apps.get_model("arxii", model_name).objects.filter(**{field: "family"}).update(
            **{field: "personal"}
        )
    apps.get_model("arxii", "LegendSize").objects.filter(key="scope_family").delete()


class Migration(migrations.Migration):
    """Data only: Family merged into Personal (ADR-4599-B). Nothing to undo on reverse."""

    dependencies = [
        ("arxii", "0194_rename_story_owner_and_scope"),
    ]

    operations = [
        migrations.RunPython(family_to_personal, migrations.RunPython.noop),
    ]
