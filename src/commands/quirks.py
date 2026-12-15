"""Likes and struggles on telnet: the ``quirk`` command and its ``like`` / ``struggle``
names (#5381), in the style of ``goal``.

Each verb is a form over one thin action (``actions/definitions/quirks.py``), the same seam
the web ``QuirkViewSet`` uses. A form cannot carry the kind, so ``like``, ``struggle`` and
``quirk`` are three commands over the same verbs made once for each: under ``like`` or
``struggle`` a quirk is named by its number among that kind's, as the list shows it, or by the
start of its name; under ``quirk`` by its kind and number (``like:1``, ``struggle:2``) or its
name, and ``add`` needs ``kind=like|struggle``. ``quirk`` alone lists both kinds and ends
with the reveries held.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from actions.definitions.quirks import (
    LIKE_VERBS,
    QUIRK_VERBS,
    STRUGGLE_VERBS,
    AnnotateTaggedCheckAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form
from world.secrets.constants import (
    LIKE_ENTRY_NAMES,
    STRUGGLE_ENTRY_NAMES,
    EntryNames,
    all_of_entries,
)

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.goals.models import CharacterGoal
    from world.quirks.models import Quirk, TaggedCheck

CMD_QUIRK = "quirk"
#: The two kinds of quirk by their names for people, the like first. Every word a player
#: types for a kind and every line that names one is built from these; none is typed here.
_KIND_NAMES: tuple[EntryNames, EntryNames] = (LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES)

SUBVERB_PRIVATE = "private"
SUBVERB_RUMOR = "rumor"
SUBVERB_WELL_KNOWN = "wellknown"
SUBVERB_RECORD = "record"
SUBVERB_NOTE = "note"
#: How many uses a record lists, newest first: one page of the web's list.
RECORD_LIST_LIMIT = 20


def kind_words() -> dict[str, str]:
    """The word a player types for each kind, taken from the kind's own name (``like``
    for the Like), in the order a list prints the kinds."""
    from world.quirks.constants import QuirkKind  # noqa: PLC0415

    return {kind.names.typed_word: kind for kind in QuirkKind}


def quirk_help() -> str:
    """The help a player reads for ``quirk``, with each kind's own words in it."""
    like, struggle = _KIND_NAMES
    word, other = like.typed_word, struggle.typed_word
    both = all_of_entries(like, struggle)
    return f"""Write your character's {both} and say who can see them.

    ``quirk`` lists your {both}, and ``{word}`` or ``{other}`` lists one kind. The ``all``
    switch shows the hidden ones too. ``{other}`` takes every verb ``{word}`` does. Under
    ``{word}`` or ``{other}`` a quirk is named by its number, as the list shows it, or by its
    name. Under ``quirk`` name it by its kind and number (``{word}:2``) or by its name, and
    name the kind to add one: ``quirk add kind={other} name=<text>``. ``private`` keeps one to
    you and staff, and with the ``shareable`` switch lets the people you share with read it.
    ``rumor`` lets it be found by digging, at a ``level=`` from 1 to 4, and ``wellknown`` puts
    it on the sheet for everyone. ``inactive`` sets one aside, ``hide`` keeps it out of your
    list and ``active`` takes it up again. One with a record on it cannot be dropped: make it
    inactive or hide it. ``record`` lists each use of one quirk, or of every entry, and
    ``note <record number>=<text>`` writes the note on one use. Every write routes through
    the same actions the web uses.
    """


def visibility_mark(entry: Any, levels: dict[int, int]) -> str:
    """How a list marks who can see an entry: nothing for a private one that is not
    shared, since that is what an entry is until its player says otherwise."""
    from world.secrets.constants import SecretLevel  # noqa: PLC0415

    if entry.is_well_known:
        return f" ({entry.get_public_reach_display()})"
    if entry.is_rumor:
        level = levels.get(entry.rumor_secret_id)
        label = entry.get_public_reach_display()
        return f" ({label}: {SecretLevel(level).label})" if level else f" ({label})"
    return " (Shareable)" if entry.is_shareable else ""


def _quirk_kind_rows(
    quirks: list[Quirk],
    word: str,
    kind: str,
    levels: dict[int, int],
    *,
    show_hidden: bool,
) -> list[str]:
    """The list lines of the quirks of one kind, numbered among all of that kind."""
    from world.quirks.constants import QuirkStatus  # noqa: PLC0415

    rows: list[str] = []
    numbered = [quirk for quirk in quirks if quirk.kind == kind]
    for number, quirk in enumerate(numbered, start=1):
        if quirk.status == QuirkStatus.HIDDEN and not show_hidden:
            continue
        status = "" if quirk.status == QuirkStatus.ACTIVE else f" ({quirk.get_status_display()})"
        rows.append(f"  [{word}:{number}] {quirk.name}{visibility_mark(quirk, levels)}{status}")
        if quirk.description:
            rows.append(f"      {quirk.description}")
    return rows


def quirk_list_lines(
    quirks: list[Quirk],
    *,
    only_kind: str | None = None,
    show_hidden: bool = False,
    skip_empty: bool = False,
) -> list[str]:
    """A character's likes and struggles as a list prints them, one heading for each kind.

    Called by ``quirk`` / ``like`` / ``struggle`` and by the ``sheet`` overview, so both
    print one line for one quirk. ``quirks`` is every quirk of the character ordered by
    kind and id (``CharacterSheet.quirk_rows``): a quirk's number counts the hidden ones
    too, so it keeps its number. ``only_kind`` keeps one kind; ``skip_empty`` leaves out
    a kind with nothing to show where the list would say "None written.".
    """
    from world.quirks.constants import QuirkKind  # noqa: PLC0415
    from world.secrets.entry_visibility import rumor_levels  # noqa: PLC0415

    levels = rumor_levels(quirks)
    lines: list[str] = []
    for word, kind in kind_words().items():
        if only_kind is not None and kind != only_kind:
            continue
        rows = _quirk_kind_rows(quirks, word, kind, levels, show_hidden=show_hidden)
        if not rows and skip_empty:
            continue
        lines.append(f"|w{QuirkKind(kind).names.plural}|n")
        lines.extend(rows or ["  None written."])
    return lines


def _record_line(use: TaggedCheck) -> str:
    """One use as the record lists it: its number, what it was about, the check and the
    result. A use with no roll says so, and a spent reverie is named last."""
    from world.quirks.constants import EntryKind  # noqa: PLC0415
    from world.quirks.readers import entry_tags  # noqa: PLC0415

    about = ", ".join(
        f"{EntryKind(tag['entry_kind']).names.singular}: {tag['name']}" for tag in entry_tags(use)
    )
    parts = [about] if about else []
    if use.outcome is None:
        parts.append("no roll")
    else:
        check = use.rolled_check
        parts.append(f"{check.name}: {use.outcome.name}" if check else use.outcome.name)
    if use.reverie_spent:
        parts.append("Reverie")
    return f"  [{use.pk}] {' - '.join(parts)}"


def record_lines(
    sheet: CharacterSheet,
    *,
    quirk: Quirk | None = None,
    goal: CharacterGoal | None = None,
) -> list[str]:
    """A character's record as telnet prints it (#5381 ruling 16), newest first: every use,
    or the uses of one quirk or one goal. Each line leads with the number ``note`` takes,
    and a use's note is printed under it. Shared with ``goal``.

    The player reads every use of their own, a very private one included; nobody else
    reads a record on telnet. Two queries whatever the length.
    """
    from world.quirks.models import TaggedCheck  # noqa: PLC0415

    uses = TaggedCheck.objects.filter(character=sheet)
    if quirk is not None:
        uses = uses.filter(quirk=quirk)
    if goal is not None:
        uses = uses.filter(goal=goal)
    total = uses.count()
    shown = uses.select_related(
        "goal", "quirk", "outcome", "check_type", "consequence_outcome__check_type"
    )[:RECORD_LIST_LIMIT]
    lines = ["|wRecord|n"]
    for use in shown:
        lines.append(_record_line(use))
        if use.note:
            lines.append(f"      {use.note}")
    if total == 0:
        lines.append("  No uses recorded.")
    elif total > RECORD_LIST_LIMIT:
        lines.append(f"  {total - RECORD_LIST_LIMIT} earlier not shown.")
    return lines


def _forms(verbs: dict[str, Any]) -> tuple[Form, ...]:
    """The forms of one of the three commands, over its own made verbs."""
    return (
        Form("", verbs["list"]),
        Form("", verbs["list"], sub_verb="list"),
        Form("[name=<name>] [description=<description>]", verbs["add"], sub_verb="add"),
        Form("<quirk> [name=<name>] [description=<description>]", verbs["set"], sub_verb="set"),
        Form("<quirk>", verbs["drop"], sub_verb="drop"),
        Form("<quirk>", verbs["inactive"], sub_verb="inactive"),
        Form("<quirk>", verbs["hide"], sub_verb="hide"),
        Form("<quirk>", verbs["active"], sub_verb="active"),
        Form("<quirk>", verbs["private"], sub_verb=SUBVERB_PRIVATE),
        Form("<quirk>", verbs["rumor"], sub_verb=SUBVERB_RUMOR),
        Form("<quirk>", verbs["wellknown"], sub_verb=SUBVERB_WELL_KNOWN),
        Form("", verbs["record"], sub_verb=SUBVERB_RECORD),
        Form("<quirk>", verbs["record"], sub_verb=SUBVERB_RECORD),
        Form("<record>=<note>", AnnotateTaggedCheckAction, sub_verb=SUBVERB_NOTE),
    )


class CmdQuirk(ArxCommand):
    # The help a player reads; ``quirk_help`` writes it from the kinds' own names.
    __doc__ = quirk_help()

    key = CMD_QUIRK
    aliases = ["quirks"]
    locks = "cmd:all()"
    takes_switches = True
    forms = _forms(QUIRK_VERBS)


class CmdLike(ArxCommand):
    __doc__ = quirk_help()

    key = LIKE_ENTRY_NAMES.typed_word
    aliases = [LIKE_ENTRY_NAMES.typed_plural]
    locks = "cmd:all()"
    takes_switches = True
    forms = _forms(LIKE_VERBS)


class CmdStruggle(ArxCommand):
    __doc__ = quirk_help()

    key = STRUGGLE_ENTRY_NAMES.typed_word
    aliases = [STRUGGLE_ENTRY_NAMES.typed_plural]
    locks = "cmd:all()"
    takes_switches = True
    forms = _forms(STRUGGLE_VERBS)
