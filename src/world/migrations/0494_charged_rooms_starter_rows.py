"""Write the starter resonance charge steps (#3771). Data-only.

ADR-0237 disposition: none at risk. The table is created empty by 0492 and nothing is
dropped or rewritten. The four starter rows are written only when the table holds no row at
all, so staff rows are never overwritten and a second run adds nothing. Each row gets a
rank, a name and a starting charge; every effect column is left blank or zero, which means
off. The values are copied here, never imported: a migration is frozen. They are
placeholders for staff to rename and retune in admin.

# seed-data-ok: the starter charge steps are the tuning rows a room's charge cannot read as a
# band without, written only into an empty table.
"""

from django.db import migrations

#: ``(rank, name, starts_at)``, copied from the starter steps.
STARTER_RESONANCE_CHARGE_STEPS = (
    (1, "<Charge Step 1>", 1),
    (2, "<Charge Step 2>", 25),
    (3, "<Charge Step 3>", 60),
    (4, "<Charge Step 4>", 100),
)


def write_starter_steps(apps, schema_editor) -> None:
    """Insert the starter steps into an empty table."""
    ResonanceChargeStep = apps.get_model("arxii", "ResonanceChargeStep")
    if ResonanceChargeStep.objects.exists():
        return
    for rank, name, starts_at in STARTER_RESONANCE_CHARGE_STEPS:
        ResonanceChargeStep.objects.create(rank=rank, name=name, starts_at=starts_at)


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0493_primumsighting_one_kind"),
    ]

    operations = [
        migrations.RunPython(write_starter_steps, migrations.RunPython.noop),
    ]
