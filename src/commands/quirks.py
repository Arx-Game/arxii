"""Likes and struggles on telnet: the ``quirk`` command and its ``like`` / ``struggle``
names (#5381), in the style of ``goal``.

A single ``ArxCommand`` routes every verb through ``action.run()``, the same seam the
web ``QuirkViewSet`` uses. Typed as ``like`` or ``struggle`` the command acts on that
kind; typed as ``quirk`` it lists both, and ``add`` needs ``kind=like|struggle``.

A quirk is named by its kind and its number there, as the list shows it: ``like:1``,
``struggle:2``. Under ``like`` or ``struggle`` the number alone is enough.

- ``like add name=<text> [description=<text>]``
- ``like set <n> [name=<text>] [description=<text>]``
- ``like drop <n>``                       : delete one with no record on it
- ``like inactive <n>`` / ``hide <n>`` / ``active <n>``
- ``like private <n> [shareable]``        : the player and staff only
- ``like rumor <n> [level=<1-4>]``        : found by digging
- ``like wellknown <n>``                  : on the sheet for everyone
- bare ``like`` / ``like list [all]``     : the list; ``all`` shows hidden ones too
  (``quirk`` alone ends the list with the reveries held)
- ``like record [<n>]``                   : each use of one quirk, or of every entry
- ``like note <record number>=<text>``    : write the note on one use
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from commands.command import ArxCommand
from commands.exceptions import CommandError
from commands.parsing import parse_kv_and_flags
from world.secrets.constants import (
    LIKE_ENTRY_NAMES,
    STRUGGLE_ENTRY_NAMES,
    EntryNames,
    all_of_entries,
)

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.goals.models import CharacterGoal
    from world.quirks.models import Quirk, TaggedCheck

CMD_QUIRK = "quirk"
#: The two kinds of quirk by their names for people, the like first. Every word a player
#: types for a kind and every line that names one is built from these; none is typed here.
_KIND_NAMES: tuple[EntryNames, EntryNames] = (LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES)

_SUBVERB_ADD = "add"
_SUBVERB_SET = "set"
_SUBVERB_DROP = "drop"
_SUBVERB_LIST = "list"
_SUBVERB_ACTIVE = "active"
_SUBVERB_INACTIVE = "inactive"
_SUBVERB_HIDE = "hide"
SUBVERB_PRIVATE = "private"
SUBVERB_RUMOR = "rumor"
SUBVERB_WELL_KNOWN = "wellknown"
#: The three verbs that say who can see an entry; ``goal`` takes the same three.
VISIBILITY_SUBVERBS = frozenset({SUBVERB_PRIVATE, SUBVERB_RUMOR, SUBVERB_WELL_KNOWN})
SUBVERB_RECORD = "record"
SUBVERB_NOTE = "note"
#: The two verbs of an entry's record; ``goal`` takes the same two.
RECORD_SUBVERBS = frozenset({SUBVERB_RECORD, SUBVERB_NOTE})
#: How many uses a record lists, newest first: one page of the web's list.
RECORD_LIST_LIMIT = 20
NOTE_USAGE = "Usage: note <record number>=<text>"
_STATUS_SUBVERBS = frozenset({_SUBVERB_ACTIVE, _SUBVERB_INACTIVE, _SUBVERB_HIDE})

_KEY_KIND = "kind"
_KEY_NAME = "name"
_KEY_DESCRIPTION = "description"
KEY_LEVEL = "level"
FLAG_SHAREABLE = "shareable"
_FLAG_ALL = "all"

_MULTIWORD_KEYS = frozenset({_KEY_NAME, _KEY_DESCRIPTION})
_NO_FLAGS: frozenset[str] = frozenset()


def kind_words() -> dict[str, str]:
    """The word a player types for each kind, taken from the kind's own name (``like``
    for the Like), in the order a list prints the kinds."""
    from world.quirks.constants import QuirkKind  # noqa: PLC0415

    return {kind.names.typed_word: kind for kind in QuirkKind}


def _typed_words() -> str:
    """The two words a player types, as a usage line names them: "like or struggle"."""
    like, struggle = _KIND_NAMES
    return f"{like.typed_word} or {struggle.typed_word}"


def _ref_usage() -> str:
    like, struggle = _KIND_NAMES
    return f"Name a quirk as {like.typed_word}:<n> or {struggle.typed_word}:<n>."


def quirk_help() -> str:
    """The help a player reads for ``quirk``, with each kind's own words in it."""
    like, struggle = _KIND_NAMES
    word, other = like.typed_word, struggle.typed_word
    both = all_of_entries(like, struggle)
    return f"""Write your character's {both} and say who can see them.

    Usage:
        quirk                           - list your {both}
        {f"{word} / {other}":<31} - list one kind
        {f"{word} list all":<31} - the list with hidden ones shown
        {word} add name=<text> [description=<text>]
        {word} set <n> [name=<text>] [description=<text>]
        {word} drop <n>
        {word} inactive <n>
        {word} hide <n>
        {word} active <n>
        {word} private <n> [shareable]
        {word} rumor <n> [level=<1-4>]
        {word} wellknown <n>
        {f"{word} record [<n>]":<31} - each use of one quirk, or of every entry
        {word} note <record number>=<text>

    ``{other}`` takes every verb ``{word}`` does. Under ``quirk`` name the kind:
    ``quirk add kind={other} name=<text>``, ``quirk rumor {other}:2``. A quirk is
    named by its kind and number, as the list shows it. One with a record on it
    cannot be dropped: make it inactive or hide it. Every write routes through
    the same actions the web uses.
    """


def visibility_kwargs(subverb: str, rest: str) -> dict[str, Any]:
    """The four visibility keys a ``private`` / ``rumor`` / ``wellknown`` line names.

    Shared with ``goal``. ``rest`` is what follows the entry's name:
    ``shareable`` for private, ``level=<1-4>`` for a rumor.
    """
    from world.secrets.constants import EntryVisibility, PublicReach  # noqa: PLC0415

    kwargs, flags = parse_kv_and_flags(
        rest, multiword_keys=_NO_FLAGS, known_flags=frozenset({FLAG_SHAREABLE})
    )
    if subverb == SUBVERB_PRIVATE:
        return {"visibility": EntryVisibility.PRIVATE, "is_shareable": FLAG_SHAREABLE in flags}
    if subverb == SUBVERB_WELL_KNOWN:
        return {"visibility": EntryVisibility.PUBLIC, "public_reach": PublicReach.WELL_KNOWN}
    chosen: dict[str, Any] = {
        "visibility": EntryVisibility.PUBLIC,
        "public_reach": PublicReach.RUMOR,
    }
    level = kwargs.get(KEY_LEVEL)
    if level is not None:
        if not level.isdigit():
            msg = "level must be a number from 1 to 4."
            raise CommandError(msg)
        chosen["secret_level"] = int(level)
    return chosen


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


def quirk_by_number(quirks: list[Quirk], kind: str, number: str, *, typed: str) -> Quirk:
    """One of ``quirks`` by its kind and its number in the list. Shared with ``goal log``.

    ``quirks`` is every quirk of the character ordered by kind and id, hidden ones
    included, so a hidden quirk keeps its number. ``typed`` is what the player wrote to
    name it, for the line that says no such quirk exists.

    Raises:
        CommandError: ``number`` is no number, or no quirk of the kind has it.
    """
    if not number.isdigit():
        raise CommandError(_ref_usage())
    of_kind = [quirk for quirk in quirks if quirk.kind == kind]
    position = int(number)
    if not 1 <= position <= len(of_kind):
        msg = f"No quirk '{typed}' found."
        raise CommandError(msg)
    return of_kind[position - 1]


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


def write_record_note(caller: ObjectDB, rest: str) -> str:
    """Run ``note <record number>=<text>`` for ``caller`` and return what the action said.

    Shared with ``goal``. Text after the ``=`` replaces the note whole; none clears it.
    """
    from actions.registry import get_action  # noqa: PLC0415

    number, sep, text = rest.partition("=")
    number = number.strip()
    if not sep or not number.isdigit():
        raise CommandError(NOTE_USAGE)
    result = get_action("annotate_tagged_check").run(
        actor=caller, tagged_check_id=int(number), note=text.strip()
    )
    return result.message or ""


class CmdQuirk(ArxCommand):
    # The help a player reads; ``quirk_help`` writes it from the kinds' own names.
    __doc__ = quirk_help()

    key = CMD_QUIRK
    aliases = [
        "quirks",
        *(word for names in _KIND_NAMES for word in (names.typed_word, names.typed_plural)),
    ]
    locks = "cmd:all()"
    action = None

    def func(self) -> None:
        try:
            raw = (self.args or "").strip()
            parts = raw.split(maxsplit=1)
            subverb = parts[0].lower() if parts else _SUBVERB_LIST
            rest = parts[1].strip() if len(parts) > 1 else ""
            if subverb == _SUBVERB_LIST:
                self._show(show_hidden=rest.lower() == _FLAG_ALL)
            elif subverb == _SUBVERB_ADD:
                self._add(rest)
            elif subverb == _SUBVERB_SET:
                self._set(rest)
            elif subverb == _SUBVERB_DROP:
                self._drop(rest)
            elif subverb in _STATUS_SUBVERBS:
                self._status(subverb, rest)
            elif subverb in VISIBILITY_SUBVERBS:
                self._visibility(subverb, rest)
            elif subverb == SUBVERB_RECORD:
                quirk = self._resolve(rest) if rest else None
                self.msg("\n".join(record_lines(self.caller.sheet_data, quirk=quirk)))
            elif subverb == SUBVERB_NOTE:
                self.msg(write_record_note(self.caller, rest))
            else:
                self.msg(self._usage())
        except CommandError as err:
            self.msg(str(err))

    # -- write verbs ----------------------------------------------------------

    def _add(self, rest: str) -> None:
        kwargs, _flags = parse_kv_and_flags(
            rest, multiword_keys=_MULTIWORD_KEYS, known_flags=_NO_FLAGS
        )
        kind = self._typed_kind() or kind_words().get((kwargs.get(_KEY_KIND) or "").lower())
        if kind is None:
            msg = f"kind must be {_typed_words()}."
            raise CommandError(msg)
        self._run(
            "create_quirk",
            kind=kind,
            name=kwargs.get(_KEY_NAME) or "",
            description=kwargs.get(_KEY_DESCRIPTION, ""),
        )

    def _set(self, rest: str) -> None:
        ref, _, changes = rest.partition(" ")
        quirk = self._resolve(ref)
        kwargs, _flags = parse_kv_and_flags(
            changes, multiword_keys=_MULTIWORD_KEYS, known_flags=_NO_FLAGS
        )
        self._run(
            "update_quirk",
            quirk_id=quirk.pk,
            name=kwargs.get(_KEY_NAME),
            description=kwargs.get(_KEY_DESCRIPTION),
        )

    def _drop(self, rest: str) -> None:
        self._run("delete_quirk", quirk_id=self._resolve(rest).pk)

    def _status(self, subverb: str, rest: str) -> None:
        from world.quirks.constants import QuirkStatus  # noqa: PLC0415

        status = {
            _SUBVERB_ACTIVE: QuirkStatus.ACTIVE,
            _SUBVERB_INACTIVE: QuirkStatus.INACTIVE,
            _SUBVERB_HIDE: QuirkStatus.HIDDEN,
        }[subverb]
        self._run("update_quirk", quirk_id=self._resolve(rest).pk, status=status)

    def _visibility(self, subverb: str, rest: str) -> None:
        ref, _, options = rest.partition(" ")
        quirk = self._resolve(ref)
        self._run("update_quirk", quirk_id=quirk.pk, **visibility_kwargs(subverb, options))

    def _run(self, key: str, **kwargs: Any) -> None:
        from actions.registry import get_action  # noqa: PLC0415

        result = get_action(key).run(actor=self.caller, **kwargs)
        if result.message:
            self.msg(result.message)

    # -- read -----------------------------------------------------------------

    def _show(self, *, show_hidden: bool) -> None:
        lines = quirk_list_lines(
            self._quirks(), only_kind=self._typed_kind(), show_hidden=show_hidden
        )
        if self._typed_kind() is None:
            from world.quirks.constants import REVERIES_HELD_LINE  # noqa: PLC0415
            from world.quirks.services import reverie_limit, reveries_held  # noqa: PLC0415

            sheet = self.caller.sheet_data
            lines.append(
                REVERIES_HELD_LINE.format(held=reveries_held(sheet), limit=reverie_limit(sheet))
            )
        self.msg("\n".join(lines))

    # -- helpers --------------------------------------------------------------

    def _typed_kind(self) -> str | None:
        """The kind the player named by typing its word or its plural (``like``,
        ``likes``); None for ``quirk``."""
        from world.quirks.constants import QuirkKind  # noqa: PLC0415

        typed = (self.cmdstring or "").lower()
        for kind in QuirkKind:
            if typed in (kind.names.typed_word, kind.names.typed_plural):
                return kind
        return None

    def _quirks(self) -> list[Quirk]:
        from world.quirks.models import Quirk  # noqa: PLC0415

        return list(Quirk.objects.filter(character=self.caller.sheet_data).order_by("kind", "id"))

    def _resolve(self, value: str | None) -> Quirk:
        """One of the character's quirks by ``like:<n>`` / ``struggle:<n>``, or by ``<n>``
        alone under ``like`` or ``struggle``. Hidden quirks keep their numbers."""
        raw = (value or "").strip().lower()
        word, sep, number = raw.partition(":")
        if sep:
            kind = kind_words().get(word)
        else:
            kind, number = self._typed_kind(), raw
        if kind is None:
            raise CommandError(_ref_usage())
        return quirk_by_number(self._quirks(), kind, number, typed=raw)

    def _usage(self) -> str:
        # Spaces around every separator: a bare ``|h`` or ``|a`` is an Evennia colour code.
        return (
            f"Usage: {_typed_words()}, then one of: list [all] | "
            "add name=<text> [description=<text>] | "
            "set <n> [name=<text>] [description=<text>] | "
            "drop <n> | inactive <n> | hide <n> | active <n> | "
            "private <n> [shareable] | rumor <n> [level=<1-4>] | wellknown <n> | "
            "record [<n>] | note <record number>=<text>"
        )
