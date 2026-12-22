"""An offer line that holds a copy of its card's name has the copy blanked (#5650).

Data only. ``DistinctionOffer.name`` is the name a stage shows for a card when it words the
card differently; blank means the card's own name. Until #5650 ``DistinctionOffer.save``
copied the card's name into a blank ``name``, so every line held a name, and a card renamed
afterwards kept its old name in character creation. ``save`` no longer copies, and every
reader shows the card's current name for a blank line (``DistinctionOffer.shown_name``).

This blanks ``name`` on two kinds of line:

- A line whose name equals its card's name today. It shows the same words before and after,
  and follows a later rename.
- Every line in the personality grid. Those lines were all made by the Distinction list's
  "Offer in the personality grid" action, which types no name. The owner made them and,
  asked on 2026-12-22, had never seen the Distinction Builder box where a line's name is
  typed, so no name was typed on one afterwards. A name there that differs from the
  card's is an old copy left by a rename (the card Efficient, renamed Meticulous), and
  blanking it makes the line show the card's current name.

A line outside the personality grid whose name differs from its card's is left as it is: a
name staff typed and a copy taken before a rename look the same there.

``DistinctionOffer`` is authored content. Nothing is created or deleted; one column changes
on existing rows. On the dev copy of production's dump of 2026-12-07 all 69 lines, every
one under Backgrounds, held their card's name.

The reverse copies the card's name back into each blank line, which is what the release
before this one needs to title a card. It does not bring back an old copy on a personality
line: that line gets the card's current name. A card's name is up to 100 characters and
a line's 80, so a longer name is left blank, as the old ``save`` could not have stored it.
"""

from django.db import migrations
from django.db.models import F, Q

LINE_NAME_MAX = 80
PERSONALITY = "personality"


def blank_copied_names(apps, schema_editor):
    DistinctionOffer = apps.get_model("arxii", "DistinctionOffer")
    DistinctionOffer.objects.filter(Q(name=F("distinction__name")) | Q(chapter=PERSONALITY)).update(
        name=""
    )


def copy_names_back(apps, schema_editor):
    DistinctionOffer = apps.get_model("arxii", "DistinctionOffer")
    blank = DistinctionOffer.objects.filter(name="").select_related("distinction")
    for offer in blank.iterator():
        card_name = offer.distinction.name
        if len(card_name) <= LINE_NAME_MAX:
            offer.name = card_name
            offer.save(update_fields=["name"])


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0218_beginnings_allowed_base_species_and_more"),
    ]

    operations = [
        migrations.RunPython(blank_copied_names, copy_names_back),
    ]
