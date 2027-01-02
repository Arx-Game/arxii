"""Services for player channels (#3299).

Access, identity, subscription, posting, live delivery, moderation, provisioning and
history pruning. Every refusal raises ``ChannelError`` with a user-safe message.

Anonymity: a message is shown under its author tenure's ``speaker_name``; no service here
returns or pushes an account name, account id, or another account's tenures.

Access is always re-derived from live state (channel active, org not covert, current
tenure holding an active membership, no ban). A ``ChannelSubscription`` row is never
proof of access.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from functools import partial
import re
from typing import TYPE_CHECKING

from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.db.models import Count, F, Q, QuerySet, Window
from django.db.models.functions import RowNumber
from django.utils import timezone
from evennia.utils.logger import log_trace

from web.webclient.message_types import ChannelMessagePayload, ChannelMessageRemovedPayload
from world.channels.constants import (
    CHANNEL_HISTORY_CAP,
    CHANNEL_MESSAGE_MAX_LENGTH,
    PUBLIC_CHANNEL_NAME,
    ChannelKind,
    ChannelNotificationLevel,
)
from world.channels.models import Channel, ChannelBan, ChannelMessage, ChannelSubscription
from world.channels.types import ChannelError
from world.covenants.models import Covenant
from world.roster.models import RosterTenure
from world.roster.selectors import current_tenure
from world.scenes.block_services import (
    account_ids_hiding_persona,
    blocked_player_ids_for,
    hidden_persona_ids_for_viewer,
)
from world.scenes.constants import PersonaType
from world.scenes.interaction_services import WEB_PROTOCOL_KEYS
from world.scenes.models import Persona
from world.scenes.mute_services import muted_sheet_ids_for, muter_player_ids_of
from world.scenes.presence import who_listing
from world.societies.houses.models import FealtyEdge
from world.societies.houses.services import vassals_of
from world.societies.models import Organization, OrganizationMembership

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB

    from evennia_extensions.models import PlayerData


class Unset:
    """Marks an argument the caller did not pass, where ``None`` is a real value."""


UNSET = Unset()

# Stored-name slot width (Channel.name max_length) and the clash suffix for org channels.
_CHANNEL_NAME_MAX = 80
_ORG_NAME_SUFFIX = " (org)"

PUBLIC_CHANNEL_DESCRIPTION = (
    "The game-wide out-of-character channel. Everyone can read and post here."
)

# Tenure -> persona -> active membership path. Every condition must sit in ONE filter()
# call so they apply to the same persona and membership row. Only the character's PRIMARY
# persona counts: a membership held by an established face (an alter ego, a Presumed Dead
# guise) never makes the true character eligible, or its first post would out the link.
_TENURE_PERSONA = "roster_entry__character_sheet__personas"
_TENURE_MEMBERSHIP = f"{_TENURE_PERSONA}__organization_memberships"


# ---------------------------------------------------------------- players


def _player_data(account: AccountDB) -> PlayerData | None:
    try:
        return account.player_data
    except ObjectDoesNotExist:
        return None


def hidden_author_player_ids(account: AccountDB) -> set[int]:
    """Players whose channel rows this account sees hidden: account blocks, either way."""
    player = _player_data(account)
    return blocked_player_ids_for(player) if player is not None else set()


def hidden_author_sheet_ids(account: AccountDB) -> set[int]:
    """Characters whose channel rows this account sees hidden by a block on their PRIMARY
    persona (a persona-scoped block included). Only primary faces count: hiding a
    character because one of its established faces is blocked would tell the reader the
    face and the character are one person."""
    persona_ids = hidden_persona_ids_for_viewer(viewer_account=account)
    if not persona_ids:
        return set()
    return set(
        Persona.objects.filter(pk__in=persona_ids, persona_type=PersonaType.PRIMARY).values_list(
            "character_sheet_id", flat=True
        )
    )


def _muted_author_sheet_ids(account: AccountDB) -> set[int]:
    player = _player_data(account)
    return muted_sheet_ids_for(player) if player is not None else set()


# ---------------------------------------------------------------- org cascade


def _org_cascade_ids(organization: Organization) -> list[int]:
    """The org and its vassals, recursively (house cascade, #1884), with every covert
    vassal's WHOLE branch cut: neither the covert vassal nor anything sworn beneath it
    reaches the liege's channel (a sub-vassal's presence would hint at the covert link).
    Mirrors ``_org_ids_reachable_for``, which walks the same edges upward."""
    vassals = vassals_of(organization, recursive=True, include_covert=False)
    return [organization.pk, *(vassal.pk for vassal in vassals)]


def _membership_tenure_q(org_ids: list[int]) -> Q:
    return Q(
        **{
            f"{_TENURE_PERSONA}__persona_type": PersonaType.PRIMARY,
            f"{_TENURE_MEMBERSHIP}__organization_id__in": org_ids,
            f"{_TENURE_MEMBERSHIP}__left_at__isnull": True,
            f"{_TENURE_MEMBERSHIP}__exiled_at__isnull": True,
        }
    )


def _org_ids_reachable_for(account: AccountDB) -> set[int]:
    """Org ids whose channel this account's current tenures reach: each non-covert org a
    current tenure's PRIMARY persona holds an active membership in, plus every liege above
    it, stopping at a covert liege (its branch is cut, as in ``_org_cascade_ids``)."""
    start = set(
        OrganizationMembership.objects.filter(
            current_tenure("persona__character_sheet", player_data_id=account.pk),
            left_at__isnull=True,
            exiled_at__isnull=True,
            organization__is_covert=False,
            persona__persona_type=PersonaType.PRIMARY,
        ).values_list("organization_id", flat=True)
    )
    found = set(start)
    frontier = start
    while frontier:
        lieges = set(
            FealtyEdge.objects.filter(vassal_id__in=frontier, liege__is_covert=False).values_list(
                "liege_id", flat=True
            )
        )
        frontier = lieges - found
        found |= frontier
    return found


# ---------------------------------------------------------------- access


def _is_banned(account: AccountDB, channel: Channel) -> bool:
    return ChannelBan.objects.filter(channel=channel, account=account).exists()


def accessible_channels_for(account: AccountDB) -> QuerySet[Channel]:
    """Active channels this account may read right now (and post in, given an eligible
    identity). Staff read every non-covert channel for ordinary moderation (spec leak
    table, "Channel content to staff"); posting in an org channel still needs a member
    tenure (``post_to_channel`` checks identity)."""
    if account.is_staff:
        allowed = ~Q(kind=ChannelKind.ORG) | Q(organization__is_covert=False)
    else:
        allowed = Q(kind=ChannelKind.PUBLIC) | Q(
            kind=ChannelKind.ORG,
            organization__is_covert=False,
            organization_id__in=_org_ids_reachable_for(account),
        )
    banned_ids = ChannelBan.objects.filter(account=account).values("channel_id")
    return (
        Channel.objects.filter(allowed, is_active=True)
        .exclude(pk__in=banned_ids)
        .select_related("organization")
    )


def can_access_channel(account: AccountDB, channel: Channel) -> bool:
    if not channel.is_active or _is_banned(account, channel):
        return False
    if channel.kind == ChannelKind.PUBLIC:
        return True
    if channel.kind == ChannelKind.STAFF:
        return bool(account.is_staff)
    if channel.organization is None or channel.organization.is_covert:
        return False
    if account.is_staff:
        return True  # moderation visibility; identity is still checked to post
    return _eligible_tenure_qs(account, channel).exists()


def findable_channels_for(account: AccountDB) -> QuerySet[Channel]:
    """Active channels this account may name, by name or id: those it can reach, is
    subscribed to (so a player who lost the org can still leave it), or is banned from
    (so the refusal says why). Every other channel answers as if it did not exist, so
    no surface confirms an org channel to a non-member."""
    reachable = (
        Q(pk__in=accessible_channels_for(account).values("pk"))
        | Q(subscriptions__account=account)
        | Q(bans__account=account)
    )
    return (
        Channel.objects.filter(reachable, is_active=True).select_related("organization").distinct()
    )


def subscriptions_by_channel(account: AccountDB) -> dict[int, ChannelSubscription]:
    """The account's own subscriptions keyed by channel pk, with what a listing shows."""
    return {
        subscription.channel_id: subscription
        for subscription in ChannelSubscription.objects.filter(account=account).select_related(
            "channel__organization",
            "display_tenure__roster_entry__character_sheet__character",
        )
    }


def channel_named(account: AccountDB, name: str) -> Channel | None:
    """The active channel this account names, matched case-insensitively on
    ``display_name`` (an ORG channel answers to its organization's live name).

    Only ``findable_channels_for`` channels are matched; any other answers None, the
    same as one that does not exist. An exact-case match wins when two channels share a
    name in different case.
    """
    wanted = (name or "").strip()
    if not wanted:
        return None
    named = (~Q(kind=ChannelKind.ORG) & Q(name__iexact=wanted)) | Q(
        kind=ChannelKind.ORG, organization__name__iexact=wanted
    )
    matches = list(findable_channels_for(account).filter(named).order_by("pk"))
    exact = [channel for channel in matches if channel.display_name == wanted]
    return (exact or matches or [None])[0]


def channel_opening(account: AccountDB, line: str) -> tuple[Channel, str] | None:
    """The channel whose name opens ``line``, and the rest of the line (#6266): "lantern
    wardens hi" is that channel and "hi". Only channels the account may name count, and the
    longest name wins. None when the line opens with no channel's name."""
    typed = line.strip().lower()
    for channel in sorted(
        findable_channels_for(account), key=lambda c: len(c.display_name), reverse=True
    ):
        name = channel.display_name.lower()
        if typed == name or typed.startswith(f"{name} "):
            return channel, line.strip()[len(name) :].strip()
    return None


# ---------------------------------------------------------------- identity


def _speaking_tenure_qs(channel: Channel) -> QuerySet[RosterTenure]:
    """Every player's current tenures whose character may speak in ``channel``."""
    qs = RosterTenure.objects.current()
    if channel.kind == ChannelKind.ORG:
        organization = channel.organization
        if organization is None or organization.is_covert:
            return qs.none()
        qs = qs.filter(_membership_tenure_q(_org_cascade_ids(organization))).distinct()
    return qs


def _eligible_tenure_qs(account: AccountDB, channel: Channel) -> QuerySet[RosterTenure]:
    return _speaking_tenure_qs(channel).filter(player_data_id=account.pk)


def eligible_tenures(account: AccountDB, channel: Channel) -> list[RosterTenure]:
    """The account's current tenures that may speak in ``channel``, by character name."""
    return list(
        _eligible_tenure_qs(account, channel)
        .select_related("roster_entry__character_sheet__character")
        .order_by("roster_entry__character_sheet__character__db_key", "pk")
    )


def default_tenure_for(account: AccountDB, channel: Channel) -> RosterTenure | None:
    """The tenure of the puppeted character (else of the selected character), if it is
    eligible here; otherwise None. Never falls back to "first eligible"."""
    eligible = {t.roster_entry.character_sheet_id: t for t in eligible_tenures(account, channel)}
    puppets = [p for p in account.get_puppeted_characters() if p is not None]
    if puppets:
        for puppet in puppets:
            if puppet.pk in eligible:
                return eligible[puppet.pk]
        return None
    player = _player_data(account)
    entry = player.selected_entry if player is not None else None
    if entry is None:
        return None
    return eligible.get(entry.character_sheet_id)


def _may_speak(account: AccountDB, channel: Channel, tenure_id: int | None) -> bool:
    return _eligible_tenure_qs(account, channel).filter(pk=tenure_id).exists()


def _check_identity(account: AccountDB, channel: Channel, tenure: RosterTenure) -> None:
    if not _may_speak(account, channel, tenure.pk):
        raise ChannelError(ChannelError.INELIGIBLE_IDENTITY)


# ---------------------------------------------------------------- subscriptions


def _require_access(account: AccountDB, channel: Channel) -> None:
    # Ban first: a ban also removes access, and the player should hear why.
    if _is_banned(account, channel):
        raise ChannelError(ChannelError.BANNED)
    if not can_access_channel(account, channel):
        raise ChannelError(ChannelError.NO_ACCESS)


def subscribe(
    account: AccountDB, channel: Channel, *, speaker_sheet_id: int | None = None
) -> ChannelSubscription:
    """Join ``channel`` (idempotent), pre-filling the speaking identity. A new subscriber
    starts caught up: what was said before they joined is history, not unread. Someone
    already in it keeps a speaker who may still speak there, and is offered one otherwise.

    ``speaker_sheet_id`` is the character the request acts as (a web tab, #5593). It is
    offered when it may speak here, and nobody otherwise. Without it the identity is
    ``default_tenure_for``."""
    _require_access(account, channel)
    existing = ChannelSubscription.objects.filter(account=account, channel=channel).first()
    if existing is not None and _may_speak(account, channel, existing.display_tenure_id):
        return existing
    if speaker_sheet_id is None:
        speaker = default_tenure_for(account, channel)
    else:
        speaker = next(
            (
                tenure
                for tenure in eligible_tenures(account, channel)
                if tenure.roster_entry.character_sheet_id == speaker_sheet_id
            ),
            None,
        )
    if existing is not None:
        return update_subscription(existing, display_tenure=speaker)
    return ChannelSubscription.objects.create(
        account=account,
        channel=channel,
        display_tenure=speaker,
        last_read_at=timezone.now(),
    )


def join_public_channel(account: AccountDB) -> None:
    """Put a new account in Public (#6266). It has no character yet, so nobody is chosen
    to speak: ``offer_public_speaker`` does that when it enters the world. Called once per
    account, so a player who leaves Public is never put back."""
    channel = ensure_public_channel()
    if _is_banned(account, channel):
        return
    ChannelSubscription.objects.get_or_create(
        account=account, channel=channel, defaults={"last_read_at": timezone.now()}
    )


def offer_public_speaker(account: AccountDB, character: ObjectDB) -> None:
    """The character a player enters the world as speaks for them in Public, unless they
    chose another who still may. Nothing for a player who is not in Public, or whom staff
    have shut out of it (a ban, or the channel switched off)."""
    subscription = ChannelSubscription.objects.filter(
        account=account, channel__kind=ChannelKind.PUBLIC, channel__name=PUBLIC_CHANNEL_NAME
    ).first()
    if subscription is not None and can_access_channel(account, subscription.channel):
        subscribe(account, subscription.channel, speaker_sheet_id=character.pk)


def update_subscription(  # noqa: PLR0913 - one keyword per independently settable preference
    subscription: ChannelSubscription,
    *,
    display_tenure: RosterTenure | None | Unset = UNSET,
    muted: bool | Unset = UNSET,
    collapsed: bool | Unset = UNSET,
    notification_level: str | Unset = UNSET,
    sort_order: int | Unset = UNSET,
) -> ChannelSubscription:
    """Change any subset of a subscription's preferences."""
    fields: list[str] = []
    if not isinstance(display_tenure, Unset):
        if display_tenure is not None:
            _check_identity(subscription.account, subscription.channel, display_tenure)
        subscription.display_tenure = display_tenure
        fields.append("display_tenure")
    if not isinstance(muted, Unset):
        subscription.muted = muted
        fields.append("muted")
    if not isinstance(collapsed, Unset):
        subscription.collapsed = collapsed
        fields.append("collapsed")
    if not isinstance(notification_level, Unset):
        subscription.notification_level = notification_level
        fields.append("notification_level")
    if not isinstance(sort_order, Unset):
        subscription.sort_order = sort_order
        fields.append("sort_order")
    if fields:
        subscription.save(update_fields=fields)
    return subscription


def unsubscribe(account: AccountDB, channel: Channel) -> None:
    ChannelSubscription.objects.filter(account=account, channel=channel).delete()


# ---------------------------------------------------------------- posting


def post_to_channel(*, account: AccountDB, channel: Channel, body: str) -> ChannelMessage:
    """Post ``body`` as the subscription's chosen tenure and deliver it live."""
    text = (body or "").strip()
    if not text:
        raise ChannelError(ChannelError.EMPTY)
    if len(text) > CHANNEL_MESSAGE_MAX_LENGTH:
        raise ChannelError(ChannelError.TOO_LONG)
    _require_access(account, channel)
    subscription = ChannelSubscription.objects.filter(account=account, channel=channel).first()
    if subscription is None:
        raise ChannelError(ChannelError.NOT_SUBSCRIBED)
    tenure = subscription.display_tenure
    if tenure is None:
        raise ChannelError(ChannelError.NO_IDENTITY)
    # Re-validated at post time: the player may have left the org or ended the tenure.
    _check_identity(account, channel, tenure)
    with transaction.atomic():
        message = ChannelMessage.objects.create(channel=channel, author_tenure=tenure, body=text)
        subscription.last_read_at = message.created_at
        subscription.save(update_fields=["last_read_at"])
    deliver_channel_message(message)
    return message


# ---------------------------------------------------------------- delivery


def _account_ids_with_access(channel: Channel, account_ids: list[int]) -> set[int]:
    """Batch form of ``can_access_channel`` over candidate account ids."""
    if not channel.is_active or not account_ids:
        return set()
    banned = set(ChannelBan.objects.filter(channel=channel).values_list("account_id", flat=True))
    candidates = [pk for pk in account_ids if pk not in banned]
    if channel.kind == ChannelKind.PUBLIC:
        return set(candidates)
    if channel.kind == ChannelKind.STAFF:
        from evennia.accounts.models import AccountDB  # noqa: PLC0415

        return set(
            AccountDB.objects.filter(pk__in=candidates, is_staff=True).values_list("pk", flat=True)
        )
    organization = channel.organization
    if organization is None or organization.is_covert:
        return set()
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    staff = set(
        AccountDB.objects.filter(pk__in=candidates, is_staff=True).values_list("pk", flat=True)
    )
    members = set(
        RosterTenure.objects.current()
        .filter(_membership_tenure_q(_org_cascade_ids(organization)))
        .filter(player_data_id__in=candidates)
        .values_list("player_data_id", flat=True)
    )
    return staff | members


#: A body that poses: a colon, then a word or ``'s``. Smileys (``:)``, ``:P``, ``:'(``) stay
#: speech. ``frontend/src/channels/spokenLine.ts`` reads a body the same way.
_POSE_BODY = re.compile(
    r"^:\s*(?:(?P<words>[^\W\d_]{2}.*)|(?P<joined>['\u2019,]\s?[^\W\d_].*))$", re.DOTALL
)


def spoken_line(speaker: str, body: str) -> str:
    """One channel line: "Ariel: hi", or "Ariel waves." for the body ``:waves.`` (#6266)."""
    pose = _POSE_BODY.match(body)
    if pose is None:
        return f"{speaker}: {body}"
    if pose["words"] is None:
        return f"{speaker}{pose['joined']}"
    return f"{speaker} {pose['words']}"


def _send(subscription: ChannelSubscription, message: ChannelMessage, *, is_own: bool) -> None:
    channel = message.channel
    speaker = message.author_tenure.speaker_name
    payload = asdict(
        ChannelMessagePayload(
            message_id=message.pk,
            channel_id=channel.pk,
            channel_name=channel.display_name,
            speaker=speaker,
            body=message.body,
            created_at=message.created_at.isoformat(),
            is_own=is_own,
            notification_level=subscription.notification_level,
        )
    )
    line = f"[{channel.display_name}] {spoken_line(speaker, message.body)}"
    for session in subscription.account.sessions.all():
        if str(session.protocol_key or "") in WEB_PROTOCOL_KEYS:
            session.msg(channel_message=((), payload))
        else:
            session.msg(text=(line, {"type": "channel"}))


def _push_best_effort(push: Callable[[], None], failure: str) -> None:
    """Run one live push; a failure is logged, never raised (the row write already
    happened, and one bad session must not stop the rest)."""
    try:
        push()
    except Exception:  # noqa: BLE001 - best-effort push; the database change is already made
        log_trace(failure)


def _send_removed(subscription: ChannelSubscription, payload: dict[str, int]) -> None:
    for session in subscription.account.sessions.all():
        if str(session.protocol_key or "") in WEB_PROTOCOL_KEYS:
            session.msg(channel_message_removed=((), payload))


def deliver_channel_message(message: ChannelMessage) -> None:
    """Push ``message`` live to every subscriber who may see it, the author included."""
    channel = message.channel
    author_player = message.author_tenure.player_data
    subscriptions = list(channel.subscriptions.select_related("account"))
    reader_ids = [s.account_id for s in subscriptions if s.account_id != author_player.pk]
    allowed = _account_ids_with_access(channel, reader_ids)
    blocked = blocked_player_ids_for(author_player)
    author_sheet_id = message.author_tenure.roster_entry.character_sheet_id
    author_primary = Persona.objects.filter(
        character_sheet_id=author_sheet_id,
        persona_type=PersonaType.PRIMARY,
    ).first()
    if author_primary is not None:
        blocked |= account_ids_hiding_persona(author_primary)
    muting = muter_player_ids_of(author_sheet_id)
    for subscription in subscriptions:
        is_own = subscription.account_id == author_player.pk
        if not is_own and (
            subscription.muted
            or subscription.account_id not in allowed
            or subscription.account_id in blocked
            or subscription.account_id in muting
        ):
            continue
        _push_best_effort(
            partial(_send, subscription, message, is_own=is_own),
            f"channel push failed for message={message.pk} subscription={subscription.pk}",
        )


# ---------------------------------------------------------------- reading


def people_on(viewer: AccountDB, channel: Channel) -> list[str]:
    """Who ``viewer`` is told is on ``channel`` (#6266), by the name each speaks under.

    Only someone ``who`` lists for this viewer as that same character counts. Quiet mode, a
    block, concealment and a mask all leave a player out. So does speaking as a character who
    is not in play or may no longer speak here, which would tie it to the player's others."""
    _require_access(viewer, channel)
    rows = list(
        channel.subscriptions.filter(
            display_tenure__in=_speaking_tenure_qs(channel),
            display_tenure__roster_entry__character_sheet__personas__persona_type=PersonaType.PRIMARY,
            display_tenure__roster_entry__character_sheet__personas__in=[
                entry.persona_id for entry in who_listing(viewer)
            ],
        ).select_related("display_tenure__roster_entry__character_sheet__character")
    )
    allowed = _account_ids_with_access(channel, [row.account_id for row in rows])
    names = [row.display_tenure.speaker_name for row in rows if row.account_id in allowed]
    return sorted(names, key=str.lower)


def history_for(account: AccountDB, channel: Channel) -> QuerySet[ChannelMessage]:
    """The channel's messages for this reader, muted authors dropped. Blocked authors
    stay in (the serializer hides them via ``hidden_author_player_ids`` and
    ``hidden_author_sheet_ids``)."""
    return (
        channel.messages.exclude(
            author_tenure__roster_entry__character_sheet_id__in=_muted_author_sheet_ids(account)
        )
        .select_related("author_tenure__roster_entry__character_sheet__character")
        .order_by("created_at", "pk")
    )


def unread_counts(account: AccountDB, subscriptions: list[ChannelSubscription]) -> dict[int, int]:
    """Unread messages per subscription pk (one query for the lot): messages after
    ``last_read_at``, own, muted and blocked authors excluded; 0 for a muted channel
    or level NONE."""
    counts = {subscription.pk: 0 for subscription in subscriptions}
    live = [
        subscription
        for subscription in subscriptions
        if not subscription.muted
        and subscription.notification_level != ChannelNotificationLevel.NONE
    ]
    if not live:
        return counts
    excluded = {account.pk} | hidden_author_player_ids(account)
    hidden_sheets = hidden_author_sheet_ids(account) | _muted_author_sheet_ids(account)
    unread = Q()
    for subscription in live:
        since = Q(channel_id=subscription.channel_id)
        if subscription.last_read_at is not None:
            since &= Q(created_at__gt=subscription.last_read_at)
        unread |= since
    rows = (
        ChannelMessage.objects.filter(unread)
        .exclude(author_tenure__player_data_id__in=excluded)
        .exclude(author_tenure__roster_entry__character_sheet_id__in=hidden_sheets)
        .order_by()
        .values("channel_id")
        .annotate(total=Count("pk"))
    )
    by_channel = {row["channel_id"]: row["total"] for row in rows}
    for subscription in live:
        counts[subscription.pk] = by_channel.get(subscription.channel_id, 0)
    return counts


def unread_count(subscription: ChannelSubscription) -> int:
    """Unread messages since ``last_read_at``; 0 for a muted channel or level NONE."""
    return unread_counts(subscription.account, [subscription])[subscription.pk]


def mark_read(subscription: ChannelSubscription) -> None:
    subscription.last_read_at = timezone.now()
    subscription.save(update_fields=["last_read_at"])


# ---------------------------------------------------------------- moderation


def _require_staff(staff_account: AccountDB) -> None:
    if not staff_account.is_staff:
        raise ChannelError(ChannelError.NOT_STAFF)


def delete_channel_message(*, message: ChannelMessage, staff_account: AccountDB) -> None:
    """Delete ``message`` and tell every subscriber's web sessions to drop it."""
    _require_staff(staff_account)
    channel = message.channel
    payload = asdict(ChannelMessageRemovedPayload(message_id=message.pk, channel_id=channel.pk))
    message.delete()
    for subscription in channel.subscriptions.select_related("account"):
        _push_best_effort(
            partial(_send_removed, subscription, payload),
            f"channel removal push failed for message={payload['message_id']} "
            f"subscription={subscription.pk}",
        )


def ban_channel_author(
    *, message: ChannelMessage, staff_account: AccountDB, reason: str = ""
) -> ChannelBan:
    """Ban the message author's account from the channel and drop its subscription."""
    _require_staff(staff_account)
    channel = message.channel
    account = message.author_tenure.player_data.account
    with transaction.atomic():
        ban, _ = ChannelBan.objects.get_or_create(
            channel=channel,
            account=account,
            defaults={"banned_by": staff_account, "reason": reason},
        )
        ChannelSubscription.objects.filter(account=account, channel=channel).delete()
    return ban


# ---------------------------------------------------------------- provisioning


def provision_org_channel(organization: Organization) -> Channel | None:
    """Get or create the ORG channel for ``organization``.

    None for a covert org, and for an org that backs a Covenant: covenant membership
    lives in CharacterCovenantRole, not OrganizationMembership, so nobody could ever
    reach that channel (ruling, #3299).
    """
    if organization.is_covert or Covenant.objects.filter(organization=organization).exists():
        return None
    existing = Channel.objects.filter(organization=organization).first()
    if existing is not None:
        return existing
    name = organization.name[:_CHANNEL_NAME_MAX]
    # PUBLIC_CHANNEL_NAME is reserved for the public channel, so an org named "Public"
    # takes the suffix and ensure_public_channel never meets an ORG row in that slot.
    if name == PUBLIC_CHANNEL_NAME or Channel.objects.filter(name=name).exists():
        name = organization.name[: _CHANNEL_NAME_MAX - len(_ORG_NAME_SUFFIX)] + _ORG_NAME_SUFFIX
        if Channel.objects.filter(name=name).exists():
            suffix = f" (org {organization.pk})"
            name = organization.name[: _CHANNEL_NAME_MAX - len(suffix)] + suffix
    return Channel.objects.create(name=name, kind=ChannelKind.ORG, organization=organization)


def provision_missing_org_channels() -> int:
    """Provision the ORG channel of every org that should have one and lacks it (seed and
    config orgs made before or outside the creation paths); return how many were made."""
    missing = Organization.objects.filter(
        is_covert=False, ooc_channel__isnull=True, covenant__isnull=True
    ).order_by("pk")
    return sum(1 for org in missing if provision_org_channel(org) is not None)


def ensure_public_channel() -> Channel:
    """Get or create the PUBLIC channel. Matches on name AND kind, so a non-public row that
    somehow holds the reserved name is never returned as the public channel."""
    clash = (
        Channel.objects.filter(name=PUBLIC_CHANNEL_NAME).exclude(kind=ChannelKind.PUBLIC).first()
    )
    if clash is not None:
        msg = (
            f"Channel {clash.pk} ({clash.kind}) holds the reserved public channel name "
            f"{PUBLIC_CHANNEL_NAME!r}; rename it before provisioning the public channel."
        )
        raise ValueError(msg)
    channel, _ = Channel.objects.get_or_create(
        name=PUBLIC_CHANNEL_NAME,
        kind=ChannelKind.PUBLIC,
        defaults={"description": PUBLIC_CHANNEL_DESCRIPTION},
    )
    return channel


# ---------------------------------------------------------------- pruning


def prune_channel_history(*, cap: int = CHANNEL_HISTORY_CAP) -> int:
    """Delete every message beyond the newest ``cap`` in each channel; return the count."""
    ranked = ChannelMessage.objects.annotate(
        rank=Window(
            expression=RowNumber(),
            partition_by=[F("channel_id")],
            order_by=[F("created_at").desc(), F("pk").desc()],
        )
    )
    stale_ids = list(ranked.filter(rank__gt=cap).values_list("pk", flat=True))
    if not stale_ids:
        return 0
    ChannelMessage.objects.filter(pk__in=stale_ids).delete()
    return len(stale_ids)
