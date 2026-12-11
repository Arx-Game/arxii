"""Plain data the narrative package passes between its functions."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EntryText:
    """One entry line's two voices as delivery sends them (#2471, #5422).

    A room or area line (``AmbientEmoteLine``) and a Mage Scar's text
    (``MagicalAlterationTemplate.entry_line``) both become one of these, so both go through
    ``world.narrative.ambient_content.send_entry_text``.
    """

    bystander_body: str
    arriver_body: str
    #: A ``NarrativeCategory`` value.
    category: str
    cooldown_minutes: int
    #: The start of the staff-only note on each message sent.
    ooc_source: str
