"""Likes and hang-ups on telnet: the ``quirk`` command and its ``like`` / ``hangup``
names (#5381), in the style of ``goal``.

A single ``ArxCommand`` routes every verb through ``action.run()``, the same seam the
web ``QuirkViewSet`` uses. Typed as ``like`` or ``hangup`` the command acts on that
kind; typed as ``quirk`` it lists both, and ``add`` needs ``kind=like|hangup``.

A quirk is named by its kind and its number there, as the list shows it: ``like:1``,
``hangup:2``. Under ``like`` or ``hangup`` the number alone is enough.

- ``like add name=<text> [description=<text>]``
- ``like set <n> [name=<text>] [description=<text>]``
- ``like drop <n>``                       : delete one with no record on it
- ``like inactive <n>`` / ``hide <n>`` / ``active <n>``
- ``like private <n> [shareable]``        : the player and staff only
- ``like rumor <n> [level=<1-4>]``        : found by digging
- ``like wellknown <n>``                  : on the sheet for everyone
- bare ``like`` / ``like list [all]``     : the list; ``all`` shows hidden ones too
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from commands.command import ArxCommand
from commands.exceptions import CommandError
from commands.parsing import parse_kv_and_flags

if TYPE_CHECKING:
    from world.quirks.models import Quirk

CMD_QUIRK = "quirk"
_WORD_LIKE = "like"
_WORD_HANG_UP = "hangup"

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
_STATUS_SUBVERBS = frozenset({_SUBVERB_ACTIVE, _SUBVERB_INACTIVE, _SUBVERB_HIDE})

_KEY_KIND = "kind"
_KEY_NAME = "name"
_KEY_DESCRIPTION = "description"
KEY_LEVEL = "level"
FLAG_SHAREABLE = "shareable"
_FLAG_ALL = "all"

_MULTIWORD_KEYS = frozenset({_KEY_NAME, _KEY_DESCRIPTION})
_NO_FLAGS: frozenset[str] = frozenset()

_REF_USAGE = "Name a quirk as like:<n> or hangup:<n>."


def kind_words() -> dict[str, str]:
    """The word a player types for each kind: ``like`` and ``hangup``."""
    from world.quirks.constants import QuirkKind  # noqa: PLC0415

    return {_WORD_LIKE: QuirkKind.LIKE, _WORD_HANG_UP: QuirkKind.HANG_UP}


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


def quirk_list_lines(
    quirks: list[Quirk],
    *,
    only_kind: str | None = None,
    show_hidden: bool = False,
    skip_empty: bool = False,
) -> list[str]:
    """A character's likes and hang-ups as a list prints them, one heading for each kind.

    Called by ``quirk`` / ``like`` / ``hangup`` and by the ``sheet`` overview, so both
    print one line for one quirk. ``quirks`` is every quirk of the character ordered by
    kind and id (``CharacterSheet.quirk_rows``): a quirk's number counts the hidden ones
    too, so it keeps its number. ``only_kind`` keeps one kind; ``skip_empty`` leaves out
    a kind with nothing to show where the list would say "None written.".
    """
    from world.quirks.constants import QuirkKind, QuirkStatus  # noqa: PLC0415
    from world.secrets.entry_visibility import rumor_levels  # noqa: PLC0415

    levels = rumor_levels(quirks)
    lines: list[str] = []
    for word, kind in kind_words().items():
        if only_kind is not None and kind != only_kind:
            continue
        rows: list[str] = []
        numbered = [quirk for quirk in quirks if quirk.kind == kind]
        for number, quirk in enumerate(numbered, start=1):
            if quirk.status == QuirkStatus.HIDDEN and not show_hidden:
                continue
            status = (
                "" if quirk.status == QuirkStatus.ACTIVE else f" ({quirk.get_status_display()})"
            )
            rows.append(f"  [{word}:{number}] {quirk.name}{visibility_mark(quirk, levels)}{status}")
            if quirk.description:
                rows.append(f"      {quirk.description}")
        if not rows and skip_empty:
            continue
        lines.append(f"|w{QuirkKind(kind).label}s|n")
        lines.extend(rows or ["  None written."])
    return lines


class CmdQuirk(ArxCommand):
    """Write your character's likes and hang-ups and say who can see them.

    Usage:
        quirk                           - list your likes and hang-ups
        like / hangup                   - list one kind
        like list all                   - the list with hidden ones shown
        like add name=<text> [description=<text>]
        like set <n> [name=<text>] [description=<text>]
        like drop <n>
        like inactive <n>
        like hide <n>
        like active <n>
        like private <n> [shareable]
        like rumor <n> [level=<1-4>]
        like wellknown <n>

    ``hangup`` takes every verb ``like`` does. Under ``quirk`` name the kind:
    ``quirk add kind=hangup name=<text>``, ``quirk rumor hangup:2``. A quirk is
    named by its kind and number, as the list shows it. One with a record on it
    cannot be dropped: make it inactive or hide it. Every write routes through
    the same actions the web uses.
    """

    key = CMD_QUIRK
    aliases = ["quirks", _WORD_LIKE, "likes", _WORD_HANG_UP, "hangups"]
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
            msg = "kind must be like or hangup."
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
        self.msg("\n".join(lines))

    # -- helpers --------------------------------------------------------------

    def _typed_kind(self) -> str | None:
        """The kind the player named by typing ``like`` or ``hangup``; None for ``quirk``."""
        typed = (self.cmdstring or "").lower().rstrip("s")
        return kind_words().get(typed)

    def _quirks(self) -> list[Quirk]:
        from world.quirks.models import Quirk  # noqa: PLC0415

        return list(Quirk.objects.filter(character=self.caller.sheet_data).order_by("kind", "id"))

    def _resolve(self, value: str | None) -> Quirk:
        """One of the character's quirks by ``like:<n>`` / ``hangup:<n>``, or by ``<n>``
        alone under ``like`` or ``hangup``. Hidden quirks keep their numbers."""
        raw = (value or "").strip().lower()
        word, sep, number = raw.partition(":")
        if sep:
            kind = kind_words().get(word)
        else:
            kind, number = self._typed_kind(), raw
        if kind is None or not number.isdigit():
            raise CommandError(_REF_USAGE)
        of_kind = [quirk for quirk in self._quirks() if quirk.kind == kind]
        position = int(number)
        if not 1 <= position <= len(of_kind):
            msg = f"No quirk '{raw}' found."
            raise CommandError(msg)
        return of_kind[position - 1]

    def _usage(self) -> str:
        # Spaces around every separator: a bare ``|h`` or ``|a`` is an Evennia colour code.
        return (
            "Usage: like or hangup, then one of: list [all] | "
            "add name=<text> [description=<text>] | "
            "set <n> [name=<text>] [description=<text>] | "
            "drop <n> | inactive <n> | hide <n> | active <n> | "
            "private <n> [shareable] | rumor <n> [level=<1-4>] | wellknown <n>"
        )
