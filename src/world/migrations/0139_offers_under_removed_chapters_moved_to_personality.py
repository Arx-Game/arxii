"""Offer lines under the removed Identity and Actor's Sheet chapters move to the personality
grid (#5381).

Step 2 of 2 of the data this branch needs. 0117 replaced the ``identity`` and
``actors_sheet`` chapters with ``personality`` and the code no longer knows either
value; a line still stored under one of them is skipped by the offer readers (logged
once), so its card would silently stop being offered. This moves each such line to
``personality``, the chapter that replaced it, where the card keeps its place in the
draft's cards.

A personality line is a choice, so ``arrives_as`` becomes ``choice`` for each line moved.
A card has at most one personality line (``distinctionoffer_one_personality_line``), so a
line is moved only when its card has none yet, and of several lines for one card (an
Actor's Sheet card could hang off each of three questions) the oldest is the one moved.
A line left under its old chapter is unchanged, and still skipped by the readers.

Data only. ``DistinctionOffer`` is authored content, so this deletes nothing and creates
nothing: it changes two columns on existing rows. On production's dump of 2026-12-06 all
69 lines are under ``backgrounds`` and none is under either old chapter, so the migration
is expected to touch none; on an empty table it does nothing.

The reverse does nothing: the old chapters no longer exist in the code.
"""

from django.db import migrations

REMOVED_CHAPTERS = ("identity", "actors_sheet")
PERSONALITY = "personality"
CHOICE = "choice"


def move_to_personality(apps, schema_editor):
    DistinctionOffer = apps.get_model("arxii", "DistinctionOffer")
    placed = set(
        DistinctionOffer.objects.filter(chapter=PERSONALITY).values_list(
            "distinction_id", flat=True
        )
    )
    stale = DistinctionOffer.objects.filter(chapter__in=REMOVED_CHAPTERS).order_by("pk")
    for offer in stale:
        if offer.distinction_id in placed:
            continue
        offer.chapter = PERSONALITY
        offer.arrives_as = CHOICE
        offer.save(update_fields=["chapter", "arrives_as"])
        placed.add(offer.distinction_id)


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0138_active_goals_below_the_minimum_made_inactive"),
    ]

    operations = [
        migrations.RunPython(move_to_personality, migrations.RunPython.noop),
    ]
