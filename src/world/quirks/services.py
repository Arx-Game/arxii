"""Service functions for personality quirks (#5381).

A player adds and changes likes and hang-ups in play with no restriction (ruling 14).
Who can see one is written through ``world.secrets.entry_visibility``, the rule a goal
shares.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from django.db import transaction

from world.quirks.constants import QUIRK_NAME_MAX_LENGTH, QuirkKind, QuirkStatus
from world.quirks.models import Quirk
from world.quirks.types import QuirkError
from world.secrets.entry_visibility import (
    PRIVATE_CHOICE,
    EntryVisibilityError,
    VisibilityChoice,
    VisibleEntry,
    clean_visibility_choice,
    has_visibility_keys,
    retire_entry_secret,
    set_entry_visibility,
    sync_rumor_secret,
)

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet


def entry_has_record(entry: VisibleEntry) -> bool:
    """Whether a like, a hang-up or a goal has activity on it (#5381 ruling 15, call 90).

    An entry with a record is never deleted: it can be made inactive or hidden, so a
    later player of the character can take it up again. A goal's record today is its
    written progress and its draws on a check. A quirk has no record yet: the record of
    checks tagged with an entry arrives with the check context (step 3 of #5381), which
    adds its own test here and nothing else.
    """
    from world.goals.models import CharacterGoal, GoalApplication, GoalJournal  # noqa: PLC0415

    if isinstance(entry, CharacterGoal):
        return (
            GoalJournal.objects.filter(goal=entry).exists()
            or GoalApplication.objects.filter(goal=entry).exists()
        )
    return False


def clean_quirk_name(name: object) -> str:
    """A quirk's name, trimmed. Shared by play and by a draft's save.

    Raises:
        QuirkError: no name, or one longer than the limit.
    """
    cleaned = name.strip() if isinstance(name, str) else ""
    if not cleaned:
        raise QuirkError.name_required()
    if len(cleaned) > QUIRK_NAME_MAX_LENGTH:
        raise QuirkError.name_too_long(QUIRK_NAME_MAX_LENGTH)
    return cleaned


def clean_quirk_kind(kind: object) -> str:
    """A quirk's kind, one of ``QuirkKind``.

    Raises:
        QuirkError: anything else.
    """
    if kind not in QuirkKind.values:
        raise QuirkError.unknown_kind()
    return str(kind)


def clean_quirk_visibility(data: Mapping[str, object]) -> VisibilityChoice | None:
    """The visibility a quirk's input names, or None when it names none.

    Raises:
        QuirkError: a choice ``clean_visibility_choice`` refuses.
    """
    if not has_visibility_keys(data):
        return None
    try:
        return clean_visibility_choice(data)
    except EntryVisibilityError as exc:
        raise QuirkError.from_visibility(exc) from exc


def create_quirk(
    *,
    character: CharacterSheet,
    kind: str,
    name: str,
    description: str = "",
    visibility: VisibilityChoice | None = None,
) -> Quirk:
    """Write a new like or hang-up for ``character``, active and private unless told
    otherwise.

    Raises:
        QuirkError: an unknown kind, or a missing or over-long name.
    """
    quirk = Quirk(
        character=character,
        kind=clean_quirk_kind(kind),
        name=clean_quirk_name(name),
        description=(description or "").strip(),
        status=QuirkStatus.ACTIVE,
    )
    # The one writer of the visibility columns saves the row, and with it a rumor's secret.
    set_entry_visibility(quirk, visibility or PRIVATE_CHOICE)
    return quirk


def update_quirk(
    quirk: Quirk,
    *,
    name: str | None = None,
    description: str | None = None,
    status: str | None = None,
    visibility: VisibilityChoice | None = None,
) -> Quirk:
    """Change a quirk in place; an argument left None keeps what the quirk has.

    The name and the text change going forward (call 104). A rumor's secret is rewritten
    with the new words. ``status`` makes the quirk active, inactive or hidden. A quirk
    made inactive or hidden keeps its visibility, so it reads as it did once it is active
    again; while it is not active nobody else is shown it.

    Raises:
        QuirkError: a missing or over-long name, or an unknown status.
    """
    # Every check runs before the first assignment: the quirk is identity-mapped, so a
    # field set before a refusal would stay changed in memory with nothing saved.
    cleaned_name = clean_quirk_name(name) if name is not None else None
    if status is not None and status not in QuirkStatus.values:
        raise QuirkError.unknown_status()

    if cleaned_name is not None:
        quirk.name = cleaned_name
    if description is not None:
        quirk.description = description.strip()
    if status is not None:
        quirk.status = status
    with transaction.atomic():
        if visibility is not None:
            set_entry_visibility(quirk, visibility)
        else:
            quirk.save()
            sync_rumor_secret(quirk)
    return quirk


def delete_quirk(quirk: Quirk) -> None:
    """Delete a quirk that has no record on it, and let go of its rumor's secret.

    Raises:
        QuirkError: the quirk has a record (``entry_has_record``).
    """
    if entry_has_record(quirk):
        raise QuirkError.has_record()
    with transaction.atomic():
        retire_entry_secret(quirk)
        quirk.delete()
