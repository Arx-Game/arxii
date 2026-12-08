"""Threads namespace command — thread management hub (#1993).

Replaces the standalone ``crossing`` command. Provides:
  threads              / threads list          — show all active threads
  threads perks <thread>                       — the thread's perk points, held perks and open perks
  threads perk buy <thread> = <perk>[/<name>]  — buy a perk, naming it if wanted
  threads perk refund <thread> = <perk>        — refund a held perk
  threads perk rename <thread> = <perk>/<name> — name a held perk

The perk verbs call the thread perk actions (``actions.definitions.thread_perks``); this module
only reads the typed line and prints the lists. The choice a crossing used to offer is a thread
perk now (``world.magic.services.perks``).
"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Any

from commands.command import ArxCommand
from commands.exceptions import CommandError
from commands.utils.thread_lookup import (
    active_threads,
    anchor_labels,
    resolve_thread,
    shared_name_pks,
    thread_label,
)
from world.magic.perk_text import counted

if TYPE_CHECKING:
    from collections.abc import Callable

    from world.character_sheets.models import CharacterSheet
    from world.magic.models import Thread, ThreadResonance
    from world.magic.types.perks import HeldPerkState, OpenPerk, ThreadPerkListing

#: The word after ``threads`` that opens the perk list, and the one that opens a perk change.
PERKS_WORD = "perks"
PERK_WORD = "perk"
BUY_WORD = "buy"
REFUND_WORD = "refund"
RENAME_WORD = "rename"
PERK_USAGE = (
    "Usage: threads perks <thread>, threads perk buy <thread> = <perk>[/<name>], "
    "threads perk refund <thread> = <perk>, threads perk rename <thread> = <perk>/<name>"
)


def _pick[T](
    rows: list[T],
    typed: str,
    names_of: Callable[[T], set[str]],
    number_of: Callable[[T], int],
    kind: str,
) -> T:
    """The one row ``typed`` names: by one of its names (any case) or by its number.

    Raises:
        CommandError: Nothing fits, or more than one does (the refusal lists each number).
    """
    wanted = typed.strip().lower()
    if wanted.isdigit():
        matches = [row for row in rows if number_of(row) == int(wanted)]
    else:
        matches = [row for row in rows if wanted in names_of(row)]
    if not matches:
        msg = f"No {kind} answers to '{typed.strip()}'."
        raise CommandError(msg)
    if len(matches) > 1:
        numbers = ", ".join(str(number_of(row)) for row in matches)
        msg = (
            f"More than one {kind} answers to '{typed.strip()}': numbers {numbers}. Use the number."
        )
        raise CommandError(msg)
    return matches[0]


def _resonance_mix(thread: Thread, rows: list[ThreadResonance]) -> str:
    """The resonances a thread holds, the leading one first, each with its share in words.

    One resonance reads as its name alone. Several read as ``Fury (most), Domination (a
    fifth)``: each row's part of what went into the thread, in words and never as a number
    (#5123). A resonance with nothing imbued is left out while another has something; a thread
    with nothing imbued yet lists its resonances by name.
    """
    from world.magic.services.drift import share_in_words  # noqa: PLC0415

    if not rows:
        return thread.resonance.name if thread.resonance else "???"
    imbued = [row for row in rows if row.amount > 0]
    if not imbued:
        return ", ".join(row.resonance.name for row in rows)
    if len(imbued) == 1:
        return imbued[0].resonance.name
    total = sum(row.amount for row in imbued)
    return ", ".join(
        f"{row.resonance.name} ({share_in_words(Decimal(row.amount) * 100 / total)})"
        for row in imbued
    )


class CmdThreads(ArxCommand):
    """Manage your threads.

    Usage:
      threads                      - show all your active threads
      threads list                 - same as above
      threads perks <thread>       - show the thread's perk points, held perks and open perks
      threads perk buy <thread> = <perk>[/<name>]
                                   - buy a perk, giving it your own name if you like
      threads perk refund <thread> = <perk>
                                   - refund a held perk (never during a scene)
      threads perk rename <thread> = <perk>/<name>
                                   - give a held perk your own name

    A thread is named by its own name, its anchor's name or its number. A perk is named by
    its name or its number, as the perk list prints them.
    """

    key = "threads"
    aliases = ["thread"]
    locks = "cmd:all()"
    help_category = "Magic"

    def _execute(self) -> None:
        sheet = self.caller.sheet_data
        if sheet is None:
            self.msg("You don't have a character sheet.")
            return

        word, _, rest = self.args.strip().partition(" ")
        if not word or word == "list":  # noqa: STRING_LITERAL
            self._list_threads(sheet)
        elif word == PERKS_WORD:
            self._show_perks(sheet, rest)
        elif word == PERK_WORD:
            self._change_perk(sheet, rest)
        else:
            self.msg(f"Usage: threads list. {PERK_USAGE}")

    def _show_perks(self, sheet: CharacterSheet, typed: str) -> None:
        from world.magic.services.perks import thread_perk_listing  # noqa: PLC0415

        if not typed.strip():
            raise CommandError(PERK_USAGE)
        thread = resolve_thread(sheet, typed, not_found_msg=_no_thread(typed))
        self.msg(_perk_screen(thread, thread_perk_listing(thread)))

    def _change_perk(self, sheet: CharacterSheet, rest: str) -> None:
        """Parse ``<buy|refund|rename> <thread> = <perk>[/<name>]`` and run the matching action."""
        from actions.definitions.thread_perks import (  # noqa: PLC0415
            BuyThreadPerkAction,
            RefundThreadPerkAction,
            RenameThreadPerkAction,
        )
        from world.magic.services.perks import thread_perk_listing  # noqa: PLC0415

        verb, _, line = rest.strip().partition(" ")
        thread_typed, equals, perk_part = line.partition("=")
        if verb not in {BUY_WORD, REFUND_WORD, RENAME_WORD} or not equals or not perk_part.strip():
            raise CommandError(PERK_USAGE)
        thread = resolve_thread(sheet, thread_typed, not_found_msg=_no_thread(thread_typed))
        perk_typed, slash, custom_name = perk_part.partition("/")
        custom_name = custom_name.strip()
        if verb == RENAME_WORD and not (slash and custom_name):
            raise CommandError(PERK_USAGE)
        if verb == REFUND_WORD and slash:
            raise CommandError(PERK_USAGE)
        listing = thread_perk_listing(thread)
        if verb == BUY_WORD:
            open_perk = _pick(
                listing.available,
                perk_typed,
                lambda row: {row.perk.name.lower()},
                lambda row: row.perk.pk,
                "perk open to this thread",
            )
            # No name typed leaves a name written before as it was.
            named: dict[str, Any] = {"custom_name": custom_name} if custom_name else {}
            result = BuyThreadPerkAction().run(
                actor=self.caller,
                thread_id=thread.pk,
                perk_id=open_perk.perk.pk,
                **named,
            )
        else:
            held = _pick(
                listing.owned,
                perk_typed,
                lambda state: {state.display_name.lower(), state.holding.perk.name.lower()},
                lambda state: state.holding.perk_id,
                "held perk",
            )
            if verb == REFUND_WORD:
                result = RefundThreadPerkAction().run(actor=self.caller, holding_id=held.holding.pk)
            else:
                result = RenameThreadPerkAction().run(
                    actor=self.caller,
                    holding_id=held.holding.pk,
                    custom_name=custom_name,
                    custom_description=held.holding.custom_description,
                )
        if result.message:
            self.send_result(result.message, failed=not result.success)

    def _list_threads(self, sheet: CharacterSheet) -> None:
        from world.magic.models import ThreadResonance  # noqa: PLC0415

        threads = active_threads(sheet)
        if not threads:
            self.msg("You have no active threads.")
            return

        anchors = anchor_labels(threads)
        shared = shared_name_pks(threads, anchors)
        # One query, read fresh: a prefetch would stay on the shared Thread instances.
        rows_by_thread: dict[int, list[ThreadResonance]] = {}
        for row in ThreadResonance.objects.filter(thread__in=threads).select_related("resonance"):
            rows_by_thread.setdefault(row.thread_id, []).append(row)
        lines = ["|wYour threads:|n"]
        for thread in threads:
            mix = _resonance_mix(thread, rows_by_thread.get(thread.pk, []))
            label = thread_label(thread, anchors[thread.pk], show_number=thread.pk in shared)
            lines.append(f"  {mix} {label} (level {thread.level})")
        self.msg("\n".join(lines))


def _no_thread(typed: str) -> str:
    return f"No thread answers to '{typed.strip()}'."


def _perk_screen(thread: Thread, listing: ThreadPerkListing) -> str:
    """The thread's perk screen as text: the counters, then Owned and Available."""
    points = listing.points
    anchor = anchor_labels([thread])[thread.pk]
    lines = [
        f"|w{thread_label(thread, anchor)}|n",
        f"{counted(points.earned, 'perk point')} earned · "
        f"{counted(points.spent, 'perk point')} spent · "
        f"{counted(points.free, 'perk point')} free",
        "|wOwned|n",
    ]
    lines.extend(_owned_lines(listing.owned) or ["  None"])
    lines.append("|wAvailable|n")
    lines.extend(_available_lines(listing.available) or ["  None"])
    return "\n".join(lines)


def _owned_lines(owned: list[HeldPerkState]) -> list[str]:
    lines = []
    for state in owned:
        perk = state.holding.perk
        staff = f" ({perk.name})" if state.display_name != perk.name else ""
        lines.append(f"  {state.display_name}{staff} [number {perk.pk}]")
        if state.display_description:
            lines.append(f"    {state.display_description}")
        if not state.active:
            lines.append(f"    Inactive: {state.inactive_reason}")
    return lines


def _available_lines(available: list[OpenPerk]) -> list[str]:
    from world.magic.exceptions import PerkNeedsResonance, PerkPointsShort  # noqa: PLC0415

    lines = []
    for row in available:
        perk = row.perk
        lines.append(f"  {perk.name} [number {perk.pk}] - {counted(row.cost, 'perk point')}")
        if perk.description:
            lines.append(f"    {perk.description}")
        if row.resonance_points_have < row.resonance_points_needed:
            named = perk.resonance or perk.affinity
            short = PerkNeedsResonance(
                row.resonance_points_needed,
                row.resonance_points_have,
                named.name if named is not None else "",
            )
            lines.append(f"    {short.user_message}")
        if row.points_short:
            lines.append(f"    {PerkPointsShort(row.points_short).user_message}")
        if not row.requires_held and row.requires is not None:
            lines.append(f"    Requires {row.requires.name}")
    return lines
