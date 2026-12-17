from django.db import migrations
from django.db.models import Exists, OuterRef


def copy_from_category(apps, schema_editor):
    """Give each condition the value its category holds (#5568).

    0200 left every condition harmful, so only the conditions of a helpful category
    need writing.
    """
    templates = apps.get_model("arxii", "ConditionTemplate").objects
    templates.filter(category__is_negative=False).update(is_negative=False)


def copy_back_to_category(apps, schema_editor):
    """On reverse, a category is helpful when it holds conditions and none is harmful.

    The reverse of 0202 has just restored the category's column as harmful on every row.
    A category with no condition stays harmful, whatever it held before.
    """
    categories = apps.get_model("arxii", "ConditionCategory").objects
    templates = apps.get_model("arxii", "ConditionTemplate").objects
    in_category = templates.filter(category_id=OuterRef("pk"))
    categories.filter(Exists(in_category)).exclude(
        Exists(in_category.filter(is_negative=True))
    ).update(is_negative=False)


class Migration(migrations.Migration):
    """Data only: runs between 0200 adding the condition's tick and 0202 removing the
    category's."""

    dependencies = [
        ("arxii", "0200_condition_template_is_negative"),
    ]

    operations = [
        migrations.RunPython(copy_from_category, copy_back_to_category),
    ]
