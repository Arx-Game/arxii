"""
Custom managers and querysets for the roster system.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

from django.db import models
from django.db.models import Q
from django.utils import timezone

from core.managers import ArxSharedMemoryQuerySet, GuardedSharedMemoryManager

if TYPE_CHECKING:
    from django.contrib.auth.models import AbstractBaseUser, AnonymousUser
    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB

    from evennia_extensions.models import PlayerData


def open_tenure_q(tenures: str = "tenures", /, **tenure_lookups: object) -> Q:
    """The one definition of "has an open tenure" (#5585).

    ``tenures`` is the lookup path from the queried model to ``RosterTenure`` rows, and
    ``tenure_lookups`` narrow that same tenure (``player_data__account=account``). Every
    condition sits in one ``Q``, so one ``filter()`` applies them all to the same tenure row.
    Callers outside this package use ``world.roster.selectors.played_by`` and
    ``current_tenure``, or the ``RosterEntry`` queryset methods below.
    """
    lookups = {f"{tenures}__{name}": value for name, value in tenure_lookups.items()}
    return Q(**{f"{tenures}__end_date__isnull": True}, **lookups)


class RosterEntryQuerySet(ArxSharedMemoryQuerySet):
    """Custom queryset for RosterEntry with filtering methods."""

    def active_rosters(self) -> RosterEntryQuerySet:
        """Filter to only entries in active rosters."""
        return self.filter(roster__is_active=True)

    def on_public_active_roster(self) -> RosterEntryQuerySet:
        """Entries on the Active roster, when players may see that roster.

        Narrower than ``active_rosters``, which takes every roster in use, of any type.
        """
        from world.roster.models.choices import RosterType  # noqa: PLC0415

        return self.filter(roster__roster_type=RosterType.ACTIVE, roster__is_public=True)

    def available_characters(self) -> RosterEntryQuerySet:
        """Entries on an applications-open roster that nobody is currently playing.

        The "currently played" set is an explicit subquery, NOT
        ``.exclude(tenures__end_date__isnull=True)``. That form compiles to a
        LEFT OUTER JOIN inside the NOT EXISTS, so an entry with *no* tenures
        yields a joined row whose ``end_date`` is NULL, matches the condition,
        and gets excluded — silently hiding every never-played character, which
        is exactly the population an Available roster exists to offer (#2728).
        """
        from world.roster.models.tenures import RosterTenure  # noqa: PLC0415

        currently_played = RosterTenure.objects.filter(end_date__isnull=True).values(
            "roster_entry_id",
        )
        return self.filter(roster__allow_applications=True).exclude(pk__in=currently_played)

    def exclude_dormant(self) -> RosterEntryQuerySet:
        """Exclude characters with any non-ACTIVE/non-ALIVE state (#671).

        Broader than the deprecated ``exclude_frozen()`` — also filters out
        HIATUS, INACTIVE, CAPTURED, COMA, RETIRED, DEAD. Used by skills and
        any other consumer that should not progress on dormant characters.
        """
        from world.character_sheets.types import ActivityState, LifecycleState  # noqa: PLC0415

        return self.filter(
            character_sheet__activity_state=ActivityState.ACTIVE,
            character_sheet__lifecycle_state=LifecycleState.ALIVE,
        )

    def by_roster_type(self, roster_type: str) -> RosterEntryQuerySet:
        """Filter by the roster's typed key (#2728), never its display name."""
        return self.filter(roster__roster_type=roster_type)

    def exclude_roster_types(self, roster_types: list[str]) -> RosterEntryQuerySet:
        """Exclude specific roster types, matched by typed key (#2728)."""
        return self.exclude(roster__roster_type__in=roster_types)

    def for_account(self, user: AccountDB) -> RosterEntryQuerySet:
        """Active roster entries for a user account (current tenures only)."""
        return self.currently_played(player_data__account=user)

    def currently_played(self, **tenure_lookups: object) -> RosterEntryQuerySet:
        """Entries somebody plays now; ``tenure_lookups`` narrow that open tenure."""
        return self.filter(open_tenure_q(**tenure_lookups))

    def listed_for(self, user: AbstractBaseUser | AnonymousUser) -> RosterEntryQuerySet:
        """Entries ``user`` may read about: all but other people's NPC-shelf entries (#3426).

        Staff see every entry. Anyone else sees an NPC-shelf entry only when they hold an
        active tenure on it, or own it (``created_by_account``: a GM's story NPC, a template
        included, #4418). ``RosterViewSet`` hides the shelf itself
        (``Roster.is_public=False``, #2728); this hides the rows on it, so an unrevealed
        story's cast is not named.
        """
        from world.roster.models.choices import RosterType  # noqa: PLC0415
        from world.roster.models.tenures import RosterTenure  # noqa: PLC0415

        if user.is_staff:
            return self
        hidden = Q(roster__roster_type=RosterType.NPC)
        if user.is_authenticated:
            held = RosterTenure.objects.filter(
                player_data__account=user, start_date__isnull=False, end_date__isnull=True
            ).values("roster_entry_id")
            hidden &= ~Q(pk__in=held) & ~Q(created_by_account=user)
        return self.exclude(hidden)

    def playable_by(self, user: AccountDB) -> RosterEntryQuerySet:
        """Entries ``user`` may play: current tenures minus NPCs lent away, plus loans (#4418).

        The same rule as ``npc_lending.playable_entries``, in one query for a caller
        that holds no loans already (``Account.cached_roster_entries``, read on
        every interaction-list request with a cold cache). Subqueries rather than
        joins, so a held entry with several loans needs no ``DISTINCT``;
        ``roster_entry_id`` is never NULL, so the ``NOT IN`` is safe.
        """
        from world.roster.constants import NPCLoanStatus  # noqa: PLC0415
        from world.roster.models.npc_lending import NPCLoan  # noqa: PLC0415
        from world.roster.models.tenures import RosterTenure  # noqa: PLC0415

        held = RosterTenure.objects.filter(player_data__account=user, end_date__isnull=True).values(
            "roster_entry_id"
        )
        active = NPCLoan.objects.filter(status=NPCLoanStatus.ACTIVE)
        borrowed = active.filter(borrower=user).values("roster_entry_id")
        lent_away = active.exclude(borrower=user).values("roster_entry_id")
        return self.filter(models.Q(pk__in=held) | models.Q(pk__in=borrowed)).exclude(
            pk__in=lent_away
        )

    def actively_overseen(self) -> RosterEntryQuerySet:
        """Entries whose character has at least one active story at an
        active (non-archived) GM table.

        Used for default roster browsing so players only see characters
        with a committed GM. The "show all" toggle bypasses this filter.
        """
        from world.gm.constants import GMTableStatus  # noqa: PLC0415

        return self.filter(
            character_sheet__story_participations__is_active=True,
            character_sheet__story_participations__story__primary_table__isnull=False,
            character_sheet__story_participations__story__primary_table__status=GMTableStatus.ACTIVE,
        ).distinct()

    def character_ids(self) -> models.QuerySet:
        """Return character PKs as a lazy subquery (not evaluated).

        Use for __in filters to let Django compose as a SQL subquery.
        CharacterSheet shares its PK with ObjectDB, so character_sheet_id is
        equivalent to character_id.
        """
        return self.values_list("character_sheet_id", flat=True)

    def exclude_characters_for_player(self, player_data: PlayerData) -> RosterEntryQuerySet:
        """Exclude characters player has access to or pending applications."""
        # Characters player is already playing
        current_chars = player_data.get_available_characters()
        queryset = self

        if current_chars:
            queryset = queryset.exclude(character_sheet__character__in=current_chars)

        # Characters with pending applications from this player
        pending_apps = player_data.applications.filter(status="pending").values_list(
            "character_id",
            flat=True,
        )
        if pending_apps:
            queryset = queryset.exclude(character_sheet_id__in=pending_apps)

        return queryset


class RosterEntryManager(GuardedSharedMemoryManager):
    """Custom manager for RosterEntry."""

    def get_queryset(self) -> RosterEntryQuerySet:
        return RosterEntryQuerySet(self.model, using=self._db)

    def active_rosters(self) -> RosterEntryQuerySet:
        return self.get_queryset().active_rosters()

    def on_public_active_roster(self) -> RosterEntryQuerySet:
        return self.get_queryset().on_public_active_roster()

    def available_characters(self) -> RosterEntryQuerySet:
        return self.get_queryset().available_characters()

    def exclude_dormant(self) -> RosterEntryQuerySet:
        return self.get_queryset().exclude_dormant()

    def by_roster_type(self, roster_type: str) -> RosterEntryQuerySet:
        return self.get_queryset().by_roster_type(roster_type)

    def exclude_roster_types(self, roster_types: list[str]) -> RosterEntryQuerySet:
        return self.get_queryset().exclude_roster_types(roster_types)

    def for_account(self, user: AccountDB) -> RosterEntryQuerySet:
        return self.get_queryset().for_account(user)

    def currently_played(self, **tenure_lookups: object) -> RosterEntryQuerySet:
        return self.get_queryset().currently_played(**tenure_lookups)

    def listed_for(self, user: AbstractBaseUser | AnonymousUser) -> RosterEntryQuerySet:
        return self.get_queryset().listed_for(user)

    def playable_by(self, user: AccountDB) -> RosterEntryQuerySet:
        return self.get_queryset().playable_by(user)

    def actively_overseen(self) -> RosterEntryQuerySet:
        return self.get_queryset().actively_overseen()

    def exclude_characters_for_player(self, player_data: PlayerData) -> RosterEntryQuerySet:
        return self.get_queryset().exclude_characters_for_player(player_data)


class RosterApplicationQuerySet(ArxSharedMemoryQuerySet):
    """Custom queryset for RosterApplication."""

    def pending(self) -> RosterApplicationQuerySet:
        """Get all pending applications."""
        return self.filter(status="pending")

    def for_character(self, character: ObjectDB) -> RosterApplicationQuerySet:
        """Get all applications for a specific character (pk-shared with the sheet)."""
        return self.filter(character_id=character.pk)

    def for_player(self, player_data: PlayerData) -> RosterApplicationQuerySet:
        """Get all applications by a specific player."""
        return self.filter(player_data=player_data)

    def approved(self) -> RosterApplicationQuerySet:
        """Get all approved applications."""
        return self.filter(status="approved")

    def denied(self) -> RosterApplicationQuerySet:
        """Get all denied applications."""
        return self.filter(status="denied")


class RosterApplicationManager(GuardedSharedMemoryManager):
    """Custom manager for RosterApplication."""

    def get_queryset(self) -> RosterApplicationQuerySet:
        return RosterApplicationQuerySet(self.model, using=self._db)

    def pending(self) -> RosterApplicationQuerySet:
        return self.get_queryset().pending()

    def for_character(self, character: ObjectDB) -> RosterApplicationQuerySet:
        return self.get_queryset().for_character(character)

    def for_player(self, player_data: PlayerData) -> RosterApplicationQuerySet:
        return self.get_queryset().for_player(player_data)

    def approved(self) -> RosterApplicationQuerySet:
        return self.get_queryset().approved()

    def denied(self) -> RosterApplicationQuerySet:
        return self.get_queryset().denied()

    def awaiting_review(self) -> RosterApplicationQuerySet:
        """Get pending applications ordered by application date"""
        return self.pending().order_by("applied_date")

    def recently_reviewed(self, days: int = 7) -> RosterApplicationQuerySet:
        """Get applications reviewed in the last N days"""
        cutoff_date = timezone.now() - timedelta(days=days)
        return self.get_queryset().filter(reviewed_date__gte=cutoff_date).exclude(status="pending")


class RosterTenureQuerySet(ArxSharedMemoryQuerySet):
    """Custom queryset for RosterTenure."""

    def current(self) -> RosterTenureQuerySet:
        """Get current (active) tenures."""
        return self.filter(end_date__isnull=True)

    def ended(self) -> RosterTenureQuerySet:
        """Get ended tenures."""
        return self.filter(end_date__isnull=False)

    def for_player(self, player_data: PlayerData) -> RosterTenureQuerySet:
        """Get tenures for a specific player."""
        return self.filter(player_data=player_data)

    def for_character(self, character: ObjectDB) -> RosterTenureQuerySet:
        """Get tenures for a specific character."""
        return self.filter(character=character)


class RosterTenureManager(GuardedSharedMemoryManager):
    """Custom manager for RosterTenure."""

    def get_queryset(self) -> RosterTenureQuerySet:
        return RosterTenureQuerySet(self.model, using=self._db)

    def current(self) -> RosterTenureQuerySet:
        return self.get_queryset().current()

    def ended(self) -> RosterTenureQuerySet:
        return self.get_queryset().ended()

    def for_player(self, player_data: PlayerData) -> RosterTenureQuerySet:
        return self.get_queryset().for_player(player_data)

    def for_character(self, character: ObjectDB) -> RosterTenureQuerySet:
        return self.get_queryset().for_character(character)
