"""Shared API permission classes."""

from typing import TYPE_CHECKING, Any

from rest_framework import permissions
from rest_framework.exceptions import NotFound, ParseError
from rest_framework.request import Request
from rest_framework.views import APIView

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.roster.models import RosterEntry


class IsCharacterOwner(permissions.BasePermission):
    """Validates the requesting account may play the character identified by
    'character_id' in the URL kwargs.

    The same rule as puppeting (#4418): the account's playable entries
    (``Account.cached_roster_entries``, ``RosterEntry.objects.playable_by``), so a
    Guide borrowing a lent NPC may act as it from the web, and its owner may not
    while it is lent. Before this a lent NPC's every web dispatch was a 403.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        if request.user.is_staff:
            return True
        character_id = view.kwargs.get("character_id")
        if character_id is None:
            return False
        return account_may_play(request.user, int(character_id))


#: The query parameter that names the character a page is about.
CHARACTER_SHEET_PARAM = "character_sheet"


def account_may_play(user: Any, character_id: int) -> bool:
    """Whether a non-staff ``user`` may play the character ``character_id`` now (#4418).

    ``IsCharacterOwner``'s rule, shared with a read that must answer the same
    question for a character named in its query (#4929).
    """
    try:
        entries = user.cached_roster_entries
    except AttributeError:
        return False
    entry = next((e for e in entries if e.character_sheet_id == character_id), None)
    if entry is None:
        return False
    tenure = entry.current_tenure
    if tenure is not None and tenure.player_data.account_id == user.pk:
        # The account's own character: only once its tenure has begun.
        return tenure.start_date is not None
    # Someone else holds it, so an ACTIVE loan to this account put it in the list.
    return True


def acting_entries(user: Any) -> "list[RosterEntry]":
    """The roster entries of the characters ``user`` can act as now (#5593).

    The one rule for who a request may act as: a character the account may play
    (``account_may_play``: a tenure that has begun, or a loan) and that the Hall offers
    (``Account.get_available_roster_entries``: an active roster, not retired). The
    ``X-Character-ID`` header, the saved selection behind a request with no header, the
    account payload's character list and ``PlaysCatalogSheet`` all ask here.
    """
    return [
        entry
        for entry in user.get_available_roster_entries()
        if account_may_play(user, entry.character_sheet_id)
    ]


def acting_entry(user: Any, character_id: int | None) -> "RosterEntry | None":
    """The roster entry of ``character_id`` when ``user`` can act as that character now."""
    return next(
        (entry for entry in acting_entries(user) if entry.character_sheet_id == character_id),
        None,
    )


def readable_sheet_ids(user: Any) -> "frozenset[int]":
    """The character sheets whose side of a fight or group ritual ``user`` may read.

    The characters the account plays (``played_character_sheet_ids``) and those it can act
    as now (``acting_entries``), so the borrower of a lent NPC reads what they act on. Empty
    for a signed-out user. What a request may DO is narrower: the acting character alone.
    """
    try:
        played = user.played_character_sheet_ids
    except AttributeError:
        return frozenset()
    return played | {entry.character_sheet_id for entry in acting_entries(user)}


def query_character_sheet_id(request: Request) -> int:
    """The ``character_sheet`` query parameter as a pk, or a 400 when it is missing or malformed.

    ASCII digits only: ``str.isdigit`` alone accepts characters such as "²" that ``int``
    refuses, which would be a 500.
    """
    raw = request.query_params.get(CHARACTER_SHEET_PARAM, "")
    if not (raw.isascii() and raw.isdigit()) or int(raw) == 0:
        msg = "character_sheet is required."
        raise ParseError(msg)
    return int(raw)


def named_sheet(request: Request) -> "CharacterSheet":
    """The character sheet the request is about: the row ``?character_sheet=<id>`` names.

    The view lists ``PlaysCatalogSheet``, which has already refused a malformed id (400)
    and a character the requester may not play (404), so a sheet that does not exist is the
    only refusal left: a 404.
    """
    from django.shortcuts import get_object_or_404  # noqa: PLC0415

    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

    return get_object_or_404(CharacterSheet, pk=query_character_sheet_id(request))


class PlaysCatalogSheet(permissions.BasePermission):
    """The ``character_sheet`` a request names is a character the requester can act as (#5593).

    For a character's own pages (her goals, her likes and struggles, her journals, her path
    intent, her heat), which the sheet page shows for any of the player's characters. The
    rule is ``acting_entry``, the one the ``X-Character-ID`` header is held to, and staff
    get no pass: nobody reads or writes these for a character they do not play. A malformed
    id is a 400; any other sheet is a 404.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        if acting_entry(request.user, query_character_sheet_id(request)) is None:
            raise NotFound
        return True
