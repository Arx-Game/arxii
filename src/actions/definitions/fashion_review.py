"""The yearly Fashion Review: read it, nominate an outfit, vote (#6166)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.definitions.item_helpers import OWN_OUTFIT
from actions.errors import TARGET_MISSING_MESSAGE
from actions.inputs.kinds import InputKind, Number, Record, Target
from actions.inputs.shapes import NamedRow
from actions.types import ActionContext, ActionResult, TargetType
from world.currency.constants import parse_coppers
from world.items.constants import FASHION_REVIEW_FEE_GOLD
from world.items.exceptions import FashionReviewError
from world.items.models import FashionNomination
from world.items.services.fashion_review import (
    acclaimed_outfits,
    cast_vote,
    last_review,
    nominate_outfit,
    open_nominations,
    review_calendar,
)

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


def _line(nomination: FashionNomination) -> str:
    """An outfit and the face that nominated it, as the public reads them."""
    face = nomination.persona
    return nomination.outfit.name if face is None else f"{nomination.outfit.name} ({face.name})"


class _NominationRow(NamedRow):
    """A nominated outfit by its name. A list of two with one name says who nominated each."""

    def label(self, value: object) -> str:
        return _line(value) if isinstance(value, FashionNomination) else super().label(value)


#: The outfits a vote may name this year.
NOMINATION = _NominationRow(
    FashionNomination, lambda _: open_nominations(), name_field="outfit.name"
)


@dataclass
class ShowFashionReviewAction(Action):
    """What is nominated this year, and which outfits gained acclaim in the last Review."""

    key: str = "show_fashion_review"
    name: str = "Fashion Review"
    icon: str = "scroll-text"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        calendar = review_calendar()
        lines = []
        if calendar is not None:
            lines += [f"|wFashion Review of {calendar.year}|n", calendar.summary]
            lines += [f"  {_line(row)}" for row in open_nominations()]
        last = last_review()
        if last is not None:
            lines.append(f"|wAcclaimed in {last.ic_year}|n")
            lines += [f"  {_line(row)}: +{row.acclaim_gained}" for row in acclaimed_outfits(last)]
        return ActionResult(
            success=True, message="\n".join(lines) or "No Fashion Review has been held yet."
        )


@dataclass
class NominateOutfitAction(Action):
    """Put an outfit of the actor's own up for the Fashion Review, at the Whisper House."""

    key: str = "nominate_outfit"
    name: str = "Nominate an Outfit"
    icon: str = "scroll-text"
    category: str = "items"
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {"outfit": Target(OWN_OUTFIT)}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        outfit = kwargs.get("outfit")
        if outfit is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        try:
            nominate_outfit(actor.sheet_data, outfit)
        except FashionReviewError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"You nominate {outfit.name} for {FASHION_REVIEW_FEE_GOLD}g.",
        )


@dataclass
class VoteFashionReviewAction(Action):
    """Leave a written vote for a nominated outfit, at the Whisper House.

    ``donation`` is coin for the house, on top of the fee. It makes the vote likelier to count.
    """

    key: str = "vote_fashion_review"
    name: str = "Vote in the Fashion Review"
    icon: str = "scroll-text"
    category: str = "items"
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "nomination": Record(NOMINATION),
        "donation": Number(minimum=0, reader=parse_coppers, optional=True),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        nomination = kwargs.get("nomination")
        if nomination is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        try:
            vote = cast_vote(actor.sheet_data, nomination, donation=kwargs.get("donation") or 0)
        except FashionReviewError as exc:
            return ActionResult(success=False, message=exc.user_message)
        worth = (
            f"It is worth {vote.acclaim} acclaim." if vote.acclaim else "It does not sway anyone."
        )
        return ActionResult(
            success=True, message=f"You leave a written vote for {nomination.outfit.name}. {worth}"
        )
