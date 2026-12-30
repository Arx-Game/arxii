"""Registry Actions for the NPC-service hire/commission loop (#1493).

Three stateless Actions wrap the existing ephemeral ``InteractionSession`` state machine.
Each surface (web viewset, telnet ``hire``) manages its own session container and delegates
the actual interaction lifecycle to ``action.run()``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.errors import TARGET_UNAVAILABLE_MESSAGE, InputRefused, RefusalReason
from actions.inputs.kinds import Flag, InputKind, Record, Target, sent_as
from actions.inputs.shapes import Shape, best_named
from actions.kwarg_parsing import id_kwarg, truthy_kwarg
from actions.types import ActionResult, TargetType, character_of

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.missions.services.offer_handler import MissionRiskUnacknowledgedError
    from world.npc_services.models import NPCRole
    from world.scenes.models import Persona

# A typed line keeps its conversation on the character's ``ndb.npc_interaction`` (#3657 tranche
# 14). The web keeps its own in the Django session and passes it as ``session``, so a call that
# carries ``session`` or ``role_id`` (the web's) never reads or writes the ndb one.


_WEB_SESSION = "session"
_WEB_ROLE = "role_id"


def _cannot_now(reason: RefusalReason) -> ActionResult:
    """The shared line for an act that cannot be done now, with the reason it cannot."""
    return ActionResult(
        success=False, message=InputRefused(TARGET_UNAVAILABLE_MESSAGE, reason).user_message
    )


def session_of(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    kwargs: dict[str, Any],
) -> Any | None:
    """The conversation in flight: the one a caller passed, else the character's own."""
    passed = kwargs.get("session")
    if passed is not None:
        return passed
    return actor.ndb.npc_interaction


def _keep_session(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    session: Any | None,
    kwargs: dict[str, Any],
) -> None:
    """Hold ``session`` as the character's conversation, or clear it once it is closed. A web
    call keeps its own and is left alone."""
    if _WEB_SESSION in kwargs or _WEB_ROLE in kwargs:
        return
    open_one = session if session is not None and not session.closed else None
    actor.ndb.npc_interaction = open_one


def offers_text(session: Any) -> str:
    """The offers a conversation lists, one line each."""
    from world.npc_services.services import serialize_npc_session_state  # noqa: PLC0415

    state = serialize_npc_session_state(session)
    lines = ["|wAvailable offers:|n"]
    for offer in state["available_offers"]:
        marker = " (final)" if offer["is_final"] else ""
        line = f"  [#{offer['id']}] {offer['label']}{marker} [{offer['kind']}]"
        if offer["price"] is not None:
            line += f" - {offer['price']['display']}"
            for extra in ("teaching_line", "fit_line", "outsider_line"):
                if offer["price"].get(extra):
                    line += f"\n      {offer['price'][extra]}"
        lines.append(line)
    return "\n".join(lines)


@dataclass(frozen=True)
class HireRole(Shape):
    """The kind of NPC to deal with: a functionary standing here (by id, placement name or role
    name), else any NPC role by name or number. The value is the ``NPCRole``."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.npc_services.models import NPCRole  # noqa: PLC0415

        return isinstance(value, NPCRole)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.npc_services.functionaries import functionary_in_location  # noqa: PLC0415
        from world.npc_services.models import NPCRole  # noqa: PLC0415

        # A functionary standing in the room is the "walk up to the NPC who is here" path (#1766);
        # the global lookup stays so staff and tests can reach a role by name from anywhere.
        functionary = functionary_in_location(actor.location, text)
        if functionary is not None:
            return [functionary.role]
        typed = text.strip()
        if typed.isdigit():
            return list(NPCRole.objects.filter(pk=int(typed)))
        return best_named(typed, NPCRole.objects.all(), lambda role: [role.name])

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.npc_services.models import NPCRole  # noqa: PLC0415

        role_id = id_kwarg(raw_id)
        return None if role_id is None else NPCRole.objects.filter(pk=role_id).first()


@dataclass(frozen=True)
class ContactFaceNamed(Shape):
    """A named NPC to deal with: someone standing here is their active face, else a face that
    can be contacted (#5403). They must hold the role asked for (#5034), because their regard
    for the character is the rapport the role's offers are read against. The value is the
    ``Persona``."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.npc_services.functionaries import persona_holds_role  # noqa: PLC0415
        from world.scenes.models import Persona  # noqa: PLC0415

        return isinstance(value, Persona) and persona_holds_role(value, bound["role"])

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.scenes.known_faces import contact_faces_named  # noqa: PLC0415
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        found = actor.search(text, quiet=True)
        if len(found) == 1 and found[0].character_sheet is not None:
            return [active_persona_for_sheet(found[0].character_sheet)]
        return list(contact_faces_named(text))

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.scenes.known_faces import contact_face  # noqa: PLC0415

        face_id = id_kwarg(raw_id)
        return None if face_id is None else contact_face(face_id)


@dataclass(frozen=True)
class OfferListed(Shape):
    """An offer of the conversation: by its number, or by the label it is listed under."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.npc_services.models import NPCServiceOffer  # noqa: PLC0415

        return isinstance(value, NPCServiceOffer)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.npc_services.models import NPCServiceOffer  # noqa: PLC0415
        from world.npc_services.services import serialize_npc_session_state  # noqa: PLC0415

        typed = text.strip().lstrip("#")
        if typed.isdigit():
            return list(NPCServiceOffer.objects.filter(pk=int(typed)))
        session = session_of(actor, {})
        if session is None:
            return []
        listed = serialize_npc_session_state(session)["available_offers"]
        labelled = best_named(typed, listed, lambda offer: [offer["label"]])
        return list(NPCServiceOffer.objects.filter(pk__in=[offer["id"] for offer in labelled]))

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.npc_services.models import NPCServiceOffer  # noqa: PLC0415

        offer_id = id_kwarg(raw_id)
        return None if offer_id is None else NPCServiceOffer.objects.filter(pk=offer_id).first()


@dataclass(frozen=True)
class SummonsToYou(Shape):
    """A summons directed at one of your faces, by its number. Ownership spans every face the
    sheet owns, so a summons sent to the primary is answerable while presenting as an alt. A
    summons sent to someone else is not found."""

    def _mine(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ) -> Any:
        from world.npc_services.models import OfferSummons  # noqa: PLC0415

        return OfferSummons.objects.filter(
            target_persona__character_sheet=actor.sheet_data
        ).select_related("offer__role", "target_persona")

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.npc_services.models import OfferSummons  # noqa: PLC0415

        return isinstance(value, OfferSummons) and self._mine(actor).filter(pk=value.pk).exists()

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        typed = text.strip().lstrip("#")
        return list(self._mine(actor).filter(pk=int(typed))) if typed.isdigit() else []

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        summons_id = id_kwarg(raw_id)
        return None if summons_id is None else self._mine(actor).filter(pk=summons_id).first()


def _risk_warning(exc: MissionRiskUnacknowledgedError) -> str:
    """What a risky mission offer puts at stake (#1770 PR4).

    When a staked linked beat drives the gate (#1780), the concrete stakes
    carry the danger, so we don't foreground the template ``risk_tier`` number
    — it can understate a low-tier template that resolves a high-risk beat.
    The numeric tier is shown only when there are no named stakes to speak for
    themselves.
    """
    if exc.stake_summaries:
        lines = ["This job is dangerous. At stake:"]
        lines.extend(f"  - {summary}" for summary in exc.stake_summaries)
    else:
        lines = [
            f"This job is dangerous (risk tier {exc.risk_tier}). At stake:",
            "  - The usual hazards of work at this tier.",
        ]
    return "\n".join(lines)


@dataclass
class StartNPCInteractionAction(Action):
    """Begin an NPC-service interaction with a role."""

    key: str = "npc_start"
    name: str = "Start NPC Interaction"
    icon: str = "handshake"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "role": Record(HireRole(), kwarg_for_web="role_id"),
        "npc": Target(ContactFaceNamed(), optional=True, kwarg_for_web="npc_persona_id"),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        from world.npc_services.services import start_interaction  # noqa: PLC0415
        from world.scenes.services import (  # noqa: PLC0415
            MissingPrimaryPersonaError,
            persona_for_character,
        )

        role: NPCRole = kwargs["role"]
        npc_persona: Persona | None = kwargs.get("npc")
        if _WEB_ROLE not in kwargs and session_of(actor, {}) is not None:
            return _cannot_now(RefusalReason.ALREADY_IN_INTERACTION)

        try:
            persona = persona_for_character(actor)
        except (AttributeError, ObjectDoesNotExist, MissingPrimaryPersonaError):
            return ActionResult(
                success=False,
                message="No active character sheet.",
                data={"invariant_breach": True},
            )

        # #2827 phase 2 — engaging a faceless co-located placement makes it
        # real: the tier-1 instantiation moment (ADR-0058's ephemeral→durable
        # seam). A room without a placement of this role is untouched (the
        # staff/tests reach-a-role-from-anywhere path stays nameless).
        if npc_persona is None and actor.location is not None:
            from world.areas.services import get_room_profile  # noqa: PLC0415
            from world.npc_services.instantiation import (  # noqa: PLC0415
                materialize_role_in_room,
            )

            room_profile = get_room_profile(actor.location)
            if room_profile is not None:
                npc_persona = materialize_role_in_room(room_profile, role)
        # Whoever answers is named: the persona asked for by name, the placement
        # made real, or the nameless role (#3657 tranche 14: a named persona had
        # been greeted by the role's name).
        display_name = npc_persona.name if npc_persona is not None else role.name

        session = start_interaction(
            role=role,
            persona=persona,
            character=actor,
            npc_persona=npc_persona,
        )
        _keep_session(actor, session, kwargs)
        return ActionResult(
            success=True,
            message=f"You begin speaking with {display_name}.\n{offers_text(session)}",
            data={"session": session},
        )


@dataclass
class ResolveNPCOfferAction(Action):
    """Resolve an offer in the current NPC-service interaction."""

    key: str = "npc_resolve"
    name: str = "Resolve NPC Offer"
    icon: str = "scroll"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "offer": Record(OfferListed(), kwarg_for_web="offer_id"),
        "confirm": sent_as("acknowledge_risk", Flag()),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.missions.services.offer_handler import (  # noqa: PLC0415
            MissionRiskUnacknowledgedError,
            acknowledge_mission_risk,
        )
        from world.npc_services.services import ResolveOfferError, resolve_offer  # noqa: PLC0415

        session = session_of(actor, kwargs)
        offer = kwargs["offer"]

        if session is None:
            return _cannot_now(RefusalReason.NO_INTERACTION)
        if session.closed:
            return _cannot_now(RefusalReason.INTERACTION_ENDED)

        # #1770 PR4: the two-phase risk opt-in lives inside npc_resolve. The
        # first resolve attempt mints NOTHING — the risk gate sits behind
        # resolve_offer's session/role/eligibility validation, so reaching
        # MissionRiskUnacknowledgedError proves the offer was currently
        # resolvable. Only then, and only with confirm passed, is
        # the idempotent ack row written and the resolve retried; without
        # the kwarg the gate error becomes the informed-consent prompt. An
        # ineligible offer can therefore never mint an ack row.
        acknowledge = truthy_kwarg(kwargs.get("confirm"))
        try:
            result = resolve_offer(session, offer)
        except MissionRiskUnacknowledgedError as exc:
            if not acknowledge:
                warning = _risk_warning(exc)
                return ActionResult(
                    success=False,
                    message=(
                        f"{warning}\nAccept again with the /confirm switch to take the job anyway."
                    ),
                    data={
                        "requires_risk_acknowledgement": True,
                        "risk_tier": exc.risk_tier,
                        "stake_summaries": list(exc.stake_summaries),
                        "risk_warning": warning,
                    },
                )
            acknowledge_mission_risk(offer, session.persona)
            try:
                result = resolve_offer(session, offer)
            except ResolveOfferError as retry_exc:
                return ActionResult(success=False, message=retry_exc.user_message)
        except ResolveOfferError as exc:
            return ActionResult(success=False, message=exc.user_message)

        _keep_session(actor, session, kwargs)
        message = result.message if session.closed else f"{result.message}\n{offers_text(session)}"
        return ActionResult(
            success=True,
            message=message,
            data={"session": session, "last_result_message": result.message},
        )


@dataclass
class EndNPCInteractionAction(Action):
    """End the current NPC-service interaction."""

    key: str = "npc_end"
    name: str = "End NPC Interaction"
    icon: str = "door-open"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.npc_services.services import end_interaction  # noqa: PLC0415

        session = session_of(actor, kwargs)
        if session is None:
            return _cannot_now(RefusalReason.NO_INTERACTION)

        end_interaction(session)
        _keep_session(actor, None, kwargs)
        return ActionResult(
            success=True,
            message="You conclude the conversation.",
            data={"session": session},
        )


@dataclass
class HireStatusAction(Action):
    """Show the conversation in flight with its offers, or the functionaries standing here.
    A listing: it changes nothing."""

    key: str = "npc_status"
    name: str = "NPC Interaction Status"
    icon: str = "handshake"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.npc_services.functionaries import functionaries_in_location  # noqa: PLC0415

        session = session_of(actor, kwargs)
        if session is not None and not session.closed:
            head = (
                f"You are speaking with {session.role.name}. Rapport is {session.current_rapport}."
            )
            return ActionResult(success=True, message=f"{head}\n{offers_text(session)}")
        lines = ["No interaction in progress. Use 'hire <name>' to start one."]
        here = [each.display_name for each in functionaries_in_location(actor.location)]
        if here:
            lines.append("|wHere:|n " + ", ".join(here))
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class AcceptSummonsAction(Action):
    """Accept a summons directed at you: starts the mission run (#2050). A risky one is accepted
    with the ``confirm`` switch."""

    key: str = "npc_summons_accept"
    name: str = "Accept Summons"
    icon: str = "scroll"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "summons": Record(SummonsToYou(), kwarg_for_web="summons_id"),
        "confirm": Flag(),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.npc_services.summons import respond_to_summons  # noqa: PLC0415

        result = respond_to_summons(
            kwargs["summons"],
            character_of(actor),
            accept=True,
            acknowledge_risk=kwargs["confirm"],
        )
        if not result.success:
            if result.risk_tier is not None:
                message = f"{result.message}\nAccept again with the /confirm switch to take it."
            else:
                message = result.message
            return ActionResult(success=False, message=message)
        return ActionResult(
            success=True, message=f"You accept the mission (run #{result.instance_pk})."
        )


@dataclass
class DeclineSummonsAction(Action):
    """Decline a summons directed at you: drops affection and bumps the refusal streak (#2050)."""

    key: str = "npc_summons_decline"
    name: str = "Decline Summons"
    icon: str = "scroll"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "summons": Record(SummonsToYou(), kwarg_for_web="summons_id"),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.npc_services.summons import respond_to_summons  # noqa: PLC0415

        result = respond_to_summons(kwargs["summons"], character_of(actor), accept=False)
        return ActionResult(success=result.success, message=result.message)


# Module-level singletons registered in actions.registry._ALL_ACTIONS.
start_npc_interaction = StartNPCInteractionAction()
resolve_npc_offer = ResolveNPCOfferAction()
end_npc_interaction = EndNPCInteractionAction()
