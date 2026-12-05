"""What a tagged check pays beyond the roll itself (#5381 rulings 50 to 53, call 93).

A tagged check is a roll its player said is about a goal, a like or a hang-up
(``TaggedCheck``). The roll pays a reverie or costs a crashout when it settles
(``world.quirks.check_context``). The rewards here come later, and each is read by the
system that pays it:

- ``tagged_entry_awards``: a nominated interaction that carries a rolled tag pays its
  writer a second XP award for each entry, beside the nomination's own. The weekly
  nomination settlement (``world.progression.services.nomination_processing``) reads it.

Nothing here is shown to anyone but the roll's own player. A reader who nominates an
interaction learns nothing about its tag: these awards go to the writer alone, and nothing
is paid to, or changed for, the nominator.
"""

from __future__ import annotations

from collections.abc import Mapping

from django.db.models import Q

from world.progression.services.nomination_processing import stepped_xp
from world.quirks.constants import TAGGED_NOMINATION_DESCRIPTION, EntryKind
from world.quirks.models import QuirkConfig, TaggedCheck
from world.quirks.types import TaggedEntryAward


def _entries_of(tagged_check: TaggedCheck) -> list[tuple[str, int]]:
    """Each entry a tagged check is about, as its kind (an ``EntryKind``) and its id: the
    goal, the like or hang-up, or both."""
    entries: list[tuple[str, int]] = []
    if tagged_check.goal_id is not None:
        entries.append((EntryKind.GOAL, tagged_check.goal_id))
    if tagged_check.quirk_id is not None:
        entries.append((tagged_check.quirk.kind, tagged_check.quirk_id))
    return entries


def tagged_entry_awards(people_by_piece: Mapping[tuple[int, int], int]) -> list[TaggedEntryAward]:
    """The XP each entry earns from the week's nominated interactions (ruling 50, call 93).

    ``people_by_piece`` is the nomination settlement's own count: for each writer's sheet
    id and interaction id, how many players nominated that one interaction this week.

    The owner's ruling (call 93 as extended on 2026-12-05): a nomination of an interaction
    that carries a quirk counts as a vote for the interaction AND as a vote for the quirk,
    and the two are separate XP awards. So each entry a nominated interaction's roll was
    about earns its own award, on the curve nominations use
    (``stepped_xp(people, QuirkConfig.tagged_check_first_xp)``), counted from the players
    who nominated that one interaction. A roll about a goal and a like is two entries and
    two awards. No weekly limit applies.

    Only a tag with a rolled result earns: a tag on a pose that rolled nothing earns
    nothing (call 95), and neither does a record that only says a reverie was spent. An
    entry tagged twice on one interaction is paid once for it.
    """
    if not people_by_piece:
        return []
    first_xp = QuirkConfig.get_singleton().tagged_check_first_xp
    rows = (
        TaggedCheck.objects.filter(
            interaction_id__in={interaction_id for _sheet_id, interaction_id in people_by_piece},
            outcome__isnull=False,
        )
        .filter(Q(goal__isnull=False) | Q(quirk__isnull=False))
        .select_related("quirk")
        .order_by("pk")
    )
    awards: list[TaggedEntryAward] = []
    paid: set[tuple[int, bool, int]] = set()
    for row in rows:
        people = people_by_piece.get((row.character_id, row.interaction_id), 0)
        amount = stepped_xp(people, first_xp)
        if amount <= 0:
            continue
        for entry_kind, entry_id in _entries_of(row):
            # A goal and a quirk are numbered apart, so "is a goal" is part of the key.
            key = (row.interaction_id, entry_kind == EntryKind.GOAL, entry_id)
            if key in paid:
                continue
            paid.add(key)
            awards.append(
                TaggedEntryAward(
                    sheet_id=row.character_id,
                    entry_kind=entry_kind,
                    amount=amount,
                    description=TAGGED_NOMINATION_DESCRIPTION.format(
                        entry=EntryKind(entry_kind).label.lower()
                    ),
                )
            )
    return awards
