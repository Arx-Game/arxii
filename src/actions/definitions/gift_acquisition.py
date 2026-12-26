"""Gift/technique/thread-weaving acquisition Actions — the action.run() seam (#2116).

Three thin REGISTRY Actions wrapping the existing, already-tested acquisition
services (`world.magic.services.gift_acquisition`, `world.magic.services.threads`)
that had zero non-test callers before this issue. Mirrors the `sanctum.py` shape:
each Action resolves its own kwargs, delegates to the service, and translates the
service's typed exceptions into a failure ``ActionResult`` — no business logic here.
Shared by telnet `CmdLearn` (`commands/gift_learning.py`) and the web magic endpoints.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.inputs.kinds import InputKind, Record
from actions.inputs.shapes import NamedRow
from actions.types import ActionResult, TargetType
from world.magic.exceptions import MagicError, ProtagonismLockedError
from world.magic.models import GiftUnlock, TechniqueTeachingOffer, ThreadWeavingTeachingOffer
from world.magic.types.alterations import AlterationGateError

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext

_MSG_NO_CHARACTER_SHEET = "You have no character sheet."

# Exceptions the gift/technique/thread-weaving acquisition services raise:
# MagicError covers XPInsufficient / GiftUnlockMissing / TechniqueCapExceeded /
# WeavingUnlockMissing (all subclass it);
# AlterationGateError is the Mage Scar advancement gate; ProtagonismLockedError
# is the protagonism-lock gate (enforce_advancement_gate checks it first);
# ValueError is raised for "already knows this technique".
_ACQUISITION_EXC = (MagicError, AlterationGateError, ProtagonismLockedError, ValueError)

# The three typed members carry a safe user_message; bare ValueError (the
# "already knows this technique" path) has only its str(). Explicit dispatch —
# getattr-with-default here would silently swallow a genuine attribute bug.
_USER_MESSAGE_EXC = (MagicError, AlterationGateError, ProtagonismLockedError)


def _acquisition_error_message(exc: Exception) -> str:
    if isinstance(exc, _USER_MESSAGE_EXC):
        return exc.user_message
    return str(exc)


def _every_row_of(model: type[Any]) -> Any:
    def scope(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
        return model.objects.all()

    return scope


# A row the learning hub lists, by its number or the name of what it teaches.
_GIFT_UNLOCK = NamedRow(GiftUnlock, _every_row_of(GiftUnlock), name_field="gift.name")
_TECHNIQUE_OFFER = NamedRow(
    TechniqueTeachingOffer, _every_row_of(TechniqueTeachingOffer), name_field="technique.name"
)
_THREAD_OFFER = NamedRow(
    ThreadWeavingTeachingOffer, _every_row_of(ThreadWeavingTeachingOffer), name_field="unlock"
)


def _actor_sheet(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM
    """Return actor.sheet_data, or None when the actor has no CharacterSheet."""
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    try:
        return actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None


@dataclass
class PurchaseGiftUnlockAction(Action):
    """Spend XP to purchase a GiftUnlock receipt — the XP gate (ADR-0053).

    Does not acquire the gift; acceptance of a TechniqueTeachingOffer
    (``AcceptTechniqueOfferAction``) is the separate acquisition step.
    """

    key: str = "purchase_gift_unlock"
    name: str = "Purchase Gift Unlock"
    icon: str = "lock-open"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF
    ap_cost: int = 0

    inputs: ClassVar[dict[str, InputKind]] = {"gift_unlock": Record(_GIFT_UNLOCK, label="gift")}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.services.gift_acquisition import spend_xp_on_gift_unlock  # noqa: PLC0415
        from world.magic.services.lesson_bonus import lesson_bonus_clause  # noqa: PLC0415
        from world.roster.models import RosterTenure  # noqa: PLC0415

        sheet = _actor_sheet(actor)
        if sheet is None:
            return ActionResult(success=False, message=_MSG_NO_CHARACTER_SHEET)

        unlock = kwargs["gift_unlock"]
        teacher = None
        teacher_tenure_id = kwargs.get("teacher_tenure_id")
        if teacher_tenure_id is not None:
            try:
                teacher = RosterTenure.objects.get(pk=teacher_tenure_id)
            except RosterTenure.DoesNotExist:
                return ActionResult(success=False, message="That teacher was not found.")

        try:
            lesson = spend_xp_on_gift_unlock(sheet, unlock, teacher=teacher)
        except _ACQUISITION_EXC as exc:
            return ActionResult(success=False, message=_acquisition_error_message(exc))

        receipt = lesson.receipt
        message = f"Unlocked {unlock.gift.name} for {receipt.xp_spent} XP."
        bonus_clause = lesson_bonus_clause(lesson.bonus)
        if bonus_clause:
            message += f" {bonus_clause}"
        return ActionResult(
            success=True,
            message=message,
            data={
                "gift_unlock_id": unlock.pk,
                "receipt_id": receipt.pk,
                "bonus_development_points": lesson.bonus.total_points,
            },
        )


@dataclass
class AcceptTechniqueOfferAction(Action):
    """Accept a TechniqueTeachingOffer — the acquisition step (#1587, #2116).

    Implicitly acquires the technique's gift on the first technique learned
    from it (requires the ``CharacterGiftUnlock`` receipt purchased via
    ``PurchaseGiftUnlockAction``).
    """

    key: str = "accept_technique_offer"
    name: str = "Accept Technique Offer"
    icon: str = "graduation-cap"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF
    ap_cost: int = 0

    inputs: ClassVar[dict[str, InputKind]] = {"offer": Record(_TECHNIQUE_OFFER)}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.services.gift_acquisition import (  # noqa: PLC0415
            accept_technique_offer as accept_technique_offer_service,
        )

        sheet = _actor_sheet(actor)
        if sheet is None:
            return ActionResult(success=False, message=_MSG_NO_CHARACTER_SHEET)

        offer = kwargs["offer"]

        try:
            progress = accept_technique_offer_service(sheet, offer)
        except _ACQUISITION_EXC as exc:
            return ActionResult(success=False, message=_acquisition_error_message(exc))

        return ActionResult(
            success=True,
            message=(
                f"You begin training {offer.technique.name}: {progress.points_accumulated} "
                f"of {progress.total_required} points.\n"
                f"Continue with 'train technique {offer.technique.name}'."
            ),
            data={
                "offer_id": offer.pk,
                "character_technique_id": progress.pk,
                "technique_id": offer.technique_id,
            },
        )


@dataclass
class AcceptThreadWeavingOfferAction(Action):
    """Accept a ThreadWeavingTeachingOffer — telnet parity with the web (#2116).

    Wraps the existing ``accept_thread_weaving_unlock`` service, the same seam
    the web ``AcceptTeachingOfferSerializer`` now dispatches through.
    """

    key: str = "accept_thread_weaving_offer"
    name: str = "Accept Thread-Weaving Offer"
    icon: str = "graduation-cap"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF
    ap_cost: int = 0

    inputs: ClassVar[dict[str, InputKind]] = {"offer": Record(_THREAD_OFFER)}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.services.lesson_bonus import lesson_bonus_clause  # noqa: PLC0415
        from world.magic.services.threads import accept_thread_weaving_unlock  # noqa: PLC0415

        sheet = _actor_sheet(actor)
        if sheet is None:
            return ActionResult(success=False, message=_MSG_NO_CHARACTER_SHEET)

        offer = kwargs["offer"]

        try:
            lesson = accept_thread_weaving_unlock(sheet, offer)
        except _ACQUISITION_EXC as exc:
            return ActionResult(success=False, message=_acquisition_error_message(exc))

        purchase = lesson.receipt
        message = f"Learned to weave {offer.unlock} for {purchase.xp_spent} XP."
        bonus_clause = lesson_bonus_clause(lesson.bonus)
        if bonus_clause:
            message += f" {bonus_clause}"
        return ActionResult(
            success=True,
            message=message,
            data={
                "offer_id": offer.pk,
                "purchase_id": purchase.pk,
                "bonus_development_points": lesson.bonus.total_points,
            },
        )


def _gift_unlock_lines(sheet: Any) -> list[str]:
    """Lines for every authored GiftUnlock: XP cost + purchased/missing status."""
    from world.magic.models import CharacterGiftUnlock  # noqa: PLC0415
    from world.magic.services.gift_acquisition import compute_gift_unlock_xp_cost  # noqa: PLC0415

    unlocks = list(GiftUnlock.objects.select_related("gift").order_by("gift__name"))
    if not unlocks:
        return ["", "There are no gift unlocks yet."]

    purchased_ids: set[int] = set()
    if sheet is not None:
        purchased_ids = set(
            CharacterGiftUnlock.objects.filter(character=sheet).values_list("unlock_id", flat=True)
        )

    lines = ["", "Gift unlocks:"]
    for unlock in unlocks:
        if sheet is not None:
            cost = compute_gift_unlock_xp_cost(unlock, sheet)
            status = "purchased" if unlock.pk in purchased_ids else "not purchased"
        else:
            cost = unlock.xp_cost
            status = "not purchased"
        lines.append(f"  [gift {unlock.pk}] {unlock.gift.name}: {cost} XP ({status})")
    return lines


def _technique_offer_lines() -> list[str]:
    """Lines for every open TechniqueTeachingOffer: pitch/cost/teacher."""
    offers = list(
        TechniqueTeachingOffer.objects.select_related("technique", "teacher").order_by("-pk")
    )
    if not offers:
        return ["", "No open technique-teaching offers."]

    lines = ["", "Technique-teaching offers:"]
    lines.extend(
        f"  [technique {offer.pk}] {offer.technique.name} — "
        f"{offer.learn_ap_cost} AP, taught by {offer.teacher.display_name}: "
        f"{offer.pitch}"
        for offer in offers
    )
    return lines


def _thread_offer_lines() -> list[str]:
    """Lines for every open ThreadWeavingTeachingOffer: pitch/cost/teacher."""
    offers = list(
        ThreadWeavingTeachingOffer.objects.select_related("unlock", "teacher").order_by("-pk")
    )
    if not offers:
        return ["", "No open thread-weaving teaching offers."]

    lines = ["", "Thread-weaving teaching offers:"]
    lines.extend(
        f"  [thread {offer.pk}] {offer.unlock} — "
        f"taught by {offer.teacher.display_name}: {offer.pitch}"
        for offer in offers
    )
    return lines


@dataclass
class LearningHubAction(Action):
    """List the open gift unlocks (XP cost, purchased or not) and the open teaching offers."""

    key: str = "learning_hub"
    name: str = "Learning"
    icon: str = "list"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF
    ap_cost: int = 0

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        lines = ["|wLearn actions|n: gift <id>, technique <id>, thread <id>"]
        lines.extend(_gift_unlock_lines(_actor_sheet(actor)))
        lines.extend(_technique_offer_lines())
        lines.extend(_thread_offer_lines())
        return ActionResult(success=True, message="\n".join(lines))
