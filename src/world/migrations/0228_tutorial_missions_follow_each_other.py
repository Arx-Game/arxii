"""Point three tutorial missions back at the mission before them (#5746).

The Loom, Sworn Together and The Long Dark each required having finished themselves, so nobody
could ever be offered one. Their rule holds the required mission's id as a plain number, and
the number stopped matching when the rows were loaded into production with new ids. This sets
each one to the mission before it in the tutorial, found by name, and only where the rule still
names the mission itself. A rule staff have changed is left alone. The reverse does nothing.
"""

from django.db import migrations

#: Each mission and the one it follows (``world.seeds.game_content.tutorial``).
FOLLOWS = {
    "The Loom": "A Simple Job",
    "Sworn Together": "The Loom",
    "The Long Dark": "Sworn Together",
}


def follow_the_mission_before(apps, schema_editor):
    MissionTemplate = apps.get_model("arxii", "MissionTemplate")
    ids = dict(
        MissionTemplate.objects.filter(name__in={*FOLLOWS, *FOLLOWS.values()}).values_list(
            "name", "pk"
        )
    )
    for name, before in FOLLOWS.items():
        if name not in ids or before not in ids:
            continue
        mission = MissionTemplate.objects.get(pk=ids[name])
        itself = {"leaf": "has_completed_mission", "params": {"template_id": mission.pk}}
        if mission.availability_rule == itself:
            itself["params"]["template_id"] = ids[before]
            mission.availability_rule = itself
            mission.save(update_fields=["availability_rule"])


class Migration(migrations.Migration):
    dependencies = [("arxii", "0227_placeholder_first_steps")]

    operations = [
        migrations.RunPython(follow_the_mission_before, migrations.RunPython.noop),
    ]
