"""Counts in the lines a player reads about thread perks (#4458)."""

from __future__ import annotations


def counted(count: int, noun: str) -> str:
    """``count`` and ``noun``, plural unless the count is one: "1 perk point", "3 points"."""
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"
