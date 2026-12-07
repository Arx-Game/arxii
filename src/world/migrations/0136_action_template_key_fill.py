"""Each social action template is given the key of the coded action that uses it (#5381).

Step 2 of 2. 0125 added ``ActionTemplate.key``, null on every row. A coded action used
to find its template by the template's NAME, so renaming what a player reads broke the
lookup. From here a coded action finds its template by ``key``.

Each row named below is matched by its name without regard to case (authored names are
capitalised on production as staff typed them) and given its action's key. The names are
the ones the social action seeder has written until now; one of them, "Restore to Sense",
is the row a player is meant to read as "Calm" once staff rename it.

Data only. ``ActionTemplate`` is authored content: the migration writes one new column on
rows that already exist, changes no name, and creates nothing. A name that matches no
row is skipped (the action then has no template, exactly as before this migration). A
name that matches more than one row is skipped too, because the key is unique and two
rows cannot share it; such a row keeps being found by its exact name. A row that already
holds a key is left alone, so running this twice changes nothing, and an empty table is
untouched.

The column stays nullable after this: a template no coded action looks up (a technique's
template, a staff-written one, a seeded "<base>: <flavour>" variant) has no key, so there
is no third migration to tighten it.

The reverse clears the keys this wrote, so 0125 can be unapplied.
"""

from django.db import migrations

#: The coded action's registry key -> the name its template was seeded under.
KEY_BY_SEEDED_NAME = {
    "intimidate": "Intimidate",
    "blackmail": "Blackmail",
    "persuade": "Persuade",
    "boon": "Boon",
    "boon_con": "Con a Boon",
    "boon_charm": "Charm a Boon",
    "boon_menace": "Menace a Boon",
    "deceive": "Deceive",
    "flirt": "Flirt",
    "feed": "Feed",
    "drain": "Drain",
    "seduce": "Seduce",
    "restore_sense": "Restore to Sense",
    "perform": "Perform",
    "entrance": "Entrance",
}


def fill_keys(apps, schema_editor):
    ActionTemplate = apps.get_model("arxii", "ActionTemplate")
    taken = set(ActionTemplate.objects.filter(key__isnull=False).values_list("key", flat=True))
    changed = []
    for key, seeded_name in KEY_BY_SEEDED_NAME.items():
        if key in taken:
            continue
        matches = list(
            ActionTemplate.objects.filter(key__isnull=True, name__iexact=seeded_name)[:2]
        )
        if len(matches) != 1:
            continue
        matches[0].key = key
        changed.append(matches[0])
    if changed:
        ActionTemplate.objects.bulk_update(changed, ["key"])


def clear_keys(apps, schema_editor):
    ActionTemplate = apps.get_model("arxii", "ActionTemplate")
    keyed = list(ActionTemplate.objects.filter(key__in=list(KEY_BY_SEEDED_NAME)))
    for template in keyed:
        template.key = None
    if keyed:
        ActionTemplate.objects.bulk_update(keyed, ["key"])


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0135_action_template_key"),
    ]

    operations = [
        migrations.RunPython(fill_keys, clear_keys),
    ]
