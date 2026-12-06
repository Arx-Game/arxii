"""Service functions for personality quirks and reveries (#5381).

A player adds and changes likes and struggles in play with no restriction (ruling 14).
Who can see one is written through ``world.secrets.entry_visibility``, the rule a goal
shares. Reveries are held, earned and spent here and nowhere else.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from django.db import transaction

from world.goals.models import GoalJournal
from world.goals.services import log_goal_progress
from world.mechanics.constants import (
    REVERIE_CATEGORY_NAME,
    REVERIE_GOALS_PER_WEEK_TARGET_NAME,
    REVERIE_HELD_LIMIT_TARGET_NAME,
    REVERIE_LIKES_PER_WEEK_TARGET_NAME,
    REVERIE_STRUGGLES_PER_WEEK_TARGET_NAME,
)
from world.mechanics.levers import lever_total
from world.quirks.constants import (
    QUIRK_NAME_MAX_LENGTH,
    REVERIE_EARNED_LINE,
    EntryKind,
    QuirkKind,
    QuirkStatus,
)
from world.quirks.models import Quirk, QuirkConfig, QuirkJournalLink, ReverieEarning, ReveriePool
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
    """Whether a like, a struggle or a goal has activity on it (#5381 ruling 15, call 90).

    An entry with a record is never deleted: it can be made inactive or hidden, so a
    later player of the character can take it up again. The record is every
    ``TaggedCheck`` that names the entry (a roll, or an interaction with no roll), and
    every journal entry written about it: a goal's written progress, and a like's or a
    struggle's entries (``QuirkJournalLink``).
    """
    from world.goals.models import CharacterGoal  # noqa: PLC0415
    from world.quirks.models import TaggedCheck  # noqa: PLC0415

    if isinstance(entry, CharacterGoal):
        return (
            GoalJournal.objects.filter(goal=entry).exists()
            or TaggedCheck.objects.filter(goal=entry).exists()
        )
    if isinstance(entry, Quirk):
        return (
            QuirkJournalLink.objects.filter(quirk=entry).exists()
            or TaggedCheck.objects.filter(quirk=entry).exists()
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
    """Write a new like or struggle for ``character``, active and private unless told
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


# --- Journal entries about a quirk -----------------------------------------------------


def log_quirk_entry(
    *,
    character: CharacterSheet,
    quirk: Quirk,
    title: str,
    content: str,
    is_public: bool = False,
) -> GoalJournal:
    """Write a journal entry about one of the character's likes or struggles (#5381).

    A player writes about a like or a struggle as they write about a goal (the owner's
    ruling of 2026-12-06). There is one journal and one XP path: the entry is written by
    ``world.goals.services.log_goal_progress`` as an entry that names no goal, so it
    counts against the same weekly XP cap as goal entries and earns no reverie, and a
    ``QuirkJournalLink`` then says which quirk it is about. Both are written in one
    transaction.

    An entry is about at most one thing: this takes no goal, and ``log_goal_progress``
    takes no quirk. A quirk of any status can be written about, as a goal of any status
    can. Who reads the entry is ``is_public``, as for a goal entry.

    Raises:
        QuirkError: ``quirk`` is another character's.
    """
    if quirk.character_id != character.pk:
        raise QuirkError.unknown_quirk()
    with transaction.atomic():
        journal = log_goal_progress(
            character=character, goal=None, title=title, content=content, is_public=is_public
        )
        QuirkJournalLink.objects.create(journal=journal, quirk=quirk)
    return journal


# --- Reveries --------------------------------------------------------------------------

#: Each source's lever target, and the ``QuirkConfig`` field holding its weekly count.
_SOURCE_ALLOWANCE: dict[str, tuple[str, str]] = {
    EntryKind.LIKE: (REVERIE_LIKES_PER_WEEK_TARGET_NAME, "like_reveries_per_week"),
    EntryKind.STRUGGLE: (REVERIE_STRUGGLES_PER_WEEK_TARGET_NAME, "struggle_reveries_per_week"),
    EntryKind.GOAL: (REVERIE_GOALS_PER_WEEK_TARGET_NAME, "goal_reveries_per_week"),
}


def reveries_held(sheet: CharacterSheet) -> int:
    """How many reveries the character holds. A character with no pool row holds none
    (#5381 ruling 34); reading never creates the row."""
    held = ReveriePool.objects.filter(pk=sheet.pk).values_list("held", flat=True).first()
    return held or 0


def reverie_limit(sheet: CharacterSheet) -> int:
    """The most reveries the character may hold (#5381 ruling 34).

    ``QuirkConfig.reverie_held_limit`` (7), moved by the ``reverie/held_limit`` lever a
    card pulls, and never below 0. A limit that drops below what the character holds
    takes nothing away: the character earns no more until they hold fewer than the limit.
    """
    lever = lever_total(sheet, REVERIE_CATEGORY_NAME, REVERIE_HELD_LIMIT_TARGET_NAME)
    return max(0, QuirkConfig.get_singleton().reverie_held_limit + lever)


def reveries_per_week(sheet: CharacterSheet, source: str) -> int:
    """How many reveries ``source`` (an ``EntryKind``) pays the character in a game week
    (#5381 rulings 38 and 39).

    The source's own ``QuirkConfig`` count (1), moved by that source's own lever, and
    never below 0. No number is shared between sources, so a card that raises one source
    raises nothing else.

    Raises:
        QuirkError: ``source`` is not a like, a struggle or a goal.
    """
    if source not in _SOURCE_ALLOWANCE:
        raise QuirkError.unknown_reverie_source()
    target_name, config_field = _SOURCE_ALLOWANCE[source]
    base: int = getattr(QuirkConfig.get_singleton(), config_field)
    return max(0, base + lever_total(sheet, REVERIE_CATEGORY_NAME, target_name))


def earn_reverie(sheet: CharacterSheet, source: str) -> bool:
    """Pay the character one reverie from ``source`` (an ``EntryKind``) when one is owed.

    One is paid only when the source still has count left this game week AND the
    character holds fewer than their limit. A refusal writes nothing: when the pool is
    full the source's week row is left as it was, so the source stays open and its next
    earning, once the character holds fewer than the limit, pays (#5381 ruling 41,
    call 108). The caller decides that something was earned (a tagged check that
    succeeded, written progress on a goal); this decides whether it pays.

    A reverie that is paid is told to the character's player in one private line once
    the enclosing transaction commits (``REVERIE_EARNED_LINE``), so neither caller has to.

    Returns:
        True when a reverie was paid, False when nothing was written.

    Raises:
        QuirkError: ``source`` is not a like, a struggle or a goal.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.game_clock.week_services import get_current_game_week  # noqa: PLC0415
    from world.magic.services.gain_fatigue import tell_player  # noqa: PLC0415

    allowance = reveries_per_week(sheet, source)
    limit = reverie_limit(sheet)
    game_week = get_current_game_week()

    with transaction.atomic():
        # One writer at a time for this character: the two counts are read and then
        # written, and two earnings at once could each pass and together overpay.
        CharacterSheet.objects.select_for_update().filter(pk=sheet.pk).exists()

        # Both counts are read from the database under the lock and written back as
        # whole values, never as "one more than the row in memory": a row in the identity
        # map keeps a value an enclosing transaction rolled back.
        held = reveries_held(sheet)
        if held >= limit:
            return False
        paid = (
            ReverieEarning.objects.filter(character=sheet, game_week=game_week, source=source)
            .values_list("count", flat=True)
            .first()
            or 0
        )
        if paid >= allowance:
            return False

        ReverieEarning.objects.update_or_create(
            character=sheet, game_week=game_week, source=source, defaults={"count": paid + 1}
        )
        ReveriePool.objects.update_or_create(character=sheet, defaults={"held": held + 1})
        # One private line to the player once the enclosing transaction commits, so every
        # caller (a won roll, written goal progress) tells them the same way.
        tell_player(sheet, REVERIE_EARNED_LINE.format(held=held + 1, limit=limit))
    return True


def spend_reverie(sheet: CharacterSheet) -> bool:
    """Take one reverie from the character (#5381 rulings 35 and 36).

    Returns:
        True when one was taken, False when the character holds none. The count never
        goes below zero.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

    with transaction.atomic():
        CharacterSheet.objects.select_for_update().filter(pk=sheet.pk).exists()
        # Read from the database under the lock, for the reason ``earn_reverie`` gives.
        held = reveries_held(sheet)
        if held <= 0:
            return False
        ReveriePool.objects.update_or_create(character=sheet, defaults={"held": held - 1})
    return True


def return_reverie(sheet: CharacterSheet) -> None:
    """Give back a reverie taken for a roll that then did not happen (#5381 step 3).

    Only ``world.quirks.check_context.release_check_context`` calls this, for a context
    that was opened and whose roll was stopped before it was made. It is no earning: no
    source's week row is touched, and the limit is not asked, because the character held
    this reverie a moment ago.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

    with transaction.atomic():
        CharacterSheet.objects.select_for_update().filter(pk=sheet.pk).exists()
        held = reveries_held(sheet)
        ReveriePool.objects.update_or_create(character=sheet, defaults={"held": held + 1})
