"""Voyage actions for the overworld travel system (#1855).

REGISTRY actions shared by telnet CmdVoyage and the web dispatcher:
- StartVoyageAction: set destination, compute route, create Voyage
- AdvanceLegAction: pay AP for next leg, move group to next hub (tempus fugit)
- CompleteVoyageAction: pay remaining AP, fast-forward to destination
- AbandonVoyageAction: end voyage at current hub
- InviteToVoyageAction, RespondVoyageInviteAction (and its accept and decline words),
  DepartVoyageAction: the party
- SetVoyageMethodAction, VoyageStatusAction: the travel method she will use, and where she is
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from actions.base import Action
from actions.constants import ActionCategory
from actions.definitions.row_inputs import RowByNumber
from actions.definitions.state_refusals import cannot_now
from actions.errors import (
    NOT_ABLE_MESSAGE,
    TARGET_INVALID_MESSAGE,
    TARGET_MISSING_MESSAGE,
    RefusalReason,
)
from actions.inputs.kinds import InputKind, Record, Target
from actions.inputs.shapes import NamedRow, PersonSeen
from actions.kwarg_parsing import truthy_kwarg
from actions.prerequisites import IsShipOwnerPrerequisite
from actions.types import ActionContext, ActionResult, TargetType
from world.travel.constants import VoyageStatus
from world.travel.models import TravelHub, TravelMethod, Voyage, VoyageInvite, VoyageParticipant
from world.travel.services import (
    VoyageError,
    abandon_voyage,
    advance_leg,
    complete_voyage,
    start_voyage,
)


def _resolve_active_persona(actor: Any):
    """Resolve the actor's active Persona via sheet_data + active_persona_for_sheet."""
    try:
        sheet = actor.sheet_data
    except AttributeError:
        return None
    if sheet is None:
        return None
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    return active_persona_for_sheet(sheet)


def _get_active_voyage(persona) -> Voyage | None:
    """Find the active voyage (DRAFT or IN_TRANSIT) for a persona."""
    participant = (
        VoyageParticipant.objects.filter(
            persona=persona,
            left_at__isnull=True,
            voyage__status__in=[VoyageStatus.DRAFT, VoyageStatus.IN_TRANSIT],
        )
        .select_related("voyage")
        .first()
    )
    return participant.voyage if participant else None


def _active_hubs(_actor: Any) -> Any:
    """The hubs a voyage may start for: the ones in service."""
    return TravelHub.objects.filter(is_active=True)


def _every_method(_actor: Any) -> Any:
    return TravelMethod.objects.all()


def _own_invites(actor: Any) -> Any:
    """The invitations addressed to the actor's face, whatever they were answered."""
    persona = _resolve_active_persona(actor)
    if persona is None:
        return VoyageInvite.objects.none()
    return VoyageInvite.objects.filter(target_persona=persona)


# A hub by its name (any case, else the start of one) or its number; the web sends the number
# as ``destination_id``. A travel method likewise; the web sends it as ``travel_method_id``.
_DESTINATION = Target(NamedRow(TravelHub, _active_hubs))
_METHOD_SHAPE = NamedRow(TravelMethod, _every_method)


@dataclass
class StartVoyageAction(Action):
    """Start a voyage to a destination hub."""

    key: str = "start_voyage"
    name: str = "Start Voyage"
    icon: str = "ship"
    category: str = "movement"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "destination": _DESTINATION,
        "method": Record(_METHOD_SHAPE, optional=True, kwarg_for_web="travel_method_id"),
    }

    def execute(
        self,
        actor: Any,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        dest_hub = kwargs.get("destination")
        if dest_hub is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)

        # The method she set with ``voyage method``, else the default one.
        travel_method = kwargs.get("method") or actor.ndb.voyage_method
        if travel_method is None:
            travel_method = TravelMethod.objects.filter(is_default=True).first()
        if travel_method is None:
            return cannot_now(RefusalReason.NO_TRAVEL_METHOD)

        ship = None
        ship_id = kwargs.get("ship_id")
        if ship_id is not None:
            from world.ships.models import ShipDetails  # noqa: PLC0415

            ship = ShipDetails.objects.filter(pk=ship_id).first()
            if ship is None:
                return ActionResult(success=False, message=TARGET_INVALID_MESSAGE)
            # The rule every other ship verb is gated by (#5034). It is asked here because a
            # voyage with no ship has none to own.
            owned, reason = IsShipOwnerPrerequisite().is_met(
                actor, context={"kwargs": {"ship": ship}}
            )
            if not owned:
                return ActionResult(success=False, message=reason)

        persona = _resolve_active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=NOT_ABLE_MESSAGE)

        try:
            voyage = start_voyage(
                leader=persona,
                destination_hub=dest_hub,
                travel_method=travel_method,
                ship=ship,
            )
        except VoyageError as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(
            success=True,
            message=f"You set out for {dest_hub.name}.",
            data={"voyage_id": voyage.pk},
        )


@dataclass
class AdvanceLegAction(Action):
    """Advance to the next hub on your voyage (tempus fugit)."""

    key: str = "advance_voyage_leg"
    name: str = "Advance Voyage"
    icon: str = "arrow-right"
    category: str = "movement"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: Any,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        persona = _resolve_active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=NOT_ABLE_MESSAGE)

        voyage = _get_active_voyage(persona)
        if voyage is None:
            return cannot_now(RefusalReason.NOT_ON_VOYAGE)

        try:
            advance_leg(voyage, caller=persona)
        except VoyageError as exc:
            return ActionResult(success=False, message=exc.user_message)

        voyage.refresh_from_db()
        if voyage.status == VoyageStatus.ARRIVED:
            return ActionResult(success=True, message="You have arrived at your destination.")

        return ActionResult(success=True, message="You continue on your journey.")


@dataclass
class CompleteVoyageAction(Action):
    """Fast-forward to your destination by paying all remaining AP."""

    key: str = "complete_voyage"
    name: str = "Complete Voyage"
    icon: str = "flag"
    category: str = "movement"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: Any,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        persona = _resolve_active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=NOT_ABLE_MESSAGE)

        voyage = _get_active_voyage(persona)
        if voyage is None:
            return cannot_now(RefusalReason.NOT_ON_VOYAGE)

        try:
            complete_voyage(voyage, caller=persona)
        except VoyageError as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(success=True, message="You arrive at your destination.")


@dataclass
class AbandonVoyageAction(Action):
    """Abandon your voyage and stay at the current hub."""

    key: str = "abandon_voyage"
    name: str = "Abandon Voyage"
    icon: str = "x"
    category: str = "movement"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: Any,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        persona = _resolve_active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=NOT_ABLE_MESSAGE)

        voyage = _get_active_voyage(persona)
        if voyage is None:
            return cannot_now(RefusalReason.NOT_ON_VOYAGE)

        try:
            abandon_voyage(voyage, caller=persona)
        except VoyageError as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(success=True, message="You end your journey here.")


@dataclass
class InviteToVoyageAction(Action):
    """Invite a co-located character to join your voyage."""

    key: str = "invite_to_voyage"
    name: str = "Invite to Voyage"
    icon: str = "user-plus"
    category: str = "movement"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SINGLE

    # The person is the face worn here; the web sends it as ``target_persona_id``.
    inputs: ClassVar[dict[str, InputKind]] = {"target": Target(PersonSeen(not_self=True))}

    def execute(
        self,
        actor: Any,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.known_faces import contact_face  # noqa: PLC0415
        from world.travel.services import invite_to_voyage  # noqa: PLC0415

        person = kwargs.get("target")
        if person is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)

        persona = _resolve_active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=NOT_ABLE_MESSAGE)

        voyage = _get_active_voyage(persona)
        if voyage is None:
            return cannot_now(RefusalReason.NOT_ON_VOYAGE)

        invitee = contact_face(person.persona.pk)
        if invitee is None:
            return ActionResult(success=False, message=TARGET_INVALID_MESSAGE)

        try:
            invite_to_voyage(voyage, persona, invitee)
        except VoyageError as exc:
            return ActionResult(success=False, message=exc.user_message)

        invitee_name = invitee.character_sheet.character.get_display_name(actor)
        return ActionResult(success=True, message=f"You invite {invitee_name} to join your voyage.")


@dataclass
class RespondVoyageInviteAction(Action):
    """Accept or decline a voyage invitation. The web sends ``accept``; a typed line chooses
    by its word, which is one of the two thin actions below."""

    key: str = "respond_voyage_invite"
    name: str = "Respond to Voyage Invite"
    icon: str = "check"
    category: str = "movement"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    # An invitation is told apart by its number, as the status listing prints it.
    inputs: ClassVar[dict[str, InputKind]] = {
        "invite": Record(RowByNumber(VoyageInvite, _own_invites))
    }

    def _accepts(self, kwargs: dict[str, Any]) -> bool:
        return truthy_kwarg(kwargs.get("accept", False))

    def execute(
        self,
        actor: Any,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.travel.services import respond_to_voyage_invite  # noqa: PLC0415

        invite = kwargs.get("invite")
        if invite is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)

        accept = self._accepts(kwargs)
        decision = VoyageInvite.Response.ACCEPTED if accept else VoyageInvite.Response.DECLINED

        try:
            respond_to_voyage_invite(invite, decision)
        except VoyageError as exc:
            return ActionResult(success=False, message=exc.user_message)

        verb = "accepted" if accept else "declined"
        return ActionResult(success=True, message=f"You {verb} the voyage invitation.")


@dataclass
class AcceptVoyageInviteAction(RespondVoyageInviteAction):
    """Accept a voyage invitation: the word ``accept``."""

    key: str = "accept_voyage_invite"
    name: str = "Accept Voyage Invite"

    def _accepts(self, kwargs: dict[str, Any]) -> bool:
        return True


@dataclass
class DeclineVoyageInviteAction(RespondVoyageInviteAction):
    """Decline a voyage invitation: the word ``decline``."""

    key: str = "decline_voyage_invite"
    name: str = "Decline Voyage Invite"
    icon: str = "x"

    def _accepts(self, kwargs: dict[str, Any]) -> bool:
        return False


@dataclass
class DepartVoyageAction(Action):
    """Depart on your voyage with accepted party members."""

    key: str = "depart_voyage"
    name: str = "Depart Voyage"
    icon: str = "ship"
    category: str = "movement"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: Any,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.travel.services import depart_voyage  # noqa: PLC0415

        persona = _resolve_active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=NOT_ABLE_MESSAGE)

        voyage = _get_active_voyage(persona)
        if voyage is None:
            return cannot_now(RefusalReason.NOT_ON_VOYAGE)

        try:
            depart_voyage(voyage, caller=persona)
        except VoyageError as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(success=True, message="You set out on your voyage.")


@dataclass
class SetVoyageMethodAction(Action):
    """Choose the travel method the next voyage you start will use."""

    key: str = "set_voyage_method"
    name: str = "Set Travel Method"
    icon: str = "route"
    category: str = "movement"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"method": Record(_METHOD_SHAPE)}

    def execute(
        self,
        actor: Any,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        method = kwargs.get("method")
        if method is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        # Held only until the server restarts: it is the choice of the moment, not a record.
        actor.ndb.voyage_method = method
        return ActionResult(success=True, message=f"Travel method set to {method.name}.")


def _hub_name(voyage: Voyage) -> str:
    return voyage.destination_hub.name if voyage.destination_hub else "unknown"


@dataclass
class VoyageStatusAction(Action):
    """Show the voyage you are on, or the invitations waiting for you."""

    key: str = "voyage_status"
    name: str = "Voyage Status"
    icon: str = "map"
    category: str = "movement"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: Any,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        persona = _resolve_active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=NOT_ABLE_MESSAGE)

        participant = (
            VoyageParticipant.objects.filter(
                persona=persona,
                left_at__isnull=True,
                voyage__status__in=[VoyageStatus.DRAFT, VoyageStatus.IN_TRANSIT],
            )
            .select_related("voyage", "voyage__destination_hub", "voyage__travel_method")
            .first()
        )
        if participant is None:
            lines = self._pending_invites(persona)
        elif participant.voyage.status == VoyageStatus.DRAFT:
            lines = self._draft_voyage(participant.voyage)
        else:
            lines = self._voyage_in_transit(participant)
        return ActionResult(success=True, message="\n".join(lines))

    @staticmethod
    def _pending_invites(persona: Any) -> list[str]:
        from world.scenes.block_services import closed_waiting_ids  # noqa: PLC0415

        pending = VoyageInvite.objects.filter(
            target_persona=persona,
            response=VoyageInvite.Response.PENDING,
        ).select_related("voyage", "voyage__destination_hub", "invited_by", "target_persona")
        hidden = closed_waiting_ids((row.pk, row.invited_by, row.target_persona) for row in pending)
        invites = [inv for inv in pending if inv.pk not in hidden]
        if not invites:
            return ["You are not currently on a voyage."]
        return [
            "You have pending voyage invitations:",
            *(
                f"  #{inv.pk}: Voyage to {_hub_name(inv.voyage)} (invited by {inv.invited_by.name})"
                for inv in invites
            ),
            "Use 'voyage accept <number>' or 'voyage decline <number>'.",
        ]

    @staticmethod
    def _draft_voyage(voyage: Voyage) -> list[str]:
        lines = [
            f"DRAFT voyage to {_hub_name(voyage)} via {voyage.travel_method.name}.",
            f"  Participants: {voyage.participants.filter(left_at__isnull=True).count()}",
        ]
        for label, response in (
            ("Accepted", VoyageInvite.Response.ACCEPTED),
            ("Pending", VoyageInvite.Response.PENDING),
            ("Declined", VoyageInvite.Response.DECLINED),
        ):
            invites = voyage.invites.filter(response=response).select_related("target_persona")
            if invites:
                lines.append(f"  {label}: " + ", ".join(i.target_persona.name for i in invites))
        lines.append("Use 'voyage depart' to set out, or 'voyage stop' to cancel.")
        return lines

    @staticmethod
    def _voyage_in_transit(participant: VoyageParticipant) -> list[str]:
        voyage = participant.voyage
        total_hubs = len(voyage.route_hubs)
        return [
            f"Voyage to {_hub_name(voyage)} "
            f"(hub {voyage.current_leg_index + 1}/{total_hubs}) "
            f"via {voyage.travel_method.name}. "
            f"Legs traveled: {participant.legs_traveled}."
        ]
