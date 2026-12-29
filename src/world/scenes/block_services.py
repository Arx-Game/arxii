"""Block resolution + lifecycle (#1278, slice 1).

An account-level block, the player-facing default, keeps two *players* apart: every character
either of them plays now is hidden from the other (ADR-6074). A block on one face stays between
those two faces.

The coded enforcement primitive the rest of the system will call: "is there an active block
between these two (player, persona) sides?" Block is mutual — it hides each side from the other —
and keyed on PlayerData (account), so it follows the *person* across re-rosters.

Slice 1 added resolution + lifecycle; slice 2 wired the **profile gate**
(``sheet_blocked_for_viewer``); slice 3 wired the **scene target picker**, since replaced by
``social_control_excluded_target_ids`` read in the social-action refusal (#5412); slice 4 wired
**feed visibility** (``hidden_persona_ids_for_viewer`` → the interaction feed excludes the blocked
party's content).
The Mute sibling, the awareness/flag + generic "Character Has You Blocked" surface, and the cron
job remain follow-up slices.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from django.db.models import Q, QuerySet
from django.utils import timezone

from world.scenes.models import Block, Mute

if TYPE_CHECKING:
    from datetime import datetime

    from evennia.objects.models import ObjectDB

    from evennia_extensions.models import PlayerData
    from world.character_sheets.models import CharacterSheet
    from world.scenes.models import BlockContactFlag, Persona


# How long a lifted block stays active (#1278).
_UNBLOCK_GRACE = timedelta(hours=1)

# How long after a block ends the same character cannot be blocked again (ADR-6074).
REBLOCK_COOLDOWN = timedelta(days=7)


def active_blocks() -> QuerySet[Block]:
    """Blocks not past their lift grace window (#1278)."""
    return Block.objects.filter(
        Q(pending_removal_at__isnull=True) | Q(pending_removal_at__gt=timezone.now())
    )


def coded_block_active(
    *,
    player_a: PlayerData,
    persona_a: Persona | None,
    player_b: PlayerData,
    persona_b: Persona | None,
) -> bool:
    """True if an active coded block sits between these two (player, persona) sides (#1278).

    Symmetric: a block hides each side from the other, so the order of the arguments does not
    matter. An ``account_level`` block matches every face of the two players (ADR-6074). A
    block on one face matches the **exact blocked persona** met by the exact blocker persona.
    Keyed on PlayerData, so a character now played by a *different* person does not match (the
    block follows the original player).
    """
    candidates = active_blocks().filter(
        Q(owner=player_a, blocked_player=player_b) | Q(owner=player_b, blocked_player=player_a)
    )

    for block in candidates:
        if block.account_level:
            return True
        # Orient the provided sides against this row: which one is the blocked player?
        if block.blocked_player_id == player_b.pk:
            blocked_face, blocker_face = persona_b, persona_a
        else:
            blocked_face, blocker_face = persona_a, persona_b

        # When the row names an exact blocked face, that face must be the one involved.
        if block.blocked_persona_id is not None and (
            blocked_face is None or blocked_face.pk != block.blocked_persona_id
        ):
            continue
        # The blocker's face must match too.
        if block.blocker_persona_id is not None and (
            blocker_face is None or blocker_face.pk != block.blocker_persona_id
        ):
            continue
        return True
    return False


def account_block_active(*, player_a: PlayerData, player_b: PlayerData) -> bool:
    """True if an active account-level Block sits between these two players, either way (#2996).

    The account-first query seam: unlike ``coded_block_active`` this ignores persona entirely —
    it's the "does either account block the other, account-wide" check every OOC seam (mail,
    journal reactions, event invites, kudos, friend adds, ...) calls. Extends
    ``coded_block_active``'s idmapper-friendly ``active_blocks().filter(...).exists()`` idiom;
    one indexed query.
    """
    return (
        active_blocks()
        .filter(
            Q(owner=player_a, blocked_player=player_b, account_level=True)
            | Q(owner=player_b, blocked_player=player_a, account_level=True)
        )
        .exists()
    )


def blocked_player_ids_for(player: PlayerData) -> set[int]:
    """Account-level Block partner ids for this player, either direction (#2996).

    The set-shaped sibling of ``account_block_active`` — the four write-then-filter delivery
    seams (mail inbox, event invitation visibility, ...) need to exclude every row from a
    blocked partner in one queryset filter rather than call ``account_block_active`` per
    candidate row. Same active-block window and ``account_level=True`` policy as
    ``account_block_active`` — no new semantics, just batched.
    """
    pairs = (
        active_blocks()
        .filter(Q(owner=player, account_level=True) | Q(blocked_player=player, account_level=True))
        .values_list("owner_id", "blocked_player_id")
    )
    ids: set[int] = set()
    for owner_id, blocked_player_id in pairs:
        ids.add(blocked_player_id if owner_id == player.pk else owner_id)
    return ids


def lift_block(block: Block, *, finalize_at: datetime) -> Block:
    """Begin lifting a block — it stays active until ``finalize_at`` (the next cron tick) (#1278).

    Deliberately delayed: an immediately-cleared block lets someone lift it, get a last word in,
    and re-block. ``finalize_expired_blocks`` removes it once the grace period elapses. Pass the
    timestamp in (the runtime forbids ``timezone.now()`` defaults in importable module code paths
    that must stay deterministic — callers compute the cron tick).
    """
    block.pending_removal_at = finalize_at
    block.save(update_fields=["pending_removal_at"])
    return block


def finalize_expired_blocks(*, now: datetime) -> int:
    """Delete ended blocks once their cooldown has passed too (cron entry point) (#1278).

    A block stops working at ``pending_removal_at`` with no help from this sweep. Its row is
    kept for ``REBLOCK_COOLDOWN`` after that, because it is what ``create_block`` reads to
    refuse blocking the same character again. Returns the number removed. ``now`` is passed in
    so the caller (the cron job) controls the clock.
    """
    expired = Block.objects.filter(pending_removal_at__lte=now - REBLOCK_COOLDOWN)
    count = expired.count()
    expired.delete()
    return count


def sheet_blocked_for_viewer(*, viewer_account: Any, sheet: CharacterSheet) -> bool:
    """True if an active block hides this character's *sheet* from this viewer (#1278).

    The no-persona-pair surface (viewing a profile / OOC sheet): the viewer isn't presenting a
    face toward the sheet, so resolution is keyed on the *sheet's* personas rather than a pair.
    Both modes Apostate ratified are applied here:

    - **Persona-scoped (either direction):** the sheet hosts the exact blocked face (the viewer
      blocked this character) or the exact blocker face (this character blocked the viewer). Only
      *this* sheet is hidden — never the player's other characters — so the block cannot be used
      to derive their alts (the anti-derivation invariant).
    - **Account-level:** this sheet's current player has an ``account_level`` block against the
      viewer, so *all* of their characters are hidden. The other direction is left out on
      purpose: a blocker who could not open the sheets of the blocked player's *other*
      characters could list them by trying each one (ADR-6074).

    One indexed ``exists()`` query (the sheet's current player is read from the prefetched tenure).
    Staff bypass blocks (handled by the caller). Returns False for an anonymous viewer.
    """
    if viewer_account is None or not viewer_account.is_authenticated:
        return False

    # Persona-scoped, either direction — keyed on the viewer's account and only this sheet's faces.
    conditions = Q(owner__account=viewer_account, blocked_persona__character_sheet_id=sheet.pk) | Q(
        blocked_player__account=viewer_account, blocker_persona__character_sheet_id=sheet.pk
    )

    # Account-level block by this sheet's current player (read from the prefetched tenure).
    roster_entry = sheet.roster_entry_or_none
    current = roster_entry.current_tenure if roster_entry is not None else None
    if current is not None:
        conditions |= Q(
            owner=current.player_data,
            blocked_player__account=viewer_account,
            account_level=True,
        )

    return active_blocks().filter(conditions).exists()


def member_blocked_viewer(*, viewer_account: Any, member_sheet: CharacterSheet) -> bool:
    """True if the member's player has an active block against the viewer (#2086).

    The one-directional check for membership-list display: "this member blocked you."
    Unlike ``sheet_blocked_for_viewer`` (which is symmetric — either direction hides
    the sheet), this checks only the *member blocked the viewer* direction, because
    the placeholder should only appear for the blocked player, not for the blocker
    (who already knows the persona they blocked).

    Staff bypass: returns False for staff (they see real names everywhere).
    """
    if viewer_account is None or not viewer_account.is_authenticated:
        return False
    if viewer_account.is_staff:
        return False

    roster_entry = member_sheet.roster_entry
    current = roster_entry.current_tenure if roster_entry is not None else None
    if current is None:
        return False
    member_player = current.player_data

    # The member's player blocked the viewer's account — persona-scoped (the
    # member's face is the blocker) or account-level (all their faces block).
    return (
        active_blocks()
        .filter(Q(owner=member_player, blocked_player__account=viewer_account))
        .exists()
    )


def hidden_persona_ids_for_viewer(*, viewer_account: Any) -> set[int]:
    """Persona ids whose content is hidden from this viewer by an active block (#1278).

    For the scene feed / presence (no persona pair): neither side sees anything the other says
    or does. Persona-scoped blocks hide the exact blocked/blocker face; an ``account_level``
    block hides *all* the faces the other player plays now. Mutual.

    At most two queries — the viewer's active blocks, plus (only when an account-level block is
    present) the other players' current personas. Empty for an anonymous viewer; staff bypass is the
    caller's concern.
    """
    if viewer_account is None or not viewer_account.is_authenticated:
        return set()

    blocks = list(
        active_blocks().filter(
            Q(owner__account=viewer_account) | Q(blocked_player__account=viewer_account)
        )
    )
    if not blocks:
        return set()

    hidden: set[int] = set()
    hidden_player_ids: set[int] = set()
    # PlayerData's pk is its account_id, so owner_id/blocked_player_id == the account pk.
    viewer_pk = viewer_account.pk
    for block in blocks:
        viewer_is_blocker = block.owner_id == viewer_pk
        if block.account_level:
            hidden_player_ids.add(block.blocked_player_id if viewer_is_blocker else block.owner_id)
        elif viewer_is_blocker:
            if block.blocked_persona_id is not None:
                hidden.add(block.blocked_persona_id)
        elif block.blocker_persona_id is not None:
            hidden.add(block.blocker_persona_id)

    if hidden_player_ids:
        from world.roster.selectors import current_tenure  # noqa: PLC0415
        from world.scenes.models import Persona  # noqa: PLC0415

        hidden.update(
            Persona.objects.filter(
                current_tenure(player_data_id__in=hidden_player_ids)
            ).values_list("pk", flat=True)
        )
    return hidden


def account_ids_hiding_persona(persona: Persona) -> set[int]:
    """The inverse of ``hidden_persona_ids_for_viewer`` for one persona (#3299): the ids of
    every account whose hidden set holds ``persona``. For a write-then-push seam that must
    skip every reader a block hides the author's face from, in two queries instead of one per
    reader. PlayerData's pk is its account_id, so the ids are account pks."""
    from world.roster.models import RosterTenure  # noqa: PLC0415

    players = set(
        RosterTenure.objects.filter(
            roster_entry__character_sheet_id=persona.character_sheet_id, end_date__isnull=True
        ).values_list("player_data_id", flat=True)
    )
    blocks = active_blocks().filter(
        Q(account_level=False, blocked_persona=persona)
        | Q(account_level=False, blocker_persona=persona)
        | Q(account_level=True, blocked_player_id__in=players)
        | Q(account_level=True, owner_id__in=players)
    )
    ids: set[int] = set()
    for block in blocks:
        is_blocked_side = (
            block.blocked_player_id in players
            if block.account_level
            else block.blocked_persona_id == persona.pk
        )
        ids.add(block.owner_id if is_blocked_side else block.blocked_player_id)
    return ids


def listeners_kept_from(persona: Persona, listeners: Iterable[ObjectDB]) -> set[int]:
    """The pks of ``listeners`` a block keeps from what ``persona`` says or does live (ADR-6074).

    The live twin of the feed's ``hidden_persona_ids_for_viewer`` exclusion. Staff bypass
    blocks, as everywhere. No query is made when nobody else here has a player.
    """
    accounts = {
        obj.pk: obj.account
        for obj in listeners
        if obj.pk != persona.character_sheet_id and obj.db_account_id is not None
    }
    if not accounts:
        return set()
    hiding = account_ids_hiding_persona(persona)
    return {pk for pk, account in accounts.items() if account.pk in hiding and not account.is_staff}


def characters_hidden_from(viewer_account: Any, characters: Iterable[ObjectDB]) -> set[int]:
    """The pks of ``characters`` a block keeps off this viewer's lists of who is about (ADR-6074).

    The room, ``who``, ``where`` and the people a picker offers. Read from the face each one
    wears, like every other block. Staff bypass blocks.
    """
    if viewer_account is None or viewer_account.is_staff:
        return set()
    hidden = hidden_persona_ids_for_viewer(viewer_account=viewer_account)
    if not hidden:
        return set()
    from world.scenes.name_search import worn_persona  # noqa: PLC0415

    return {
        character.pk
        for character in characters
        if (face := worn_persona(character)) is not None and face.pk in hidden
    }


def _sheet_player(sheet: CharacterSheet) -> PlayerData | None:
    """The PlayerData currently playing this character sheet, or None (#1278)."""
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    try:
        roster_entry = sheet.roster_entry
    except ObjectDoesNotExist:
        return None
    if roster_entry is None:
        return None
    current = roster_entry.current_tenure
    return current.player_data if current is not None else None


def persona_player(persona: Persona) -> PlayerData | None:
    """The PlayerData currently playing this persona's character, or None (#1278)."""
    return _sheet_player(persona.character_sheet)


def _block_matches_target(
    block: Block,
    *,
    target: Persona,
    initiator: Persona,
    target_player_id: int,
    initiator_player_id: int,
) -> bool:
    """Return whether a block candidate excludes the target persona."""
    if block.blocked_player_id == target_player_id:
        blocked_face_id, blocker_face_id = target.pk, initiator.pk
    elif block.owner_id == target_player_id and block.blocked_player_id == initiator_player_id:
        blocked_face_id, blocker_face_id = initiator.pk, target.pk
    else:
        return False
    if block.account_level:
        return True
    if block.blocked_persona_id is not None and block.blocked_persona_id != blocked_face_id:
        return False
    return block.blocker_persona_id is None or block.blocker_persona_id == blocker_face_id


def _block_excluded_target_ids(
    *,
    initiator_persona: Persona,
    initiator_player_id: int,
    targets: list[Persona],
    player_ids_by_sheet: dict[int, int],
    target_player_ids: set[int],
) -> set[int]:
    """Match existing symmetric Block scope against a target batch."""
    candidates = list(
        active_blocks().filter(
            Q(owner_id=initiator_player_id, blocked_player_id__in=target_player_ids)
            | Q(blocked_player_id=initiator_player_id, owner_id__in=target_player_ids)
        )
    )
    return {
        target.pk
        for target in targets
        if (
            (target_player_id := player_ids_by_sheet.get(target.character_sheet_id)) is not None
            and any(
                _block_matches_target(
                    block,
                    target=target,
                    initiator=initiator_persona,
                    target_player_id=target_player_id,
                    initiator_player_id=initiator_player_id,
                )
                for block in candidates
            )
        )
    }


def _mute_excluded_target_ids(
    *,
    initiator_persona: Persona,
    targets: list[Persona],
    player_ids_by_sheet: dict[int, int],
    target_player_ids: set[int],
) -> set[int]:
    """Match existing one-way IC Mute scope against a target batch."""
    muted_owner_ids = set(
        Mute.objects.filter(
            owner_id__in=target_player_ids, mute_ic=True, muted_persona_id=initiator_persona.pk
        ).values_list("owner_id", flat=True)
    )
    return {
        target.pk
        for target in targets
        if player_ids_by_sheet.get(target.character_sheet_id) in muted_owner_ids
    }


def social_control_excluded_target_ids(
    *, initiator_persona: Persona, target_personas: Iterable[Persona]
) -> set[int]:
    """Return targets excluded by an active Block or IC Mute.

    Block remains symmetric and exact-face/account scoped. Mute remains one-way: the target's
    player must own an IC Mute naming the initiator face. The query work
    is batched for the full target list so callers do not issue one social-control query per name.
    Missing current players fail open, matching the existing Block and Mute service seams.

    Args:
        initiator_persona: The player-authored face making the interaction.
        target_personas: The resolved faces the interaction intends to target.

    Returns:
        Persona primary keys that must be refused before the interaction is written.
    """
    targets = list(target_personas)
    if not targets:
        return set()

    from world.roster.models import RosterTenure  # noqa: PLC0415

    sheet_ids = {initiator_persona.character_sheet_id} | {
        target.character_sheet_id for target in targets
    }
    player_ids_by_sheet = dict(
        RosterTenure.objects.filter(
            roster_entry__character_sheet_id__in=sheet_ids,
            end_date__isnull=True,
        ).values_list("roster_entry__character_sheet_id", "player_data_id")
    )
    initiator_player_id = player_ids_by_sheet.get(initiator_persona.character_sheet_id)
    if initiator_player_id is None:
        return set()

    target_player_ids = {
        player_id
        for target in targets
        if (player_id := player_ids_by_sheet.get(target.character_sheet_id)) is not None
    }
    if not target_player_ids:
        return set()

    excluded = _block_excluded_target_ids(
        initiator_persona=initiator_persona,
        initiator_player_id=initiator_player_id,
        targets=targets,
        player_ids_by_sheet=player_ids_by_sheet,
        target_player_ids=target_player_ids,
    )
    excluded.update(
        _mute_excluded_target_ids(
            initiator_persona=initiator_persona,
            targets=targets,
            player_ids_by_sheet=player_ids_by_sheet,
            target_player_ids=target_player_ids,
        )
    )
    return excluded


def closed_request_targets(
    *,
    sender_sheet: CharacterSheet,
    target_sheets: Iterable[CharacterSheet],
    flag: bool = False,
    scene: Any = None,
    unless: Callable[[CharacterSheet], bool] | None = None,
) -> list[CharacterSheet]:
    """The targets a block or an IC mute closes a request from ``sender_sheet`` to (#5846).

    Read from the faces the characters wear, never a face the caller names, so the answer
    cannot say who is under a mask. The requests that are not social actions ask it: trades,
    treatment, anima rituals and casts. An invitation is kept under the face it names, so it
    asks ``closed_request_faces`` about that face. Social actions ask through
    ``social_actions_closed_to_sender``. The closed sheets come back in the order given, and
    one block and mute read serves all of them. The caller words the refusal with
    ``NOT_RECEPTIVE_REFUSAL`` under the name the sender is shown for the first.
    """
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    faces = [active_persona_for_sheet(sheet) for sheet in target_sheets]
    closed = closed_request_faces(
        sender_sheet=sender_sheet, faces=faces, flag=flag, scene=scene, unless=unless
    )
    return [face.character_sheet for face in closed]


def closed_request_faces(
    *,
    sender_sheet: CharacterSheet,
    faces: Iterable[Persona],
    flag: bool = False,
    scene: Any = None,
    unless: Callable[[CharacterSheet], bool] | None = None,
) -> list[Persona]:
    """The ``faces`` a block or an IC mute closes a request from ``sender_sheet`` to (#5846).

    An invitation names a face its character may not wear now, and is judged by that face, as
    ``closed_waiting_ids`` judges it in the invited player's lists. Judged by the worn face,
    a refusal under the one named would say that the two are one person.

    ``flag`` tells staff of every player asked who has blocked the sender, refused or not: a
    block on one face lets a request through between two others, and only staff may know
    (``flag_blocked_contact_attempt``). A request passes it; a menu that only reads which rows
    to offer does not. ``unless`` exempts a sheet, and is asked only about one that would be
    closed or flagged.
    """
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    faces = list(faces)
    if not faces:
        return []
    sender = active_persona_for_sheet(sender_sheet)
    excluded = social_control_excluded_target_ids(initiator_persona=sender, target_personas=faces)
    blockers = _sheets_that_blocked(sender_sheet, faces) if flag else set()
    if unless is not None:
        faces = [
            face
            for face in faces
            if not (
                (face.pk in excluded or face.character_sheet_id in blockers)
                and unless(face.character_sheet)
            )
        ]
    for face in faces:
        if face.character_sheet_id in blockers:
            flag_blocked_contact_attempt(initiator_persona=sender, target_persona=face, scene=scene)
    return [face for face in faces if face.pk in excluded]


def _sheets_that_blocked(sender_sheet: CharacterSheet, faces: list[Persona]) -> set[int]:
    """Sheets behind ``faces`` whose player blocked the sender's player, whatever the faces."""
    sender_player = _sheet_player(sender_sheet)
    if sender_player is None:
        return set()
    from world.roster.selectors import sheets_played_by_players  # noqa: PLC0415

    blockers = active_blocks().filter(blocked_player=sender_player)
    return set(
        sheets_played_by_players(blockers.values_list("owner_id", flat=True))
        .filter(character_sheet_id__in={face.character_sheet_id for face in faces})
        .values_list("character_sheet_id", flat=True)
    )


def closed_waiting_ids(rows: Iterable[tuple[int, Persona | None, Persona]]) -> set[int]:
    """The waiting requests a block or an IC mute keeps out of their target's lists (#5846).

    Each row is ``(id, the sender's face, the face asked)``, as the request stored them; a row
    whose sender's face is gone has nobody to close it against. The
    rows stay in the database, and the sender's own lists are not filtered. The same Block and
    IC mute scope as ``social_control_excluded_target_ids``, read in three queries however
    many requests and senders there are, since a list has many senders and one reader.
    """
    rows = [(pk, sender, target) for pk, sender, target in rows if sender is not None]
    if not rows:
        return set()

    from world.roster.models import RosterTenure  # noqa: PLC0415

    player_ids_by_sheet = dict(
        RosterTenure.objects.filter(
            roster_entry__character_sheet_id__in={
                face.character_sheet_id for _pk, *faces in rows for face in faces
            },
            end_date__isnull=True,
        ).values_list("roster_entry__character_sheet_id", "player_data_id")
    )
    players = set(player_ids_by_sheet.values())
    blocks = list(active_blocks().filter(owner_id__in=players, blocked_player_id__in=players))
    mutes = list(Mute.objects.filter(owner_id__in=players, mute_ic=True))

    closed: set[int] = set()
    for pk, sender, target in rows:
        sender_player = player_ids_by_sheet.get(sender.character_sheet_id)
        target_player = player_ids_by_sheet.get(target.character_sheet_id)
        if sender_player is None or target_player is None:
            continue
        if any(
            {block.owner_id, block.blocked_player_id} == {sender_player, target_player}
            and _block_matches_target(
                block,
                target=target,
                initiator=sender,
                target_player_id=target_player,
                initiator_player_id=sender_player,
            )
            for block in blocks
        ) or any(
            mute.owner_id == target_player and mute.muted_persona_id == sender.pk for mute in mutes
        ):
            closed.add(pk)
    return closed


def org_join_blocked(*, joining_sheet: CharacterSheet, member_sheets: Any) -> bool:
    """True if an active block sits between the joining player and any member's player (#1278).

    The org/covenant gate: you can't join an org that holds a member who has blocked you (or whom
    you've blocked). Player-level — the block applies regardless of which face, since joining an org
    is an account-relevant, deliberate act; the joiner is told only generically (no name), so no
    identity is derivable. One query.
    """
    joining_player = _sheet_player(joining_sheet)
    if joining_player is None:
        return False
    member_player_ids = {
        player.pk for sheet in member_sheets if (player := _sheet_player(sheet)) is not None
    }
    member_player_ids.discard(joining_player.pk)
    if not member_player_ids:
        return False
    return (
        active_blocks()
        .filter(
            (Q(owner=joining_player) & Q(blocked_player_id__in=member_player_ids))
            | (Q(blocked_player=joining_player) & Q(owner_id__in=member_player_ids))
        )
        .exists()
    )


def create_block(
    *,
    blocker_account: Any,
    blocker_persona: Persona,
    blocked_persona: Persona,
    reason: str,
    account_level: bool = False,
) -> Block:
    """Block ``blocked_persona`` for the requesting account, persona→persona (#1278).

    ``reason`` is required (it's forwarded to staff). Idempotent per
    (owner, blocked_player, blocker_persona, blocked_persona) — re-blocking the same pair returns
    the existing row. Raises ValidationError if the target persona has no current player, or if
    the player's block on this character ended less than ``REBLOCK_COOLDOWN`` ago.

    The cooldown is about the character named, never the player behind it: refusing one of that
    player's other characters would say that the two are one person (ADR-6074).

    ``account_level`` defaults to False (the persona-narrow shape) so internal/test callers that
    don't pass it explicitly are unaffected. Player-facing entry points (``CmdBlock``,
    ``BlockViewSet.create``) pass ``account_level=True`` explicitly — that's the #2996 Decision 1
    account-first default; this function's own default stays narrow.
    """
    from django.core.exceptions import ValidationError  # noqa: PLC0415

    from evennia_extensions.models import PlayerData  # noqa: PLC0415

    blocker_player, _ = PlayerData.objects.get_or_create(account=blocker_account)
    blocked_player = persona_player(blocked_persona)
    if blocked_player is None:
        msg = "That character has no current player to block."
        raise ValidationError(msg)
    if blocked_player.pk == blocker_player.pk:
        msg = "You cannot block your own character."
        raise ValidationError(msg)

    now = timezone.now()
    ended = Block.objects.filter(
        owner=blocker_player,
        blocked_player=blocked_player,
        blocked_persona=blocked_persona,
        pending_removal_at__lte=now,
    )
    latest = ended.order_by("-pending_removal_at").first()
    if latest is not None and latest.pending_removal_at + REBLOCK_COOLDOWN > now:
        opens = latest.pending_removal_at + REBLOCK_COOLDOWN
        msg = (
            f"You lifted a block on {blocked_persona.name} recently, so you cannot block them "
            f"again until {opens:%B} {opens.day}. Until then you can mute them, or report them "
            "to staff if they are harassing you."
        )
        raise ValidationError(msg)
    ended.delete()

    block, created = Block.objects.get_or_create(
        owner=blocker_player,
        blocked_player=blocked_player,
        blocker_persona=blocker_persona,
        blocked_persona=blocked_persona,
        defaults={"reason": reason, "account_level": account_level, "pending_removal_at": None},
    )
    # ``defaults`` only apply on INSERT (the django_get_or_create gotcha). On a re-block (the row
    # already exists — the real path being a re-block within the unblock grace window) refresh the
    # staff-facing ``reason`` to the latest one rather than silently keeping the stale one (#1326).
    update_fields: list[str] = []
    # Blocking the player widens a block on the one face; a block is never narrowed this way.
    if account_level and not block.account_level:
        block.account_level = True
        update_fields.append("account_level")
    if not created and block.reason != reason:
        block.reason = reason
        update_fields.append("reason")
    # Re-blocking a pair mid-grace cancels the pending removal (it's active again).
    if block.pending_removal_at is not None:
        block.pending_removal_at = None
        update_fields.append("pending_removal_at")
    if update_fields:
        block.save(update_fields=update_fields)
    _refresh_room_of(blocker_persona)
    return block


def _refresh_room_of(persona: Persona) -> None:
    """Send the room's list again, so that the two sides of a new block drop off it at once."""
    room = persona.character_sheet.character.location
    if hasattr(room, "_broadcast_room_state"):
        room._broadcast_room_state()  # noqa: SLF001


def request_unblock(block: Block) -> Block:
    """Begin unblocking — the block stays active for ``_UNBLOCK_GRACE`` more (#1278).

    Deliberately delayed (lift → snipe → re-block guard). When it ends, ``REBLOCK_COOLDOWN``
    starts.
    """
    return lift_block(block, finalize_at=timezone.now() + _UNBLOCK_GRACE)


def share_block_account_wide(block: Block) -> Block:
    """Escalate a block on one face to a block between the two players (#1278, ADR-6074)."""
    if not block.account_level:
        block.account_level = True
        block.save(update_fields=["account_level"])
        if block.blocker_persona is not None:
            _refresh_room_of(block.blocker_persona)
    return block


def flag_blocked_contact_attempt(
    *,
    initiator_persona: Persona,
    target_persona: Persona,
    scene: Any = None,
) -> BlockContactFlag | None:
    """Record a blocked player's attempt to contact the blocker, for staff (#1278).

    Fires when an active block exists where the *target* blocked the *initiator* — i.e. a blocked
    player is reaching the blocker (typically via a non-blocked identity, since the coded block
    already stops the exact pair). The anti-derivation rule means we do NOT code-prevent this
    (that would leak the alt); instead staff — who see real identities — get the flag, with zero
    signal to either player. Deduped per (blocked, blocker, scene). Returns the flag, or None when
    there is no such block.
    """
    initiator_player = persona_player(initiator_persona)
    target_player = persona_player(target_persona)
    if initiator_player is None or target_player is None:
        return None
    if not active_blocks().filter(owner=target_player, blocked_player=initiator_player).exists():
        return None

    from world.scenes.models import BlockContactFlag  # noqa: PLC0415

    # PlayerData's pk is its account_id, so player.pk == the account FK target.
    flag, _ = BlockContactFlag.objects.get_or_create(
        blocker_account_id=target_player.pk,
        blocked_account_id=initiator_player.pk,
        scene=scene,
        defaults={"initiator_persona": initiator_persona, "target_persona": target_persona},
    )
    return flag
