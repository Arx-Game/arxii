"""Telnet faces of prayer and the GM-sent vision (#3779).

Thin: parsing only, every rule lives in the actions.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from commands.command import ArxCommand
from world.items.constants import MeaningSignalKind
from world.worship.constants import InvocationPieceSource

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.pacts.types import PactOfferSummary
    from world.worship.types import InvocationBonusRow, InvocationOption

_SWITCH_REVEAL = "reveal"
_SWITCH_PRAYER = "prayer"


_PRAY_USAGE = "Usage: pray[/ap <n>][/for <character>] <being>=<your words>"
_SWITCH_AP = "ap"
_SWITCH_FOR = "for"


class CmdPray(ArxCommand):  # noqa: COMMAND_FORMS - value-carrying switches /ap and /for
    """Pray to a being in your own words.

    Usage:
        pray <being>=<your words>
        pray/ap <n> <being>=<your words>
        pray/for <character> <being>=<your words>

    A prayer is a message: staff read them, and a god may answer one with a
    vision. At a shrine or temple of the being, /ap spends action points
    praying and earns favor, up to a weekly limit. Praying in dire straits
    calls on the being to save you, one roll at your own odds. /for prays that
    way for a character here who is in dire straits: you roll and pay, and the
    help lands on them.
    """

    key = "pray"
    locks = "cmd:all()"
    help_category = "Social"
    takes_switches = True
    action = None

    def func(self) -> None:
        from actions.definitions.worship import PrayAction  # noqa: PLC0415

        raw = (self.args or "").strip()
        switches = {switch.lower() for switch in self.switches}
        if "=" not in raw or switches - {_SWITCH_AP, _SWITCH_FOR}:
            self.msg(_PRAY_USAGE)
            return
        head, text = (part.strip() for part in raw.split("=", 1))
        kwargs: dict[str, Any] = {}
        if _SWITCH_AP in switches:
            number, _, head = head.partition(" ")
            kwargs["ap"] = number
            head = head.strip()
        if _SWITCH_FOR in switches:
            name, head = _split_prayed_for(head)
            kwargs["on_behalf_of_name"] = name
        if not head or not text:
            self.msg(_PRAY_USAGE)
            return
        result = PrayAction().run(actor=self.caller, being_name=head, text=text, **kwargs)
        if result.message:
            self.msg(result.message)


def _split_prayed_for(head: str) -> tuple[str, str]:
    """Split "<character> <being>" where either name may have spaces: the longest being name
    that is a real active being ends it, else the character is the first word."""
    from world.worship.models import WorshippedBeing  # noqa: PLC0415

    words = head.split()
    # One read of the active beings' names, then each candidate ending is tested against it.
    names = {
        name.lower()
        for name in WorshippedBeing.objects.filter(is_active=True).values_list("name", flat=True)
    }
    for cut in range(1, len(words)):
        being = " ".join(words[cut:])
        if being.lower() in names:
            return " ".join(words[:cut]), being
    return (words[0], " ".join(words[1:])) if words else ("", "")


class CmdVision(ArxCommand):  # noqa: COMMAND_FORMS - value-carrying switch and a / pair
    """Send a character a vision from a being (staff).

    Usage:
        vision[/reveal] <character>/<being>=<prose>
        vision/prayer <id> <character>/<being>=<prose>

    /reveal tells the recipient which being sent it. /prayer <id> marks the
    prayer this answers. A Codex clue or an episode is attached from the web
    dialog; the telnet face carries only the prose.
    """

    key = "vision"
    takes_switches = True
    locks = "cmd:perm(Admin)"
    help_category = "GM"
    action = None

    def func(self) -> None:
        from actions.definitions.worship import SendVisionAction  # noqa: PLC0415

        raw = (self.args or "").strip()
        switches = {switch.lower() for switch in self.switches}
        prayer_id: int | None = None
        if _SWITCH_PRAYER in switches:
            head, _, raw = raw.partition(" ")
            try:
                prayer_id = int(head)
            except ValueError:
                self.msg("Usage: vision/prayer <id> <character>/<being>=<prose>")
                return
            raw = raw.strip()
        if "=" not in raw or "/" not in raw.split("=", 1)[0]:
            self.msg("Usage: vision[/reveal] <character>/<being>=<prose>")
            return
        target, body = (part.strip() for part in raw.split("=", 1))
        recipient_name, being_name = (part.strip() for part in target.split("/", 1))
        result = SendVisionAction().run(
            actor=self.caller,
            account=self.account,
            recipient_name=recipient_name,
            being_name=being_name,
            body=body,
            reveal_source=_SWITCH_REVEAL in switches,
            prayer=prayer_id,
        )
        if result.message:
            self.msg(result.message)


class CmdInvoke(ArxCommand):  # noqa: COMMAND_FORMS - a bare listing, no action
    """See which beings you can call on for a check, and how hard it is.

    Usage:
        invoke
        invoke <being>

    Calling on a being's favor rolls an invocation check first; its result adds
    a bonus to the check you declared it on. Favor is not spent, but each call
    uses one of the week's invocations for that being, even a failed one.

    To call on a being, add '/invoke <being>[=<line>]' to the check:
        check <name> [at <band>] /invoke <being>[=<line>]
        check answer <call-id> /invoke <being>[=<line>]
        mission resolve <id> <n>/invoke <being>[=<line>]
        mission pick <id> <n>/invoke <being>[=<line>]
        persuade <character> /invoke <being>[=<line>]   (and the other social actions)

    The line is optional and describes how it shows; the room sees it, except
    for a secret faith, where the room hears only that you call on something.
    """

    key = "invoke"
    locks = "cmd:all()"
    help_category = "Social"
    action = None

    def func(self) -> None:
        from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
        from world.worship.invocation_services import (  # noqa: PLC0415
            find_being_to_invoke,
            invocation_bonus_table,
            invocation_options,
        )

        sheet = self.caller.character_sheet
        if sheet is None:
            self.msg("You have no character sheet.")
            return
        options = invocation_options(sheet, scene=get_active_scene(self.caller.location))
        name = (self.args or "").strip()
        if name:
            being = find_being_to_invoke(sheet, name)
            options = [option for option in options if being and option.being.pk == being.pk]
            if not options:
                self.msg(f"You have no standing with a being called '{name}'.")
                return
        if not options:
            self.msg("You have no favor with any being to call on.")
            return
        lines = ["|wCall on favor|n"]
        for option in options:
            lines.extend(_render_invocation_option(option, detailed=bool(name)))
        bonuses = " · ".join(_bonus_text(row) for row in invocation_bonus_table(sheet))
        lines.append(f"Bonus to the next check for each result: {bonuses}")
        lines.append("Add '/invoke <being>[=<line>]' to a check to call on one.")
        self.msg("\n".join(lines))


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
        if piece.counted:
            reasons = "; ".join(
                MeaningSignalKind(signal.kind).label.lower()
                + (f" · {signal.detail}" if signal.detail else "")
                for signal in piece.meaning.signals
            )
            lines.append(
                f"{head}: counts toward the ease; {reasons}"
                if reasons
                else f"{head}: counts toward the ease"
            )
        elif piece.points == 0 and piece.source != InvocationPieceSource.WORN:
            lines.append(f"{head}: not counting yet; a keepsake counts once its wait has passed")
        elif piece.points == 0:
            lines.append(f"{head}: bought; no history beyond holding it, so it counts for nothing")
        else:
            lines.append(
                f"{head}: only the {worn.items_counted_max} pieces with the most meaning count"
            )
    if worn.earning_percent:
        lines.append(
            f"    Wearing these adds {worn.earning_percent}% to your earning rate with "
            f"{option.being.name}."
        )
    return lines


_SWITCH_CLOSE = "close"
_SWITCH_ACCEPT = "accept"


class CmdPledge(ArxCommand):  # noqa: COMMAND_FORMS - text and offer sub-verbs
    """Pledge yourself to a being, follow your pledge, and close it.

    Usage:
        pledge                                  - your pledge and what it has earned
        pledge <being>                          - the pledges a being offers you
        pledge <being>/<pledge>[=<prayer>]      - take one, with optional words
        pledge/close[=<item>[,<item>...]]       - close it with its closing rite, giving
                                                  up items to ease the rite
        pledge/close/accept[=<item>,...]        - close it and accept the pact it offers

    A pledge has a favor target and a span. Every favor you earn with the being
    after pledging counts toward it: deeds that grant a resonance it values,
    sacrifices at its shrine, its rites, holy-site prayer and ceremony offerings.
    Reaching the target does not close it; its closing rite does, in a live
    scene. A first failed close leaves one more try within the span. A pledge may
    offer a pact with its being: accepted at the close, it is signed if the rite
    resolves the pledge at Success or better.
    """

    key = "pledge"
    takes_switches = True
    locks = "cmd:all()"
    help_category = "Social"
    action = None

    def func(self) -> None:
        sheet = self.caller.character_sheet
        if sheet is None:
            self.msg("You have no character sheet.")
            return
        switches = {switch.lower() for switch in self.switches}
        raw = (self.args or "").strip()
        if _SWITCH_CLOSE in switches:
            from actions.definitions.worship import ClosePledgeAction  # noqa: PLC0415

            names = [name.strip() for name in raw.lstrip("=").split(",") if name.strip()]
            result = ClosePledgeAction().run(
                actor=self.caller,
                item_names=names,
                accept_pact=_SWITCH_ACCEPT in switches,
            )
            if result.message:
                self.msg(result.message)
            return
        if not raw:
            self.msg(_render_own_pledge(sheet))
            return
        target, _, prayer = raw.partition("=")
        being_name, slash, pledge_name = (part.strip() for part in target.partition("/"))
        if not slash:
            self.msg(_render_offered(sheet, being_name))
            return
        from actions.definitions.worship import TakePledgeAction  # noqa: PLC0415

        result = TakePledgeAction().run(
            actor=self.caller,
            being_name=being_name,
            pledge_name=pledge_name,
            prayer=prayer.strip(),
        )
        if result.message:
            self.msg(result.message)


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
        f"  What you gain: {being} becomes your patron: its bond ultimate can be among your "
        f"choices at Audere, and you can choose {being} on a technique that brings a being "
        "into a fight. Plus your current stage's effects."
    )
    lines.append("  If you fall short: every change of stage rolls its resist check first.")
    for number, stage in enumerate(summary.stages, start=1):
        effects = [*summary.condition_effects, *stage.effects]
        if stage.is_last:
            effects.append("the pact ends, if its resist check fails")
        detail = f": {'; '.join(effects)}" if effects else ""
        lines.append(f"    {number}. {stage.name}{detail}")
    return lines


def _render_offered(sheet: CharacterSheet, being_name: str) -> str:
    from world.worship.models import WorshippedBeing  # noqa: PLC0415
    from world.worship.pledge_services import offered_pledges, service_terms  # noqa: PLC0415

    being = WorshippedBeing.objects.filter(name__iexact=being_name, is_active=True).first()
    if being is None:
        return f"No being '{being_name}' is known."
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
    lines.append(f"Take one with 'pledge {being.name}/<pledge>[=<prayer>]'.")
    return "\n".join(lines)


class CmdSacrifice(ArxCommand):  # noqa: COMMAND_FORMS - text and offer sub-verbs
    """Sacrifice items you carry at a being's shrine or temple.

    Usage:
        sacrifice <item>[,<item>...][=<being>][ ; <your own line>]

    The items are given up and feed the being's worship pool. Each one that means
    something to you rolls a check eased by what it means, and the roll sets the favor you
    earn: more for an item carrying a facet the being favors. An item the being asked for
    on your pledge eases its own roll and cannot make it a critical failure. Name the
    being when the place is holy to two. A being your GM table stewards takes a sacrifice
    anywhere: name it. After a semicolon you may add one line of your own, heard in the
    room after the system line.
    """

    key = "sacrifice"
    locks = "cmd:all()"
    help_category = "Social"
    action = None

    def func(self) -> None:
        from actions.definitions.worship import SacrificeAction  # noqa: PLC0415

        raw, _, player_line = (self.args or "").strip().partition(";")
        items, _, being_name = raw.partition("=")
        names = [name.strip() for name in items.split(",") if name.strip()]
        if not names:
            self.msg("Usage: sacrifice <item>[,<item>...][=<being>][ ; <your own line>]")
            return
        result = SacrificeAction().run(
            actor=self.caller,
            item_names=names,
            being_name=being_name.strip(),
            player_line=player_line.strip(),
        )
        if result.message:
            self.msg(result.message)
