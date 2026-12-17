from django.db import migrations, models


class Migration(migrations.Migration):
    """Schema only: the condition gets its own helpful-or-harmful tick (#5568).

    Every existing row starts harmful, the column's default. 0201 then copies each
    condition's value from its category, and 0202 removes the category's column.
    """

    dependencies = [
        ("arxii", "0199_remove_condition_flags"),
    ]

    operations = [
        migrations.AddField(
            model_name="conditiontemplate",
            name="is_negative",
            field=models.BooleanField(
                db_default=True,
                default=True,
                help_text="Is this condition harmful to its bearer?",
            ),
        ),
    ]
