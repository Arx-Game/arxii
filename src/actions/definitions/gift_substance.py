"""Conjuring a gift's substance with no technique (#5018, #5125).

A fire caster raises the place's Primum of fire by one step: no roll, no power of its own,
only the place's Primum (for everyone, while she stays) and a room line naming her. It costs
one shared anima amount, priced by her own control alone, so outside a fight it is usually
free. At the top step nothing more can be conjured.

In a fight it is an immediate act, once a round, never the round's declared action: the
shape of Dig deep (``DigDeepAction``), with its own once-a-round marker
(``CharacterEngagement.last_conjured_round``). REGISTRY actions are never round-declared.

Never refused, greyed out or hidden for lack of anima (owner ruling, #5023): a conjuring past
her anima goes through ``deduct_anima`` and the soulfray path. When she already carries
soulfray and the move costs anima, the first press shows the existing soulfray warning and
asks for confirmation (``confirm_soulfray_risk``), as a cast does.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from django.db import transaction

from actions.base import Action
from actions.inputs.kinds import Flag, InputKind, Record
from actions.inputs.shapes import Shape, best_named
from actions.kwarg_parsing import id_kwarg, truthy_kwarg
from actions.types import ActionResult, TargetType
from world.magic.types.substance import ConjureOffer, SubstanceBlock

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.combat.models import CombatParticipant

NO_GIFT_MESSAGE = "You hold no gift whose substance you can conjure."
ALREADY_THIS_ROUND_MESSAGE = "You have already conjured this round."
NOT_DECLARING_MESSAGE = "Wait for the next round to open before you conjure."


def _sheet(actor: ObjectDB):  # noqa: OBJECTDB_PARAM - the acting character
    from world.magic.services.techniques import _get_character_sheet  # noqa: PLC0415

    return _get_character_sheet(actor)


def fight_participant(actor: ObjectDB) -> CombatParticipant | None:  # noqa: OBJECTDB_PARAM
    """Her ACTIVE participant in a fight that has not finished, newest first, or None."""
    from world.combat.constants import ParticipantStatus  # noqa: PLC0415
    from world.combat.models import CombatParticipant  # noqa: PLC0415
    from world.scenes.constants import RoundStatus  # noqa: PLC0415

    sheet = _sheet(actor)
    if sheet is None:
        return None
    return (
        CombatParticipant.objects.filter(
            character_sheet=sheet,
            status=ParticipantStatus.ACTIVE,
        )
        .exclude(encounter__status=RoundStatus.COMPLETED)
        .select_related("encounter")
        .order_by("-encounter__created_at")
        .first()
    )


def _offers_for(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> list[ConjureOffer]:
    """The gifts she can conjure the substance of, priced as her fight (if any) prices them."""
    from world.magic.services.substance import conjure_offers  # noqa: PLC0415

    participant = fight_participant(actor)
    lethal = participant.encounter.is_lethal if participant is not None else True
    return conjure_offers(actor, lethal=lethal)


@dataclass(frozen=True)
class ConjurableGift(Shape):
    """A gift whose substance she can conjure with no technique, by the substance's label (any
    case, else the start of one). The value is the priced ``ConjureOffer``; the web sends the
    gift's number under ``<name>_id``."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, ConjureOffer) and any(
            each.gift_id == value.gift_id for each in _offers_for(actor)
        )

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        return best_named(text, _offers_for(actor), lambda each: [each.plan.label])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return _offers_for(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        gift_id = id_kwarg(raw_id)
        return next((each for each in _offers_for(actor) if each.gift_id == gift_id), None)


def _mark_round(participant: CombatParticipant) -> str | None:
    """Lock her engagement and take this round's conjuring; a refusal message if spent."""
    from world.combat.dig_deep import combat_engagement_of  # noqa: PLC0415
    from world.mechanics.engagement import CharacterEngagement  # noqa: PLC0415

    engagement = combat_engagement_of(participant)
    if engagement is None:
        return None
    round_number = participant.encounter.round_number
    # Read as a value under lock, never the identity-mapped instance (the dig deep rule).
    marker = (
        CharacterEngagement.objects.select_for_update()
        .filter(pk=engagement.pk)
        .values_list("last_conjured_round", flat=True)
        .get()
    )
    if marker == round_number:
        return ALREADY_THIS_ROUND_MESSAGE
    engagement.last_conjured_round = round_number
    engagement.save(update_fields=["last_conjured_round"])
    return None


def _charge_and_apply(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    offer: ConjureOffer,
    participant: CombatParticipant | None,
    *,
    lethal: bool,
) -> ActionResult:
    """Take this round's conjuring (in a fight), charge it, and write it. One transaction."""
    from world.magic.models import CharacterAnima, SoulfrayConfig  # noqa: PLC0415
    from world.magic.services.anima import deduct_anima  # noqa: PLC0415
    from world.magic.services.soulfray import accumulate_soulfray  # noqa: PLC0415
    from world.magic.services.substance import apply_substance_plan  # noqa: PLC0415

    sheet = _sheet(actor)
    with transaction.atomic():
        if participant is not None:
            refusal = _mark_round(participant)
            if refusal is not None:
                return ActionResult(success=False, message=refusal)
        deficit = deduct_anima(actor, offer.cost_before_cap, lethal=lethal)
        anima = CharacterAnima.objects.filter(character_id=actor.pk).first()
        if anima is not None and offer.cost_before_cap > 0:
            accumulate_soulfray(
                character=actor,
                anima=anima,
                deficit=deficit,
                soulfray_config=SoulfrayConfig.objects.cached_singleton(),
                check_result=None,
                lethal=lethal,
            )
        apply_substance_plan(offer.plan, sheet=sheet)
    cost_text = "free" if offer.effective_cost == 0 else f"{offer.effective_cost} anima"
    return ActionResult(
        success=True,
        message=f"You conjure {offer.plan.label}. Cost: {cost_text}.",
        data={"cost": offer.effective_cost, "gift_id": offer.gift_id},
    )


@dataclass
class ConjureSubstanceAction(Action):
    """Conjure her gift's substance with no technique: the place's Primum rises a step.

    ``gift`` is the gift to conjure from, found by the substance's label when typed and by the
    gift's number from the web. ``confirm`` (the switch ``/confirm``) and the web's
    ``confirm_soulfray_risk`` go ahead past the soulfray warning.
    """

    key: str = "conjure_substance"
    name: str = "Conjure from your gift"
    icon: str = "sparkles"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "gift": Record(ConjurableGift()),
        "confirm": Flag(),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        confirm_soulfray_risk: object = False,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.models import CharacterAnima  # noqa: PLC0415
        from world.magic.services.soulfray import get_soulfray_warning  # noqa: PLC0415
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        offer = kwargs.get("gift")
        if _sheet(actor) is None or offer is None:
            return ActionResult(success=False, message=NO_GIFT_MESSAGE)
        participant = fight_participant(actor)
        lethal = participant.encounter.is_lethal if participant is not None else True
        label = offer.plan.label
        if offer.plan.blocked == SubstanceBlock.AT_TOP:
            return ActionResult(
                success=False, message=f"No more {label} can be conjured here.", data={"cost": 0}
            )
        if not offer.plan.conjures:
            return ActionResult(
                success=False, message=f"You cannot conjure {label}: {offer.cost_line}."
            )
        if participant is not None and participant.encounter.status != RoundStatus.DECLARING:
            return ActionResult(success=False, message=NOT_DECLARING_MESSAGE)
        anima = CharacterAnima.objects.filter(character_id=actor.pk).first()
        warning = (
            get_soulfray_warning(
                actor, requested_cost=offer.cost_before_cap, anima=anima, lethal=lethal
            )
            if offer.cost_before_cap > 0
            else None
        )
        confirmed = truthy_kwarg(kwargs.get("confirm")) or truthy_kwarg(confirm_soulfray_risk)
        if warning is not None and not confirmed:
            return ActionResult(
                success=False,
                message=(
                    warning.shortfall_line
                    or (
                        f"Conjuring {label} will cost {offer.effective_cost} anima and may "
                        "worsen your condition."
                    )
                ),
                data={"needs_soulfray_confirm": True, "cost": offer.effective_cost},
            )
        return _charge_and_apply(actor, offer, participant, lethal=lethal)


@dataclass
class ListConjureOffersAction(Action):
    """List her gifts whose substance she can conjure, and what each would cost here."""

    key: str = "list_conjure_offers"
    name: str = "What you can conjure"
    icon: str = "list"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        offers = _offers_for(actor)
        if not offers:
            return ActionResult(success=True, message=NO_GIFT_MESSAGE)
        lines = [
            f"Your gift: {each.plan.label} ({each.cost_line} here)"
            if each.plan.conjures
            else f"Your gift: {each.plan.label} ({each.cost_line})"
            for each in offers
        ]
        return ActionResult(success=True, message="\n".join(lines))
