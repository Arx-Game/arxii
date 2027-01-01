"""Forget the showcases that players had switched off (#6160).

The next migration drops the switch, and a row then means "show this piece". A row that was
switched off has to go first, or its piece would be on show again.
"""

from django.db import migrations


def forget_hidden_showcases(apps, schema_editor):
    apps.get_model("arxii", "ShowcaseState").objects.filter(is_active=False).delete()


class Migration(migrations.Migration):
    dependencies = [("arxii", "0255_item_materials")]

    operations = [migrations.RunPython(forget_hidden_showcases, migrations.RunPython.noop)]
