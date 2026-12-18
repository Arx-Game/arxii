"""
Roster selector functions.

Shared utilities for resolving accounts from characters via roster tenure,
plus planned selector functions for character application filtering.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser
from django.db.models import Q, QuerySet
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB

from world.character_sheets.models import CharacterSheet
from world.roster.managers import open_tenure_q
from world.roster.models import RosterEntry, RosterTenure


def current_tenure(sheet: str = "character_sheet", /, **tenure_lookups: object) -> Q:
    """A filter for rows whose character somebody plays now.

    ``sheet`` is the lookup path from the queried model to its ``CharacterSheet``: the default
    suits a model with a ``character_sheet`` foreign key, and ``""`` is ``CharacterSheet``
    itself. ``tenure_lookups`` narrow that same open tenure
    (``player_data_id__in=blocked_ids``). OR-ed with another ``Q`` the join turns into a left
    join, where a character with no tenure also reads as "end date is null": pass
    ``pk__isnull=False`` there.

    Never pass this to ``exclude()``. Django tests each condition of an ``exclude()`` against
    a different tenure row, so "an open tenure" and "a tenure of a blocked player" stop being
    the same tenure. Exclude with ``sheets_played_by_players``.
    """
    tenures = f"{sheet}__roster_entry__tenures" if sheet else "roster_entry__tenures"
    return open_tenure_q(tenures, **tenure_lookups)


def played_by(account: AbstractBaseUser | AnonymousUser, sheet: str = "character_sheet") -> Q:
    """A filter for rows whose character ``account`` plays now. ``sheet`` as in ``current_tenure``.

    This is the one place that walks sheet -> roster entry -> open tenure -> player -> account
    (#5585). ``Covenant.objects.filter(played_by(user, "memberships__character_sheet"))``.
    """
    return current_tenure(sheet, player_data__account=account)


def sheets_played_by_players(
    player_ids: Iterable[int],
) -> QuerySet[RosterEntry, dict[str, Any]]:
    """The sheets that one of ``player_ids`` plays now, as a subquery of sheet ids.

    For hiding rows by who plays their character now:
    ``queryset.exclude(author__in=sheets_played_by_players(blocked_ids))``. A player who gave
    the character up is not its player, so a block on them hides nothing of that character.
    """
    return RosterEntry.objects.currently_played(player_data_id__in=player_ids).values(
        "character_sheet_id"
    )


def get_account_for_character(character: ObjectDB) -> AccountDB | None:
    """Get the account currently playing this character via roster tenure.

    Args:
        character: An ObjectDB instance (Evennia character).

    Returns the account or None if no active tenure.
    """
    tenure = (
        RosterTenure.objects.filter(
            roster_entry__character_sheet__character=character,
            end_date__isnull=True,
        )
        .select_related("player_data__account")
        .first()
    )
    if tenure is None:
        return None
    return tenure.player_data.account


def active_player_character_sheets() -> list[CharacterSheet]:
    """Return every CharacterSheet whose roster_entry has a current (unended) tenure.

    "Current tenure" means a RosterTenure with end_date__isnull=True, matching
    the RosterTenure.is_current property definition (tenures.py:117).

    Filters on tenure pk__isnull=False to avoid the LEFT JOIN / NULL ambiguity
    (a sheet with no tenures would otherwise pass the end_date__isnull=True check).

    Returns a de-duplicated list in a single query; no queries-in-loops.
    """
    return list(
        CharacterSheet.objects.filter(current_tenure("", pk__isnull=False))
        .select_related("roster_entry")
        .distinct()
    )
