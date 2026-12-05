"""Models for personality quirks (#5381).

A quirk is a Like or a Hang-up a player writes about their own character, in their own
words. It sits beside goals: a player says that a check they are already making is about
one of their quirks, and the quirk never calls for a check of its own. A quirk has no
point value.
"""

from typing import ClassVar

from django.db import models

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from evennia_extensions.mixins import RelatedCacheClearingMixin
from world.quirks.constants import QUIRK_NAME_MAX_LENGTH, QuirkKind, QuirkStatus
from world.secrets.entry_visibility import VisibleEntry


class Quirk(RelatedCacheClearingMixin, VisibleEntry, SharedMemoryModel):
    """One Like or Hang-up a character holds (#5381 rulings 9 to 16).

    A Like is something the character enjoys doing and is invigorated by. A Hang-up is
    something that rattles the character or that they find hard to refuse. Both are the
    player's own text: a name and a description of any length.

    Who can see a quirk is the four columns of ``VisibleEntry``, shared with
    ``CharacterGoal`` and written only by
    ``world.secrets.entry_visibility.set_entry_visibility``.
    """

    #: Saving or deleting a quirk clears the sheet's cached rows
    #: (``CharacterSheet.quirk_rows``, ADR-0278), as a goal does for ``goal_rows``.
    related_cache_fields: ClassVar[list[str]] = ["character"]

    character = models.ForeignKey(
        "arxii.CharacterSheet",
        on_delete=models.CASCADE,
        related_name="quirks",
    )
    kind = models.CharField(
        max_length=10,
        choices=QuirkKind.choices,
        help_text="A Like or a Hang-up.",
    )
    name = models.CharField(
        max_length=QUIRK_NAME_MAX_LENGTH,
        help_text="The quirk's name, in the player's words.",
    )
    description = models.TextField(
        blank=True,
        help_text="The quirk at length, in the player's words.",
    )
    status = models.CharField(
        max_length=10,
        choices=QuirkStatus.choices,
        default=QuirkStatus.ACTIVE,
        help_text="Active, set aside (inactive) or hidden from the player's own list.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta(VisibleEntry.Meta):
        ordering = ["character_id", "kind", "id"]

    def __str__(self) -> str:
        return f"{self.character} - {self.get_kind_display()}: {self.name}"

    def rumor_words(self) -> tuple[str, str]:
        return self.name, self.description
