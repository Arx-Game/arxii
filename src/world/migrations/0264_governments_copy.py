"""Governments and claimants, step 2 of 3 (#6197): carry the rows across.

The five old ways a title passed become three plus settings each law already has. A
claim moves from the claimant's sheet to their place in the family tree. A claim with
no person behind it, which is a house's, is removed: the owner ruled on 2026-12-31 that
only people claim (production held no claims that day).
"""

from __future__ import annotations

from django.db import migrations

BLOOD = "blood"
PASSES = {
    "primogeniture_wedlock": BLOOD,
    "matrilineal_recognition": BLOOD,
    "female_line": BLOOD,
    "chosen_heir": "story",
    "tanistry_election": "vote",
}


def carry_over(apps, schema_editor):
    db = schema_editor.connection.alias
    law_rows = apps.get_model("arxii", "SuccessionLaw").objects.using(db)
    # Gender first: it reads the old way of passing.
    law_rows.filter(enatic_tiebreak=True, gender_tiebreak="").update(gender_tiebreak="female")
    law_rows.filter(derivation="female_line").update(gender_tiebreak="female_only")
    for old, new in PASSES.items():
        law_rows.filter(derivation=old).update(derivation=new)

    people = apps.get_model("arxii", "Kinsperson").objects.using(db)
    claims = apps.get_model("arxii", "TitleClaim").objects.using(db)
    for claim in claims.exclude(claimant=None):
        person = people.filter(sheet_id=claim.claimant_id).first()
        if person is not None:
            claims.filter(pk=claim.pk).update(claimant_kin_id=person.pk)
    claims.filter(claimant_kin=None).delete()

    # A pasted layout used to write its own line number as the charter's note, which the
    # public realm page would now show.
    charters = apps.get_model("arxii", "CharteredFief").objects.using(db)
    charters.filter(basis__startswith="By the layout, line ").update(basis="")


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0263_governments_expand"),
    ]

    operations = [
        migrations.RunPython(carry_over, migrations.RunPython.noop),
    ]
