"""Player inactivity-detection service surface (#671).

Holds the weekly cron sweep that flips ``CharacterSheet.activity_state`` based
on the computed ``decay_tier``, plus the four player-action services
(``declare_hiatus`` / ``end_hiatus`` / ``freeze_character`` /
``unfreeze_character``) and the staff/player lifecycle setter.

The weekly cron is registered in ``world.game_clock.tasks``. Player-action
services are wired into views / commands at the call-site layer.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import Prefetch
from django.utils import timezone

if TYPE_CHECKING:
    from evennia_extensions.models import PlayerData
    from world.character_sheets.models import CharacterSheet
    from world.roster.models import Roster, RosterEntry, RosterTenure


# 30-day cooldown floor on OC freeze/thaw swaps.
FREEZE_COOLDOWN_DAYS = 30

# Maximum hiatus length players can self-declare (1 IRL year).
MAX_HIATUS_DAYS = 365


class InactivityServiceError(Exception):
    """Base class for inactivity-service exceptions.

    Subclasses carry a ``user_message`` attribute so view layers can surface
    a player-friendly string without exposing internal IDs / state.
    """

    def __init__(self, message: str, *, user_message: str | None = None) -> None:
        super().__init__(message)
        self.user_message = user_message or message


class HiatusError(InactivityServiceError):
    """Hiatus declaration or end is invalid."""


class FreezeError(InactivityServiceError):
    """Freeze or unfreeze action is invalid."""


class LifecycleStateError(InactivityServiceError):
    """Invalid lifecycle_state transition."""


class ReleaseError(InactivityServiceError):
    """A player-initiated give-up is invalid."""


class ReservedForCreatorError(InactivityServiceError):
    """An original character is reserved to the account that created it (#3055).

    Raised by ``RosterApplication.approve`` so every approval path (staff API, GM queue,
    admin action) refuses a rival application, including one filed before the reservation
    began. ``code`` and ``user_message`` match ``SlotsFullError`` so callers handle both alike.
    """

    code = "reserved_for_creator"


def current_roster_entry(sheet: CharacterSheet) -> RosterEntry | None:
    """The RosterEntry for this sheet, or None when one doesn't exist.

    RosterEntry is OneToOne to CharacterSheet, accessible as
    ``sheet.roster_entry`` via the reverse relation. Returns None when no
    RosterEntry has been created (valid for test/NPC characters that haven't
    gone through the roster workflow). The public lookup consumed by
    stories' beat-completion attribution and the stakes pillar-12
    player-held gate.
    """
    from world.roster.models import RosterEntry  # noqa: PLC0415

    try:
        return sheet.roster_entry
    except RosterEntry.DoesNotExist:
        return None


def _inactive_tiers() -> frozenset[str]:
    """Tiers at or past the 30-day bar at which a character is marked INACTIVE.

    RECENT_INACTIVE (14d) is deliberately absent — it is a scheduling signal
    ("is anyone even a little inactive?") and flips nothing (#2728 §3).
    """
    from world.character_sheets.types import DecayTier  # noqa: PLC0415

    return frozenset(
        {
            DecayTier.SHORT_INACTIVE,
            DecayTier.LONG_INACTIVE,
            DecayTier.DORMANT,
        },
    )


def sweep_activity_states() -> dict[str, int]:
    """Weekly: demote characters who have stopped showing up, and release them.

    **Demotion only** (#2728 §6). Promotion is event-driven — ``mark_character_active``
    fires on login/puppet, so a returning player is ACTIVE immediately instead of
    waiting up to a week for cron. This sweep therefore never needs to examine a
    non-ACTIVE sheet to catch a return, which is also what keeps its scan bounded
    to the population that can actually change.

    Population is characters on the **Active roster**. A Story NPC sits on the NPC
    shelf and is excluded by construction rather than by a special case (#2728 §10),
    and an unplayed character on Available has no one to go inactive.

    ``ActivityRequirement`` no longer decides *whether* a character is swept — every
    character goes INACTIVE at 30 days so nothing accrues income or takes decay for
    someone who isn't there. It decides which signals count, and whether inactivity
    also releases the character (#2728 §4/§7).

    ``FROZEN`` is never touched by cron; ``HIATUS`` is the player's own exemption and
    is only ended here when it has expired.

    **A swept character costs writes only.** Everything the loop reads is fetched in
    bulk below, so the read cost is flat in the playerbase — pinned by the slope
    guards in ``test_sweep_query_slope`` rather than left to inspection, because a
    per-character read is invisible at ten characters and ruinous at a thousand.

    Returns a small telemetry dict so the scheduler can log per-tick volume.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.character_sheets.types import ActivityState  # noqa: PLC0415
    from world.roster.models import Roster, RosterTenure  # noqa: PLC0415
    from world.roster.models.choices import RosterType  # noqa: PLC0415

    flipped_to_inactive = 0
    hiatus_expired = 0
    released = 0

    now = timezone.now()
    on_active_shelf = CharacterSheet.objects.filter(
        roster_entry__roster__roster_type=RosterType.ACTIVE,
    )

    # Resolved once, before any mutation: a release needs the Available shelf, and
    # discovering it is missing halfway through would leave a partially-swept run
    # with some sheets already flipped. A shelf that was never seeded means there is
    # nowhere to release anyone to, so the run ends before touching anything and the
    # next run, after seeding, does the whole sweep.
    available_roster = Roster.objects.filter(roster_type=RosterType.AVAILABLE).first()
    if available_roster is None:
        return {"flipped_to_inactive": 0, "hiatus_expired": 0}

    # Everything the demotion loop reads is fetched in bulk, so a swept character
    # costs writes only (#2728). Each piece earns its place:
    #   roster_entry__roster   — the shelf, read by ``move_to_roster``
    #   true_profile           — ``CharacterSheet.save`` persists it on every save (#1270)
    #   tenures + their player — ``decay_tier`` walks tenure -> player_data -> account
    #                            for the login signal, and ``RosterTenure``'s
    #                            related-cache clearing touches both again on save
    # ``to_attr`` fills ``RosterEntry.cached_tenures`` directly, which is what
    # ``current_tenure`` reads — and it leaves Django's own prefetch cache alone, so
    # ``entry.tenures`` stays a live relation for anyone else. The prefetch is scoped
    # to this queryset rather than the shared base above because the hiatus pass needs
    # none of it.
    inactive_tiers = _inactive_tiers()
    demotable = (
        on_active_shelf.filter(activity_state=ActivityState.ACTIVE)
        .select_related("roster_entry__roster", "true_profile")
        .prefetch_related(
            Prefetch(
                "roster_entry__tenures",
                queryset=RosterTenure.objects.select_related("player_data__account"),
                to_attr="cached_tenures",
            ),
        )
    )
    for sheet in demotable.iterator(chunk_size=500):
        entry = current_roster_entry(sheet)
        try:
            if sheet.decay_tier not in inactive_tiers:
                continue
            sheet.activity_state = ActivityState.INACTIVE
            sheet.save(update_fields=["activity_state", "updated_date"])
            flipped_to_inactive += 1
            if release_inactive_character(sheet, available_roster=available_roster):
                released += 1
        finally:
            # The filled list lives on the RosterEntry instance, and SharedMemoryModel
            # hands that same instance to every later reader in the process — so
            # leaving it would pin a mid-sweep snapshot of the tenures indefinitely.
            # The sweep cleans up after itself unconditionally, ``continue`` included.
            if entry is not None:
                entry.invalidate_tenure_cache()

    # Hiatus expiry runs AFTER demotion, deliberately. A player's decay clock keeps
    # running through their declared absence, so expiring a hiatus and demoting in
    # the same tick would flag — and for a roster character, release — someone the
    # instant their vacation ended, before they had any chance to log back in. That
    # is the precise outcome the hiatus setting exists to prevent. Expiring here
    # leaves them ACTIVE until the next run, which is the grace period.
    expired_hiatus = on_active_shelf.filter(
        activity_state=ActivityState.HIATUS,
        activity_state_until__lt=now,
    )
    for sheet in expired_hiatus.iterator(chunk_size=500):
        _set_active(sheet)
        hiatus_expired += 1

    return {
        "flipped_to_inactive": flipped_to_inactive,
        "hiatus_expired": hiatus_expired,
        "released": released,
    }


def is_story_npc(sheet: CharacterSheet) -> bool:
    """Whether this character is a story NPC: one on the NPC shelf, whoever plays it (#4418).

    NPC-ness is a property of the character, never of who is at the keyboard. A major
    NPC a GM or Guide plays keeps no consent prompts and no PvP protection, exactly as
    when nobody plays it. The shelf is the ruling: ``RosterType.NPC``.

    A GM or Staff OOC character also sits on the NPC shelf but is a person's own
    character, not a story NPC, so a typeclass in ``TYPECLASS_TO_CHARACTER_TYPE``
    (``GMCharacter`` / ``StaffCharacter``) is excluded. See ADR-4418.

    One query via ``current_roster_entry`` (the shelf is read off the entry).
    """
    entry = current_roster_entry(sheet)
    return entry is not None and entry_is_story_npc(entry)


def entry_is_story_npc(entry: RosterEntry) -> bool:
    """``is_story_npc`` for a roster entry already in hand, with no query of its own (#4418).

    The same rule, read off the entry's roster and its character's typeclass, both
    loaded with the entry wherever a list serializes it.
    """
    from web.api.character_type import TYPECLASS_TO_CHARACTER_TYPE  # noqa: PLC0415
    from world.roster.models.choices import RosterType  # noqa: PLC0415

    if entry.roster.roster_type != RosterType.NPC:
        return False
    return entry.character_sheet.character.db_typeclass_path not in TYPECLASS_TO_CHARACTER_TYPE


def story_npc_sheet_ids(sheet_ids: Iterable[int]) -> set[int]:
    """The subset of ``sheet_ids`` that are story NPCs, in one query (#4418).

    The batched form of ``is_story_npc`` for callers that already hold many sheets
    (a battle's opposing participants). Same rule: on the NPC shelf and not a GM or
    Staff OOC typeclass. ``RosterEntry.character_sheet`` is the sheet's pk, so the
    sheet id is read off the entry directly.
    """
    from web.api.character_type import TYPECLASS_TO_CHARACTER_TYPE  # noqa: PLC0415
    from world.roster.models import RosterEntry  # noqa: PLC0415
    from world.roster.models.choices import RosterType  # noqa: PLC0415

    return set(
        RosterEntry.objects.filter(
            character_sheet_id__in=list(sheet_ids),
            roster__roster_type=RosterType.NPC,
        )
        .exclude(
            character_sheet__character__db_typeclass_path__in=list(TYPECLASS_TO_CHARACTER_TYPE)
        )
        .values_list("character_sheet_id", flat=True)
    )


def is_player_character(sheet: CharacterSheet) -> bool:
    """Whether this character counts as a player character for PC/NPC rulings
    (#4091, #4418).

    A story NPC (``is_story_npc``) is never a player character, even while a GM or
    Guide plays it: the ruling follows the character, not who holds it (ADR-4418).
    Otherwise True when EITHER of these holds:

    1. **It is held by an account** -- an active ``RosterTenure`` on its current
       ``RosterEntry``. This is the offline-safe half: Evennia's
       ``unpuppet_object`` clears ``character.db_account`` the instant nobody is
       connected (``del obj.account`` -- ``evennia/accounts/accounts.py``), so an
       OFFLINE player's character would otherwise read as an NPC. A bare
       ``RosterEntry`` without a tenure does not count -- major NPCs are rostered
       too (see ``RosterEntry``'s own docstring).
    2. **Someone is puppeting it right now** -- ``character.db_account`` is set.
       This was the pre-#4091 test at every call site, so no character that used
       to count as a PC stops counting as one, short of the story-NPC exclusion.

    The puppet check is free (no query); the shelf and tenure halves cost one query
    via ``current_roster_entry`` plus one (cached) via ``RosterEntry.current_tenure``
    -- safe to call once per check; batch callers should use ``story_npc_sheet_ids``
    and fetch tenures themselves rather than loop this.
    """
    if is_story_npc(sheet):
        return False
    return _is_held_or_puppeted(sheet)


def _is_held_or_puppeted(sheet: CharacterSheet) -> bool:
    """The two halves of ``is_player_character`` that follow its story-NPC test."""
    if sheet.character.db_account is not None:
        return True
    entry = current_roster_entry(sheet)
    return entry is not None and entry.current_tenure is not None


def is_staff_held_story_npc(sheet: CharacterSheet) -> bool:
    """Whether this is a story NPC that a staff account plays (#5439, ADR-5439).

    The account that plays an NPC is ``current_player_of``: the borrower of its ACTIVE
    loan, or else the holder of its tenure. Being connected does not matter, so the answer
    is the same while the staff member is offline. A story NPC a GM or Guide plays reads
    False, and so does one that nobody plays.
    """
    return is_story_npc(sheet) and _played_by_staff(sheet)


def _played_by_staff(sheet: CharacterSheet) -> bool:
    from world.roster.services.npc_lending import current_player_of  # noqa: PLC0415

    player = current_player_of(sheet)
    return bool(player is not None and player.is_staff)


def answers_for_itself(sheet: CharacterSheet) -> bool:
    """Whether this character is asked before another character's action lands on it (#5439).

    True for a player character (``is_player_character``) and for a story NPC a staff
    account plays (``is_staff_held_story_npc``). A staff member's story NPC carries other
    players' stories, so it gets a player's say over what is done to it: the consent prompt
    and the consent settings. Every other story NPC takes what is done to it (ADR-4418).

    This is the TARGET's question only, and it is not the PC/NPC ruling. A staff-held story
    NPC stays a story NPC wherever ``is_player_character``, ``is_story_npc`` or
    ``is_pvp_protected_victim`` is asked: a player character can kill it, it acts as an NPC,
    and it earns nothing a player character earns. Ask this only where being a player
    character gives the target a prompt, a refusal or a hold.
    """
    if is_story_npc(sheet):
        return _played_by_staff(sheet)
    return _is_held_or_puppeted(sheet)


def is_pvp_protected_victim(sheet: CharacterSheet) -> bool:
    """Whether the PvP wall (ADR-0023) protects this character as a victim (#4418).

    Deliberately conservative on the victim side: a story NPC (``is_story_npc``) is
    never protected, whoever plays it, and anything else is protected when it is a
    player character (``is_player_character``) OR it has a roster entry at all, on
    any non-NPC shelf -- Available, Pending, Restricted, Frozen with no tenure, or
    a GM/Staff OOC character on the NPC shelf. Only a character with no roster
    entry and nobody puppeting it is an NPC victim. A released or unheld roster
    character is someone's character, so a PC cannot kill it. See ADR-4418.
    """
    if is_story_npc(sheet):
        return False
    return sheet.character.db_account is not None or current_roster_entry(sheet) is not None


def is_original_character(sheet: CharacterSheet) -> bool:
    """Whether this character is a player's own creation (#3996).

    Roster versus original character is the entry's ``creation_provenance``: staff
    and GM-table entries are roster characters; a PLAYER entry is an original
    character. A sheet with no entry is nobody's roster character either.
    """
    from world.roster.models.choices import CreationProvenance  # noqa: PLC0415

    entry = current_roster_entry(sheet)
    return entry is not None and entry.creation_provenance == CreationProvenance.PLAYER


def may_auto_release(sheet: CharacterSheet) -> bool:
    """Whether an inactive character should be handed back to the roster (#2728 §7).

    The inactivity flag is broad; the release is narrow, and conflating the two is
    the main thing to get right. Taking a character away is only justified when
    someone else is waiting for it — true of a roster character whose authored
    stories block on its absence, not of a player's own creation.

    * original character (PLAYER provenance) — **never**. A player's own character
      is theirs; they freeze it instead (#3996).
    * ``activity_requirement`` NONE — no. That is the authored "this character
      carries no activity expectation" tier.
    * NPCs — excluded by shelf before this is ever called.
    """
    from world.roster.models.choices import ActivityRequirement  # noqa: PLC0415

    if is_original_character(sheet):
        return False
    entry = current_roster_entry(sheet)
    if entry is None:
        return False
    return entry.activity_requirement in {
        ActivityRequirement.HIGH,
        ActivityRequirement.LOW,
    }


@transaction.atomic
def release_inactive_character(
    sheet: CharacterSheet,
    *,
    available_roster: Roster | None = None,
) -> bool:
    """End the current tenure and hand the character back to Available.

    Returns True when a release happened. No-op (False) when the character is not
    eligible per ``may_auto_release`` or nobody currently holds it.

    The tenure is *ended*, never deleted — player history is the roster's whole
    point, and a returning player is re-seated onto the same row by
    ``RosterApplication.approve`` rather than becoming "2nd player of X" when they
    are the same person.

    ``available_roster`` lets a bulk caller resolve the shelf once; single callers
    can omit it.
    """
    from world.roster.models import Roster  # noqa: PLC0415
    from world.roster.models.choices import RosterType  # noqa: PLC0415

    if not may_auto_release(sheet):
        return False

    entry = current_roster_entry(sheet)
    if entry is None:
        return False
    tenure = entry.current_tenure
    if tenure is None:
        return False

    if available_roster is None:
        available_roster = Roster.objects.get(roster_type=RosterType.AVAILABLE)

    end_tenure_to_available(entry, tenure, available_roster)
    return True


def end_tenure_to_available(
    entry: RosterEntry, tenure: RosterTenure, available_roster: Roster
) -> None:
    """End ``tenure`` and put ``entry`` back on the Available shelf.

    Shared by the inactivity sweep, a player's own give-up and the beta cutover. The
    tenure is ended, never deleted, so a returning player is re-seated onto the same row.
    """
    tenure.end_date = timezone.now()
    tenure.save(update_fields=["end_date"])
    entry.move_to_roster(available_roster)
    # The tenure caches memoise the pre-release state; the caller may go on to read
    # accepts_applications, which would otherwise still see an open tenure.
    entry.invalidate_tenure_cache()


def end_all_tenures_to_available(entry: RosterEntry, available_roster: Roster) -> int:
    """End every open tenure on ``entry`` and put it on the Available shelf (#3055).

    The beta cutover ends all roster tenures regardless of activity or origin, which the
    single-character release above refuses to do for an original character. An entry with
    no open tenure is left where it is: it is already unclaimed, and its shelf (Pending,
    Restricted, ...) is staff's choice. Returns how many tenures ended.
    """
    entry.invalidate_tenure_cache()
    open_tenures = [tenure for tenure in entry.cached_tenures if tenure.is_current]
    for tenure in open_tenures:
        end_tenure_to_available(entry, tenure, available_roster)
    return len(open_tenures)


def reserving_account_id(entry: RosterEntry) -> int | None:
    """The account an original character is reserved to, or None when it is not reserved.

    An original character (PLAYER provenance) belongs to the account that authored it
    (``created_by_account``), so only that account may ever claim it again. A staff or
    GM-table character, or an original character with no recorded author, is open to
    anyone. No separate flag: the two roster fields already carry the reservation (#3055).
    """
    from world.roster.models.choices import CreationProvenance  # noqa: PLC0415

    if entry.creation_provenance != CreationProvenance.PLAYER:
        return None
    return entry.created_by_account_id


def is_reserved_against(entry: RosterEntry, account_id: int) -> bool:
    """Whether ``entry`` is reserved to some other account than ``account_id``."""
    reserved_to = reserving_account_id(entry)
    return reserved_to is not None and reserved_to != account_id


@transaction.atomic
def release_tenure(sheet: CharacterSheet, *, player_data: PlayerData) -> None:
    """A player gives up a roster character they hold (#3996).

    Ends the current tenure and returns the entry to Available so another player
    can take it, freeing one of the player's character slots. Raises
    ``ReleaseError`` when the character is an original character (those freeze
    instead), when ``player_data`` does not hold it, or when it is puppeted right
    now (leave the world first: never strand a puppet on the grid).
    """
    from world.roster.models import Roster  # noqa: PLC0415
    from world.roster.models.choices import RosterType  # noqa: PLC0415

    if is_original_character(sheet):
        msg = f"Character {sheet.pk} is an original character; freeze it instead."
        raise ReleaseError(msg, user_message="An original character is frozen, not given up.")
    entry = current_roster_entry(sheet)
    tenure = entry.current_tenure if entry is not None else None
    if entry is None or tenure is None or tenure.player_data_id != player_data.pk:
        msg = f"Character {sheet.pk} is not held by player {player_data.pk}."
        raise ReleaseError(msg, user_message="That isn't one of your characters.")
    if sheet.character.sessions.count():
        msg = f"Character {sheet.pk} is puppeted; refuse to release."
        raise ReleaseError(msg, user_message="Leave the world as this character first.")

    available_roster = Roster.objects.get(roster_type=RosterType.AVAILABLE)
    end_tenure_to_available(entry, tenure, available_roster)


def mark_character_active(sheet: CharacterSheet) -> bool:
    """Promote a returning player's character on login/puppet (#2728 §6).

    Event-driven so a returning player is playable immediately rather than up to a
    week later. Only INACTIVE is cleared: HIATUS is the player's own declaration
    and ends via ``end_hiatus`` or expiry, and FROZEN carries a cooldown that
    ``unfreeze_character`` enforces. Returns True when a flip happened.
    """
    from world.character_sheets.types import ActivityState  # noqa: PLC0415

    if sheet.activity_state != ActivityState.INACTIVE:
        return False
    _set_active(sheet)
    return True


def declare_hiatus(sheet: CharacterSheet, end_date: datetime) -> None:
    """Player declares an IRL absence; ``activity_state -> HIATUS until end_date``.

    Raises ``HiatusError`` if ``end_date`` is not in the future or exceeds
    ``MAX_HIATUS_DAYS`` (sanity cap).
    """
    from world.character_sheets.types import ActivityState  # noqa: PLC0415

    now = timezone.now()
    if end_date <= now:
        msg = f"Hiatus end_date {end_date} is not in the future."
        raise HiatusError(msg, user_message="Hiatus end date must be in the future.")

    max_end = now + timedelta(days=MAX_HIATUS_DAYS)
    if end_date > max_end:
        msg = f"Hiatus end_date {end_date} exceeds {MAX_HIATUS_DAYS}-day cap."
        raise HiatusError(
            msg,
            user_message=f"Hiatus cannot exceed {MAX_HIATUS_DAYS} days.",
        )

    with transaction.atomic():
        sheet.activity_state = ActivityState.HIATUS
        sheet.activity_state_until = end_date
        sheet.save(update_fields=["activity_state", "activity_state_until", "updated_date"])


def end_hiatus(sheet: CharacterSheet) -> None:
    """Early-return from hiatus. ``activity_state -> ACTIVE``."""
    from world.character_sheets.types import ActivityState  # noqa: PLC0415

    if sheet.activity_state != ActivityState.HIATUS:
        msg = f"Character {sheet.pk} is not on HIATUS (current: {sheet.activity_state})."
        raise HiatusError(msg, user_message="Character is not on hiatus.")
    _set_active(sheet)


def freeze_character(sheet: CharacterSheet) -> None:
    """Mark an original character FROZEN with a 30-day cooldown.

    Raises ``FreezeError`` if the sheet is not an original character (roster
    characters are given up, see ``release_tenure``), not currently ACTIVE, or not
    currently ALIVE. Freezing FREES a character slot (#3996); the slot ledger in
    ``world.roster.services.slots`` leaves frozen characters out of the count.
    """
    from world.character_sheets.types import ActivityState, LifecycleState  # noqa: PLC0415

    if not is_original_character(sheet):
        msg = f"Character {sheet.pk} is not an original character; cannot freeze."
        raise FreezeError(msg, user_message="Only original characters can be frozen.")
    if sheet.activity_state != ActivityState.ACTIVE:
        msg = f"Character {sheet.pk} is not ACTIVE (current: {sheet.activity_state})."
        raise FreezeError(msg, user_message="Only active characters can be frozen.")
    if sheet.lifecycle_state != LifecycleState.ALIVE:
        msg = f"Character {sheet.pk} is not ALIVE (current: {sheet.lifecycle_state})."
        raise FreezeError(msg, user_message="Only living characters can be frozen.")

    now = timezone.now()
    with transaction.atomic():
        sheet.activity_state = ActivityState.FROZEN
        sheet.activity_state_until = now + timedelta(days=FREEZE_COOLDOWN_DAYS)
        sheet.save(update_fields=["activity_state", "activity_state_until", "updated_date"])


def unfreeze_character(sheet: CharacterSheet) -> None:
    """Thaw a frozen character; enforces the 30-day cooldown floor.

    Raises ``FreezeError`` if the sheet is not FROZEN or if the cooldown
    has not yet expired.
    """
    from world.character_sheets.types import ActivityState  # noqa: PLC0415

    if sheet.activity_state != ActivityState.FROZEN:
        msg = f"Character {sheet.pk} is not FROZEN (current: {sheet.activity_state})."
        raise FreezeError(msg, user_message="Character is not frozen.")

    now = timezone.now()
    if sheet.activity_state_until is not None and now < sheet.activity_state_until:
        # Part of a day is a day still to wait (#5839).
        days_remaining = -((now - sheet.activity_state_until) // timedelta(days=1))
        msg = f"Character {sheet.pk} cooldown not yet expired ({days_remaining} days remaining)."
        raise FreezeError(
            msg,
            user_message=(
                f"Cannot thaw for {days_remaining} more day{'' if days_remaining == 1 else 's'}."
            ),
        )
    _set_active(sheet)


def set_lifecycle_state(
    sheet: CharacterSheet,
    state: str,
    *,
    actor: object | None = None,  # noqa: ARG001
) -> None:
    """Set ``lifecycle_state`` on a sheet.

    ``actor`` is reserved for permission checks (staff-authoritative for
    CAPTURED/COMA/DEAD; player-authoritative for RETIRED on their own OCs).
    Permission enforcement lives in the view layer for now — this service
    is the atomic write.
    """
    from world.character_sheets.types import LifecycleState  # noqa: PLC0415

    if state not in LifecycleState.values:
        msg = f"Invalid lifecycle_state {state!r}"
        raise LifecycleStateError(msg, user_message=f"Invalid lifecycle state: {state}")

    now = timezone.now()
    with transaction.atomic():
        sheet.lifecycle_state = state
        sheet.lifecycle_state_at = now
        sheet.save(update_fields=["lifecycle_state", "lifecycle_state_at", "updated_date"])


def _set_active(sheet: CharacterSheet) -> None:
    """Reset activity_state to ACTIVE and clear the state-until timestamp."""
    from world.character_sheets.types import ActivityState  # noqa: PLC0415

    sheet.activity_state = ActivityState.ACTIVE
    sheet.activity_state_until = None
    sheet.save(update_fields=["activity_state", "activity_state_until", "updated_date"])
