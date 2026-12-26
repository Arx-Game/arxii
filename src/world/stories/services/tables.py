"""Service functions for Story.primary_table assignment and GM offer lifecycle."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone
from evennia.accounts.models import AccountDB

from world.gm.constants import GMTableStatus
from world.gm.models import GMProfile, GMTable
from world.stories.constants import GroupStoryRequestStatus, StoryGMOfferStatus, StoryOwner
from world.stories.exceptions import (
    GroupStoryRequestError,
    StoryGMOfferError,
    StoryGMOfferWaitingError,
)
from world.stories.models import GroupStoryProgress, GroupStoryRequest, Story, StoryGMOffer
from world.stories.services.frontier import TERMINAL_PROGRESS_STATUSES
from world.stories.services.progress import activate_running_story

if TYPE_CHECKING:
    from world.covenants.models import Covenant

# Notification kind constants for _send_offer_notification — internal identifiers only.
_KIND_CREATED = "created"
_KIND_ACCEPTED = "accepted"
_KIND_DECLINED = "declined"


@transaction.atomic
def assign_story_to_table(*, story: Story, table: GMTable) -> Story:
    """Assign a story to a GM's table. Sets primary_table; clears any prior assignment.

    A Group story's run goes with it: it stops at the old table and is taken up at the new one.

    The one place a story that exists gets its GM. A story already under way starts to run
    here (``activate_running_story``); the GM it had loses it (``drop_former_gm``).

    Service trusts pre-validated inputs — permission gating happens in the
    serializer/view layer per canonical pattern.
    """
    if story.primary_table_id is not None and story.primary_table.gm_id != table.gm_id:
        drop_former_gm(story=story, gm=story.primary_table.gm)
    if story.primary_table_id is not None and story.primary_table_id != table.pk:
        _stop_group_run(story=story, table=story.primary_table)
    story.primary_table = table
    story.save(update_fields=["primary_table", "updated_at"])
    _take_up_group_run(story=story, table=table)
    activate_running_story(story)
    return story


def _stop_group_run(*, story: Story, table: GMTable) -> None:
    """Stop a Group story's run at ``table``. Its status stays: the run is not finished."""
    for run in story.group_progress_records.filter(gm_table=table, is_active=True):
        run.is_active = False
        run.save(update_fields=["is_active"])


def _take_up_group_run(*, story: Story, table: GMTable) -> None:
    """Carry a stopped Group run on at ``table``, from the episode it had reached.

    Nothing to do while the story runs somewhere, or when no run of it was left unfinished.
    """
    if story.owner != StoryOwner.GROUP or story.completed_at is not None:
        return
    runs = story.group_progress_records
    if runs.filter(is_active=True).exists():
        return
    stopped = (
        runs.exclude(status__in=TERMINAL_PROGRESS_STATUSES)
        .order_by("-last_advanced_at", "-pk")
        .first()
    )
    if stopped is None:
        return
    run, _ = GroupStoryProgress.objects.get_or_create(story=story, gm_table=table)
    run.current_episode = stopped.current_episode
    run.status = stopped.status
    run.is_active = True
    # A whole save, so that ``last_advanced_at`` says this is now the story's latest run.
    run.save()


def drop_former_gm(*, story: Story, gm: GMProfile) -> None:
    """Take a GM who no longer runs ``story`` off its ``owners`` and ``active_gms`` (#5764).

    The GM's rights come from the table, so they end with it. A GM who made the story's
    character for a table was also written into ``owners``, which would outlast the table.
    Every other owner stays.
    """
    story.owners.remove(gm.account)
    story.invalidate_owner_cache()
    story.active_gms.remove(gm)


@transaction.atomic
def detach_story_from_table(*, story: Story) -> Story:
    """Clear the primary_table; story enters 'seeking GM' state.

    Story history and participations are preserved. The story becomes orphaned
    (no active oversight) until a GM accepts it via the Wave 3 offer flow. The GM's own rights
    end with it.
    """
    if story.primary_table is not None:
        _stop_group_run(story=story, table=story.primary_table)
        drop_former_gm(story=story, gm=story.primary_table.gm)
    story.primary_table = None
    story.save(update_fields=["primary_table", "updated_at"])
    return story


# ---------------------------------------------------------------------------
# Wave 3 — StoryGMOffer lifecycle services
# ---------------------------------------------------------------------------


def offer_is_waiting(story: Story, gm: GMProfile) -> bool:
    """Whether an offer of ``story`` to ``gm`` still waits for an answer."""
    return StoryGMOffer.objects.filter(
        story=story, offered_to=gm, status=StoryGMOfferStatus.PENDING
    ).exists()


def offer_story_to_gm(
    *,
    story: Story,
    offered_to: GMProfile,
    offered_by_account: AccountDB,
    message: str = "",
) -> StoryGMOffer:
    """Player offers a personal CHARACTER-owned story to a specific GM.

    Pre-conditions (validated by caller; service performs defensive checks):
    - story.owner == CHARACTER
    - story.primary_table is None (must withdraw from current GM first)

    A second offer to the same GM while one waits raises
    ``StoryGMOfferWaitingError`` before the insert.

    On success: creates StoryGMOffer with status=PENDING; sends a
    NarrativeMessage to the GM so they see the offer in their feed.
    """
    if story.owner != StoryOwner.CHARACTER:
        msg = "Only a story with a Personal owner can be offered to a GM."
        raise StoryGMOfferError(msg)
    if story.primary_table_id is not None:
        raise StoryGMOfferError(StoryGMOfferError.HAS_A_TABLE)
    if offer_is_waiting(story, offered_to):
        raise StoryGMOfferWaitingError

    with transaction.atomic():
        offer = StoryGMOffer.objects.create(
            story=story,
            offered_to=offered_to,
            offered_by_account=offered_by_account,
            message=message,
        )
        _send_offer_notification(offer, kind=_KIND_CREATED)
    return offer


def accept_story_offer(*, offer: StoryGMOffer, response_note: str = "") -> StoryGMOffer:
    """GM accepts the offer; story is assigned to the GM's first ACTIVE table.

    Raises StoryGMOfferError if the offer is not PENDING, the story already has a
    table, or the GM has no ACTIVE table to receive it.
    """
    if offer.status != StoryGMOfferStatus.PENDING:
        msg = "Offer is no longer pending and cannot be accepted."
        raise StoryGMOfferError(msg)
    if offer.story.primary_table_id is not None:
        raise StoryGMOfferError(StoryGMOfferError.HAS_A_TABLE)
    table = offer.offered_to.tables.filter(status=GMTableStatus.ACTIVE).first()
    if table is None:
        msg = "The receiving GM has no active table to assign the story to."
        raise StoryGMOfferError(msg)
    with transaction.atomic():
        offer.status = StoryGMOfferStatus.ACCEPTED
        offer.response_note = response_note
        offer.responded_at = timezone.now()
        offer.save(update_fields=["status", "response_note", "responded_at", "updated_at"])
        assign_story_to_table(story=offer.story, table=table)
        _send_offer_notification(offer, kind=_KIND_ACCEPTED)
    return offer


def decline_story_offer(*, offer: StoryGMOffer, response_note: str = "") -> StoryGMOffer:
    """GM declines the offer; story stays detached (primary_table unchanged)."""
    if offer.status != StoryGMOfferStatus.PENDING:
        msg = "Offer is no longer pending and cannot be declined."
        raise StoryGMOfferError(msg)
    with transaction.atomic():
        offer.status = StoryGMOfferStatus.DECLINED
        offer.response_note = response_note
        offer.responded_at = timezone.now()
        offer.save(update_fields=["status", "response_note", "responded_at", "updated_at"])
        _send_offer_notification(offer, kind=_KIND_DECLINED)
    return offer


def withdraw_story_offer(*, offer: StoryGMOffer) -> StoryGMOffer:
    """Player rescinds a pending offer."""
    if offer.status != StoryGMOfferStatus.PENDING:
        msg = "Offer is no longer pending and cannot be withdrawn."
        raise StoryGMOfferError(msg)
    with transaction.atomic():
        offer.status = StoryGMOfferStatus.WITHDRAWN
        offer.responded_at = timezone.now()
        offer.save(update_fields=["status", "responded_at", "updated_at"])
    return offer


def _send_offer_notification(offer: StoryGMOffer, *, kind: str) -> None:
    """Send a NarrativeMessage about a StoryGMOffer state change.

    kind:
        "created"  — sent to the GM who received the offer (offer.offered_to)
        "accepted" — sent to the player who made the offer (story.character_sheet)
        "declined" — sent to the player who made the offer (story.character_sheet)

    Recipient CharacterSheet resolution:
        KIND_CREATED: walk GMProfile -> account -> primary character -> CharacterSheet via
        get_notification_target_for_gm(). If the GM has no resolvable CharacterSheet,
        the notification is skipped — the GM offer inbox query surfaces offers without push.
        KIND_ACCEPTED/DECLINED: use story.character_sheet (the player's character).

    If no character_sheet is resolvable the notification is skipped gracefully.
    The notice is the game's own and names no sender: the page reads a message that an
    account sent as one from a GM (#5833).
    """
    # Lazy import to avoid circular dependency at module load time.
    from world.gm.services import get_notification_target_for_gm  # noqa: PLC0415
    from world.narrative.constants import NarrativeCategory  # noqa: PLC0415
    from world.narrative.services import send_narrative_message  # noqa: PLC0415

    story = offer.story

    if kind == _KIND_CREATED:
        # Notify the GM being approached, not the player who offered.
        character_sheet = get_notification_target_for_gm(offer.offered_to)
        if character_sheet is None:
            # GM has no resolvable character sheet — skip notification gracefully.
            # The GM offer inbox query (Wave 5 frontend) surfaces the offer regardless.
            return
        body = (
            f"A player has offered you their story '{story.title}'. "
            f"Visit your GM offer inbox to accept or decline."
        )
    elif kind in (_KIND_ACCEPTED, _KIND_DECLINED):
        # Notify the player who made the offer (the story's character's account).
        character_sheet = story.character_sheet
        if character_sheet is None:
            # TODO(wave-7): fallback notification path when story.character_sheet is None
            return
        verb = "accepted" if kind == _KIND_ACCEPTED else "declined"
        body = f"Your story offer for '{story.title}' has been {verb} by the GM."
    else:
        return  # Unknown kind — ignore.

    try:  # notification is best-effort; don't block the offer, but log a real failure
        send_narrative_message(
            recipients=[character_sheet],
            body=body,
            category=NarrativeCategory.SYSTEM,
            related_story=story,
        )
    except Exception as exc:  # noqa: BLE001 — best-effort notify; capture, don't propagate
        from world.player_submissions.services import report_error  # noqa: PLC0415

        report_error(exc, label="story_offer_notification")


# ---------------------------------------------------------------------------
# #2119 — GroupStoryRequest lifecycle: covenant-scoped broadcast GM asks.
# ---------------------------------------------------------------------------


def request_gm_for_covenant(
    *,
    covenant: Covenant,
    requested_by_account: AccountDB,
    message: str = "",
) -> GroupStoryRequest:
    """Post an open, broadcast ask for a GM to run a story for this covenant.

    Pre-conditions (validated by caller; service performs defensive checks):
    - covenant is not dissolved.

    A DB-level partial unique constraint prevents a second PENDING request
    for the same covenant; IntegrityError will surface if violated — the
    service does not pre-check it (mirrors offer_story_to_gm), and
    ``RequestGMForCovenantAction`` answers it in words.
    """
    if covenant.dissolved_at is not None:
        msg = "A dissolved covenant cannot request a GM."
        raise GroupStoryRequestError(msg)
    return GroupStoryRequest.objects.create(
        covenant=covenant,
        requested_by_account=requested_by_account,
        message=message,
    )


@transaction.atomic
def claim_group_story_request(
    *,
    request: GroupStoryRequest,
    gm_profile: GMProfile,
    table: GMTable | None = None,
    title: str = "",
    description: str = "",
) -> GroupStoryRequest:
    """GM claims a covenant's open request: creates the GROUP-owned Story and
    seats the covenant's active members at the GM's table in one step.

    Raises GroupStoryRequestError if the request is not PENDING or the GM
    has no ACTIVE table to receive it (table defaults to the GM's first
    ACTIVE table, mirroring accept_story_offer).
    """
    if request.status != GroupStoryRequestStatus.PENDING:
        msg = "This request is no longer pending and cannot be claimed."
        raise GroupStoryRequestError(msg)
    table = table or gm_profile.tables.filter(status=GMTableStatus.ACTIVE).first()
    if table is None:
        msg = "You have no active table to run this story at."
        raise GroupStoryRequestError(msg)

    covenant = request.covenant
    story = Story.objects.create(
        owner=StoryOwner.GROUP,
        covenant=covenant,
        primary_table=table,
        title=title or f"{covenant.name}: a story begins",
        description=description,
    )
    GroupStoryProgress.objects.create(story=story, gm_table=table)
    _seat_covenant_members(covenant=covenant, table=table)

    request.status = GroupStoryRequestStatus.ACCEPTED
    request.claimed_by = gm_profile
    request.created_story = story
    request.responded_at = timezone.now()
    request.save(
        update_fields=["status", "claimed_by", "created_story", "responded_at", "updated_at"]
    )
    _send_group_request_claimed_notification(request)
    return request


def withdraw_group_story_request(*, request: GroupStoryRequest) -> GroupStoryRequest:
    """Covenant officer rescinds a pending request."""
    if request.status != GroupStoryRequestStatus.PENDING:
        msg = "This request is no longer pending and cannot be withdrawn."
        raise GroupStoryRequestError(msg)
    with transaction.atomic():
        request.status = GroupStoryRequestStatus.WITHDRAWN
        request.responded_at = timezone.now()
        request.save(update_fields=["status", "responded_at", "updated_at"])
    return request


def _seat_covenant_members(*, covenant: Covenant, table: GMTable) -> None:
    """Seat every active covenant member at *table* under the face they swore under.

    Calls join_table() per member (Decision 4 — no covenant field on
    GMTableMembership; per-persona rows achieve "join as a unit"). Nobody swears
    under a mask, so what a member wears at the time does not matter (#5794).
    """
    from world.covenants.models import CharacterCovenantRole  # noqa: PLC0415
    from world.gm.services import join_table  # noqa: PLC0415

    active_roles = CharacterCovenantRole.objects.filter(
        covenant=covenant, left_at__isnull=True
    ).select_related("sworn_as")
    for role in active_roles:
        join_table(table, role.sworn_as)


def _send_group_request_claimed_notification(request: GroupStoryRequest) -> None:
    """Best-effort notify the covenant officer who authored the request of the claim."""
    from world.narrative.constants import NarrativeCategory  # noqa: PLC0415
    from world.narrative.services import send_narrative_message  # noqa: PLC0415
    from world.roster.services.selection import selected_character  # noqa: PLC0415

    # The officer's account has no designated character, so the notice goes to the one
    # the account has selected (#5288), whether or not anyone is logged in as it.
    character = selected_character(request.requested_by_account)
    if character is None:
        # No selected character — skip notification gracefully.
        return
    character_sheet = character.sheet_data
    covenant = request.covenant
    story = request.created_story
    body = f"Your GM request for {covenant.name} has been claimed — '{story.title}' begins."
    try:
        send_narrative_message(
            recipients=[character_sheet],
            body=body,
            category=NarrativeCategory.SYSTEM,
            sender_account=None,
            related_story=story,
        )
    except Exception as exc:  # noqa: BLE001 — best-effort notify; capture, don't propagate
        from world.player_submissions.services import report_error  # noqa: PLC0415

        report_error(exc, label="group_story_request_notification")
