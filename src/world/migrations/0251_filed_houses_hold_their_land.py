from django.db import migrations
from django.db.models import OuterRef, Subquery


def carry_filed_lands(apps, schema_editor):
    """A house already sent to staff holds its land under the new rule (#6162).

    The hold reads the land off the draft, and the migration before this one added that
    column empty. A house filed before this deploy has its land only on its claim, so the
    claim's land is copied onto its draft. A refused claim holds nothing and is left alone.
    """
    CharacterDraft = apps.get_model("arxii", "CharacterDraft")
    HouseClaim = apps.get_model("arxii", "HouseClaim")
    filed = HouseClaim.objects.filter(status__in=("pending", "approved"))
    CharacterDraft.objects.filter(
        claimed_title__isnull=True, pk__in=filed.values("draft_id")
    ).update(
        claimed_title_id=Subquery(filed.filter(draft_id=OuterRef("pk")).values("title_id")[:1])
    )


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0250_character_creation_holds_a_pick"),
    ]

    operations = [
        migrations.RunPython(carry_filed_lands, migrations.RunPython.noop),
    ]
