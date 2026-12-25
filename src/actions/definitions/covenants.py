"""Single-actor covenant lifecycle REGISTRY actions — the action.run() seam
for engage/disengage/leave/kick/rank/transfer/stand-down (#1346), and a vow
holder choosing a focus pick (#4929).

Thin wrappers over world.covenants.services; the web viewsets call the same
services directly. CovenantError → failure ActionResult(exc.user_message)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.definitions.covenant_inputs import (
    NOT_IN_A_COVENANT,
    CovenantMember,
    CovenantRankNamed,
    OwnCovenant,
    acting_membership,
    authority_in,
    member_of_named_covenant,
)
from actions.errors import TARGET_INVALID_MESSAGE
from actions.inputs.kinds import InputKind, Number, Record, Target
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext

# The covenant an act is for. Left out, the actor's only membership is taken; the web names
# the covenant by its number under ``covenant_id``.
_COVENANT = Record(OwnCovenant(), optional=True)
_AMOUNT = Number(minimum=1)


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


@dataclass
class EngageCovenantMembershipAction(Action):
    """Engage a character's covenant role for the current scene."""

    key: str = "engage_covenant_membership"
    name: str = "Engage Covenant"
    icon: str = "shield"
    category: str = "covenant"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"covenant": _COVENANT}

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

        membership, error = acting_membership(actor, kwargs)
        if error:
            return error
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

    inputs: ClassVar[dict[str, InputKind]] = {"covenant": _COVENANT}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.covenants.services import clear_engaged_membership  # noqa: PLC0415

        membership, error = acting_membership(actor, kwargs)
        if error:
            return error
        clear_engaged_membership(membership=membership)
        return ActionResult(success=True, message="You disengage your covenant role.")


@dataclass
class LeaveCovenantAction(Action):
    """Voluntarily leave a covenant."""

    key: str = "leave_covenant"
    name: str = "Leave Covenant"
    icon: str = "door-open"
    category: str = "covenant"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"covenant": _COVENANT}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.covenants.services import leave_covenant  # noqa: PLC0415

        membership, error = acting_membership(actor, kwargs)
        if error:
            return error
        return _run_service(
            lambda: leave_covenant(membership=membership),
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

    inputs: ClassVar[dict[str, InputKind]] = {
        "covenant": _COVENANT,
        "target": Target(CovenantMember()),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.covenants.services import kick_member  # noqa: PLC0415

        target, error = member_of_named_covenant(kwargs)
        if error:
            return error
        held, error = authority_in(actor, target, "can_kick")
        if error:
            return error
        return _run_service(
            lambda: kick_member(target=target, actor=held),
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

    inputs: ClassVar[dict[str, InputKind]] = {
        "covenant": _COVENANT,
        "target": Target(CovenantMember()),
        "rank": Record(CovenantRankNamed()),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.covenants.services import assign_rank  # noqa: PLC0415

        target, error = member_of_named_covenant(kwargs)
        if error:
            return error
        rank = kwargs["rank"]
        if rank.covenant_id != target.covenant_id:
            return ActionResult(success=False, message=TARGET_INVALID_MESSAGE)
        held, error = authority_in(actor, target, "can_manage_ranks")
        if error:
            return error
        return _run_service(
            lambda: assign_rank(membership=target, actor=held, rank=rank),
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

    inputs: ClassVar[dict[str, InputKind]] = {
        "covenant": _COVENANT,
        "target": Target(CovenantMember()),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.covenants.services import transfer_top  # noqa: PLC0415

        new_top, error = member_of_named_covenant(kwargs)
        if error:
            return error
        held, error = authority_in(actor, new_top, "can_manage_ranks")
        if error:
            return error
        return _run_service(
            lambda: transfer_top(covenant=new_top.covenant, actor=held, new_top_membership=new_top),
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

    inputs: ClassVar[dict[str, InputKind]] = {"covenant": _COVENANT, "amount": _AMOUNT}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.covenants.treasury import deposit_covenant_funds  # noqa: PLC0415

        membership, error = acting_membership(actor, kwargs)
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

    inputs: ClassVar[dict[str, InputKind]] = {"covenant": _COVENANT, "amount": _AMOUNT}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.covenants.treasury import withdraw_covenant_funds  # noqa: PLC0415

        membership, error = acting_membership(actor, kwargs)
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

    inputs: ClassVar[dict[str, InputKind]] = {"covenant": _COVENANT}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.covenants.services import stand_down_battle_covenant  # noqa: PLC0415

        membership, error = acting_membership(actor, kwargs)
        if error:
            return error
        return _run_service(
            lambda: stand_down_battle_covenant(covenant=membership.covenant),
            "The banners are lowered; the covenant stands down.",
        )


@dataclass
class ListCovenantMembershipsAction(Action):
    """The covenants the character belongs to, with role, rank and engagement."""

    key: str = "list_covenant_memberships"
    name: str = "Covenant Memberships"
    icon: str = "shield"
    category: str = "covenant"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.covenants.selectors import get_active_memberships  # noqa: PLC0415

        sheet = actor.character_sheet
        memberships = [] if sheet is None else get_active_memberships(character_sheet=sheet)
        if not memberships:
            return ActionResult(success=False, message=NOT_IN_A_COVENANT)
        lines = ["Your covenant memberships:"]
        for m in memberships:
            status = "engaged" if m.engaged else "disengaged"
            rank_name = m.rank.name if m.rank else "No rank"
            lines.append(
                f"  {m.covenant.name}  ({m.covenant_role.name})  [Rank: {rank_name}]  [{status}]"
            )
        return ActionResult(success=True, message="\n".join(lines))
