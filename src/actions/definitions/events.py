"""Event lifecycle + invitation RSVP actions (#1499).

Exposes the player-facing event verbs as real ``Action``s on the shared
``action.run()`` seam (ADR-0001) — converging the web ``EventViewSet`` and the
telnet ``CmdEvent`` on one path. All are REGISTRY backend, ``target_type=SELF``
(the actor acts on an event/invitation resolved by id). They wrap the existing
``world.events.services`` functions; no game logic lives here.

- ``CreateEventAction`` (key ``event_create``) — create a DRAFT event as host.
- ``ScheduleEventAction`` / ``StartEventAction`` / ``CompleteEventAction`` /
  ``CancelEventAction`` — host lifecycle transitions.
- ``InviteToEventAction`` (key ``event_invite``) — invite a persona/org/society.
- ``RespondInvitationAction`` (key ``respond_invitation``) — invitee RSVP.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ObjectDoesNotExist

from actions.base import Action
from actions.constants import ActionCategory
from actions.definitions.events_inputs import (
    ANSWER,
    BY,
    CONTAINER,
    DESC,
    EVENT,
    EVENT_BY_ROW,
    GRANDEUR_AMOUNT,
    GRANDEUR_CATEGORY,
    GRANDEUR_ORGANIZATION,
    INVITATION,
    INVITE_ORGANIZATION,
    PERSONA,
    PHASE,
    ROOM,
    SOCIETY,
    TEXT,
    VISIBILITY,
    WHEN,
)
from actions.inputs.kinds import InputKind
from actions.kwarg_parsing import acting_account
from actions.prerequisites import Prerequisite
from actions.types import ActionResult, TargetType
from world.events.services import is_event_host

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.events.models import Event, EventInvitation
    from world.scenes.models import Persona


_MSG_NO_CHARACTER = "You must have an active character with a persona to manage events."
_MSG_WHICH_EVENT = "Which event? Give its number."
_MSG_WHICH_INVITATION = "Which invitation? Give its number."
_MSG_HOST_OR_STAFF_ONLY = "Only the event host or staff can do that."


@dataclass
class HasCharacterSheetPrerequisite(Prerequisite):
    """Actor must have a CharacterSheet (an active character)."""

    def is_met(
        self,
        actor: ObjectDB,
        target: ObjectDB | None = None,
        context: dict | None = None,
    ) -> tuple[bool, str]:
        try:
            actor.sheet_data  # noqa: B018
        except (AttributeError, ObjectDoesNotExist):
            return False, "No active character."
        return True, ""


def _actor_sheet(actor: ObjectDB) -> Any:
    try:
        return actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None


def _actor_persona(actor: ObjectDB) -> Persona | None:
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    sheet = _actor_sheet(actor)
    if sheet is None:
        return None
    try:
        return active_persona_for_sheet(sheet)
    except ObjectDoesNotExist:
        return None


def _event_or_none(event_id: Any) -> Event | None:
    from world.events.models import Event  # noqa: PLC0415

    if event_id is None:
        return None
    try:
        return Event.objects.get(pk=int(event_id))
    except (Event.DoesNotExist, ValueError, TypeError):
        return None


def _invitation_or_none(invitation_id: Any) -> EventInvitation | None:
    from world.events.models import EventInvitation  # noqa: PLC0415

    if invitation_id is None:
        return None
    try:
        return EventInvitation.objects.select_related("event").get(pk=int(invitation_id))
    except (EventInvitation.DoesNotExist, ValueError, TypeError):
        return None


def parse_when(value: Any) -> datetime | str:
    """A ``when=`` text as a timezone-aware datetime, or the line that refuses it.

    Accepts ISO 8601 (``Z``, numeric offset, microseconds) or ``YYYY-MM-DD [HH:MM[:SS]]``. A
    naive datetime is read in the server's current timezone so it compares against the aware
    ``timezone.now()`` (``USE_TZ=True``). ``CreateEventAction`` rejects past times.
    """
    from django.utils import timezone  # noqa: PLC0415

    if not value:
        return "Give a time, for example when=2026-07-04 19:00."
    candidate = str(value).strip()
    tz = timezone.get_current_timezone()
    # ISO 8601 first (Python 3.11+ fromisoformat handles 'Z', offset, microseconds).
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        parsed = None
    if parsed is None:
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                parsed = datetime.strptime(candidate, fmt).replace(tzinfo=tz)
            except ValueError:
                parsed = None
                continue
            break
    if parsed is None:
        return (
            f"Cannot read when='{value}' as a time. "
            "Write it as 2026-07-04 19:00 or 2026-07-04T19:00:00."
        )
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=tz)


def _create_preflight_error(name: Any, location_id: Any, scheduled_real_time: Any) -> str | None:
    """Return the first input-validation error for ``CreateEventAction``, or None.

    Consolidates the name/location/time checks (one return each in the action
    body) so ``CreateEventAction.execute`` stays under ruff's return ceiling
    (PLR0911).
    """
    if not name:
        return "An event name is required."
    if location_id is None:
        return "An event location is required."
    if not isinstance(scheduled_real_time, datetime):
        return "A scheduled time is required."
    from django.utils import timezone  # noqa: PLC0415

    if scheduled_real_time <= timezone.now():
        return "Scheduled time must be in the future."
    return None


def _is_host_or_gm(account: Any, event: Event) -> bool:
    """True if *account* is a host, a scene GM of the event, or staff.

    Mirrors ``IsEventHostGMOrStaff``: staff short-circuits, then host, then an
    active-scene GM participation on the event's scene. All three are
    account-based (a staffer or GM can manage an event with no character).
    """
    if account.is_staff:
        return True
    if is_event_host(account, event):
        return True
    from world.scenes.models import Scene  # noqa: PLC0415

    return Scene.objects.filter(
        event=event,
        is_active=True,
        participations__account=account,
        participations__is_gm=True,
    ).exists()


def _is_staff(account: Any) -> bool:
    return account.is_staff


@dataclass
class CreateEventAction(Action):
    """Create a DRAFT event with the actor's active persona as primary host."""

    key: str = "event_create"
    name: str = "Create Event"
    icon: str = "calendar-plus"
    category: str = "events"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF
    # What a typed line names; the REST create sends ``location_id``, ``description``,
    # ``scheduled_real_time``, ``is_public`` and ``time_phase`` itself, which the inputs write
    # under as well.
    inputs: ClassVar[dict[str, InputKind]] = {
        "name": TEXT,
        "room": ROOM,
        "when": WHEN,
        "desc": DESC,
        "visibility": VISIBILITY,
        "phase": PHASE,
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.events.services import create_event  # noqa: PLC0415
        from world.events.types import EventError  # noqa: PLC0415
        from world.game_clock.constants import TimePhase  # noqa: PLC0415

        persona = _actor_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_CHARACTER)

        name = kwargs.get("name")
        location_id = kwargs.get("location_id")
        scheduled_real_time = kwargs.get("scheduled_real_time")
        if scheduled_real_time is None and kwargs.get("when") is not None:
            read = parse_when(kwargs.get("when"))
            if isinstance(read, str):
                return ActionResult(success=False, message=read)
            scheduled_real_time = read
        err = _create_preflight_error(name, location_id, scheduled_real_time)
        if err:
            return ActionResult(success=False, message=err)

        try:
            event = create_event(
                name=name,
                description=kwargs.get("description", "") or "",
                location_id=int(location_id),
                scheduled_real_time=scheduled_real_time,
                host_persona=persona,
                is_public=kwargs.get("is_public", True),
                scheduled_ic_time=kwargs.get("scheduled_ic_time"),
                time_phase=kwargs.get("time_phase", TimePhase.DAY),
                account=actor.active_account,
            )
        except EventError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"You create the event '{event.name}' (#{event.pk}, draft).",
            data={"event_id": event.pk},
        )


class _HostLifecycleAction(Action):
    """Base for account-authorized host event-lifecycle transitions.

    These transitions (schedule/start/complete/cancel) are **account-authorized**:
    a staffer or scene GM can manage an event they do not own, with no character
    involved, so they take an ``account`` kwarg (not an actor) and carry no
    character-sheet prerequisite. The host/GM/staff gate is the same account-
    based predicate as the DRF permission classes (``IsEventHostOrStaff`` /
    ``IsEventHostGMOrStaff``); the viewset passes ``actor=None`` through
    ``action.run()``. Field-free (only shares the no-op prerequisite gate).
    """

    inputs: ClassVar[dict[str, InputKind]] = {"event": EVENT}

    def get_prerequisites(self) -> list[Prerequisite]:
        return []


@dataclass
class ScheduleEventAction(_HostLifecycleAction):
    """Transition an event from DRAFT to SCHEDULED (host/staff)."""

    key: str = "event_schedule"
    name: str = "Schedule Event"
    icon: str = "calendar-clock"
    category: str = "events"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB | None,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.events.services import schedule_event  # noqa: PLC0415
        from world.events.types import EventError  # noqa: PLC0415

        account = acting_account(actor, kwargs)
        event = _event_or_none(kwargs.get("event_id"))
        if event is None:
            return ActionResult(success=False, message=_MSG_WHICH_EVENT)
        if account is None or not (is_event_host(account, event) or _is_staff(account)):
            return ActionResult(success=False, message=_MSG_HOST_OR_STAFF_ONLY)
        try:
            schedule_event(event)
        except EventError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"'{event.name}' is now scheduled.",
            data={"event_id": event.pk},
        )


@dataclass
class StartEventAction(_HostLifecycleAction):
    """Transition an event from SCHEDULED to ACTIVE, spawning its Scene."""

    key: str = "event_start"
    name: str = "Start Event"
    icon: str = "play"
    category: str = "events"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB | None,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.events.services import start_event  # noqa: PLC0415
        from world.events.types import EventError  # noqa: PLC0415

        account = acting_account(actor, kwargs)
        event = _event_or_none(kwargs.get("event_id"))
        if event is None:
            return ActionResult(success=False, message=_MSG_WHICH_EVENT)
        if account is None or not (is_event_host(account, event) or _is_staff(account)):
            return ActionResult(success=False, message=_MSG_HOST_OR_STAFF_ONLY)
        try:
            start_event(event, account=account)
        except EventError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"'{event.name}' has started.",
            data={"event_id": event.pk},
        )


@dataclass
class CompleteEventAction(_HostLifecycleAction):
    """Transition an event from ACTIVE to COMPLETED (host, scene GM, or staff)."""

    key: str = "event_complete"
    name: str = "Complete Event"
    icon: str = "check-check"
    category: str = "events"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB | None,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.events.services import complete_event  # noqa: PLC0415
        from world.events.types import EventError  # noqa: PLC0415

        account = acting_account(actor, kwargs)
        event = _event_or_none(kwargs.get("event_id"))
        if event is None:
            return ActionResult(success=False, message=_MSG_WHICH_EVENT)
        if account is None or not (_is_host_or_gm(account, event) or _is_staff(account)):
            return ActionResult(
                success=False,
                message="Only the host, a scene GM, or staff can do that.",
            )
        try:
            complete_event(event)
        except EventError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"'{event.name}' is complete.",
            data={"event_id": event.pk},
        )


@dataclass
class CancelEventAction(_HostLifecycleAction):
    """Cancel a DRAFT or SCHEDULED event (host/staff only — not GMs)."""

    key: str = "event_cancel"
    name: str = "Cancel Event"
    icon: str = "calendar-x"
    category: str = "events"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB | None,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.events.services import cancel_event  # noqa: PLC0415
        from world.events.types import EventError  # noqa: PLC0415

        account = acting_account(actor, kwargs)
        event = _event_or_none(kwargs.get("event_id"))
        if event is None:
            return ActionResult(success=False, message=_MSG_WHICH_EVENT)
        if account is None or not (is_event_host(account, event) or _is_staff(account)):
            return ActionResult(success=False, message=_MSG_HOST_OR_STAFF_ONLY)
        try:
            cancel_event(event)
        except EventError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"'{event.name}' has been cancelled.",
            data={"event_id": event.pk},
        )


@dataclass
class InviteToEventAction(Action):
    """Invite a persona, organization, or society to an event (host/staff).

    Account-authorized (a staffer can invite without a character); takes an
    ``account`` kwarg and passes ``actor=None`` through ``action.run()``. A typed line runs it
    as the character, under the character's own account.

    Exactly one of ``persona``, ``org`` and ``society`` names who is invited; the web names
    ``target_type`` and ``target_id`` itself.
    """

    key: str = "event_invite"
    name: str = "Invite to Event"
    icon: str = "user-plus"
    category: str = "events"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF
    inputs: ClassVar[dict[str, InputKind]] = {
        "event": EVENT,
        "persona": PERSONA,
        "org": INVITE_ORGANIZATION,
        "society": SOCIETY,
        "by": BY,
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return []

    def execute(
        self,
        actor: ObjectDB | None,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.db import IntegrityError  # noqa: PLC0415
        from django.shortcuts import get_object_or_404  # noqa: PLC0415

        from world.events.constants import InvitationTargetType  # noqa: PLC0415
        from world.events.services import (  # noqa: PLC0415
            invite_organization,
            invite_persona,
            invite_society,
        )
        from world.events.types import EventError  # noqa: PLC0415
        from world.scenes.known_faces import contact_faces  # noqa: PLC0415
        from world.scenes.models import Persona  # noqa: PLC0415
        from world.societies.models import Organization, Society  # noqa: PLC0415

        if sum(kwargs.get(name) is not None for name in ("persona", "org", "society")) > 1:
            return ActionResult(
                success=False,
                message="Invite one at a time with persona=, org=, or society=.",
            )
        account = acting_account(actor, kwargs)
        event = _event_or_none(kwargs.get("event_id"))
        if event is None:
            return ActionResult(success=False, message=_MSG_WHICH_EVENT)
        if account is None or not (is_event_host(account, event) or _is_staff(account)):
            return ActionResult(success=False, message="Only the event host or staff can invite.")
        target_type = kwargs.get("target_type")
        target_id = kwargs.get("target_id")
        target_model = (
            {
                InvitationTargetType.PERSONA: Persona,
                InvitationTargetType.ORGANIZATION: Organization,
                InvitationTargetType.SOCIETY: Society,
            }.get(target_type)
            if target_id is not None
            else None
        )
        if target_model is None:
            return ActionResult(
                success=False,
                message="Say who to invite with persona=, org=, or society=.",
            )
        # An invitation is contact: a temporary face taken off is not found (#5403).
        targets = contact_faces() if target_model is Persona else target_model
        target = get_object_or_404(targets, pk=target_id)

        invited_by_id = kwargs.get("invited_by_persona_id")
        if invited_by_id is not None:
            # A block is read against this face, so it is one of the sender's own.
            invited_by = _inviting_face(account, invited_by_id)
            if invited_by is None:
                return ActionResult(success=False, message=EventError.INVITE_NOT_YOUR_FACE)
        else:
            invited_by = _sending_host_face(event, account)

        invite_fn = {
            InvitationTargetType.PERSONA: invite_persona,
            InvitationTargetType.ORGANIZATION: invite_organization,
            InvitationTargetType.SOCIETY: invite_society,
        }[target_type]
        try:
            invitation = invite_fn(event, target, invited_by=invited_by)
        except IntegrityError:
            return ActionResult(success=False, message=EventError.INVITE_DUPLICATE)
        target_name = target.name if hasattr(target, "name") else f"#{target.pk}"
        if target_type == InvitationTargetType.PERSONA:
            _tell_invitee(event, invitation, target)
        return ActionResult(
            success=True,
            message=f"You invite {target_name} to '{event.name}'.",
            data={"invitation_id": invitation.pk},
        )


def _inviting_face(account: Any, persona_id: int) -> Persona | None:
    """Resolve an active face the sender is allowed to invite through."""
    from world.scenes.known_faces import known_persona  # noqa: PLC0415

    persona = known_persona(persona_id)
    if persona is not None and (_is_staff(account) or persona.pk in account.cached_persona_ids):
        return persona
    return None


def _sending_host_face(event: Event, account: Any) -> Persona | None:
    """The host face an invitation is sent from when none is named: the sender's own, else
    (a staff sender) the primary host's."""
    hosts = list(
        event.hosts.filter(persona__isnull=False).select_related("persona").order_by("-is_primary")
    )
    for host in hosts:
        if host.persona_id in account.cached_persona_ids:
            return host.persona
    return next((host.persona for host in hosts if host.is_primary), None)


def _tell_invitee(event: Event, invitation: EventInvitation, target: Persona) -> None:
    """Tell the invited persona's character an invitation is waiting: on telnet with the two
    replies to type, on the web with where to answer. Until #3657's journey asked, an
    invitee learned of an invitation only by reading ``event show``; nothing told them (the
    same gap the org invite had). An invitee who blocked or muted the sender is told
    nothing, and the sender is not told that."""
    from world.events.services import invitations_not_hidden  # noqa: PLC0415
    from world.scenes.block_services import persona_player  # noqa: PLC0415
    from world.scenes.interaction_services import non_web_sessions  # noqa: PLC0415

    if not invitations_not_hidden([invitation], persona_player(target)):
        return
    inviter = invitation.invited_by
    opening = f"{inviter.name} invites you" if inviter is not None else "You are invited"
    character = target.character_sheet.character
    typed = non_web_sessions(character)
    for session in character.sessions.all():
        replies = (
            f"To accept, type 'event rsvp {invitation.pk} answer=accept'. "
            f"To decline, type 'event rsvp {invitation.pk} answer=decline'."
            if session in typed
            else "Accept or decline on the event's page."
        )
        character.msg(f"{opening} to '{event.name}'. {replies}", session=session)


@dataclass
class RespondInvitationAction(Action):
    """An invitee RSVPs accept/decline to their own persona invitation."""

    key: str = "respond_invitation"
    name: str = "RSVP"
    icon: str = "calendar-check"
    category: str = "events"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF
    inputs: ClassVar[dict[str, InputKind]] = {"invitation": INVITATION, "answer": ANSWER}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.events.constants import InvitationResponse  # noqa: PLC0415
        from world.events.services import respond_to_invitation  # noqa: PLC0415
        from world.events.types import EventError  # noqa: PLC0415

        persona = _actor_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_CHARACTER)
        invitation = _invitation_or_none(kwargs.get("invitation_id"))
        if invitation is None:
            return ActionResult(success=False, message=_MSG_WHICH_INVITATION)

        response = kwargs.get("response")
        if response not in InvitationResponse.values:
            return ActionResult(success=False, message="Answer with 'accept' or 'decline'.")
        try:
            respond_to_invitation(invitation, persona, response=response)
        except EventError as exc:
            return ActionResult(success=False, message=exc.user_message)

        verb = "accept" if response == InvitationResponse.ACCEPTED else "decline"
        return ActionResult(
            success=True,
            message=f"You {verb} the invitation to '{invitation.event.name}'.",
            data={"invitation_id": invitation.pk, "response": response},
        )


# Module-level singletons — registered in actions/registry.py
event_create = CreateEventAction()
event_schedule = ScheduleEventAction()
event_start = StartEventAction()
event_complete = CompleteEventAction()
event_cancel = CancelEventAction()
event_invite = InviteToEventAction()
respond_invitation = RespondInvitationAction()


@dataclass
class CaterEventAction(Action):
    """Flag a container as catering for the room's event (#2869).

    The vessel keeps living its life; from here on any consumable put into
    it tags for the event and feeds the host's Hospitality prestige.
    """

    key: str = "event_cater"
    name: str = "Set Out for Catering"
    icon: str = "utensils"
    category: str = "events"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF
    inputs: ClassVar[dict[str, InputKind]] = {"container": CONTAINER}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.events.constants import EventStatus  # noqa: PLC0415
        from world.events.models import Event  # noqa: PLC0415
        from world.events.services import designate_catering_container  # noqa: PLC0415
        from world.events.types import EventError  # noqa: PLC0415

        room = actor.location
        profile = room.room_profile if room is not None else None
        if profile is None:
            return ActionResult(success=False, message="There is no event here.")
        event = (
            Event.objects.filter(
                location=profile,
                status__in=[EventStatus.SCHEDULED, EventStatus.ACTIVE],
            )
            .order_by("-scheduled_real_time")
            .first()
        )
        if event is None:
            return ActionResult(success=False, message="There is no event here.")
        container = kwargs.get("container")
        if container is None:
            return ActionResult(
                success=False, message="Which container do you want to set out for catering?"
            )
        name = container.display_name
        try:
            designate_catering_container(event, actor, container)
        except EventError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=(
                f"{name} is set out for {event.name}. Anything edible placed in it "
                "will be remembered as part of the spread."
            ),
        )


def _parse_grandeur_amount(raw: Any) -> int | None:
    """A positive int amount, or None (unparseable or non-positive)."""
    try:
        amount = int(raw)
    except (TypeError, ValueError):
        return None
    return amount if amount > 0 else None


def _grandeur_input_error(category: Any, amount: int | None) -> str | None:
    """The first input-validation error for ``ContributeGrandeurAction``, or None.

    Consolidates the category/amount checks (mirrors ``_create_preflight_error``)
    so ``execute`` stays under ruff's return ceiling (PLR0911).
    """
    from world.events.constants import GrandeurCategory  # noqa: PLC0415

    if category not in GrandeurCategory.values:
        return "Which category: venue, entertainment, favors, or decor?"
    if amount is None:
        return "Grandeur investment must be a positive amount."
    return None


def _resolve_grandeur_source(persona: Persona, organization_id: Any) -> tuple[Any, Any] | str:
    """The (from_purse, from_treasury) pair for a grandeur spend, or an error message.

    No ``organization_id`` spends from the actor's own purse; naming one spends
    from that organization's treasury, gated on ``can_spend_treasury`` here at
    the Action layer (mirrors ``WithdrawCovenantFundsAction``'s rank gate) —
    never silently in the service.
    """
    from world.currency.services import (  # noqa: PLC0415
        can_spend_treasury,
        get_or_create_purse,
        get_or_create_treasury,
    )
    from world.events.types import EventError  # noqa: PLC0415
    from world.societies.models import Organization  # noqa: PLC0415

    if organization_id is None:
        return get_or_create_purse(persona.character_sheet), None
    organization = Organization.objects.filter(pk=organization_id).first()
    if organization is None:
        return "That organization does not exist."
    treasury = get_or_create_treasury(organization)
    if not can_spend_treasury(treasury, persona):
        return EventError.GRANDEUR_NOT_AUTHORIZED
    return None, treasury


@dataclass
class ContributeGrandeurAction(Action):
    """Spend on a once-in-a-lifetime event's grandeur budget (#2357).

    Venue/entertainment/favors/decor — the uncovered slices of a wedding or
    coronation budget (food stays ``CaterEventAction``'s lane). A treasury-
    sourced spend requires the actor's persona to hold spend authority on the
    named organization (mirrors ``WithdrawCovenantFundsAction``'s rank gate,
    checked here at the Action layer, never silently in the service); a
    purse-sourced spend (the default, no ``organization_id``) is open to any
    persona with a character sheet.
    """

    key: str = "event_invest_grandeur"
    name: str = "Invest in Grandeur"
    icon: str = "gem"
    category: str = "events"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF
    inputs: ClassVar[dict[str, InputKind]] = {
        "event": EVENT_BY_ROW,
        "category": GRANDEUR_CATEGORY,
        "amount": GRANDEUR_AMOUNT,
        "org": GRANDEUR_ORGANIZATION,
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.events.services import contribute_grandeur  # noqa: PLC0415
        from world.events.types import EventError  # noqa: PLC0415

        persona = _actor_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_CHARACTER)
        event = _event_or_none(kwargs.get("event_id"))
        if event is None:
            return ActionResult(success=False, message=_MSG_WHICH_EVENT)

        category = kwargs.get("category")
        amount = _parse_grandeur_amount(kwargs.get("amount"))
        input_error = _grandeur_input_error(category, amount)
        if input_error:
            return ActionResult(success=False, message=input_error)

        source = _resolve_grandeur_source(persona, kwargs.get("organization_id"))
        if isinstance(source, str):
            return ActionResult(success=False, message=source)
        from_purse, from_treasury = source

        try:
            row = contribute_grandeur(
                event,
                persona,
                category=category,
                amount=amount,
                from_purse=from_purse,
                from_treasury=from_treasury,
            )
        except EventError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"You invest in the {category} of '{event.name}'.",
            data={"contribution_id": row.pk},
        )


def _fmt_time(when: datetime) -> str:
    return when.strftime("%Y-%m-%d %H:%M")


def _location_name(event: Event) -> str:
    try:
        return event.location.objectdb.db_key
    except AttributeError:
        return "(unknown room)"


def _host_label(host: Any) -> str:
    name = host.persona.name if host.persona else "(deleted)"
    return f"{name}{' (primary)' if host.is_primary else ''}"


def _rsvp_label(response: str) -> str:
    from world.events.constants import InvitationResponse  # noqa: PLC0415

    labels = {
        InvitationResponse.ACCEPTED: "|gaccepted|n",
        InvitationResponse.DECLINED: "|rdeclined|n",
        InvitationResponse.PENDING: "pending",
    }
    return labels.get(response, response)


def _invitation_label(invitation: EventInvitation) -> str:
    target = invitation.get_active_target()
    target_name = target.name if target else "(removed)"
    target_type = invitation.get_target_type_display()
    return f"[#{invitation.pk}] {target_type} {target_name} — {_rsvp_label(invitation.response)}"


def _render_detail(event: Event, account: Any) -> str:
    """One event's detail: where, when, its hosts and the invitations the viewer may read."""
    from world.events.services import invitations_shown_to  # noqa: PLC0415

    lines = [
        f"|wEvent #{event.pk}: {event.name}|n — {event.get_status_display()}",
        f"Location: {_location_name(event)}",
        f"When: {_fmt_time(event.scheduled_real_time)} ({event.time_phase})",
        f"Visibility: {'public' if event.is_public else 'private'}",
    ]
    if event.description:
        lines.append(f"{event.description}")
    hosts = list(event.hosts.select_related("persona"))
    if hosts:
        lines.append("|wHosts:|n " + ", ".join(_host_label(h) for h in hosts))
    invitations = invitations_shown_to(
        event.invitations.select_related("target_persona", "target_organization", "target_society"),
        hosts,
        sheet_ids=account.played_character_sheet_ids if account else (),
        is_staff=bool(account and account.is_staff),
        viewer=account,
    )
    if invitations:
        lines.append("|wInvitations:|n")
        lines.extend(f"  {_invitation_label(inv)}" for inv in invitations)
    else:
        lines.append("No invitations yet.")
    return "\n".join(lines)


@dataclass
class ListEventsAction(Action):
    """The events to come and running now that the actor may see, soonest first, and their
    own drafts (a listing: ``event`` and ``event list``)."""

    key: str = "list_events"
    name: str = "Events"
    icon: str = "calendar"
    category: str = "events"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return []

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.db.models import Q  # noqa: PLC0415

        from world.events.constants import EventStatus  # noqa: PLC0415
        from world.events.services import get_visible_events  # noqa: PLC0415

        persona = _actor_persona(actor)
        current = Q(status__in=(EventStatus.SCHEDULED, EventStatus.ACTIVE))
        if persona is not None:
            current |= Q(
                status=EventStatus.DRAFT,
                hosts__persona__character_sheet_id=persona.character_sheet_id,
            )
        events = list(
            get_visible_events(persona).filter(current).distinct().order_by("scheduled_real_time")
        )
        if not events:
            return ActionResult(success=True, message="No events to show.")
        lines = ["|wUpcoming events:|n"]
        lines.extend(
            f"[#{event.pk}] |w{event.name}|n ({event.get_status_display()}) — "
            f"{_location_name(event)} @ {_fmt_time(event.scheduled_real_time)}"
            for event in events
        )
        lines.append("Use 'event show <id>' for detail.")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ShowEventAction(Action):
    """Show one event the actor may see: hosts, and the invitations they may read."""

    key: str = "show_event"
    name: str = "Show Event"
    icon: str = "calendar-search"
    category: str = "events"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF
    inputs: ClassVar[dict[str, InputKind]] = {"event": EVENT}

    def get_prerequisites(self) -> list[Prerequisite]:
        return []

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.events.models import Event  # noqa: PLC0415
        from world.events.services import get_visible_events  # noqa: PLC0415

        event_id = kwargs.get("event_id")
        event = get_visible_events(_actor_persona(actor)).filter(pk=event_id).first()
        if event is None:
            # Visible-events scoping hides private and cancelled events the actor cannot see;
            # both answers stop short of telling which one it is.
            known = Event.objects.filter(pk=event_id).exists()
            line = (
                f"No event #{event_id} visible to you."
                if known
                else (f"No event #{event_id} found.")
            )
            return ActionResult(success=False, message=line)
        return ActionResult(success=True, message=_render_detail(event, actor.account))
