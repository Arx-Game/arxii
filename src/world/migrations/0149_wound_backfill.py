"""Fill the new wound columns from the rows that already exist (#5436). Data only.

Before this migration every wound was one ``WoundDetails`` row tied one-to-one to the
condition instance the wound check applied, so each existing row is a major wound and its
character is the condition instance's target. ``CharacterSheet`` shares ``ObjectDB``'s primary
key, so ``character_sheet_id`` is the instance's ``target_id``. Each treatment attempt that
aimed at a wound condition instance now also names that instance's wound.

A wound row whose instance target has no character sheet cannot be given a character, and a
wound with no character is meaningless, so it is deleted. Wounds are alpha play state
(ADR-0237), and a wound is only ever stamped from a character sheet, so no such row is
expected.
"""

from django.db import migrations
from django.db.models import Exists, OuterRef, Subquery


def fill_wound_columns(apps, schema_editor):
    Wound = apps.get_model("arxii", "Wound")
    ConditionInstance = apps.get_model("arxii", "ConditionInstance")
    CharacterSheet = apps.get_model("arxii", "CharacterSheet")
    TreatmentAttempt = apps.get_model("arxii", "TreatmentAttempt")

    owner = ConditionInstance.objects.filter(pk=OuterRef("condition_instance_id"))
    sheet_exists = CharacterSheet.objects.filter(pk=OuterRef("target_id"))
    sheeted_owner = owner.filter(Exists(sheet_exists))
    Wound.objects.filter(character_sheet__isnull=True).update(
        character_sheet_id=Subquery(sheeted_owner.values("target_id")[:1]),
    )
    Wound.objects.filter(character_sheet__isnull=True).delete()

    wound_of_instance = Wound.objects.filter(
        condition_instance_id=OuterRef("target_condition_instance_id")
    )
    TreatmentAttempt.objects.filter(
        target_wound__isnull=True, target_condition_instance__isnull=False
    ).update(target_wound_id=Subquery(wound_of_instance.values("pk")[:1]))


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0148_wound_expand"),
    ]

    operations = [
        migrations.RunPython(fill_wound_columns, migrations.RunPython.noop),
    ]
