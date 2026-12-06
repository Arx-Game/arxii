"""What a viewer reads of the check context on an interaction (#5381 rulings 27 and 42).

One builder, ``check_context_payload``, decides it for the scene feed. The rules, each a
leak the spec's analysis names:

- **The tag** (which goal, like or struggle a roll or an interaction is about) is sent to
  its own player and to staff, and to nobody else, even when the entry itself is public.
- **"A reverie was spent"** is sent to the roller, to the scene's GM and to staff.
- **A very private interaction** keeps its record for the player alone: staff and the GM
  read nothing of it (call 89).
- **The room-wide live frame** has no viewer, and carries neither.

A viewer who may read nothing gets no payload at all, so that the presence of a payload
never says "this roll was tagged".
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db.models import Q

from world.quirks.constants import EntryKind
from world.quirks.types import CheckContextPayload, EntryTagPayload
from world.scenes.constants import InteractionVisibility

if TYPE_CHECKING:
    from collections.abc import Iterable

    from world.magic.services.pose_marks import PoseViewer
    from world.quirks.models import TaggedCheck
    from world.scenes.models import Interaction


def entry_tags(tagged_check: TaggedCheck) -> list[EntryTagPayload]:
    """The entries one tagged check is about, as its own player reads them: the goal by its
    title and the like or struggle by its name, as each reads now."""
    tags: list[EntryTagPayload] = []
    goal = tagged_check.goal
    if goal is not None:
        tags.append(EntryTagPayload(entry_kind=EntryKind.GOAL, id=goal.pk, name=goal.title))
    quirk = tagged_check.quirk
    if quirk is not None:
        tags.append(EntryTagPayload(entry_kind=quirk.kind, id=quirk.pk, name=quirk.name))
    return tags


def _is_scene_gm(interaction: Interaction, viewer: PoseViewer) -> bool:
    """Whether ``viewer`` is the GM of the scene the interaction belongs to (never an owner)."""
    return interaction.scene_id is not None and interaction.scene.is_gm(viewer.account)


def _own_sheet_ids(viewer: PoseViewer) -> frozenset[int]:
    """The sheets "mine" means for ``viewer``: the character the viewer is acting as, not
    every sheet the account plays, so in one character's tab the player reads nothing of
    another character's tags."""
    return frozenset({viewer.sheet.pk}) if viewer.sheet is not None else viewer.sheet_ids


def _read_rows(
    rows: Iterable[TaggedCheck],
    own_sheet_ids: frozenset[int],
    *,
    staff: bool,
    gm_or_staff: bool,
) -> tuple[list[EntryTagPayload], bool, int | None]:
    """The tags, the reverie flag and the viewer's own record id read off ``rows``."""
    tags: list[EntryTagPayload] = []
    reverie_spent = False
    own_record_id: int | None = None
    for row in rows:
        mine = row.character_id in own_sheet_ids
        if mine and own_record_id is None:
            own_record_id = row.pk
        if mine or staff:
            tags.extend(entry_tags(row))
        if row.reverie_spent and (mine or gm_or_staff):
            reverie_spent = True
    return tags, reverie_spent, own_record_id


def check_context_payload(
    interaction: Interaction, viewer: PoseViewer | None
) -> CheckContextPayload | None:
    """What ``viewer`` reads of the tagged checks recorded on ``interaction``, or None.

    ``viewer`` is who is reading the feed; None is the room-wide live frame, which carries
    nothing. The tags go to the record's own player and, unless the interaction is very
    private, to staff. That a reverie was spent goes to the roller and, unless the
    interaction is very private, to the scene's GM and staff. ``tagged_check_id`` is the
    record the player may annotate, so only that player is given it.
    """
    if viewer is None:
        return None
    rows = interaction.cached_tagged_checks
    if not rows:
        return None
    very_private = interaction.visibility == InteractionVisibility.VERY_PRIVATE
    staff = viewer.is_staff and not very_private
    gm_or_staff = staff or (not very_private and _is_scene_gm(interaction, viewer))
    tags, reverie_spent, own_record_id = _read_rows(
        rows, _own_sheet_ids(viewer), staff=staff, gm_or_staff=gm_or_staff
    )
    if not tags and not reverie_spent:
        return None
    return CheckContextPayload(
        tagged_check_id=own_record_id, tags=tags, reverie_spent=reverie_spent
    )


def records_staff_may_read() -> Q:
    """The filter for the tagged checks staff may read (call 89): every record but the
    ones that are their player's alone.

    A record on a very private interaction is the player's alone. A record that was
    linked to an interaction and has lost it (the writer deleted the pose) can no longer
    say whether it was very private, so it is treated as if it was. A record that never
    had an interaction has nothing to hide. Used by the record API and by the admin, so
    the two cannot disagree.
    """
    return Q(interaction_timestamp__isnull=True) | (
        Q(interaction__isnull=False)
        & ~Q(interaction__visibility=InteractionVisibility.VERY_PRIVATE)
    )


__all__ = ["check_context_payload", "entry_tags", "records_staff_may_read"]
