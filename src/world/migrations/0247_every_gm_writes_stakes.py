from django.db import migrations


def let_every_level_write_stakes(apps, schema_editor):
    """Every GM may say what a win and a loss lead to, up to their level's risk and scope (#6146).

    Only the switch moves. Staff can turn it off again for a level.
    """
    GMLevelCap = apps.get_model("arxii", "GMLevelCap")
    GMLevelCap.objects.filter(allow_custom_stakes=False).update(allow_custom_stakes=True)


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0246_non_lethal_story"),
    ]

    operations = [
        migrations.RunPython(let_every_level_write_stakes, migrations.RunPython.noop),
    ]
