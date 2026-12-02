"""Single-actor covenant lifecycle REGISTRY actions — the action.run() seam
for engage/disengage/leave/kick/rank/transfer/stand-down (#1346), and a vow
holder choosing a focus pick (#4929).

Thin wrappers over world.covenants.services; the web viewsets call the same
services directly. CovenantError → failure ActionResult(exc.user_message)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.base import Action
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.covenants.models import CharacterCovenantRole


def _run_service(mutation: Callable[[], None], success_message: str) -> ActionResult:
    """Run a covenant service mutation, mapping CovenantError → failure result.

    Shared by every covenant Action whose only failure mode is a service-raised
    ``CovenantError`` (the curated ``user_message`` is surfaced verbatim)."""
    from world.covenants.exceptions import CovenantError  # noqa: PLC0415

    try:
        mutation()
    except CovenantError as exc:
        return ActionResult(success=False, message=exc.user_message)
    return ActionResult(success=True, message=success_message)


def _resolve_actor_membership(
    actor: ObjectDB, kwargs: dict[str, Any]
) -> tuple[CharacterCovenantRole | None, ActionResult | None]:
    """Resolve the membership a treasury Action operates on: (membership, error).

    Telnet callers (``commands/covenant.py``) resolve the caller's own membership
    themselves and pass it directly as ``kwargs["membership"]`` — used as-is when
    it's genuinely a ``CharacterCovenantRole`` instance. The web dispatch path
    (``DispatchActionView`` -> ``dispatch_player_action``) only ever carries
    JSON-safe primitives (a raw ``{"membership": 5}`` int can reach here — see
    ``src/actions/CLAUDE.md``'s "objectdb_target_kwargs does NOT auto-resolve on
    the REST dispatch path" note), so a non-instance value is NOT trusted as a
    resolved membership; it falls through to the ``covenant_id`` path below,
    which resolves the ACTOR'S OWN active membership in that covenant — never a
    client-supplied membership id, so there is no way to act on someone else's
    membership from the wire (#2992).
    """
    from world.covenants.exceptions import NotAnActiveCovenantMemberError  # noqa: PLC0415
    from world.covenants.models import CharacterCovenantRole  # noqa: PLC0415

    membership = kwargs.get("membership")
    if isinstance(membership, CharacterCovenantRole):
        return membership, None

    covenant_id = kwargs.get("covenant_id")
    membership = None
    if covenant_id is not None:
        membership = (
            CharacterCovenantRole.objects.filter(
                covenant_id=covenant_id,
                character_sheet_id=actor.pk,
                left_at__isnull=True,
            )
            .select_related("rank", "covenant")
            .first()
        )
    if membership is None:
        return None, ActionResult(
            success=False, message=NotAnActiveCovenantMemberError.user_message
        )
    return membership, None


@dataclass
class EngageCovenantMembershipAction(Action):
    """Engage a character's covenant role for the current scene."""

    key: str = "engage_covenant_membership"
    name: str = "Engage Covenant"
    icon: str = "shield"
    category: str = "covenant"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.covenants.exceptions import (  # noqa: PLC0415
            CovenantEngagementPrerequisiteNotMetError,
        )
        from world.covenants.handlers import can_engage_membership  # noqa: PLC0415
        from world.covenants.services import set_engaged_membership  # noqa: PLC0415

        membership = kwargs["membership"]
        if not can_engage_membership(membership):
            return ActionResult(
                success=False,
                message=CovenantEngagementPrerequisiteNotMetError.user_message,
            )
        set_engaged_membership(membership=membership)
        return ActionResult(success=True, message="You engage your covenant role.")


@dataclass
class DisengageCovenantMembershipAction(Action):
    """Disengage a character's covenant role."""

    key: str = "disengage_covenant_membership"
    name: str = "Disengage Covenant"
    icon: str = "shield-off"
    category: str = "covenant"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.covenants.services import clear_engaged_membership  # noqa: PLC0415

        clear_engaged_membership(membership=kwargs["membership"])
        return ActionResult(success=True, message="You disengage your covenant role.")


@dataclass
class LeaveCovenantAction(Action):
    """Voluntarily leave a covenant."""

    key: str = "leave_covenant"
    name: str = "Leave Covenant"
    icon: str = "door-open"
    category: str = "covenant"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.covenants.services import leave_covenant  # noqa: PLC0415

        return _run_service(
            lambda: leave_covenant(membership=kwargs["membership"]),
            "You leave the covenant.",
        )


@dataclass
class KickCovenantMemberAction(Action):
    """Remove a member from a covenant by rank authority."""

    key: str = "kick_covenant_member"
    name: str = "Kick Covenant Member"
    icon: str = "user-minus"
    category: str = "covenant"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.covenants.services import kick_member  # noqa: PLC0415

        return _run_service(
            lambda: kick_member(target=kwargs["target"], actor=kwargs["actor_membership"]),
            "You remove them from the covenant.",
        )


@dataclass
class AssignCovenantRankAction(Action):
    """Assign a rank to a covenant member."""

    key: str = "assign_covenant_rank"
    name: str = "Assign Covenant Rank"
    icon: str = "crown"
    category: str = "covenant"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.covenants.services import assign_rank  # noqa: PLC0415

        return _run_service(
            lambda: assign_rank(
                membership=kwargs["membership"],
                actor=kwargs["actor_membership"],
                rank=kwargs["rank"],
            ),
            "Rank assigned.",
        )


@dataclass
class TransferTopRankAction(Action):
    """Transfer the top rank of a covenant to another member."""

    key: str = "transfer_covenant_top_rank"
    name: str = "Transfer Top Rank"
    icon: str = "flag"
    category: str = "covenant"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.covenants.services import transfer_top  # noqa: PLC0415

        return _run_service(
            lambda: transfer_top(
                covenant=kwargs["covenant"],
                actor=kwargs["actor_membership"],
                new_top_membership=kwargs["new_top_membership"],
            ),
            "The top rank passes to them.",
        )


@dataclass
class DepositCovenantFundsAction(Action):
    """Deposit coppers from your purse into the covenant treasury."""

    key: str = "deposit_covenant_funds"
    name: str = "Deposit Covenant Funds"
    icon: str = "piggy-bank"
    category: str = "covenant"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.covenants.treasury import deposit_covenant_funds  # noqa: PLC0415

        membership, error = _resolve_actor_membership(actor, kwargs)
        if error:
            return error
        return _run_service(
            lambda: deposit_covenant_funds(membership=membership, amount=kwargs["amount"]),
            "You add your coin to the covenant's coffers.",
        )


@dataclass
class WithdrawCovenantFundsAction(Action):
    """Withdraw coppers from the covenant treasury into your purse (rank-gated)."""

    key: str = "withdraw_covenant_funds"
    name: str = "Withdraw Covenant Funds"
    icon: str = "hand-coins"
    category: str = "covenant"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.covenants.treasury import withdraw_covenant_funds  # noqa: PLC0415

        membership, error = _resolve_actor_membership(actor, kwargs)
        if error:
            return error
        return _run_service(
            lambda: withdraw_covenant_funds(membership=membership, amount=kwargs["amount"]),
            "You draw coin from the covenant's coffers.",
        )


@dataclass
class StandDownBattleCovenantAction(Action):
    """Stand down a battle covenant, ending its active status."""

    key: str = "stand_down_battle_covenant"
    name: str = "Stand Down"
    icon: str = "flag-off"
    category: str = "covenant"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.covenants.services import stand_down_battle_covenant  # noqa: PLC0415

        return _run_service(
            lambda: stand_down_battle_covenant(covenant=kwargs["covenant"]),
            "The banners are lowered; the covenant stands down.",
        )


def _optional_int(value: object) -> int | None:
    """An id kwarg as an int: the web sends a JSON number, a hand-typed call a string."""
    if value is None or value == "":
        return None
    try:
        return int(str(value))
    except ValueError:
        return None


@dataclass
class ChooseVowFocusPickAction(Action):
    """A vow holder chooses one focus pick within its level's budget (#4929).

    Kwargs: ``pick_id`` (web) or ``pick_name`` (telnet), and ``covenant_id`` when the
    holder has vows in more than one covenant. The pick is looked up only among the
    actor's own vows (``resolve_pick_for_choice``), so no client-sent id can reach
    another character's membership.
    """

    key: str = "choose_vow_focus_pick"
    name: str = "Choose Vow Pick"
    icon: str = "sparkles"
    category: str = "covenant"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.covenants.exceptions import CovenantError  # noqa: PLC0415
        from world.covenants.focus_picks import (  # noqa: PLC0415
            choose_vow_focus_pick,
            focus_pick_budget,
            resolve_pick_for_choice,
            spent_at_level,
        )

        sheet = actor.sheet_data
        try:
            membership, pick = resolve_pick_for_choice(
                sheet,
                pick_id=_optional_int(kwargs.get("pick_id")),
                pick_name=str(kwargs.get("pick_name") or "").strip(),
                covenant_id=_optional_int(kwargs.get("covenant_id")),
            )
            choose_vow_focus_pick(membership, pick)
        except CovenantError as exc:
            return ActionResult(success=False, message=exc.user_message)
        level = pick.min_thread_level
        spent = spent_at_level(membership, level)
        return ActionResult(
            success=True,
            message=f"You take {pick.name}. Level {level}: {spent} of {focus_pick_budget()}.",
            data={"pick_id": pick.pk, "membership_id": membership.pk},
        )
