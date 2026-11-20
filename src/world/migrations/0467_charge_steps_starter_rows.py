"""Write the starter resonance charge steps (#3771). Data-only.

ADR-0237 disposition: none at risk. The table was created empty by 0465 and nothing is
dropped or rewritten. The four starter rows are written only when the table holds no row at
all, so staff rows are never overwritten and a second run adds nothing. The numbers are
copied here, never imported: a migration is frozen. They are placeholders for staff to
rename and retune in admin.

# seed-data-ok: the starter charge steps are the tuning rows a matched-resonance power line
# and the lingering tick cannot read without, written only into an empty table.
"""

from django.db import migrations

#: ``(rank, name, starts_at, match_power, dwell_corruption)``, copied from the starter steps.
STARTER_RESONANCE_CHARGE_STEPS = (
    (1, "Faint", 1, 1, 1),
    (2, "Marked", 25, 2, 2),
    (3, "Heavy", 60, 3, 3),
    (4, "Overwhelming", 100, 4, 4),
)


def write_starter_steps(apps, schema_editor) -> None:
    """Insert the starter steps into an empty table."""
    ResonanceChargeStep = apps.get_model("arxii", "ResonanceChargeStep")
    if ResonanceChargeStep.objects.exists():
        return
    for rank, name, starts_at, match_power, dwell_corruption in STARTER_RESONANCE_CHARGE_STEPS:
        ResonanceChargeStep.objects.create(
            rank=rank,
            name=name,
            starts_at=starts_at,
            match_power=match_power,
            dwell_corruption=dwell_corruption,
        )


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0466_primumsighting_one_kind"),
    ]

    operations = [
        migrations.RunPython(write_starter_steps, migrations.RunPython.noop),
    ]
