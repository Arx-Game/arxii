from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0259_item_template_can_adorn"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="apartmentsite",
            name="apartment_site_one_source",
        ),
        migrations.RenameField(
            model_name="apartmentsite",
            old_name="beginnings",
            new_name="only_beginning",
        ),
        migrations.AddField(
            model_name="apartmentsite",
            name="beginnings",
            field=models.ManyToManyField(
                blank=True,
                help_text="A new character of any of these Beginnings gets a bedroom here.",
                related_name="apartment_sites",
                to="arxii.beginnings",
            ),
        ),
    ]
