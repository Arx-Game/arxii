"""
Core roster models: Roster and RosterEntry.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.utils.functional import cached_property

if TYPE_CHECKING:
    from world.roster.models.npc_lending import NPCLoan
    from world.roster.models.tenures import RosterTenure

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from evennia_extensions.cached_property import PrunedCachedProperty
from world.roster.constants import NPCLoanStatus
from world.roster.managers import RosterEntryManager
from world.roster.models.choices import ActivityRequirement, CreationProvenance, RosterType


class Roster(NaturalKeyMixin, SharedMemoryModel):
    """
    Groups of characters by status (Active, Inactive, Available, etc.).
    """

    name = models.CharField(
        max_length=50,
        unique=True,
        help_text="e.g., Active, Inactive, Available",
    )
    roster_type = models.CharField(
        max_length=16,
        choices=RosterType.choices,
        unique=True,
        help_text=(
            "The shelf this roster IS — the key code matches on (#2728). `name` is"
            " a display label only."
        ),
    )
    description = models.TextField(
        blank=True,
        help_text="Description of this roster category",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Can characters in this roster be played?",
    )
    is_public = models.BooleanField(
        default=True,
        help_text="Can characters in this roster be seen by players?",
    )
    allow_applications = models.BooleanField(
        default=True,
        help_text="Can players apply for characters in this roster?",
    )
    sort_order = models.PositiveIntegerField(default=0, help_text="Display order")

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["roster_type"]

    def __str__(self) -> str:
        return self.name

    class Meta:
        ordering: ClassVar[list[str]] = ["sort_order", "name"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(roster_type__in=RosterType.values),
                name="roster_roster_type_in_vocabulary",
            ),
        ]


class RosterEntry(SharedMemoryModel):
    """
    Bridge table linking characters to rosters. This is the core way to distinguish
    playable characters (and major NPCs) from regular game objects.
    Character's current roster status (Active, Inactive, etc.) lives here.
    """

    character_sheet = models.OneToOneField(
        "arxii.CharacterSheet",
        on_delete=models.CASCADE,
        related_name="roster_entry",
        help_text="The character sheet for this roster entry.",
    )
    roster = models.ForeignKey(Roster, on_delete=models.CASCADE, related_name="entries")

    # Profile picture - references specific media from character's current tenure
    profile_picture = models.ForeignKey(
        "arxii.TenureMedia",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="profile_for_entries",
        help_text="Profile picture for this character",
    )

    def clean(self) -> None:
        """Validate that the worn picture is this character's: a tenure's or its own art."""
        super().clean()
        if self.profile_picture and self.profile_picture.owning_entry_id() != self.pk:
            raise ValidationError(
                {
                    "profile_picture": "The worn look must be this character's own picture.",
                },
            )

    # Movement tracking
    joined_roster = models.DateTimeField(auto_now_add=True)
    previous_roster = models.ForeignKey(
        Roster,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="former_entries",
    )

    last_puppeted = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When this character last entered the game world",
    )

    # Authored per character, NOT derived from the shelf (#2728). A character's
    # activity bar follows from the nature of the character and the authored
    # stories it is tied to, so it must survive the Available -> Active move that
    # approval performs — a shelf-level value would be flattened to whatever the
    # Active roster carries the moment anyone started playing. Staff edit it by
    # hand in the admin as a character's role changes.
    activity_requirement = models.CharField(
        max_length=4,
        choices=ActivityRequirement.choices,
        default=ActivityRequirement.HIGH,
        help_text=(
            "Inactivity bar for this character (#671, #2728). Governs which"
            " signals count — HIGH = any-persona IC action + account login;"
            " LOW = account login only — and whether an inactive character is"
            " auto-released (HIGH/LOW yes, NONE no). Every character is flagged"
            " INACTIVE at 30 days regardless; this decides the consequences."
        ),
    )

    # Staff notes
    gm_notes = models.TextField(blank=True)

    # Creation provenance — a viewable quality/trust signal (#1506). Set at creation:
    # self character-creation → PLAYER, staff add-to-roster → STAFF, a player-GM's
    # table character → GM_TABLE (with the authoring account + the table it was made for).
    creation_provenance = models.CharField(
        max_length=16,
        choices=CreationProvenance.choices,
        default=CreationProvenance.PLAYER,
        help_text="Who authored this character — a display-only quality/trust signal.",
    )
    created_by_account = models.ForeignKey(
        "accounts.AccountDB",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="authored_roster_entries",
        help_text="Account that authored this character (the GM, the staffer, or the player).",
    )
    created_for_table = models.ForeignKey(
        "arxii.GMTable",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="authored_roster_entries",
        help_text="For GM_TABLE provenance: the GM table this character was created for.",
    )

    # Custom manager
    objects = RosterEntryManager()

    # Timestamps
    created_date = models.DateTimeField(auto_now_add=True)
    updated_date = models.DateTimeField(auto_now=True)

    @cached_property
    def cached_tenures(self) -> list[RosterTenure]:
        """Cached list of tenures for this entry, newest first.

        Doubles as the fill target for bulk callers: a ``cached_property`` stores its
        value in the instance ``__dict__``, which is exactly where ``Prefetch(...,
        to_attr="cached_tenures")`` writes. So a caller that prefetches the relation
        primes this property directly and every ``current_tenure`` / ``first_tenure``
        read below it comes back free (the weekly activity sweep does this, #2728).

        Note the sort must agree between the two fill paths — the lazy one here and a
        prefetch queryset — which is why newest-first lives in
        ``RosterTenure.Meta.ordering`` rather than being restated at either site.
        """
        return list(self.tenures.all())

    @PrunedCachedProperty
    def cached_active_loans(self) -> list[NPCLoan]:
        """The ACTIVE loan of this character, in a list of at most one (#5642). Cleared by any
        ``NPCLoan`` write (``PopsParentRowsMixin``)."""
        return list(self.npc_loans.filter(status=NPCLoanStatus.ACTIVE).select_related("borrower"))

    def invalidate_tenure_cache(self) -> None:
        """Drop this instance's memoised tenures.

        Mandatory after any tenure mutation, and after any bulk fill, because
        ``SharedMemoryModel`` hands the *same* Python object back to the next reader:
        a list left here outlives the operation that produced it and would go on
        answering for the rest of the process (#2728).
        """
        self.__dict__.pop("cached_tenures", None)

    @property
    def current_tenure(self) -> RosterTenure | None:
        """Most recent tenure without an end date."""
        current = [tenure for tenure in self.cached_tenures if tenure.is_current]
        return current[0] if current else None

    @property
    def first_tenure(self) -> RosterTenure | None:
        """The first player's tenure (player_number=1), or None.

        Credit only. Who may act for the character is ``current_tenure`` (#5766).
        """
        return next(
            (t for t in self.cached_tenures if t.player_number == 1),
            None,
        )

    @property
    def accepts_applications(self) -> bool:
        """Return True if this character can accept applications."""
        return self.roster.allow_applications and self.current_tenure is None

    def move_to_roster(self, new_roster: Roster) -> None:
        """Move character to a different roster"""
        self.previous_roster = self.roster
        self.roster = new_roster
        self.joined_roster = timezone.now()
        self.save()

    def __str__(self) -> str:
        return f"{self.character_sheet.character.name} ({self.roster.name})"

    class Meta:
        verbose_name = "Roster Entry"
        verbose_name_plural = "Roster Entries"
