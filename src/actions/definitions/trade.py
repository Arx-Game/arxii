"""Player<->player negotiated trade actions (#2990).

Thin action/service-function pairs per the action-centric architecture: each
action owns its prerequisite checks (adjacency, session/stake membership) and
calls the matching ``world.items.trade.services`` function for the mutation
— same shape as ``GiveAction``/``GiveCoinsAction``. Staging/confirming stay
quiet (no room broadcast — every drag-and-drop UI edit narrating would be
spammy); propose/accept/cancel and a completed trade narrate to the room,
since those are the dramatic beats worth seeing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ValidationError
from evennia.objects.models import ObjectDB

from actions.base import Action
from actions.constants import ActionCategory
from actions.definitions.duels import presented_name
from actions.definitions.gm_inputs import as_target
from actions.definitions.item_helpers import resolve_item_instance
from actions.inputs.kinds import InputKind, Target
from actions.inputs.shapes import PersonSeen
from actions.prerequisites import Prerequisite, resolve_actor_sheet
from actions.target_resolution import resolve_persona_pk_to_character
from actions.types import ActionContext, ActionResult, TargetType
from flows.scene_data_manager import SceneDataManager
from flows.service_functions.communication import message_location
from world.items.exceptions import (
    NaturalWeaponNotRemovable,
    NotInPossession,
    RecipientConsentDenied,
    RecipientNotAdjacent,
)
from world.items.trade.exceptions import (
    NotATradeParty,
    TradeAlreadyResolved,
    TradeCoinOverBalance,
    TradeCoinShort,
    TradeError,
    TradeItemAlreadyStaked,
    TradeItemUnavailable,
    TradeNotActive,
    TradeNotProposed,
)
from world.items.trade.models import TradeItemStake, TradeSession
from world.items.trade.services import (
    accept_trade,
    cancel_trade,
    confirm,
    other_party_sheet,
    propose_trade,
    require_can_propose,
    set_coin_offer,
    stake_item,
    unstake_item,
)
from world.roster.services.activity import is_player_character
from world.roster.services.presence import session_count
from world.scenes.action_services import NOT_RECEPTIVE_REFUSAL
from world.scenes.block_services import sheet_blocked_for_viewer
from world.scenes.name_search import worn_persona_of_sheet

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet

_NO_SHEET_MESSAGE = "You have no character sheet."
_NO_TRADE_MESSAGE = "That trade no longer exists."
_WITH_WHOM_MESSAGE = "Propose a trade with whom?"
_CANNOT_TRADE_MESSAGE = "They can't trade."


def _amount_kwarg(kwargs: dict[str, Any]) -> int | None:
    """Return the ``amount`` kwarg if it's a non-negative int, else ``None``.

    Unlike ``_positive_amount`` (currency actions), 0 is valid here — it's
    how a party clears a coin offer they already staged.
    """
    amount = kwargs.get("amount")
    if isinstance(amount, int) and amount >= 0:
        return amount
    return None


def _fetch_session(kwargs: dict[str, Any]) -> TradeSession | None:
    session_id = kwargs.get("session_id")
    if session_id is None:
        return None
    return TradeSession.objects.filter(pk=session_id).first()


def _resolve_target(kwargs: dict[str, Any]) -> ObjectDB | None:
    """Resolve the ``target`` kwarg: an object already, or the raw pk the trade panel sends for
    an item to stage (a character to trade with is bound by ``ProposeTradeAction``'s input).
    """
    target = kwargs.get("target")
    if target is None or isinstance(target, ObjectDB):
        return target
    return ObjectDB.objects.filter(pk=target).first()


def _announce(
    actor_sheet: CharacterSheet,
    context: ActionContext | None,
    session: TradeSession,
    text: str,
) -> None:
    """Tell the room a step of ``session``, naming both by the faces they trade as (#5758).

    ``{other}`` is the other side: as each listener sees them while they stand here under that
    face, and by that face's name once they left or changed it. An actor who no longer wears
    the face of the trade says nothing: the line would join the two faces.
    """
    if not _wears_the_face_of(session, actor_sheet):
        return
    other_sheet = other_party_sheet(session, actor_sheet)
    sdm = context.scene_data if context else SceneDataManager()
    other_state = None
    if other_sheet.character.location == actor_sheet.character.location and _wears_the_face_of(
        session, other_sheet
    ):
        other_state = sdm.initialize_state_for_object(other_sheet.character)
    message_location(
        sdm.initialize_state_for_object(actor_sheet.character),
        text,
        target=other_state,
        mapping={"other": other_state or session.name_of(other_sheet.pk)},
    )


def _wears_the_face_of(session: TradeSession, sheet: CharacterSheet) -> bool:
    return worn_persona_of_sheet(sheet) == session.face_of(sheet.pk)


def _propose_refusal(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character, as ``Action.run`` takes it
    target: ObjectDB | None,  # noqa: OBJECTDB_PARAM - whoever the client named
) -> str | None:
    """Why ``actor`` can't propose a trade to ``target``, or None when they can."""
    if target is None:
        return _WITH_WHOM_MESSAGE
    actor_sheet = resolve_actor_sheet(actor)
    if actor_sheet is None:
        return _NO_SHEET_MESSAGE
    target_sheet = resolve_actor_sheet(target)
    if target_sheet is None:
        return _CANNOT_TRADE_MESSAGE
    try:
        require_can_propose(actor_sheet, target_sheet)
    except (TradeError, RecipientNotAdjacent) as exc:
        return exc.user_message
    if not _answers_a_trade(target_sheet):
        return _CANNOT_TRADE_MESSAGE
    if _blocked(actor, target_sheet):
        return NOT_RECEPTIVE_REFUSAL.format(target=presented_name(actor, target))
    return None


def _answers_a_trade(sheet: CharacterSheet) -> bool:
    """Whether somebody is there to answer: a player's character, or an NPC being played now."""
    return is_player_character(sheet) or session_count(sheet.character) > 0


def _blocked(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character, as ``Action.run`` takes it
    target_sheet: CharacterSheet,
) -> bool:
    """A block between the two closes a trade, as it does a challenge (#3827, #5412)."""
    account = actor.account
    return account is not None and sheet_blocked_for_viewer(
        viewer_account=account, sheet=target_sheet
    )


def trade_is_closed(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the viewer of the menu
    target_sheet: CharacterSheet,
) -> bool:
    """True when the menu on a name has no Trade row at all, as with ``challenge_is_closed``."""
    return not _answers_a_trade(target_sheet) or _blocked(actor, target_sheet)


@dataclass
class TradePartnerPrerequisite(Prerequisite):
    """The two can open a trade: the one check for ``run()`` and the persona menu (ADR-4030)."""

    def is_met(
        self,
        actor: ObjectDB,
        target: ObjectDB | None = None,
        context: dict | None = None,
    ) -> tuple[bool, str]:
        del target  # the action's own kwarg names the partner
        kwargs = (context or {}).get("kwargs", {})
        partner = _resolve_target(kwargs)
        if partner is None:
            # The persona menu names the face under ``target_persona_id``.
            partner = resolve_persona_pk_to_character(kwargs.get("target_persona_id"))
        refusal = _propose_refusal(actor, partner)
        return refusal is None, refusal or ""


@dataclass
class ProposeTradeAction(Action):
    """Open a negotiated trade with a co-located character."""

    key: str = "propose_trade"
    name: str = "Propose Trade"
    icon: str = "handshake"
    category: str = "items"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SINGLE

    # The character to trade with. The web client sends the face as ``target_persona_id``; a
    # body's own number under ``target`` is read too.
    inputs: ClassVar[dict[str, InputKind]] = {
        "partner": Target(
            PersonSeen(not_self=True),
            optional=True,
            wire=as_target,
            kwarg_for_web="target_persona_id",
            object_id_keys=("target", "target_id"),
        )
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [TradePartnerPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        # ``run()`` has asked ``TradePartnerPrerequisite``, so both have a sheet.
        target = _resolve_target(kwargs)
        if target is None:
            return ActionResult(success=False, message=_WITH_WHOM_MESSAGE)

        actor_sheet = actor.sheet_data
        try:
            session = propose_trade(actor_sheet, target.sheet_data)
        except (TradeError, RecipientNotAdjacent) as exc:
            return ActionResult(success=False, message=exc.user_message)

        _announce(actor_sheet, context, session, "$You() $conj(offer) to trade with {other}.")
        return ActionResult(success=True, data={"session_id": session.pk})


@dataclass
class AcceptTradeAction(Action):
    """Accept a proposed trade, opening it up for staging."""

    key: str = "accept_trade"
    name: str = "Accept Trade"
    icon: str = "handshake"
    category: str = "items"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SINGLE

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        session = _fetch_session(kwargs)
        if session is None:
            return ActionResult(success=False, message=_NO_TRADE_MESSAGE)

        actor_sheet = resolve_actor_sheet(actor)
        if actor_sheet is None:
            return ActionResult(success=False, message=_NO_SHEET_MESSAGE)

        try:
            accept_trade(session, actor_sheet)
        except (NotATradeParty, TradeNotProposed) as exc:
            return ActionResult(success=False, message=exc.user_message)

        _announce(actor_sheet, context, session, "$You() $conj(accept) {other}'s trade offer.")
        return ActionResult(success=True, data={"session_id": session.pk})


@dataclass
class StageTradeItemAction(Action):
    """Put an item on the table in an active trade session."""

    key: str = "stage_trade_item"
    name: str = "Stage Trade Item"
    icon: str = "handshake"
    category: str = "items"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SINGLE

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        session = _fetch_session(kwargs)
        if session is None:
            return ActionResult(success=False, message=_NO_TRADE_MESSAGE)

        target = _resolve_target(kwargs)
        item_instance = resolve_item_instance(target) if target is not None else None
        if item_instance is None:
            return ActionResult(success=False, message="Stage what?")

        actor_sheet = resolve_actor_sheet(actor)
        if actor_sheet is None:
            return ActionResult(success=False, message=_NO_SHEET_MESSAGE)

        try:
            stake = stake_item(session, actor_sheet, item_instance)
        except (
            TradeNotActive,
            NotATradeParty,
            NotInPossession,
            TradeItemAlreadyStaked,
            RecipientConsentDenied,
            NaturalWeaponNotRemovable,
        ) as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(success=True, data={"stake_id": stake.pk})


@dataclass
class UnstageTradeItemAction(Action):
    """Pull a staged item back off the table."""

    key: str = "unstage_trade_item"
    name: str = "Unstage Trade Item"
    icon: str = "handshake"
    category: str = "items"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SINGLE

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        stake_id = kwargs.get("stake_id")
        stake = TradeItemStake.objects.filter(pk=stake_id).first() if stake_id is not None else None
        if stake is None:
            return ActionResult(success=False, message="That item is not on the table.")

        actor_sheet = resolve_actor_sheet(actor)
        if actor_sheet is None:
            return ActionResult(success=False, message=_NO_SHEET_MESSAGE)
        if stake.offered_by_sheet_id != actor_sheet.pk:
            return ActionResult(success=False, message="That's not yours to unstage.")

        try:
            unstake_item(stake)
        except TradeNotActive as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(success=True)


@dataclass
class SetTradeCoinAction(Action):
    """Set the coin offered in an active trade session."""

    key: str = "set_trade_coin"
    name: str = "Set Trade Coin"
    icon: str = "coins"
    category: str = "items"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SINGLE

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        session = _fetch_session(kwargs)
        if session is None:
            return ActionResult(success=False, message=_NO_TRADE_MESSAGE)
        amount = _amount_kwarg(kwargs)
        if amount is None:
            return ActionResult(success=False, message="Offer how much coin?")

        actor_sheet = resolve_actor_sheet(actor)
        if actor_sheet is None:
            return ActionResult(success=False, message=_NO_SHEET_MESSAGE)

        try:
            set_coin_offer(session, actor_sheet, amount)
        except (TradeNotActive, NotATradeParty, TradeCoinOverBalance) as exc:
            return ActionResult(success=False, message=exc.user_message)
        except ValidationError as exc:
            return ActionResult(success=False, message="; ".join(exc.messages))

        return ActionResult(success=True)


@dataclass
class ConfirmTradeAction(Action):
    """Confirm the current offer; executes the swap once both sides confirm."""

    key: str = "confirm_trade"
    name: str = "Confirm Trade"
    icon: str = "handshake"
    category: str = "items"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SINGLE

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        session = _fetch_session(kwargs)
        if session is None:
            return ActionResult(success=False, message=_NO_TRADE_MESSAGE)

        actor_sheet = resolve_actor_sheet(actor)
        if actor_sheet is None:
            return ActionResult(success=False, message=_NO_SHEET_MESSAGE)

        try:
            session = confirm(session, actor_sheet)
        except (
            TradeNotActive,
            NotATradeParty,
            TradeItemUnavailable,
            TradeCoinShort,
            RecipientNotAdjacent,
        ) as exc:
            return ActionResult(success=False, message=exc.user_message)

        if session.status == TradeSession.Status.COMPLETED:
            _announce(actor_sheet, context, session, "$You() and {other} complete a trade.")
            return ActionResult(success=True, data={"session_id": session.pk, "completed": True})

        return ActionResult(
            success=True,
            message="Confirmed. Waiting on the other side.",
            data={"session_id": session.pk, "completed": False},
        )


@dataclass
class CancelTradeAction(Action):
    """Cancel a trade session — either party, any time before it completes."""

    key: str = "cancel_trade"
    name: str = "Cancel Trade"
    icon: str = "handshake"
    category: str = "items"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SINGLE

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        session = _fetch_session(kwargs)
        if session is None:
            return ActionResult(success=False, message=_NO_TRADE_MESSAGE)

        actor_sheet = resolve_actor_sheet(actor)
        if actor_sheet is None:
            return ActionResult(success=False, message=_NO_SHEET_MESSAGE)

        try:
            cancel_trade(session, actor_sheet)
        except (NotATradeParty, TradeAlreadyResolved) as exc:
            return ActionResult(success=False, message=exc.user_message)

        _announce(actor_sheet, context, session, "$You() $conj(call) off the trade with {other}.")
        return ActionResult(success=True)
