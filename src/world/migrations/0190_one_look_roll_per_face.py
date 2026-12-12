"""Keep one look roll per face per scene or day (#5423).

A look and an identify each kept their own roll (``LookResult.kind``) before #5423 merged
identify into the look's one roll. Where a viewer holds both rows for one face, the look's row
is kept and the other deleted; ``0191`` then drops ``kind`` and makes the face unique without
it. LookResult is alpha play state (ADR-0237): a deleted roll is rolled again on the next look.
"""

from django.db import migrations


def keep_one_roll(apps, schema_editor):
    LookResult = apps.get_model("arxii", "LookResult")
    seen = set()
    doomed = []
    rows = LookResult.objects.order_by("-kind", "pk").values_list(
        "pk", "viewer_id", "persona_id", "disguise_form_id", "scene_id", "day"
    )
    # "look" sorts after "identify", so descending puts each face's look row first.
    for pk, *face in rows:
        key = tuple(face)
        if key in seen:
            doomed.append(pk)
        else:
            seen.add(key)
    LookResult.objects.filter(pk__in=doomed).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0189_study_findings"),
    ]

    operations = [
        migrations.RunPython(keep_one_roll, migrations.RunPython.noop),
    ]
