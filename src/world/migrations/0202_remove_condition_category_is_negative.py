from django.db import migrations


class Migration(migrations.Migration):
    """Schema only: the category's helpful-or-harmful tick goes (#5568).

    Data disposition (ADR-0237): restructure. 0201 copied the value to every condition
    of the category before this runs.
    """

    dependencies = [
        ("arxii", "0201_condition_is_negative_from_category"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="conditioncategory",
            name="is_negative",
        ),
    ]
