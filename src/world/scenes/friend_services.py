"""Service functions for the OOC friends list (#1727).

A trusted-RP-partner list (Block's positive twin), entirely separate from the IC relationship
tracker. Friendships are **per tenure on both sides** — re-roster-safe and alt-private — and the
friend end names the face that was shown (#5403): access, alerts and admission follow it alone.
Consumed by the login/logoff watch alerts and the ``FRIENDS_WHITELIST`` consent mode (#1698).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.db.models import Q

from world.scenes.models import Friendship
from world.scenes.name_search import worn_persona_of_sheet
from world.scenes.persona_display import identity_revealed_to_viewer

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from evennia_extensions.models import PlayerData
    from world.roster.models import RosterTenure
    from world.scenes.models import Persona

# Neutral and constant on purpose (#2996 Decision 2, mirrors journals.types.JournalError
# .UNAVAILABLE) — a rejection here can't leak that a block is involved: "not available to
# friend right now" has many innocent causes (no active tenure, moderation, ...). Never says
# "blocked."
_FRIEND_UNAVAILABLE = "That character is not available to add as a friend right now."


def public_face(tenure: RosterTenure) -> Persona:
    """The face a pick by tenure names: that character's own (the public roster entry)."""
    return tenure.roster_entry.character_sheet.primary_persona


def _friender_knows(friender_tenure: RosterTenure, face: Persona) -> bool:
    """Whether the friender may know which character is behind ``face``."""
    return identity_revealed_to_viewer(
        face, viewer_sheet=friender_tenure.roster_entry.character_sheet
    )


def _blocked(friender_tenure: RosterTenure, friend_tenure: RosterTenure) -> bool:
    """Whether an account-level Block sits between the two players, either direction (#2996).

    Fail-open when either side has no ``player_data`` (can't prove a block, so don't manufacture
    one) — mirrors every other #2996 seam's policy.
    """
    from world.scenes.block_services import account_block_active  # noqa: PLC0415

    friender_player = friender_tenure.player_data
    friend_player = friend_tenure.player_data
    if friender_player is None or friend_player is None:
        return False
    return account_block_active(player_a=friender_player, player_b=friend_player)


def _refused(friender_tenure: RosterTenure, friend_tenure: RosterTenure, face: Persona) -> bool:
    """Whether a block refuses this add out loud.

    Someone who blocked this player is refused only for the character she named: a refusal for
    another one would tell her that the same person plays it (ADR-6074).
    """
    from world.scenes.block_services import active_blocks  # noqa: PLC0415

    friender_id, friend_id = friender_tenure.player_data_id, friend_tenure.player_data_id
    return (
        active_blocks()
        .filter(
            Q(owner_id=friend_id, blocked_player_id=friender_id)
            | Q(owner_id=friender_id, blocked_player_id=friend_id, blocked_persona=face),
            account_level=True,
        )
        .exists()
    )


def add_friend(
    *, friender_tenure: RosterTenure, friend_tenure: RosterTenure, face: Persona | None = None
) -> Friendship:
    """Mark ``face`` (default: the character's own) as a friend of ``friender_tenure``
    (idempotent).

    An account-level Block rejects the add with a shared neutral failure before anything is
    written (#2996 Decision 2). It never does so where the rejection would say who is under a
    face (#5403) or that a blocked player plays this character too (ADR-6074). Such a row is
    written and counts for nothing while the block stands.
    """
    face = face or public_face(friend_tenure)
    if _friender_knows(friender_tenure, face) and _refused(friender_tenure, friend_tenure, face):
        raise ValidationError(_FRIEND_UNAVAILABLE)
    friendship, _ = Friendship.objects.get_or_create(
        friender_tenure=friender_tenure, friend_tenure=friend_tenure, friend_persona=face
    )
    return friendship


def add_friend_all_characters(
    *, player_data: PlayerData, friend_tenure: RosterTenure, face: Persona | None = None
) -> int:
    """Fan out a friend designation across **all the player's current characters** (#1727).

    The opt-in "friend from all my characters" — one ``Friendship`` row per active tenure the player
    holds (idempotent), each independently removable. Returns the number of the player's tenures.

    Loops through ``add_friend`` per tenure (#2996) rather than writing ``Friendship`` rows
    directly — the fan-out gets the same account-block gate as the single-add path for free,
    with no separate check to keep in sync. The block test is player-level (not tenure-level),
    so it resolves identically for every one of the player's tenures — a blocked pair fails on
    the very first tenure, before any row is written.
    """
    from world.roster.models import RosterTenure  # noqa: PLC0415

    tenures = list(
        RosterTenure.objects.filter(player_data=player_data, end_date__isnull=True).exclude(
            pk=friend_tenure.pk
        )
    )
    for tenure in tenures:
        add_friend(friender_tenure=tenure, friend_tenure=friend_tenure, face=face)
    return len(tenures)


def _rows_naming(
    friender_tenure: RosterTenure, friend_tenure: RosterTenure, face: Persona
) -> list[Friendship]:
    return [
        row
        for row in friender_tenure.cached_friendships_made
        if row.friend_tenure_id == friend_tenure.pk and row.friend_persona_id == face.pk
    ]


def remove_friend(
    *, friender_tenure: RosterTenure, friend_tenure: RosterTenure, face: Persona | None = None
) -> None:
    """Drop this friend designation from one character (the friender's others stay)."""
    for row in _rows_naming(friender_tenure, friend_tenure, face or public_face(friend_tenure)):
        row.delete()


def is_friend(
    *, owner_tenure: RosterTenure, friend_tenure: RosterTenure, face: Persona | None = None
) -> bool:
    """Has ``owner_tenure`` friended the face ``friend_tenure``'s character shows?

    The #1698 FRIENDS_WHITELIST predicate. ``face`` defaults to the face worn now; a
    friendship with one face says nothing about another (#5403).
    """
    face = face or worn_persona_of_sheet(friend_tenure.roster_entry.character_sheet)
    if face is None or not _rows_naming(owner_tenure, friend_tenure, face):
        return False
    return not _blocked(owner_tenure, friend_tenure)


def friender_accounts(friend_tenure: RosterTenure, face: Persona) -> list:
    """The accounts whose current characters have friended ``face`` — who a watch alert tells."""
    from world.roster.models import RosterTenure  # noqa: PLC0415

    friender_tenures = (
        RosterTenure.objects.filter(
            friendships_made__friend_tenure=friend_tenure,
            friendships_made__friend_persona=face,
            end_date__isnull=True,
        )
        .select_related("player_data__account")
        .distinct()
    )
    accounts: dict[int, object] = {}
    for friender in friender_tenures:
        account = friender.player_data.account
        if account is None:
            continue
        if _blocked(friender, friend_tenure):
            continue
        accounts.setdefault(account.pk, account)
    return list(accounts.values())


def notify_friends_of_status(character: ObjectDB, *, online: bool) -> None:
    """Alert online frienders that this face has come online / gone offline — the watch list.

    A friend watches a **face** of a character's current tenure: the alert goes out only while
    the character wears that face, under its name (#5403). On puppet/unpuppet we notify the
    *players* who friended it — OOC, to their account (``msg`` to an offline account is a
    harmless no-op, so offline frienders simply don't see it). Only **active** friender tenures
    count (a friender who re-rostered away no longer watches). Best-effort: a notification failure
    must never break login/logout.
    """
    from evennia.utils.logger import log_trace  # noqa: PLC0415

    try:
        sheet = character.sheet_data
        entry = sheet.roster_entry
        tenure = entry.current_tenure if entry is not None else None
        face = worn_persona_of_sheet(sheet)
        if tenure is None or face is None:
            return
        verb = "has come online" if online else "has gone offline"
        message = f"|w[Friends]|n {face.name} {verb}."
        for account in friender_accounts(tenure, face):
            account.msg(message)
    except Exception:  # noqa: BLE001 — best-effort watch alert; never break the login hook (#1164)
        log_trace(f"friend watch-alert failed for {character}")
