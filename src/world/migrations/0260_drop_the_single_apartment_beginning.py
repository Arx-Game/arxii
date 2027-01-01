from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0259_copy_each_apartment_sites_beginning"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="apartmentsite",
            name="only_beginning",
        ),
    ]
