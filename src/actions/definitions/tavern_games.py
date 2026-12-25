"""Tavern games actions (#3292): the open/join/roll/leave seam.

Thin REGISTRY wrappers over ``world.tavern_games.services``; shared by the
web Place-bar game widget and the telnet ``wager`` namespace. Every mutation
converges here, no business logic in the command or the viewset. The web names the table
(``session``) and the place; a typed line names neither, so each verb falls back to the
actor's own place and the game open there.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from evennia.objects.models import ObjectDB

from actions.base import Action
from actions.constants import ActionCategory
from actions.definitions.state_refusals import cannot_now
from actions.errors import RefusalReason
from actions.inputs.kinds import InputKind, Number, Record
from actions.inputs.shapes import NamedRow
from actions.types import ActionResult, TargetType
from world.tavern_games.exceptions import TavernGameError
from world.tavern_games.models import TavernGame

if TYPE_CHECKING:
    from actions.types import ActionContext
    from world.scenes.place_models import Place
    from world.tavern_games.models import GameSession

_MSG_NO_PERSONA = "You have no active character."


def _active_persona(actor: ObjectDB):
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    sheet = actor.character_sheet
    if sheet is None:
        return None
    return active_persona_for_sheet(sheet)


def _active_games(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    return TavernGame.objects.filter(is_active=True)


#: A game a table may be opened for: an active one, by name or number.
ACTIVE_GAME = NamedRow(TavernGame, _active_games)


def _place_of(actor: ObjectDB) -> Place | None:
    """The place the actor's active persona sits at, or None."""
    from world.scenes.place_models import PlacePresence  # noqa: PLC0415

    persona = _active_persona(actor)
    if persona is None:
        return None
    presence = PlacePresence.objects.filter(persona=persona).select_related("place").first()
    return None if presence is None else presence.place


def _open_session_at(place: Place) -> GameSession | None:
    """The newest open table at ``place``, or None."""
    from world.tavern_games.constants import GameSessionState  # noqa: PLC0415
    from world.tavern_games.models import GameSession  # noqa: PLC0415

    return (
        GameSession.objects.filter(place=place, state=GameSessionState.OPEN)
        .select_related("game")
        .order_by("-opened_at")
        .first()
    )


def _table_for(actor: ObjectDB, sent: Any) -> tuple[GameSession | None, ActionResult | None]:
    """The table a verb acts on: the one the web sent, else the open table at her place.

    Returns ``(table, None)``, or ``(None, refusal)`` when she is at no place or none is open.
    """
    if sent is not None:
        return sent, None
    place = _place_of(actor)
    if place is None:
        return None, cannot_now(RefusalReason.NO_PLACE)
    table = _open_session_at(place)
    if table is None:
        return None, cannot_now(RefusalReason.NO_OPEN_GAME)
    return table, None


@dataclass
class _TavernGameAction(Action):
    """Shared shape for tavern-game verbs."""

    category: str = "scenes"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF


@dataclass
class OpenGameAction(_TavernGameAction):
    """Open a new table. Inputs: ``game``, ``ante`` (in coppers); kwarg ``place``, which a
    typed line leaves out and the actor's own place stands in for."""

    key: str = "tavern_game_open"
    name: str = "Open Tavern Game"
    icon: str = "dice-multiple"

    inputs: ClassVar[dict[str, InputKind]] = {
        "game": Record(ACTIVE_GAME),
        # The game's own range is the service's to refuse, in its own words.
        "ante": Number(minimum=1),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.tavern_games.services import open_session  # noqa: PLC0415

        persona = _active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_PERSONA)
        game = kwargs.get("game")
        ante = kwargs.get("ante")
        place = kwargs.get("place") or _place_of(actor)
        if place is None:
            return cannot_now(RefusalReason.NO_PLACE)
        if game is None or ante is None:
            return ActionResult(success=False, message="Open which game, where, for what ante?")
        try:
            session = open_session(place=place, game=game, persona=persona, ante=int(ante))
        except TavernGameError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"You open a game of {game.name} at {place.name} (ante {ante}).",
            data={"session_id": session.pk},
        )


@dataclass
class JoinGameAction(_TavernGameAction):
    """Ante in and take a seat at the open table. Kwarg ``session``, left out on telnet."""

    key: str = "tavern_game_join"
    name: str = "Join Tavern Game"
    icon: str = "cash-plus"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.tavern_games.services import join_session  # noqa: PLC0415

        persona = _active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_PERSONA)
        session, refusal = _table_for(actor, kwargs.get("session"))
        if refusal is not None:
            return refusal
        try:
            join_session(session=session, persona=persona)
        except TavernGameError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"You ante {session.ante} coppers and join the game.",
            data={"session_id": session.pk},
        )


@dataclass
class RollGameAction(_TavernGameAction):
    """Roll the dice for the current hand. Kwarg ``session``, left out on telnet."""

    key: str = "tavern_game_roll"
    name: str = "Roll Tavern Game Dice"
    icon: str = "dice-6"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.tavern_games.services import roll  # noqa: PLC0415

        persona = _active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_PERSONA)
        session, refusal = _table_for(actor, kwargs.get("session"))
        if refusal is not None:
            return refusal
        try:
            seat = roll(session=session, persona=persona)
        except TavernGameError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"You roll a {seat.roll_result}!",
            data={"session_id": session.pk, "roll_result": seat.roll_result},
        )


@dataclass
class LeaveGameAction(_TavernGameAction):
    """Leave the table; the ante comes back unless the actor has rolled this hand.

    Kwarg ``session``, left out on telnet.
    """

    key: str = "tavern_game_leave"
    name: str = "Leave Tavern Game"
    icon: str = "exit-run"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.tavern_games.services import leave_session  # noqa: PLC0415

        persona = _active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_PERSONA)
        session, refusal = _table_for(actor, kwargs.get("session"))
        if refusal is not None:
            return refusal
        try:
            refunded = leave_session(session=session, persona=persona)
        except TavernGameError as exc:
            return ActionResult(success=False, message=exc.user_message)
        message = (
            "You leave the table and take back your ante."
            if refunded
            else "You leave the table. Your ante stays in the pot."
        )
        return ActionResult(success=True, message=message)


@dataclass
class ShowGameAction(_TavernGameAction):
    """Show the open table at your place, with each seat's roll. A listing."""

    key: str = "tavern_game_show"
    name: str = "Show Tavern Game"
    icon: str = "dice-multiple"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        place = _place_of(actor)
        if place is None:
            return cannot_now(RefusalReason.NO_PLACE)
        session = _open_session_at(place)
        if session is None:
            return ActionResult(success=True, message="There's no open game here.")
        lines = [
            f"|w{session.game.name}|n at {place.name}: ante {session.ante}, pot {session.pot}."
        ]
        for seat in session.seats.select_related("persona"):
            status = f"rolled {seat.roll_result}" if seat.roll_result is not None else "waiting"
            lines.append(f"  {seat.persona.name}: {status}")
        return ActionResult(success=True, message="\n".join(lines))
