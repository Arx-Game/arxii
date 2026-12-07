"""
RosterTenure model for tracking player-character relationships.
"""

from __future__ import annotations

from typing import ClassVar, cast

from django.db import models
from evennia.objects.models import ObjectDB

from core.descriptors import ReverseOneToOneOrNone
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from evennia_extensions.cached_property import PrunedCachedProperty
from evennia_extensions.mixins import RelatedCacheClearingMixin
from world.roster.managers import RosterTenureManager


def _ordinal(number: int) -> str:
    """1 -> '1st', 2 -> '2nd', 11 -> '11th', 22 -> '22nd'."""
    special_ordinal_start = 10
    special_ordinal_end = 13
    if special_ordinal_start <= number % 100 <= special_ordinal_end:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{suffix}"


class RosterTenure(RelatedCacheClearingMixin, SharedMemoryModel):
    """
    Tracks when a player plays a character with built-in anonymity.
    Players are identified only as "1st player", "2nd player", etc.
    Links to RosterEntry to keep all roster-related data together.
    """

    # Reverse-OneToOne safe accessor (#2386): missing row -> None.
    social_consent_preference_or_none = ReverseOneToOneOrNone("social_consent_preference")

    # Reverse-OneToOne safe accessor (#2386): missing row -> None.
    display_settings_or_none = ReverseOneToOneOrNone("display_settings")

    player_data = models.ForeignKey(
        "arxii.PlayerData",
        on_delete=models.CASCADE,
        related_name="tenures",
    )
    roster_entry = models.ForeignKey(
        "arxii.RosterEntry",
        on_delete=models.CASCADE,
        related_name="tenures",
    )

    # Automatically clear player_data and account caches when tenure changes.
    # Account.cached_primary_persona_ids depends on (player_data, end_date)
    # — any tenure save (create, end-date set, etc.) needs to invalidate it.
    # The roster entry's ``cached_tenures`` too (#5206): approval reads the new entry's
    # tenures before it writes the player's, and the identity-mapped entry kept that empty
    # list, so the newly approved owner read their own sheet as a stranger.
    related_cache_fields: ClassVar[list[str]] = [
        "player_data",
        "player_data.account",
        "roster_entry",
    ]

    # Anonymity system
    player_number = models.PositiveIntegerField(
        help_text="1st, 2nd, 3rd player of this character",
        default=1,
    )

    # Tenure tracking
    start_date = models.DateTimeField(null=True, blank=True)
    end_date = models.DateTimeField(
        null=True,
        blank=True,
        help_text="null = current player",
    )

    # Application tracking
    applied_date = models.DateTimeField(null=True, blank=True)
    approved_date = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        "arxii.PlayerData",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="approved_tenures",
    )

    # Staff notes (visible to staff only)
    tenure_notes = models.TextField(
        blank=True,
        help_text="Notes about this specific tenure",
    )

    # Photo storage (Cloudinary) - tied to tenure, not character
    # This prevents photo galleries from being wiped when characters change hands
    photo_folder = models.CharField(
        max_length=255,
        blank=True,
        help_text="Cloudinary folder for this tenure's photos",
    )

    # Custom manager
    objects = RosterTenureManager()

    @PrunedCachedProperty
    def cached_friendships_made(self) -> list:
        """The friends this tenure has added, with the face each row names (#5403). Cleared by
        any ``Friendship`` save or delete."""
        return list(
            self.friendships_made.select_related(
                "friend_persona",
                "friend_tenure__roster_entry__character_sheet__character",
            ).order_by("pk")
        )

    @PrunedCachedProperty
    def cached_consent_whitelist(self) -> list:
        """This tenure's consent whitelist rows (#5403). Cleared by any row save or delete."""
        return list(
            self.social_consent_whitelist_owned.select_related(
                "category",
                "allowed_persona",
                "allowed_tenure__roster_entry__character_sheet__character",
            ).order_by("pk")
        )

    @PrunedCachedProperty
    def cached_consent_blacklist(self) -> list:
        """This tenure's consent blacklist rows (#5403). Cleared by any row save or delete."""
        return list(
            self.social_consent_blacklist_owned.select_related(
                "category",
                "blocked_persona",
                "blocked_tenure__roster_entry__character_sheet__character",
            ).order_by("pk")
        )

    @property
    def display_name(self) -> str:
        """Returns anonymous display like '2nd player of Ariel'"""
        character_name = self._character_name
        if self.player_number is None:
            return f"Player of {character_name}"
        return f"{_ordinal(cast(int, self.player_number))} player of {character_name}"

    @property
    def speaker_name(self) -> str:
        """The name a player speaks under in a channel: the bare character name for the
        first player of a character, else the anonymous '2nd player of Ariel' form.
        Never carries the account name."""
        if self.player_number == 1:
            return self._character_name
        return self.display_name

    @property
    def _character_name(self) -> str:
        if not self.roster_entry:
            return "Unknown Character"
        return self.roster_entry.character_sheet.character.name

    @property
    def is_current(self) -> bool:
        """True if this is the current active tenure for the character"""
        return self.end_date is None

    @property
    def character(self) -> ObjectDB | None:
        """Convenience property to access character through roster_entry."""
        return self.roster_entry.character_sheet.character if self.roster_entry else None

    def __str__(self) -> str:
        status = "current" if self.is_current else f"ended {self.end_date}"
        return f"{self.display_name} ({status})"

    class Meta:
        # Newest tenure first. Declared here rather than restated at each call site so
        # a prefetched ``tenures`` relation arrives already sorted — ``RosterEntry
        # .cached_tenures`` can then read ``.all()`` and be served from the prefetch
        # cache instead of issuing a per-entry ``order_by`` query (#2728).
        ordering: ClassVar[list[str]] = ["-start_date"]
        unique_together: ClassVar[list[str]] = [
            "roster_entry",
            "player_number",
        ]  # Each character has 1st, 2nd, etc.
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["roster_entry", "end_date"]),  # Find current player
            models.Index(
                fields=["player_data", "end_date"],
            ),  # Find player's current chars
        ]
        verbose_name = "Roster Tenure"
        verbose_name_plural = "Roster Tenures"
