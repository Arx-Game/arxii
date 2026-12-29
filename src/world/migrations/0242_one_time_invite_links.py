from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0241_blank_level_health_rows"),
    ]

    operations = [
        migrations.AlterField(
            model_name="accountinvite",
            name="email",
            field=models.EmailField(
                blank=True,
                db_index=True,
                default="",
                help_text="The only address that may use it. Blank: the first person to use the link.",
                max_length=254,
            ),
        ),
    ]
