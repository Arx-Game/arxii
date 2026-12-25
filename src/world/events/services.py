"""Service functions for event lifecycle, invitations, and visibility."""

from datetime import datetime, timedelta
import math
from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import Q, QuerySet, Sum
from django.utils import timezone

from evennia_extensions.models import ObjectDisplayData, RoomProfile, room_is_publicly_listed
from world.events.constants import RSVP_OPEN_STATUSES, EventStatus, InvitationTargetType
from world.events.models import (
    CateringRole,
    Event,
    EventCatering,
    EventGrandeurContribution,
    EventHost,
    EventInvitation,
    EventModification,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB

    from evennia_extensions.models import PlayerData
    from world.currency.models import CharacterPurse, OrganizationTreasury
    from world.items.models import ItemInstance
from world.events.types import EventError
from world.game_clock.constants import TimePhase
from world.game_clock.jump import JumpPlan
from world.game_clock.services import get_ic_date_for_real_time
from world.scenes.block_services import blocked_player_ids_for, persona_player
from world.scenes.constants import ScenePrivacyMode
from world.scenes.known_faces import is_listed_face
from world.scenes.models import Persona, Scene, SceneParticipation
from world.scenes.mute_services import muted_player_ids_for
from world.societies.models import Organization, OrganizationMembership, Society

# Minimum gap between events at the same location (real hours)
LOCATION_GAP_HOURS = 6


def validate_location_gap(
    location_id: int,
    scheduled_real_time: datetime,
    exclude_event_id: int | None = None,
) -> bool:
    """Check that no other event at this location is within LOCATION_GAP_HOURS.

    Returns True if the time slot is available.
    """
    window_start = scheduled_real_time - timedelta(hours=LOCATION_GAP_HOURS)
    window_end = scheduled_real_time + timedelta(hours=LOCATION_GAP_HOURS)
    qs = Event.objects.filter(
        location_id=location_id,
        scheduled_real_time__gte=window_start,
        scheduled_real_time__lte=window_end,
    ).exclude(status__in=[EventStatus.CANCELLED, EventStatus.COMPLETED])
    if exclude_event_id:
        qs = qs.exclude(id=exclude_event_id)
    return not qs.exists()


def may_hold_event_in(
    location: RoomProfile, persona: Persona | None, *, account: "AccountDB | None" = None
) -> bool:
    """Whether ``persona``, played by ``account``, may hold an event in this room (#5034).

    Anyone may hold one in a publicly listed room. An event opens any other room to its
    guests, and a public event opens its scene to every reader, so there it takes the
    standing that changing the room takes (TENANT or better, never a guest key). A GM also
    holds events in their own story area and their own scene room, and staff anywhere.
    """
    from world.gm.models import StoryArea  # noqa: PLC0415
    from world.instances.constants import InstanceStatus  # noqa: PLC0415
    from world.instances.models import InstancedRoom  # noqa: PLC0415
    from world.locations.constants import LocationRole  # noqa: PLC0415
    from world.locations.services import has_standing  # noqa: PLC0415

    room = location.objectdb
    if room_is_publicly_listed(room) or has_standing(persona, room, at_least=LocationRole.TENANT):
        return True
    if account is None:
        return False
    return (
        account.is_staff
        or StoryArea.objects.filter(area_id=location.area_id, gm__account=account).exists()
        or InstancedRoom.objects.filter(
            room=location, gm_owner__account=account, status=InstanceStatus.ACTIVE
        ).exists()
    )


def ic_time_of_event(scheduled_real_time: datetime) -> datetime:
    """The in-game date of an event at this real time: the one a running clock will show by
    then or a paused clock shows, else, with no clock, the real one (#5712)."""
    return get_ic_date_for_real_time(scheduled_real_time) or scheduled_real_time


def create_event(  # noqa: PLR0913 - event creation requires all scheduling fields
    *,
    name: str,
    location_id: int,
    scheduled_real_time: datetime,
    host_persona: Persona,
    description: str = "",
    is_public: bool = True,
    scheduled_ic_time: datetime | None = None,
    time_phase: str = TimePhase.DAY,
    status: str = EventStatus.DRAFT,
    account: "AccountDB | None" = None,
) -> Event:
    """Create an event with a primary host.

    If scheduled_ic_time is not provided, it is read from the game clock
    (``ic_time_of_event``).
    Validates the location gap constraint before creating. ``account`` is who creates it,
    for the rooms staff and GMs may use (``may_hold_event_in``).

    Raises:
        EventError: If the host may not hold an event in the room, or the location time
            slot is unavailable.
    """
    location = RoomProfile.objects.filter(pk=location_id).first()
    if location is None or not may_hold_event_in(location, host_persona, account=account):
        raise EventError(EventError.ROOM_NOT_YOURS)
    if not validate_location_gap(location_id, scheduled_real_time):
        raise EventError(EventError.LOCATION_GAP)

    if scheduled_ic_time is None:
        scheduled_ic_time = ic_time_of_event(scheduled_real_time)

    event = Event.objects.create(
        name=name,
        description=description,
        location_id=location_id,
        status=status,
        is_public=is_public,
        scheduled_real_time=scheduled_real_time,
        scheduled_ic_time=scheduled_ic_time,
        time_phase=time_phase,
    )
    EventHost.objects.create(event=event, persona=host_persona, is_primary=True)
    return event


def schedule_event(event: Event) -> Event:
    """Transition an event from DRAFT to SCHEDULED."""
    if event.status != EventStatus.DRAFT:
        raise EventError(EventError.SCHEDULE_INVALID)
    event.status = EventStatus.SCHEDULED
    event.save(update_fields=["status", "updated_at"])
    return event


def _apply_room_overlay(event: Event) -> None:
    """Apply the event's room description overlay to the room's temporary description."""
    try:
        overlay = event.modification.room_description_overlay
    except EventModification.DoesNotExist:
        return
    if not overlay:
        return
    display_data, _ = ObjectDisplayData.objects.get_or_create(object_id=event.location_id)
    display_data.temporary_description = overlay
    display_data.save(update_fields=["temporary_description", "updated_date"])


def _revert_room_overlay(event: Event) -> None:
    """Clear the room's temporary description if it still matches this event's overlay.

    Only clears if the current temporary_description matches the event's overlay,
    so a subsequent event's overlay is not accidentally wiped.
    """
    try:
        overlay = event.modification.room_description_overlay
    except EventModification.DoesNotExist:
        return
    if not overlay:
        return
    try:
        display_data = ObjectDisplayData.objects.get(object_id=event.location_id)
    except ObjectDisplayData.DoesNotExist:
        return
    if display_data.temporary_description == overlay:
        display_data.temporary_description = ""
        display_data.save(update_fields=["temporary_description", "updated_date"])


def _session_gm_may_hold_it(event: Event) -> bool:
    """Whether a GM of the story this event is a session of has a right to its room (#5034).

    The GM schedules the session in a room of theirs, and the host may be somebody else's
    character, who has none. The GM's right is asked for now, because it can end too.
    """
    from world.stories.constants import SessionRequestStatus  # noqa: PLC0415

    sessions = event.session_requests.filter(status=SessionRequestStatus.SCHEDULED)
    return any(
        may_hold_event_in(event.location, None, account=gm)
        for session in sessions.select_related("episode__chapter__story")
        for gm in session.story.owners.all()
    )


def _check_room_is_open_to(event: Event, account: "AccountDB | None") -> None:
    """Refuse a start in a room the host has no right to, or one where a scene is running.

    The host's right is asked for again here because it can end after the event is made. A
    session of a story also runs in a room that is its GM's. A room has one scene at a time,
    as with Start Scene: the event needs a scene of its own, which ending the event finishes.
    """
    host = event.hosts.filter(is_primary=True).select_related("persona").first()
    persona = host.persona if host is not None else None
    if not (
        may_hold_event_in(event.location, persona, account=account)
        or _session_gm_may_hold_it(event)
    ):
        raise EventError(EventError.ROOM_NOT_YOURS)
    if Scene.objects.active_for_room(event.location.objectdb).exists():
        raise EventError(EventError.SCENE_ALREADY_ACTIVE)


def _make_scene_owners(scene: Scene, event: Event) -> None:
    """Mark who may run an event's new scene: those Start Scene would, and the hosts.

    A host need not be in the room to start the event, and must be able to end its scene.
    """
    from world.scenes.scene_admin_services import (  # noqa: PLC0415
        add_present_as_co_owners,
        enroll_present_table_gms,
    )

    room = event.location.objectdb
    add_present_as_co_owners(scene, room)
    enroll_present_table_gms(scene, room)
    for host in event.hosts.filter(persona__isnull=False).select_related("persona"):
        account = host.persona.character_sheet.character.active_account
        if account is not None:
            SceneParticipation.objects.update_or_create(
                scene=scene, account=account, defaults={"is_owner": True}
            )


def start_event(event: Event, *, account: "AccountDB | None" = None) -> Event:
    """Transition an event from SCHEDULED to ACTIVE and create a linked Scene.

    The Scene is created at the event's location with the event's name.
    Privacy mode auto-derived: public events get public scenes; private events
    require a non-public room (``Event.is_public`` is calendar visibility,
    distinct from ``RoomProfile.is_public`` which governs room listing).
    Starting a private event in a publicly-listed room is rejected with
    ``EventError.PRIVATE_IN_PUBLIC_ROOM``. Applies room description overlay
    if configured.

    Wraps scene creation + status update in a transaction. Uses
    select_for_update to prevent duplicate scenes from concurrent requests.

    ``account`` is who starts it, for the rooms staff and GMs may use.

    Raises:
        EventError: If the event is not SCHEDULED, if a private event is
            attempted in a publicly-listed room, if the host may not hold an
            event in the room, or if a scene is already running there.
    """
    with transaction.atomic():
        event = Event.objects.select_for_update().get(pk=event.pk)
        if event.status != EventStatus.SCHEDULED:
            raise EventError(EventError.START_INVALID)

        privacy = ScenePrivacyMode.PUBLIC if event.is_public else ScenePrivacyMode.PRIVATE
        if privacy != ScenePrivacyMode.PUBLIC and event.location.is_public:
            raise EventError(EventError.PRIVATE_IN_PUBLIC_ROOM)
        _check_room_is_open_to(event, account)
        from world.scenes.place_services import create_scene_in_room  # noqa: PLC0415

        scene = create_scene_in_room(
            event.location.objectdb, name=event.name, privacy_mode=privacy, event=event
        )
        # Link any accepted crossover invites to this freshly-spawned scene —
        # creates the EpisodeScene row for each invited story's accepted episode
        # and enrolls the invited Lead GM as a scene GM (#2002).
        from world.stories.services.crossover import (  # noqa: PLC0415
            link_accepted_invites_for_scene,
        )

        link_accepted_invites_for_scene(scene, event)
        # In this transaction: the scene is announced when it commits, and each page is
        # told then whether its player is an owner. After the crossover link, which only
        # makes a GM of an account that has no row yet.
        _make_scene_owners(scene, event)

        _apply_room_overlay(event)

        event.status = EventStatus.ACTIVE
        event.started_at = timezone.now()
        event.save(update_fields=["status", "started_at", "updated_at"])
    return event


def _finish_event_scenes(event: Event) -> None:
    """Finish any active scenes linked to this event.

    ``finish_scene_full`` is the one path a room's scene ends by (#5774), so an event's scene
    pays its rewards, releases a waiting narration prompt, sends lent NPCs home and tells the
    guests' pages, as End Scene does.
    """
    from world.scenes.scene_admin_services import finish_scene_full  # noqa: PLC0415

    # At most one active scene per event (enforced by unique_active_scene_per_event constraint)
    for scene in Scene.objects.filter(event=event, is_active=True):
        finish_scene_full(scene)


def complete_event(event: Event) -> Event:
    """Transition an event from ACTIVE to COMPLETED, finish linked scenes, and revert room."""
    with transaction.atomic():
        event = Event.objects.select_for_update().get(pk=event.pk)
        if event.status != EventStatus.ACTIVE:
            raise EventError(EventError.COMPLETE_INVALID)
        _finish_event_scenes(event)
        _revert_room_overlay(event)
        event.status = EventStatus.COMPLETED
        event.ended_at = timezone.now()
        event.save(update_fields=["status", "ended_at", "updated_at"])
        _award_catering_prestige(event)
        _award_grandeur_prestige(event)
    return event


# --- Event catering → host prestige (#2852) ---------------------------------
# Mirrors the ceremony finish→prestige precedent: the one reward hook on event
# completion. Magnitudes PLACEHOLDER.

CATERING_PRESTIGE_ITEM_CAP = 12
CATERING_DEED_MINIMUM_SCORE = 2


def designate_catering_container(
    event: Event, contributor: "ObjectDB", container_instance: "ItemInstance"
) -> EventCatering:
    """Flag a container as catering for *event* (#2869).

    The vessel keeps living its life — it is not consumed, moved, or locked.
    From here on, any consumable put into it tags for this event and counts
    toward the host's Hospitality prestige. Re-flagging is idempotent.
    """
    if event.status not in (EventStatus.SCHEDULED, EventStatus.ACTIVE):
        raise EventError(EventError.CATER_INVALID)
    if not container_instance.template.is_container:
        raise EventError(EventError.CATER_NOT_CONTAINER)
    persona = _contributor_persona(contributor)
    if persona is None:
        raise EventError(EventError.CATER_NO_PERSONA)
    row, _created = EventCatering.objects.get_or_create(
        event=event,
        item_instance=container_instance,
        defaults={"role": CateringRole.CONTAINER, "contributed_by": persona},
    )
    return row


def catering_event_for_container(container_instance: "ItemInstance") -> Event | None:
    """The open event this container is currently catering, if any (#2869)."""
    row = (
        EventCatering.objects.filter(
            item_instance=container_instance,
            role=CateringRole.CONTAINER,
            event__status__in=(EventStatus.SCHEDULED, EventStatus.ACTIVE),
        )
        .select_related("event")
        .order_by("-created_at")
        .first()
    )
    return row.event if row is not None else None


def tag_catered_provision(
    item_instance: "ItemInstance",
    container_instance: "ItemInstance",
    contributor: "ObjectDB | None" = None,
) -> EventCatering | None:
    """Tag a consumable set out in a catering vessel (#2869).

    Called from the put-in path. Non-consumables and un-flagged containers
    are silently ignored — putting a knife in a banquet table is just
    storage. The tag is permanent and deduped per (event, item): taking the
    dish back out (or eating it) never untags it, and shuffling it in and
    out cannot farm prestige.
    """
    if not item_instance.template.is_consumable:
        return None
    event = catering_event_for_container(container_instance)
    if event is None:
        return None
    row, _created = EventCatering.objects.get_or_create(
        event=event,
        item_instance=item_instance,
        defaults={
            "role": CateringRole.PROVISION,
            "contributed_by": _contributor_persona(contributor),
        },
    )
    return row


def catering_history(item_instance: "ItemInstance") -> list[EventCatering]:
    """Every event this item has served at, newest first (#2869) — the souvenir."""
    return list(EventCatering.objects.filter(item_instance=item_instance).select_related("event"))


def _contributor_persona(contributor: "ObjectDB | None"):
    """The acting persona behind a catering act, or None."""
    if contributor is None:
        return None
    sheet = contributor.character_sheet
    if sheet is None:
        return None
    return sheet.active_persona or sheet.primary_persona


def _catering_score(event: Event) -> int:
    """Sum of quality multipliers over the tagged provisions, capped (#2869).

    Reads the live items — the spread is whatever was set out, whether or
    not it is still sitting in the vessel when the night ends.
    """
    rows = list(
        event.catering.filter(role=CateringRole.PROVISION).select_related(
            "item_instance__quality_tier"
        )[:CATERING_PRESTIGE_ITEM_CAP]
    )
    total = 0.0
    for row in rows:
        tier = row.item_instance.quality_tier
        total += float(tier.stat_multiplier) if tier is not None else 1.0
    return round(total)


def _award_catering_prestige(event: Event) -> None:
    """The host's prestige and their house's stature from a catered spread.

    Minted a Hospitality *Legend deed* until #3463. A feast risks nothing, so
    under the bard test it is worth no song — prestige and stature only. The
    function keeps its name because prestige is what it was always for; the
    legend deed was the part that did not belong.
    """
    score = _catering_score(event)
    if score < CATERING_DEED_MINIMUM_SCORE:
        return
    host = (
        EventHost.objects.filter(event=event, is_primary=True).select_related("persona").first()
        or EventHost.objects.filter(event=event).select_related("persona").first()
    )
    if host is None or host.persona is None:
        return
    _apply_grand_display(host.persona, score)


def _apply_grand_display(persona, score: int) -> None:
    """A lavish enough spread is a grand display (#3093): the host's house
    looks stronger than the ledgers say. Bounded upward bluff — the mirror
    of whisper campaigns."""
    from world.societies.houses.stature_services import apply_grand_display  # noqa: PLC0415
    from world.societies.models import OrganizationMembership  # noqa: PLC0415

    membership = (
        OrganizationMembership.objects.active()
        .filter(persona=persona, organization__family__isnull=False)
        .select_related("organization", "rank")
        .order_by("rank__tier")
        .first()
    )
    if membership is None:
        return
    apply_grand_display(membership.organization, score)


# --- Event grandeur → host/honoree prestige (#2357) --------------------------
# Catering-shaped sibling for the once-in-a-lifetime event spend (wedding,
# coronation, grand ball): a currency sink recorded per contribution, summed
# into a sqrt-diminishing-returns score at completion, minted via the same
# create_solo_deed + apply_grand_display pipeline catering uses. Ratified
# 2026-08-15: for ceremony-linked (WEDDING/CORONATION) events the economic
# cost IS the gate — no is_milestone flag, no cooldown bookkeeping; plain
# diminishing returns apply to every event alike. All magnitudes PLACEHOLDER.

GRANDEUR_COPPER_TO_POINT_RATE = 1000
GRANDEUR_SCORE_CAP = 40
GRANDEUR_DEED_MINIMUM_SCORE = 3


# Ceremony type keys whose honorees get an additive grandeur cut (#2357 amendments).
# "coronation" is not yet a valid CeremonyTypeKey choice (lands with #2358) — the
# plain string check is forward-compatible: no Ceremony row can carry that key
# until #2358 adds it, so this simply never matches until then.
def contribute_grandeur(  # noqa: PLR0913 - purse/treasury source pair is co-equal, mirrors transfer()
    event: Event,
    persona: Persona,
    *,
    category: str,
    amount: int,
    from_purse: "CharacterPurse | None" = None,
    from_treasury: "OrganizationTreasury | None" = None,
) -> EventGrandeurContribution:
    """Spend on an event's grandeur budget — a currency sink tagged per category (#2357).

    Mirrors ``designate_catering_container``'s shape: validates the event is
    still open for contribution, moves the money through the audited
    ``currency.services.transfer`` sink (null destination), then records the
    tagged row. The purse-vs-treasury source and any treasury spend-authority
    check are the caller's responsibility (the Action layer, mirroring
    catering's contributor resolution) — this function just moves the money
    and tags it.

    **Nonrefundable by design** (ruled by the controller 2026-08-15, spec
    silent): a SCHEDULED event can take contributions and later be
    ``cancel_event``'d — there is no grandeur-specific unwind on cancellation.
    ``transfer``'s null destination is a genuine sink (the coppers are gone,
    not parked anywhere recoverable), and no prestige is minted either
    (``_award_grandeur_prestige`` only ever runs from ``complete_event``). This
    reads as a nonrefundable-deposit flavor — throwing money at a wedding that
    falls through doesn't buy it back — rather than an oversight; revisit if
    that flavor call turns out wrong.

    Raises:
        EventError: If the event is not SCHEDULED/ACTIVE, or funds are short.
    """
    if event.status not in (EventStatus.SCHEDULED, EventStatus.ACTIVE):
        raise EventError(EventError.GRANDEUR_INVALID)
    from django.core.exceptions import ValidationError as DjangoValidationError  # noqa: PLC0415

    from world.currency.services import transfer  # noqa: PLC0415

    try:
        row = transfer(
            amount=amount,
            reason=f"Grandeur investment: {category} at {event.name}",
            from_purse=from_purse,
            from_treasury=from_treasury,
        )
    except DjangoValidationError as exc:
        raise EventError(EventError.GRANDEUR_INSUFFICIENT_FUNDS) from exc
    return EventGrandeurContribution.objects.create(
        event=event,
        category=category,
        contributed_by=persona,
        amount_spent=amount,
        transfer=row,
    )


def _grandeur_score(event: Event) -> int:
    """Sqrt-diminishing-returns score off total grandeur spend, capped (#2357).

    A house that dumps 10x the coppers gets ~3x the score, not 10x — the
    diminishing-returns lever the issue asks for. Reads the live rows, same
    shape as ``_catering_score``.
    """
    total_spent = (
        EventGrandeurContribution.objects.filter(event=event).aggregate(total=Sum("amount_spent"))[
            "total"
        ]
        or 0
    )
    if total_spent <= 0:
        return 0
    points = total_spent / GRANDEUR_COPPER_TO_POINT_RATE
    return min(GRANDEUR_SCORE_CAP, round(math.sqrt(points)))


def _award_grandeur_prestige(event: Event) -> None:
    """The host's prestige and stature from the event's spend (#2357).

    Minted a Grandeur *Legend deed* until #3463; coin buys fame and stature,
    never Legend. The honoree cut went with it — see
    ``_award_grandeur_honoree_cut``.
    """
    score = _grandeur_score(event)
    if score < GRANDEUR_DEED_MINIMUM_SCORE:
        return
    host = (
        EventHost.objects.filter(event=event, is_primary=True).select_related("persona").first()
        or EventHost.objects.filter(event=event).select_related("persona").first()
    )
    if host is None or host.persona is None:
        return
    _apply_grand_display(host.persona, score)


def cancel_event(event: Event) -> Event:
    """Cancel an event from DRAFT or SCHEDULED status."""
    with transaction.atomic():
        event = Event.objects.select_for_update().get(pk=event.pk)
        if event.status in (EventStatus.COMPLETED, EventStatus.CANCELLED):
            raise EventError(EventError.CANCEL_TERMINAL)
        if event.status == EventStatus.ACTIVE:
            raise EventError(EventError.CANCEL_ACTIVE)
        event.status = EventStatus.CANCELLED
        event.ended_at = timezone.now()
        event.save(update_fields=["status", "ended_at", "updated_at"])
    return event


def add_host(event: Event, persona: Persona, *, is_primary: bool = False) -> EventHost:
    """Add a host to an event."""
    return EventHost.objects.create(event=event, persona=persona, is_primary=is_primary)


def invitations_shown_to(
    invitations: "Iterable[EventInvitation]",
    hosts: "Iterable[EventHost]",
    *,
    sheet_ids: "Collection[int]",
    is_staff: bool,
    viewer: "AccountDB | None" = None,
) -> list[EventInvitation]:
    """The invitations a viewer playing ``sheet_ids`` reads off an event's guest list (#5403).

    An invitation to a face no list may show (a temporary mask) is read only by a host, staff
    and the character it was sent to. The viewer's own invitation from a player they blocked or
    muted is left out.
    """
    invitations = list(invitations)
    own = [
        invitation
        for invitation in invitations
        if (face := invitation.target_persona) is not None and face.character_sheet_id in sheet_ids
    ]
    # ``player_data`` is a query each time it is read, so only an invitee costs one.
    shown = invitations_not_hidden(own, viewer.player_data) if own and viewer else own
    hidden = {row.pk for row in own} - {row.pk for row in shown}
    invitations = [invitation for invitation in invitations if invitation.pk not in hidden]
    if is_staff or any(
        host.persona and host.persona.character_sheet_id in sheet_ids for host in hosts
    ):
        return invitations
    return [
        invitation
        for invitation in invitations
        if (face := invitation.target_persona) is None
        or is_listed_face(face)
        or face.character_sheet_id in sheet_ids
    ]


def invitations_not_hidden(
    invitations: "Iterable[EventInvitation]", viewer_player: "PlayerData | None"
) -> list[EventInvitation]:
    """The invitations whose sender ``viewer_player`` has not blocked or muted (#2996).

    The row is always written, so the sender's own answer never changes.
    """
    invitations = list(invitations)
    if viewer_player is None or not invitations:
        return invitations
    hidden_players = blocked_player_ids_for(viewer_player) | muted_player_ids_for(
        viewer_player=viewer_player
    )
    if not hidden_players:
        return invitations
    return [
        invitation
        for invitation in invitations
        if (sender := invitation.invited_by) is None
        or (player := persona_player(sender)) is None
        or player.pk not in hidden_players
    ]


def invited_event_ids(persona_ids: "Iterable[int]", viewer_player: "PlayerData | None") -> set[int]:
    """Events that invite one of these faces by name, less those from a hidden sender."""
    invitations = EventInvitation.objects.filter(
        target_type=InvitationTargetType.PERSONA,
        target_persona_id__in=persona_ids,
    ).select_related("invited_by__character_sheet__roster_entry")
    return {row.event_id for row in invitations_not_hidden(invitations, viewer_player)}


def is_event_host(account: "AccountDB", event: Event) -> bool:
    """Whether one of the faces of ``account``'s characters hosts ``event``."""
    return event.hosts.filter(persona_id__in=account.cached_persona_ids).exists()


def invite_persona(
    event: Event,
    target_persona: Persona,
    *,
    invited_by: Persona | None = None,
) -> EventInvitation:
    """Invite a persona to an event."""
    return EventInvitation.objects.create(
        event=event,
        target_type=InvitationTargetType.PERSONA,
        target_persona=target_persona,
        invited_by=invited_by,
    )


def invite_organization(
    event: Event,
    organization: Organization,
    *,
    invited_by: Persona | None = None,
) -> EventInvitation:
    """Invite an organization to an event."""
    return EventInvitation.objects.create(
        event=event,
        target_type=InvitationTargetType.ORGANIZATION,
        target_organization=organization,
        invited_by=invited_by,
    )


def invite_society(
    event: Event,
    society: Society,
    *,
    invited_by: Persona | None = None,
) -> EventInvitation:
    """Invite a society to an event."""
    return EventInvitation.objects.create(
        event=event,
        target_type=InvitationTargetType.SOCIETY,
        target_society=society,
        invited_by=invited_by,
    )


def set_room_description_overlay(event: Event, overlay_text: str) -> EventModification:
    """Set or update the room description overlay for an event."""
    mod, _ = EventModification.objects.update_or_create(
        event=event,
        defaults={"room_description_overlay": overlay_text},
    )
    return mod


def group_invited_q(persona_ids: "Iterable[int]") -> Q:
    """Events that invite an organization or society one of these faces belongs to now."""
    memberships = OrganizationMembership.objects.active().filter(persona_id__in=persona_ids)
    return Q(
        invitations__target_type=InvitationTargetType.ORGANIZATION,
        invitations__target_organization__in=memberships.values("organization_id"),
    ) | Q(
        invitations__target_type=InvitationTargetType.SOCIETY,
        invitations__target_society__in=memberships.values("organization__society_id"),
    )


def get_visible_events(
    persona: Persona | None = None,
    *,
    include_public: bool = True,
) -> QuerySet[Event]:
    """Return events visible to a persona.

    Public events are always included (if include_public=True).
    Private events are included if the character is a host, directly invited,
    or belongs now to an invited organization or society, under any of their faces.
    """
    qs = Event.objects.exclude(status=EventStatus.CANCELLED)

    if persona is None:
        return qs.filter(is_public=True) if include_public else qs.none()

    face_ids = list(persona.character_sheet.personas.values_list("pk", flat=True))
    public_q = Q(is_public=True) if include_public else Q()
    host_q = Q(hosts__persona_id__in=face_ids)
    invited_q = Q(pk__in=invited_event_ids(face_ids, persona_player(persona)))

    return qs.filter(public_q | host_q | invited_q | group_invited_q(face_ids)).distinct()


def respond_to_invitation(
    invitation: EventInvitation,
    persona: Persona,
    *,
    response: str,
) -> EventInvitation:
    """Record an invitee's RSVP (ACCEPTED / DECLINED) on a PERSONA invitation.

    Only persona-targeted invitations carry an RSVP — an org/society invitation
    has no per-member row. The *persona* must be a face of the character the
    invitation was sent to, whichever face they wear now. Setting the response is
    idempotent: re-responding toggles/overwrites the prior value and refreshes
    ``responded_at``.

    Raises:
        EventError: if the invitation is not a persona invite, was sent to another
            character, or belongs to an ACTIVE/COMPLETED/CANCELLED event.
    """
    if invitation.target_type != InvitationTargetType.PERSONA:
        raise EventError(EventError.RSVP_NOT_PERSONA)
    target = invitation.target_persona
    if target is None or target.character_sheet_id != persona.character_sheet_id:
        raise EventError(EventError.RSVP_NOT_YOURS)
    # RSVP only while the event is still open (DRAFT/SCHEDULED). Once active or
    # finished the host has moved past the headcount.
    if invitation.event.status not in RSVP_OPEN_STATUSES:
        raise EventError(EventError.RSVP_CLOSED)
    invitation.response = response
    invitation.responded_at = timezone.now()
    invitation.save(update_fields=["response", "responded_at"])
    return invitation


def upcoming_events() -> QuerySet[Event]:
    """Events that have not begun and whose real start is still ahead."""
    return Event.objects.filter(
        status__in=(EventStatus.DRAFT, EventStatus.SCHEDULED),
        scheduled_real_time__gt=timezone.now(),
    )


def shift_upcoming_events(plan: JumpPlan, delta: timedelta) -> int:
    """Plan moving every upcoming event's IC time by ``delta``; return how many (#5248).

    Called by ``game_clock.services.set_clock`` when staff jump the date, so an event
    still to come stays on the calendar the world is now on. It records the new times
    on ``plan`` and changes nothing itself. An IC time someone adjusted by hand keeps
    its distance from the calendar. Events that have begun or ended keep the IC moment
    they captured. Raises ``OverflowError`` if a time would leave the calendar.
    """
    if not delta:
        return 0
    events = list(upcoming_events())
    for event in events:
        plan.set(event, "scheduled_ic_time", event.scheduled_ic_time + delta)
    return len(events)
