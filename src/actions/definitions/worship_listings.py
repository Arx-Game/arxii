"""Worship listings: what a character may call on, the pledge she holds, what a being offers
(#4333, #4520, #5350).

Thin actions over the worship services. Each reads one thing and says it; nothing changes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action, ActionResult
from actions.definitions.invoke_inputs import InvocableBeing
from actions.definitions.worship_inputs import ACTIVE_BEING
from actions.errors import NOT_FOUND_TEMPLATE
from actions.inputs.kinds import InputKind, Record
from actions.types import ActionContext, TargetType
from world.items.constants import MeaningSignalKind
from world.worship.constants import InvocationPieceSource

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.pacts.types import PactOfferSummary
    from world.worship.models import WorshippedBeing
    from world.worship.types import InvocationBonusRow, InvocationOption, WornPiece

NO_SHEET = "You have no character sheet."


def _bonus_text(row: InvocationBonusRow) -> str:
    """One result's bonus for ``invoke``: "Success: Large", or "Failure: none"."""
    if not row.has_bonus:
        return f"{row.outcome_name}: none"
    return f"{row.outcome_name}: {row.size or 'a bonus'}"


def _render_invocation_option(option: InvocationOption, *, detailed: bool) -> list[str]:
    """One being's line for ``invoke``: the check's head, uses left, or why it is refused."""
    from world.checks.text import check_head  # noqa: PLC0415

    head = f"  {option.being.name} (favor {option.favor})"
    card = option.check_card
    if card is None or not option.can_invoke:
        return [f"{head}: {option.refusal}"]
    lines = [
        f"{head}: {check_head(card.check_name, card.difficulty_word, card.rank_gap)}; "
        f"{option.uses_left} of {option.uses_per_week} left this week"
    ]
    if detailed:
        if option.eased_by:
            eases = " · ".join(ease.label for ease in option.eased_by)
            lines.append(f"    What eases this roll: {eases}.")
        lines.extend(_render_worn(option))
    return lines


def _worn_piece_heading(piece_name: str, source: str, being: str, facet: str) -> str:
    if source == InvocationPieceSource.KEEPSAKE:
        return f"    Kept: {piece_name} (a keepsake of {being})"
    if source == InvocationPieceSource.RELIC:
        return f"    Relic: {piece_name} (a relic of {being})"
    return f"    Worn: {piece_name} ({facet}, favored)"


def _worn_piece_line(head: str, piece: WornPiece, items_counted_max: int) -> str:
    """One worn piece's line: whether it counts toward the ease and why, or why not."""
    if piece.counted:
        reasons = "; ".join(
            MeaningSignalKind(signal.kind).label.lower()
            + (f" · {signal.detail}" if signal.detail else "")
            for signal in piece.meaning.signals
        )
        return (
            f"{head}: counts toward the ease; {reasons}"
            if reasons
            else f"{head}: counts toward the ease"
        )
    if piece.points == 0 and piece.source != InvocationPieceSource.WORN:
        return f"{head}: not counting yet; a keepsake counts once its wait has passed"
    if piece.points == 0:
        return f"{head}: bought; no history beyond holding it, so it counts for nothing"
    return f"{head}: only the {items_counted_max} pieces with the most meaning count"


def _render_worn(option: InvocationOption) -> list[str]:
    """The worn pieces carrying a facet the being favors, for ``invoke <being>`` (#4520):
    each by name, what it means and whether it counts. It prints no ease or difficulty
    points (#5373)."""
    worn = option.worn
    if worn is None or not worn.pieces:
        return []
    lines = []
    for piece in worn.pieces:
        head = _worn_piece_heading(
            piece.item_name, piece.source, option.being.name, piece.facet_name
        )
        lines.append(_worn_piece_line(head, piece, worn.items_counted_max))
    if worn.earning_percent:
        lines.append(
            f"    Wearing these adds {worn.earning_percent}% to your earning rate with "
            f"{option.being.name}."
        )
    return lines


def _render_own_pledge(sheet: CharacterSheet) -> str:
    from django.utils import timezone  # noqa: PLC0415
    from django.utils.timesince import timeuntil  # noqa: PLC0415

    from world.worship.constants import PledgeState  # noqa: PLC0415
    from world.worship.pledge_services import latest_pledge_for, pledge_card  # noqa: PLC0415

    details = latest_pledge_for(sheet)
    if details is None:
        return "You hold no pledge. 'pledge <being>' lists what a being offers."
    card = pledge_card(details)
    being = details.pledge.being.name
    head = (
        f"|wPledge|n to {being}: {details.pledge.name}. "
        f"{card.progress} of {card.target} favor since pledging."
    )
    if card.state == PledgeState.READY:
        head += f" Ready to close. {timeuntil(card.time_limit, timezone.now())} left."
    elif card.state == PledgeState.OPEN:
        head += f" {timeuntil(card.time_limit, timezone.now())} left."
    else:
        head += f" {PledgeState(card.state).label}."
    lines = [head]
    lines.extend(f"  {line.label}: {line.calculation}" for line in card.credits)
    if card.requests:
        lines.append(f"{being} asks for:")
        for request in card.requests:
            hint = f" ({request.hint})" if request.hint else ""
            lines.append(
                f"  {request.asked_for}: {request.given} of {request.quantity} given, "
                f"{request.points} points each, at the {request.where}{hint}"
            )
    if card.retry_available:
        lines.append("Your first close failed; one more try is left within the span.")
    if card.state in (PledgeState.OPEN, PledgeState.READY):
        from world.pacts.services import offered_pact_summary  # noqa: PLC0415

        summary = offered_pact_summary(details.pledge)
        if summary is not None:
            lines.extend(_pact_offer_lines(summary))
            lines.append("Accept it at the close with 'pledge/close/accept'.")
    return "\n".join(lines)


def _weeks(count: int) -> str:
    return f"{count} game week" if count == 1 else f"{count} game weeks"


def _pact_offer_lines(summary: PactOfferSummary) -> list[str]:
    """The pact a pledge offers, as text: the offer, then its system summary."""
    from world.pacts.constants import CharacterPactCommitmentKind  # noqa: PLC0415

    being = summary.being_name
    lines = [f"Offered at the close: a pact with {being}.", f"  {summary.offer_text}"]
    lines.extend(
        f"  You commit to: earn {row.amount} favor with {being} every "
        f"{_weeks(summary.period_weeks)}. Favor comes from deeds it values, sacrifices at "
        "its shrine and its rites. Nothing is spent."
        for row in summary.commitments
        if row.kind == CharacterPactCommitmentKind.FAVOR_EARNED
    )
    lines.extend(f"  Promise (not checked by the game): {promise}" for promise in summary.promises)
    lines.append(
        f"  What you gain: {being} becomes your patron and may offer you a powerful technique in "
        f"a fight. You can name {being} when a technique calls a being into the fight. You also "
        "get the effects of your current stage."
    )
    lines.append("  If you fall short: every change of stage rolls its resist check first.")
    for number, stage in enumerate(summary.stages, start=1):
        effects = [*summary.condition_effects, *stage.effects]
        if stage.is_last:
            effects.append("the pact ends, if its resist check fails")
        detail = f": {'; '.join(effects)}" if effects else ""
        lines.append(f"    {number}. {stage.name}{detail}")
    return lines


def _render_offered(sheet: CharacterSheet, being: WorshippedBeing) -> str:
    from world.worship.pledge_services import offered_pledges, service_terms  # noqa: PLC0415

    pledges = offered_pledges(being)
    if not pledges:
        return f"{being.name} offers no pledge."
    from world.pacts.services import offered_pact_summary  # noqa: PLC0415

    lines = [f"|wPledges {being.name} offers|n"]
    for pledge in pledges:
        lines.append(
            f"  {pledge.name}: favor target {pledge.favor_target} within "
            f"{_weeks(pledge.span_weeks)}; closed with {pledge.closing_rite.name}."
        )
        summary = offered_pact_summary(pledge)
        if summary is not None:
            lines.extend(f"    {line}" for line in _pact_offer_lines(summary))
    terms = service_terms(sheet, being)
    lines.append(f"What earns favor with {being.name} for you:")
    lines.extend(f"  {line.label}: {line.amount}" for line in terms.lines)
    lines.append(
        f"  Your earning rate: {terms.rate.total}% (applies to all). Base favor from deeds "
        f"is capped at {terms.weekly_deed_cap} a week, before your earning rate."
    )
    lines.append(f"Take one with 'pledge <pledge> to {being.name}[=<prayer>]'.")
    return "\n".join(lines)


@dataclass
class InvocationOptionsAction(Action):
    """See which beings you can call on for a check, and how hard it is (``invoke [<being>]``).

    Kwargs: ``being`` (optional): the one being to read in full.
    """

    key: str = "invocation_options"
    name: str = "Call on Favor"
    icon: str = "hands"
    category: str = "worship"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "being": Record(InvocableBeing(), optional=True),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
        from world.worship.invocation_services import (  # noqa: PLC0415
            invocation_bonus_table,
            invocation_options,
        )

        sheet = actor.character_sheet
        if sheet is None:
            return ActionResult(success=False, message=NO_SHEET)
        options = invocation_options(sheet, scene=get_active_scene(actor.location))
        being = kwargs.get("being")
        if being is not None:
            options = [option for option in options if option.being.pk == being.pk]
            if not options:
                return ActionResult(
                    success=False, message=NOT_FOUND_TEMPLATE.format(typed=being.name)
                )
        if not options:
            return ActionResult(
                success=False, message="You have no favor with any being to call on."
            )
        lines = ["|wCall on favor|n"]
        for option in options:
            lines.extend(_render_invocation_option(option, detailed=being is not None))
        bonuses = " · ".join(_bonus_text(row) for row in invocation_bonus_table(sheet))
        lines.append(f"Bonus to the next check for each result: {bonuses}")
        lines.append("Add 'invoke=<being> [line=<words>]' to a check to call on one.")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class OwnPledgeAction(Action):
    """Read your pledge and what it has earned (``pledge``)."""

    key: str = "pledge_own"
    name: str = "Your Pledge"
    icon: str = "hand-heart"
    category: str = "worship"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        sheet = actor.character_sheet
        if sheet is None:
            return ActionResult(success=False, message=NO_SHEET)
        return ActionResult(success=True, message=_render_own_pledge(sheet))


@dataclass
class PledgeOffersAction(Action):
    """Read the pledges a being offers you and what earns favor with it (``pledge <being>``)."""

    key: str = "pledge_offers"
    name: str = "Pledges Offered"
    icon: str = "hand-heart"
    category: str = "worship"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"being": Record(ACTIVE_BEING)}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        sheet = actor.character_sheet
        if sheet is None:
            return ActionResult(success=False, message=NO_SHEET)
        being = kwargs["being"]
        return ActionResult(success=True, message=_render_offered(sheet, being))
