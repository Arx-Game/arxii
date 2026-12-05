"""Models for personality quirks and reveries (#5381).

A quirk is a Like or a Hang-up a player writes about their own character, in their own
words. It sits beside goals: a player says that a check they are already making is about
one of their quirks, and the quirk never calls for a check of its own. A quirk has no
point value.

A reverie is a small currency a character earns from likes, hang-ups and goals and spends
to lift the result of a roll one tier. ``ReveriePool`` is how many a character holds,
``ReverieEarning`` is what each source has paid in a game week, and the one-row
``QuirkConfig`` holds the numbers staff tune.
"""

from typing import ClassVar

from django.db import models

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from evennia_extensions.mixins import RelatedCacheClearingMixin
from world.quirks.constants import (
    DEFAULT_REVERIE_HELD_LIMIT,
    DEFAULT_REVERIES_PER_WEEK,
    QUIRK_NAME_MAX_LENGTH,
    EntryKind,
    QuirkKind,
    QuirkStatus,
)
from world.secrets.entry_visibility import VisibleEntry

CHARACTER_SHEET_MODEL = "arxii.CharacterSheet"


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
        CHARACTER_SHEET_MODEL,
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


class ReveriePool(SharedMemoryModel):
    """The reveries one character holds (#5381 rulings 33 and 34).

    One row for each character sheet, sharing its key. A character who has never earned a
    reverie has no row and holds none. ``world.quirks.services`` is the only writer:
    ``earn_reverie`` adds one and ``spend_reverie`` takes one, and the count never goes
    below zero. The limit is not stored here; it is ``reverie_limit(sheet)``.
    """

    character = models.OneToOneField(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="reverie_pool",
    )
    held = models.PositiveIntegerField(
        default=0,
        help_text="Reveries the character holds now.",
    )

    def __str__(self) -> str:
        return f"Reveries: {self.character} ({self.held})"


class ReverieEarning(SharedMemoryModel):
    """What one source has paid one character in one game week (#5381 rulings 38 and 39).

    A source is a like, a hang-up or a goal. One row for each character, week and source
    makes a payment past the source's weekly count impossible to write unnoticed, and a
    payment can never be booked against another source. The week's total is only ever the
    sum of the three rows: no column holds it. A row is written only when a reverie is
    paid, so an earning refused because the character already holds the limit leaves the
    source open (ruling 41).
    """

    character = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="reverie_earnings",
    )
    game_week = models.ForeignKey(
        "arxii.GameWeek",
        on_delete=models.CASCADE,
        related_name="reverie_earnings",
    )
    source = models.CharField(
        max_length=10,
        choices=EntryKind.choices,
        help_text="What paid: a like, a hang-up or a goal.",
    )
    count = models.PositiveIntegerField(
        default=0,
        help_text="Reveries this source has paid the character this game week.",
    )

    class Meta:
        ordering = ["-game_week", "character_id", "source"]
        constraints = [
            models.UniqueConstraint(
                fields=["character", "game_week", "source"],
                name="unique_reverie_earning_per_sheet_week_source",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.character} - {self.get_source_display()}: {self.count}"


SINGLETON_PK = 1


class QuirkConfig(SharedMemoryModel):
    """Singleton: the numbers behind reveries, the crashout and the two XP awards (#5381).

    One row at pk 1, read through ``get_singleton``, which falls back to the field
    defaults (without saving them) on a database that has no row, as ``FatigueConfig``
    does. A card moves the reverie numbers for one character through the ``reverie``
    levers (``world.mechanics.constants``); this row is what every character starts from.
    """

    reverie_held_limit = models.PositiveSmallIntegerField(
        default=DEFAULT_REVERIE_HELD_LIMIT,
        help_text="The most reveries a character holds, before any card.",
    )
    like_reveries_per_week = models.PositiveSmallIntegerField(
        default=DEFAULT_REVERIES_PER_WEEK,
        help_text="Reveries a character's likes pay in a game week, before any card.",
    )
    hang_up_reveries_per_week = models.PositiveSmallIntegerField(
        default=DEFAULT_REVERIES_PER_WEEK,
        help_text="Reveries a character's hang-ups pay in a game week, before any card.",
    )
    goal_reveries_per_week = models.PositiveSmallIntegerField(
        default=DEFAULT_REVERIES_PER_WEEK,
        help_text="Reveries written progress on a goal pays in a game week, before any card.",
    )
    crashout_fatigue = models.PositiveSmallIntegerField(
        default=10,
        help_text="Fatigue a crashout adds, before any card.",
    )
    crashout_dismay = models.PositiveSmallIntegerField(
        default=2,
        help_text="Dismay a crashout adds, before any card.",
    )
    dismay_condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="The Dismay condition a crashout builds. Empty means a crashout adds none.",
    )
    goal_completion_xp = models.PositiveSmallIntegerField(
        default=10,
        help_text="XP for the first goal a character completes in a calendar month.",
    )
    tagged_check_first_xp = models.PositiveSmallIntegerField(
        default=1,
        help_text="XP for the first nomination of a check tagged with a like, hang-up or goal.",
    )

    class Meta:
        verbose_name = "Quirk config"
        verbose_name_plural = "Quirk config"

    @classmethod
    def get_singleton(cls) -> "QuirkConfig":
        """The row at pk 1, or an unsaved row of the field defaults when a database has none.

        Never writes: the numbers are read on paths that must create nothing (a page asking
        how many reveries a character holds), and the defaults are the shipped numbers, so a
        database without the row reads what a seeded one does.
        """
        try:
            return cls.objects.get(pk=SINGLETON_PK)
        except cls.DoesNotExist:
            return cls(pk=SINGLETON_PK)

    def __str__(self) -> str:
        return (
            f"Quirk config ({self.reverie_held_limit} reveries held, "
            f"crashout {self.crashout_fatigue} fatigue)"
        )
