"""Threads namespace command — thread management hub (#1993).

Replaces the standalone ``crossing`` command. Provides:
  threads              / threads list          — show all active threads

The choice a crossing used to offer is a thread perk now (``world.magic.services.perks``).
"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from commands.command import ArxCommand
from commands.utils.thread_lookup import (
    active_threads,
    anchor_labels,
    shared_name_pks,
    thread_label,
)

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.magic.models import Thread, ThreadResonance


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
    """

    key = "threads"
    aliases = ["thread"]
    locks = "cmd:all()"
    help_category = "Magic"

    def func(self) -> None:
        sheet = self.caller.sheet_data
        if sheet is None:
            self.msg("You don't have a character sheet.")
            return

        args = self.args.strip().split()
        if not args or args[0] == "list":  # noqa: STRING_LITERAL
            self._list_threads(sheet)
        else:
            self.msg("Usage: threads list")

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
