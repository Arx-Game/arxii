"""Staff saves of character creation's headings and paragraphs (#5346).

``CGExplanation`` rows are the words a stage shows: a heading, the paragraph under it.
Staff edit them on the admin page or in place on the stage itself. Both go through
``save_cg_copy``, which keeps the text a save replaces and keeps a reworded heading's
help entry attached.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from world.character_creation.models import CGExplanation, CGExplanationVersion
from world.help.services import follow_heading_rename, heading_rename_conflict

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB

    from world.contributors.models import ContentContributor

#: A key with this ending is a heading; a heading finds its help entry by its words.
HEADING_SUFFIX = "_heading"


def is_heading_key(key: str) -> bool:
    return key.endswith(HEADING_SUFFIX)


def stored_text(key: str) -> str | None:
    """The saved text for ``key``, or None when no row exists yet."""
    return CGExplanation.objects.filter(key=key).values_list("text", flat=True).first()


def rename_conflict(key: str, text: str, *, previous_text: str = "") -> str | None:
    """Why saving ``text`` under ``key`` would strand a heading's help entry, or None.

    ``previous_text`` is the wording the page showed when no row exists yet (a stage's
    built-in heading), so the entry that answered to it can still be found.
    """
    if not is_heading_key(key):
        return None
    old = stored_text(key)
    return heading_rename_conflict(old if old is not None else previous_text, text)


def before_text_change(row: CGExplanation, old: str, new: str, account: AccountDB | None) -> None:
    """What every save of a CG copy row does before it writes the new words.

    For a heading, the help entry that answered to the old words is renamed to the new
    ones (raising ``ValidationError`` before anything is written when another entry
    already uses them). For a saved row, the text being replaced is kept as a version.
    The web editor and the admin page both call this, so neither can skip it.
    """
    if is_heading_key(row.key):
        follow_heading_rename(old, new)
    if row.pk and old and old != new:
        CGExplanationVersion.objects.create(explanation=row, text=old, saved_by=account)


@transaction.atomic
def save_cg_copy(
    key: str,
    text: str,
    *,
    account: AccountDB | None,
    contributor: ContentContributor | None,
    previous_text: str = "",
) -> CGExplanation:
    """Create or change one row of character creation copy.

    Keeps the text it replaces as a ``CGExplanationVersion``. For a heading, the help
    entry that answered to the old words is renamed to the new ones first, and a
    collision there raises ``ValidationError`` before anything is written.
    """
    row = CGExplanation.objects.filter(key=key).first()
    if row is None:
        row = CGExplanation(key=key)
        old = previous_text
    else:
        old = row.text
    before_text_change(row, old, text, account)
    row.text = text
    if contributor is not None:
        row.written_by = contributor
        row.written_on = timezone.now().date()
    row.save()
    return row


@transaction.atomic
def restore_cg_copy(
    version: CGExplanationVersion,
    *,
    account: AccountDB | None,
    contributor: ContentContributor | None,
) -> CGExplanation:
    """Put an earlier version back. The text it replaces is kept as a version too."""
    return save_cg_copy(
        version.explanation.key, version.text, account=account, contributor=contributor
    )
