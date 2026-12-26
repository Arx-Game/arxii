"""Worship actions (#3777): performing a being's rite in a live scene."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from evennia.objects.models import ObjectDB

from actions.base import Action, ActionResult
from actions.definitions.worship_inputs import ACTIVE_BEING, OfferedPledge
from actions.inputs.kinds import Flag, InputKind, Number, Record, Target, Text, sent_as
from actions.inputs.requirements import IsItem
from actions.inputs.shapes import Carried, PersonSeen, RealPerson
from actions.kwarg_parsing import acting_account
from actions.types import ActionContext, TargetType
from world.gm.constants import GMLevel

if TYPE_CHECKING:
    from world.worship.types import ClosingOutcome


def _rite_favor_sentences(outcome, being_name: str) -> list[str]:
    """The rite's favor line: what was credited, any part that paid owed favor first (#4349),
    or that the being already marked this rite this week."""
    if outcome.favor_granted or outcome.favor_owed_paid:
        earned = f"+{outcome.favor_granted} favor with {being_name}"
        if outcome.favor_owed_paid:
            earned += f", and {outcome.favor_owed_paid} base favor paid what you owe"
        return [f"{earned}."]
    if outcome.favor_capped:
        return [f"{being_name} has already rewarded this rite from you this week."]
    return []


def _resolve_rite(kwargs: dict[str, Any]):
    """(rite, error): a ``rite`` object wins; else ``rite_name`` (+ ``being_name``)."""
    from world.worship.models import WorshipRite  # noqa: PLC0415

    rite = kwargs.get("rite")
    if rite is not None:
        return rite, None
    name = (kwargs.get("rite_name") or "").strip()
    if not name:
        return None, ActionResult(success=False, message="Perform which rite?")
    rites = WorshipRite.objects.filter(name__iexact=name, is_active=True, being__is_active=True)
    being_name = (kwargs.get("being_name") or "").strip()
    if being_name:
        rites = rites.filter(being__name__iexact=being_name)
    rites = list(rites.select_related("being", "kind")[:2])
    if not rites:
        return None, ActionResult(success=False, message="No such rite.")
    if len(rites) > 1:
        return None, ActionResult(
            success=False, message="More than one being has a rite by that name; name the being."
        )
    return rites[0], None


@dataclass
class PerformWorshipRiteAction(Action):
    """Perform one of a being's rites in the scene you stand in (#3777).

    kwargs:
        rite: A ``WorshipRite`` (required unless ``rite_name`` is given).
        rite_name: The rite's name; ``being_name`` narrows it when two beings
            share one.
        item_ids / item_names: optional items you carry and give up during the rite
            (#4530); their meaning eases its roll.
    """

    key: str = "worship_rite"
    name: str = "Perform Rite"
    icon: str = "flame"
    category: str = "worship"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        from world.magic.services.resonance_checks import gain_bonus_clause  # noqa: PLC0415
        from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
        from world.worship.exceptions import WorshipRiteError  # noqa: PLC0415
        from world.worship.live_services import route_live_answer  # noqa: PLC0415
        from world.worship.rite_services import perform_worship_rite  # noqa: PLC0415

        rite, error = _resolve_rite(kwargs)
        if error is not None:
            return error
        try:
            sheet = actor.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            sheet = None
        if sheet is None:
            return ActionResult(
                success=False, message="You have no character sheet to worship with."
            )
        scene = get_active_scene(actor.location)
        if scene is None:
            return ActionResult(success=False, message="A rite is performed in a live scene.")
        items, error = _offered_items(actor, kwargs)
        if error is not None:
            return error
        try:
            outcome = perform_worship_rite(sheet, rite, scene=scene, offered_items=items)
        except WorshipRiteError as exc:
            return ActionResult(success=False, message=exc.user_message)
        _broadcast_rite_line(sheet, rite, actor)
        # #4333 slice 5: a GM running the scene may answer the rite live. A pledge's
        # closing rite never comes through here (ClosePledgeAction), so it never prompts.
        route_live_answer(outcome.performance, scene)
        parts = [
            f"You perform {rite.name} in the name of {rite.being.name}: {outcome.outcome_name}."
        ]
        if outcome.resonance_granted:
            parts.append(f"+{outcome.resonance_granted} {rite.resonance.resonance.name} resonance.")
            if clause := gain_bonus_clause(
                rite.resonance.resonance.affinity, outcome.resonance_bonus_percent
            ):
                parts.append(clause)
        parts.extend(_rite_favor_sentences(outcome, rite.being.name))
        parts.extend(_gift_sentences(outcome))
        return ActionResult(
            success=True,
            message=" ".join(parts),
            data={
                "outcome": outcome.outcome_name,
                "resonance_granted": outcome.resonance_granted,
                "favor_granted": outcome.favor_granted,
                "favor_capped": outcome.favor_capped,
            },
        )


def _resolve_being(kwargs: dict[str, Any]):
    from world.worship.models import WorshippedBeing  # noqa: PLC0415

    being = kwargs.get("being")
    if isinstance(being, WorshippedBeing):
        return being, None
    if being not in (None, ""):
        # The web dispatches the being's pk (``PrayDialog``, the pledge and
        # sacrifice dialogs); telnet names it.
        row = WorshippedBeing.objects.filter(pk=being, is_active=True).first()
        if row is None:
            return None, ActionResult(success=False, message="No such being is known.")
        return row, None
    name = (kwargs.get("being_name") or "").strip()
    if not name:
        return None, ActionResult(success=False, message="Name the being.")
    being = WorshippedBeing.objects.filter(name__iexact=name, is_active=True).first()
    if being is None:
        return None, ActionResult(success=False, message=f"No being '{name}' is known.")
    return being, None


def _actor_persona_and_room(actor: ObjectDB):
    """(persona, room_profile, error) for the room the actor stands in."""
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    try:
        sheet = actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        sheet = None
    if sheet is None:
        return None, None, ActionResult(success=False, message="You have no character sheet.")
    try:
        persona = active_persona_for_sheet(sheet)
    except ObjectDoesNotExist:
        persona = None
    if persona is None:
        return None, None, ActionResult(success=False, message="You have no persona to act as.")
    location = actor.location
    profile = location.room_profile_or_none if location is not None else None
    if profile is None:
        return (
            None,
            None,
            ActionResult(success=False, message="This place has no room to consecrate."),
        )
    return persona, profile, None


@dataclass
class FoundShrineAction(Action):
    """Found a shrine of a being in a room you own (#3778). kwargs: ``being`` or ``being_name``."""

    key: str = "shrine_found"
    name: str = "Found Shrine"
    icon: str = "candle"
    category: str = "worship"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.worship.consecration_services import found_shrine  # noqa: PLC0415
        from world.worship.exceptions import ConsecrationError  # noqa: PLC0415

        persona, profile, error = _actor_persona_and_room(actor)
        if error is not None:
            return error
        being, error = _resolve_being(kwargs)
        if error is not None:
            return error
        try:
            found_shrine(profile, being, persona)
        except ConsecrationError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message=f"You found a shrine of {being.name} here.")


@dataclass
class DissolveShrineAction(Action):
    """Dissolve the shrine in the room you stand in (#3778): its founder or the room's holder."""

    key: str = "shrine_dissolve"
    name: str = "Dissolve Shrine"
    icon: str = "candle-off"
    category: str = "worship"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.worship.consecration_services import dissolve_shrine, shrine_at  # noqa: PLC0415
        from world.worship.exceptions import ConsecrationError  # noqa: PLC0415

        persona, profile, error = _actor_persona_and_room(actor)
        if error is not None:
            return error
        shrine = shrine_at(profile)
        if shrine is None:
            return ActionResult(success=False, message="There is no shrine here.")
        try:
            dissolve_shrine(shrine, persona)
        except ConsecrationError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True, message=f"The shrine of {shrine.being.name} is dissolved."
        )


@dataclass
class DedicateTempleAction(Action):
    """Dedicate the building you stand in to a being (#3778): ``being`` or ``being_name``."""

    key: str = "temple_dedicate"
    name: str = "Dedicate Temple"
    icon: str = "church"
    category: str = "worship"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.worship.consecration_services import (  # noqa: PLC0415
            building_over,
            dedicate_temple,
        )
        from world.worship.exceptions import ConsecrationError  # noqa: PLC0415

        persona, profile, error = _actor_persona_and_room(actor)
        if error is not None:
            return error
        building = building_over(profile)
        if building is None:
            return ActionResult(success=False, message="This room is not inside a building.")
        being, error = _resolve_being(kwargs)
        if error is not None:
            return error
        try:
            dedicate_temple(building, being, persona)
        except ConsecrationError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True, message=f"You dedicate {building.area.name} as a temple of {being.name}."
        )


@dataclass
class RevokeTempleAction(Action):
    """Revoke the temple dedication of the building you stand in (#3778)."""

    key: str = "temple_revoke"
    name: str = "Revoke Temple"
    icon: str = "church-off"
    category: str = "worship"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.worship.consecration_services import revoke_temple, temple_over  # noqa: PLC0415
        from world.worship.exceptions import ConsecrationError  # noqa: PLC0415

        persona, profile, error = _actor_persona_and_room(actor)
        if error is not None:
            return error
        dedication = temple_over(profile)
        if dedication is None:
            return ActionResult(success=False, message="This building is not a temple.")
        try:
            revoke_temple(dedication, persona)
        except ConsecrationError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True, message=f"The temple of {dedication.being.name} is no longer dedicated."
        )


def _sheet_of(actor: ObjectDB):
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    try:
        return actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None


@dataclass
class PrayAction(Action):
    """Pray to a being in your own words (#3779).

    Inputs:
        being: whom the prayer is to.
        text: the words.
        ap: at a shrine or temple of the being, the action points to spend praying (#4349);
            favor is earned by the points, up to the weekly limit.
        on_behalf_of: a character here in dire straits to pray for. The roll and its cost are
            yours; the help lands on them.
    """

    key: str = "pray"
    name: str = "Pray"
    icon: str = "hands"
    category: str = "worship"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "being": Record(ACTIVE_BEING),
        "on_behalf_of": Target(PersonSeen(not_self=True), optional=True, label="person"),
        "ap": Number(minimum=1, optional=True),
        "text": Text(),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.worship.exceptions import PrayerError  # noqa: PLC0415
        from world.worship.prayer_services import pray  # noqa: PLC0415

        being = kwargs["being"]
        sheet = _sheet_of(actor)
        if sheet is None:
            return ActionResult(success=False, message="You have no character sheet to pray with.")
        prayed_for = kwargs.get("on_behalf_of")
        for_sheet = None if prayed_for is None else _sheet_of(prayed_for.character)
        try:
            outcome = pray(
                sheet,
                being,
                str(kwargs["text"]),
                on_behalf_of=for_sheet,
                ap=kwargs.get("ap") or 0,
            )
        except PrayerError as exc:
            return ActionResult(success=False, message=exc.user_message)
        parts = [f"You pray to {being.name}."]
        if outcome.ap_spent:
            earned = f"+{outcome.devotion_granted} favor with {being.name}"
            if outcome.owed_paid:
                earned += f", and {outcome.owed_paid} base favor paid what you owe"
            parts.append(f"You spend {outcome.ap_spent} AP in prayer: {earned}.")
        parts.extend(outcome.lines)
        intervention = outcome.intervention
        return ActionResult(
            success=True,
            message=" ".join(parts),
            data={
                "prayer_id": outcome.prayer.pk,
                "devotion_granted": outcome.devotion_granted,
                "ap_spent": outcome.ap_spent,
                "owed_paid": outcome.owed_paid,
                "at_holy_site": outcome.at_holy_site,
                "dire_straits": outcome.dire_straits.kind,
                "answered": outcome.answered,
                "intervention_status": intervention.status if intervention else "",
                "intervention_outcome": (
                    intervention.outcome.name
                    if intervention is not None and intervention.outcome is not None
                    else ""
                ),
                "favor_spent": intervention.cost.favor_spent if intervention else 0,
                "favor_owed": intervention.cost.favor_owed if intervention else 0,
                "wait_hours": intervention.cost.wait_hours if intervention else 0,
            },
        )


_NO_BEING_PROMPT = "There is no such being answer prompt."


def _optional_row(model, kwargs: dict[str, Any], key: str):
    """The row for ``kwargs[key]`` (an instance or a pk), None when absent, or an error."""
    value = kwargs.get(key)
    if value is None or value == "":
        return None, None
    if isinstance(value, model):
        return value, None
    row = model.objects.filter(pk=value).first()
    if row is None:
        return None, ActionResult(success=False, message=f"No {key} with id {value}.")
    return row, None


@dataclass
class SendVisionAction(Action):
    """A GM sends a character a vision from a being (#3779). Staff only.

    Inputs: ``recipient`` (the character, by the real name a GM tool finds), ``being``,
    ``body``, ``reveal`` (tell the recipient which being sent it) and ``prayer`` (the prayer
    this answers). A Codex ``clue`` or an ``episode`` is attached by the web dialog.
    """

    key: str = "vision_send"
    name: str = "Send Vision"
    icon: str = "eye"
    category: str = "worship"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "recipient": Target(RealPerson(GMLevel.SENIOR)),
        "being": Record(ACTIVE_BEING),
        "prayer": Number(minimum=1, optional=True),
        "reveal": Flag(),
        "body": Text(),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from evennia.accounts.models import AccountDB  # noqa: PLC0415

        from world.clues.models import Clue  # noqa: PLC0415
        from world.stories.models import Episode  # noqa: PLC0415
        from world.worship.exceptions import VisionError  # noqa: PLC0415
        from world.worship.models import Prayer  # noqa: PLC0415
        from world.worship.prayer_services import send_vision  # noqa: PLC0415

        account = acting_account(actor, kwargs)
        if not isinstance(account, AccountDB) or not account.is_staff:
            return ActionResult(success=False, message="Only staff send visions.")
        recipient = kwargs["recipient"].character.sheet_data
        being = kwargs["being"]
        prayer, error = _optional_row(Prayer, kwargs, "prayer")
        if error is not None:
            return error
        clue, error = _optional_row(Clue, kwargs, "clue")
        if error is not None:
            return error
        episode, error = _optional_row(Episode, kwargs, "episode")
        if error is not None:
            return error
        try:
            vision = send_vision(
                recipient=recipient,
                being=being,
                body=str(kwargs["body"]),
                sent_by=account,
                reveal_source=bool(kwargs.get("reveal")),
                prayer=prayer,
                clue=clue,
                episode=episode,
            )
        except VisionError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"A vision from {being.name} reaches {recipient.character.key}.",
            data={"vision_id": vision.pk},
        )


def _broadcast_rite_line(sheet, rite, actor: ObjectDB) -> None:
    """The room line every performed rite gets (#4333): "<name> performs <rite>."
    It says nothing of the roll, the reward or a pledge the rite closes."""
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415
    from world.worship.pledge_services import broadcast_room_line  # noqa: PLC0415

    persona = active_persona_for_sheet(sheet)
    broadcast_room_line(persona, f"{persona.name} performs {rite.name}.", location=actor.location)


def _web_answer_keys(kwargs: dict[str, Any]) -> dict[str, Any]:
    """``kwargs`` with a typed ``answer=``, ``miracle=`` or ``clue=`` also under the key the web
    sends it (``answer_id``)."""
    read = dict(kwargs)
    for typed, sent in (("answer", "answer_id"), ("miracle", "miracle_id"), ("clue", "clue_id")):
        if read.get(sent) is None and read.get(typed) is not None:
            read[sent] = read[typed]
    return read


def _answer_options(prompt, account) -> ActionResult:
    """What the steward can send for a prompt: the being's answers at or below the tier,
    whether their own text is allowed, and the clues they may attach (#4333 slice 4)."""
    from world.gm.constants import GMPromptKind  # noqa: PLC0415
    from world.worship.steward_services import (  # noqa: PLC0415
        answer_options,
        answer_window_ends,
        catalogue_clues,
        may_write_free_text,
        prompt_summary,
    )

    if prompt.kind != GMPromptKind.BEING_ANSWER:
        return ActionResult(success=False, message=_NO_BEING_PROMPT)
    if prompt.rite_performance_id is not None:
        return ActionResult(success=True, message=_live_answer_options(prompt, account))
    if prompt.pledge is None:
        return ActionResult(success=False, message=_NO_BEING_PROMPT)
    details = prompt.pledge
    lines = [prompt_summary(prompt), f"  Pledge: {details.pledge.name}."]
    if details.prayer is not None:
        lines.append(f"  Prayer: {details.prayer.text}")
    for answer in answer_options(details):
        first = (answer.answer_text or answer.delay_text).strip().splitlines()[0][:80]
        lines.append(f"  answer={answer.pk} ({answer.outcome_tier.name}) {first}")
    if may_write_free_text(details):
        clues = catalogue_clues(details.pledge.being)
        clue_text = ", ".join(f"clue={c.pk} {c.name}" for c in clues) or "none linked"
        lines.append(f"  text=<your words> is allowed. Clues you may attach: {clue_text}.")
    else:
        lines.append("  Your own text is allowed on Success and Critical Success only.")
    ends = answer_window_ends(prompt)
    lines.append(
        f"  Dismissed or unanswered by {ends:%Y-%m-%d %H:%M}, an authored answer is drawn."
    )
    return ActionResult(success=True, message="\n".join(lines))


def _live_answer_options(prompt, account) -> str:
    """What a scene GM can send for a rite performed in their scene (#4333 slice 5)."""
    from world.worship.live_services import live_panel  # noqa: PLC0415
    from world.worship.steward_services import prompt_summary  # noqa: PLC0415

    panel = live_panel(prompt, account=account)
    lines = [prompt_summary(prompt)]
    if panel.limit_reason:
        lines.append(f"  {panel.limit_reason} Nothing more can be sent this week.")
    for option in panel.answers:
        answer = option.answer
        first = (answer.answer_text or answer.delay_text).strip().splitlines()[0][:80]
        lines.append(
            f"  answer={answer.pk} ({answer.outcome_tier.name}, sent {option.used_count} times)"
            f" {first}"
        )
    for miracle_option in panel.miracles:
        miracle = miracle_option.miracle
        state = miracle_option.reason or "may be performed"
        lines.append(f"  miracle={miracle.pk} {miracle.name}: {state}")
    if panel.may_adapt:
        lines.append("  Add text=<words> to answer=<id> to edit the answer's main text.")
    lines.append("  gm prompt dismiss sends nothing.")
    return "\n".join(lines)


def _answer_live_rite(prompt, account, answer, kwargs: dict[str, Any]) -> ActionResult:
    """The scene GM answers a rite live: one answer, or one miracle (#4333 slice 5)."""
    from world.worship.exceptions import StewardAnswerError  # noqa: PLC0415
    from world.worship.live_services import send_live_answer  # noqa: PLC0415
    from world.worship.models import Miracle  # noqa: PLC0415

    miracle, error = _optional_row(Miracle, {"miracle": kwargs.get("miracle_id")}, "miracle")
    if error is not None:
        return error
    try:
        sent = send_live_answer(
            prompt,
            resolver=account,
            answer=answer,
            miracle=miracle,
            text=str(kwargs.get("text") or ""),
        )
    except StewardAnswerError as exc:
        return ActionResult(success=False, message=exc.user_message)
    if sent.vision is not None:
        _broadcast_live_onlooker_line(sent)
        message = f"Sent as a vision from {sent.being.name}."
    else:
        message = f"{sent.being.name} worked a miracle: {sent.miracle.name}."
    return ActionResult(
        success=True,
        message=message,
        data={
            "prompt_id": prompt.pk,
            "vision_id": sent.vision.pk if sent.vision is not None else None,
            "miracle_performance_id": sent.performance.pk if sent.performance else None,
            "held": False,
        },
    )


def _broadcast_live_onlooker_line(sent) -> None:
    """A live answer's ``onlooker_line``: the one room line others see of it, in the
    room the rite was performed in. Staff-authored, so a secret faith carries no
    player text."""
    line = sent.answer.onlooker_line.strip() if sent.answer is not None else ""
    character = sent.sheet.character
    if not line or character.location is None:
        return
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415
    from world.worship.pledge_services import broadcast_room_line  # noqa: PLC0415

    broadcast_room_line(active_persona_for_sheet(sent.sheet), line, location=character.location)


def _broadcast_onlooker_line(sheet, delivery, actor: ObjectDB) -> None:
    """An answer's ``onlooker_line`` (#4333 slice 3): the one room line others see
    of an answer, after the rite line, when the vision was delivered at the rite.
    It is staff-authored, so a secret faith's close still carries no player text;
    a held answer sends no room line when the pool later pays for it."""
    if delivery is None or delivery.vision is None or delivery.answer is None:
        return
    line = delivery.answer.onlooker_line.strip()
    if not line:
        return
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415
    from world.worship.pledge_services import broadcast_room_line  # noqa: PLC0415

    broadcast_room_line(active_persona_for_sheet(sheet), line, location=actor.location)


@dataclass
class TakePledgeAction(Action):
    """Pledge yourself to a being (#4333 slice 2).

    Inputs: ``pledge`` (one the ``being`` offers; the web sends its number alone) and
    ``prayer`` (optional words to the being, logged as a Prayer).
    """

    key: str = "pledge_take"
    name: str = "Pledge Yourself"
    icon: str = "hand-heart"
    category: str = "worship"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "being": Record(ACTIVE_BEING, optional=True),
        "pledge": Record(OfferedPledge()),
        "prayer": Text(optional=True),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.worship.exceptions import PledgeError  # noqa: PLC0415
        from world.worship.pledge_services import (  # noqa: PLC0415
            earning_rate_breakdown,
            take_pledge,
        )

        pledge = kwargs["pledge"]
        sheet = _sheet_of(actor)
        if sheet is None:
            return ActionResult(success=False, message="You have no character sheet.")
        try:
            details = take_pledge(sheet, pledge, prayer_text=str(kwargs.get("prayer") or ""))
        except PledgeError as exc:
            return ActionResult(success=False, message=exc.user_message)
        rate = earning_rate_breakdown(sheet, pledge.being)
        weeks = "game week" if pledge.span_weeks == 1 else "game weeks"
        rate_parts = f"{rate.base}%"
        if rate.chosen_bonus:
            rate_parts += f" + {rate.chosen_bonus}% Chosen"
        if rate.modifiers:
            rate_parts += f" + {rate.modifiers}% favor earning modifiers"
        if rate.worn_bonus:
            rate_parts += f" + {rate.worn_bonus}% what you wear"
        message = (
            f"You pledge yourself to {pledge.being.name}: {pledge.name}. "
            f"Favor target {pledge.favor_target} within {pledge.span_weeks} {weeks}. "
            f"Your earning rate with {pledge.being.name}: {rate.total}% ({rate_parts})."
        )
        return ActionResult(
            success=True,
            message=message,
            data={"pledge_details_id": details.pk, "project_id": details.project_id},
        )


@dataclass
class ClosePledgeAction(Action):
    """Close your open pledge with its closing rite (#4333 slice 2, design 3).

    Needs the favor target reached. Performed in the live scene where you stand;
    one is started if none runs. No shrine is required. ``accept`` accepts the pledge's pact
    offer, signed if the rite resolves it at Success or better (#4341). ``items`` are given up
    during the rite: their meaning eases its roll (#4530).
    """

    key: str = "pledge_close"
    name: str = "Close Pledge"
    icon: str = "flame"
    category: str = "worship"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "items": Target(
            Carried(), optional=True, many=True, kwarg_for_web="item_ids", needs=(IsItem(),)
        ),
        "accept": Flag(),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.worship.exceptions import PledgeError, WorshipRiteError  # noqa: PLC0415
        from world.worship.pledge_services import (  # noqa: PLC0415
            close_pledge,
            open_pledge_for,
        )

        sheet = _sheet_of(actor)
        if sheet is None:
            return ActionResult(success=False, message="You have no character sheet.")
        details = open_pledge_for(sheet)
        if details is None:
            return ActionResult(success=False, message="You hold no open pledge.")
        project = details.project
        if project.current_progress < (project.threshold_target or 0):
            return ActionResult(
                success=False, message="Your pledge has not reached its favor target yet."
            )
        scene, error = _scene_to_close_in(actor, sheet)
        if error is not None:
            return error
        try:
            outcome = close_pledge(
                sheet,
                scene=scene,
                offered_items=kwargs.get("items") or [],
                accept_pact=bool(kwargs.get("accept")),
            )
        except (PledgeError, WorshipRiteError) as exc:
            return ActionResult(success=False, message=exc.user_message)
        _broadcast_rite_line(sheet, outcome.rite, actor)
        _broadcast_onlooker_line(sheet, outcome.delivery, actor)
        being = details.pledge.being.name
        awaiting = outcome.delivery is not None and outcome.delivery.awaiting_steward
        message = _closing_message(outcome, being, awaiting=awaiting)
        return ActionResult(
            success=True,
            message=message,
            data={
                "outcome": outcome.outcome_name,
                "resolved": outcome.resolved,
                "award": outcome.award,
                "awaiting_steward": awaiting,
                "pact_signed": outcome.pact is not None,
            },
        )


def _closing_award_words(outcome: ClosingOutcome, being: str) -> str:
    """The closing award's calculation; what paid owed favor first is said, never a bare +0."""
    owed = outcome.award_owed_paid
    if not owed:
        return (
            f"{outcome.award_base} base, at {outcome.earning_rate_percent}% = "
            f"+{outcome.award} favor with {being}."
        )
    paid = f"{outcome.award_base + owed} base, {owed} paid what you owe"
    if not outcome.award_base:
        return f"{paid}."
    return (
        f"{paid}, {outcome.award_base} left, at {outcome.earning_rate_percent}% = "
        f"+{outcome.award} favor with {being}."
    )


def _closing_message(outcome: ClosingOutcome, being: str, *, awaiting: bool) -> str:
    """The closer's line: the rite's tier, the award, and the pact accepted or refused."""
    if not outcome.resolved:
        message = (
            f"You close your pledge with {outcome.rite.name}: {outcome.outcome_name}. "
            f"{being} has not accepted it yet. You may try once more within the time "
            "limit."
        )
    else:
        message = (
            f"You close your pledge with {outcome.rite.name}: {outcome.outcome_name}. "
            f"Closing award for {outcome.outcome_name}: {_closing_award_words(outcome, being)}"
            if outcome.award or outcome.award_owed_paid
            else f"You close your pledge with {outcome.rite.name}: {outcome.outcome_name}."
        )
    if awaiting:
        # A stewarded being's table GM answers it (slice 4); the vision comes later.
        message += f" {being}'s answer will come later."
    if outcome.pact is not None:
        message += f" {being} is now your patron. Your pact begins."
    elif outcome.pact_refusal:
        message += f" {outcome.pact_refusal}"
    return message


#: Spellings of a true boolean flag in an action's kwargs (web dispatch sends JSON
#: true; a telnet or form caller may send the string).


def _scene_to_close_in(actor: ObjectDB, sheet):
    """(scene, error): the room's live scene with the actor in it, starting or
    joining one through ``StartSceneAction`` when needed."""
    from actions.definitions.scenes import StartSceneAction  # noqa: PLC0415
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
    from world.worship.rite_services import scene_participant  # noqa: PLC0415

    scene = get_active_scene(actor.location)
    if scene is None or not scene_participant(scene, sheet):
        started = StartSceneAction().run(actor=actor)
        if not started.success:
            return None, started
        scene = get_active_scene(actor.location)
    if scene is None:
        return None, ActionResult(success=False, message="A pledge is closed in a live scene.")
    return scene, None


@dataclass
class SacrificeAction(Action):
    """Sacrifice items you carry at a being's shrine or temple (#4333 slice 2).

    Inputs: ``items`` (what you carry), ``being`` (optional, when the place is holy to two
    beings) and ``line`` (optional, your own line, heard in the room after the system line,
    #4530).
    """

    key: str = "sacrifice"
    name: str = "Sacrifice"
    icon: str = "flame"
    category: str = "worship"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "items": Target(Carried(), many=True, kwarg_for_web="item_ids", needs=(IsItem(),)),
        "being": Record(ACTIVE_BEING, optional=True),
        "line": Text(optional=True),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.ceremonies.services import sacrifice_items  # noqa: PLC0415
        from world.worship.exceptions import PledgeError  # noqa: PLC0415

        sheet = _sheet_of(actor)
        if sheet is None:
            return ActionResult(success=False, message="You have no character sheet.")
        try:
            outcome = sacrifice_items(
                sheet,
                kwargs["items"],
                being=kwargs.get("being"),
                player_line=str(kwargs.get("line") or ""),
            )
        except PledgeError as exc:
            return ActionResult(success=False, message=exc.user_message)
        where = (
            f"at {outcome.being.name}'s {outcome.site}"
            if outcome.site
            else f"to {outcome.being.name}"
        )
        lines = [
            f"You sacrifice {item.name} {where}. {item.calculation}." for item in outcome.items
        ]
        return ActionResult(
            success=True,
            message="\n".join(lines),
            data={"credited": sum(item.credited for item in outcome.items)},
        )


def _offered_items(actor: ObjectDB, kwargs: dict[str, Any]):
    """(items, error): the items given up during a rite (#4530), none when none are named."""
    if not (kwargs.get("item_ids") or kwargs.get("item_names")):
        return [], None
    return _carried_items(actor, kwargs)


def _gift_sentences(outcome) -> list[str]:
    """What the items given up during a rite did, for the action's message."""
    if not outcome.items_given:
        return []
    given = ", ".join(outcome.items_given)
    if outcome.items_ease:
        return [f"You gave up {given}; it eased the rite by {outcome.items_ease}."]
    if outcome.items_uncounted:
        return [
            f"You gave up {given}; it did not count, as you have already given up as many "
            "as the rite or the week allows."
        ]
    return [f"You gave up {given}; it meant nothing to the rite."]


def _carried_items(actor: ObjectDB, kwargs: dict[str, Any]):
    """(items, error): ``item_ids`` the actor carries, or ``item_names`` found in
    their inventory."""
    from world.items.models import ItemInstance  # noqa: PLC0415

    ids = kwargs.get("item_ids") or []
    names: list[str] = kwargs.get("item_names") or []
    if ids:
        try:
            pks = [int(pk) for pk in ids]
        except (TypeError, ValueError):
            return None, ActionResult(success=False, message="Choose items to sacrifice.")
        items = list(
            ItemInstance.objects.filter(pk__in=pks, game_object__db_location=actor).select_related(
                "template", "game_object"
            )
        )
        if len(items) != len(set(pks)):
            return None, ActionResult(success=False, message="You are not carrying all of those.")
        return items, None
    if not names:
        return None, ActionResult(success=False, message="Sacrifice what?")
    items = []
    for name in names:
        found = actor.search(name, location=actor, quiet=True)
        obj = found[0] if found else None
        instance = ItemInstance.objects.filter(game_object=obj).first() if obj else None
        if instance is None:
            return None, ActionResult(success=False, message=f"You carry no '{name}'.")
        items.append(instance)
    return items, None


@dataclass
class AnswerBeingPromptAction(Action):
    """A stewarded being's table GM answers a closed pledge (#4333 slice 4).

    Account-authorized like the other GM prompt actions: ``actor`` may be None
    (the web dispatches with the request's account). Only the GM the prompt is
    addressed to, or staff, may answer.

    kwargs:
        account: the answering GM's account.
        prompt_id: the ``BEING_ANSWER`` prompt.
        answer_id: one of the being's authored answers at or below the tier; or
        text: the GM's own words (Success and Critical Success only), with
        clue_id: optional, one of the clues the being's answers already link.

    A prompt raised by a rite in a GM-run scene (#4333 slice 5) is answered live
    instead: ``answer_id`` (with ``text`` to edit its main text, for a GM level that
    may adapt answers) or ``miracle_id``.
    """

    key: str = "gm_being_answer"
    name: str = "Answer for a being"
    icon: str = "sparkles"
    category: str = "worship"
    target_type: TargetType = TargetType.SELF

    # Typed, the answer, the miracle and the clue are numbers (``answer=3``); the web sends them
    # as ``answer_id``, ``miracle_id`` and ``clue_id``. A line that sends none of them and no
    # words lists what the steward can send.
    inputs: ClassVar[dict[str, InputKind]] = {
        "prompt": sent_as("prompt_id", Number(minimum=1)),
        "answer": Number(minimum=1, optional=True),
        "miracle": Number(minimum=1, optional=True),
        "clue": Number(minimum=1, optional=True),
        "text": Text(optional=True),
    }

    def execute(
        self, actor: ObjectDB | None, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from core_management.permissions import is_staff_observer  # noqa: PLC0415
        from world.clues.models import Clue  # noqa: PLC0415
        from world.gm.models import GMPrompt  # noqa: PLC0415
        from world.worship.exceptions import StewardAnswerError  # noqa: PLC0415
        from world.worship.models import Answer  # noqa: PLC0415
        from world.worship.steward_services import send_steward_answer  # noqa: PLC0415

        account = acting_account(actor, kwargs)
        if account is None and actor is not None:
            from commands.utils.gm_resolution import resolve_account_or_none  # noqa: PLC0415

            account = resolve_account_or_none(actor)
        prompt = GMPrompt.objects.filter(pk=kwargs.get("prompt_id")).first()
        not_yours = "That prompt is not addressed to you."
        if prompt is None or account is None:
            return ActionResult(success=False, message=not_yours)
        if not is_staff_observer(account) and prompt.addressed_to_id != account.pk:
            return ActionResult(success=False, message=not_yours)
        kwargs = _web_answer_keys(kwargs)
        if not any(kwargs.get(key) for key in ("answer_id", "miracle_id", "clue_id", "text")):
            return _answer_options(prompt, account)
        answer, error = _optional_row(Answer, {"answer": kwargs.get("answer_id")}, "answer")
        if error is not None:
            return error
        if prompt.rite_performance_id is not None:
            return _answer_live_rite(prompt, account, answer, kwargs)
        clue, error = _optional_row(Clue, {"clue": kwargs.get("clue_id")}, "clue")
        if error is not None:
            return error
        try:
            delivery = send_steward_answer(
                prompt,
                resolver=account,
                answer=answer,
                text=str(kwargs.get("text") or ""),
                clue=clue,
            )
        except StewardAnswerError as exc:
            return ActionResult(success=False, message=exc.user_message)
        being = prompt.pledge.pledge.being.name
        if delivery.held:
            message = f"Sent. {being}'s worship pool is short; the vision goes out once it can pay."
        else:
            message = f"Sent as a vision from {being}."
        return ActionResult(
            success=True,
            message=message,
            data={
                "prompt_id": prompt.pk,
                "vision_id": delivery.vision.pk if delivery.vision is not None else None,
                "held": delivery.held,
            },
        )
