"""IC missive REGISTRY actions (#3289): send, reply, read, accept, refuse and the listing.

Thin wrappers over ``world.messengers.services``; the rules (methods, blocks, custody of
coin and items) live there and every refusal is a ``MissiveError`` whose ``user_message``
is shown as-is. Each action declares its inputs, so a recipient, a missive, a face, a way of
sending and an item are found and refused by the shared shapes, the same way for the typed
line and the web. A missive the actor may not see is never told apart from one that is not
there.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.definitions.row_inputs import RowByNumber
from actions.inputs.kinds import InputKind, Number, Record, Target, Text, Tool, sent_as
from actions.inputs.shapes import Carried, FaceScope, KnownFace, NamedRow, item_of
from actions.types import ActionResult, PersonInput, TargetType
from world.currency.constants import parse_coppers
from world.messengers.models import Missive, TransmissionMethod
from world.scenes.models import Persona

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.character_sheets.models import CharacterSheet
    from world.items.models import ItemInstance

NO_CHARACTER = "No active character."
ACCEPTED = "You accept what came with the missive."
REFUSED = "You refuse it; the messenger takes it back."
NO_FACE = "You have no face to send under."
UNDATED = "undated"
_PREVIEW_LENGTH = 40


class _Refusal(Exception):
    """A failure inside this module, carried up to one ``ActionResult``."""

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


def _sheet_of(actor: ObjectDB) -> CharacterSheet:
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    try:
        sheet = actor.sheet_data
    except (AttributeError, ObjectDoesNotExist) as exc:
        raise _Refusal(NO_CHARACTER) from exc
    if sheet is None:
        raise _Refusal(NO_CHARACTER)
    return sheet


def _visible_missives(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    """The missives the actor may see: the one rule, whatever the reason one is not there."""
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.messengers.services import visible_missives_for  # noqa: PLC0415

    try:
        sheet = actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return Missive.objects.none()
    return visible_missives_for(sheet) if sheet is not None else Missive.objects.none()


def _own_faces(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    """The actor's own non-system faces: the ones a letter may go out under."""
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    try:
        sheet = actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return Persona.objects.none()
    if sheet is None:
        return Persona.objects.none()
    return Persona.objects.filter(character_sheet=sheet, is_system=False).order_by("pk")


# A missive the actor may see, told apart by the number the listing shows.
MISSIVE = RowByNumber(Missive, _visible_missives)
# One of the actor's own faces a letter may go out under, by name or number.
SENDING_FACE = NamedRow(Persona, _own_faces)
# A way a letter travels, by name or number; the service checks the actor may use it.
TRANSMISSION = NamedRow(TransmissionMethod, lambda _actor: TransmissionMethod.objects.all())


def _items(kwargs: dict[str, Any]) -> list[ItemInstance]:
    """The items bound to ``items``, each as the row it is, once. Whether the actor still holds
    each one is the service's check."""
    items: list[ItemInstance] = []
    for each in kwargs.get("items") or []:
        item = item_of(each)
        if item is not None and item not in items:
            items.append(item)
    return items


def _send(
    actor: ObjectDB,
    *,
    sender: Persona,
    recipient: Persona,
    kwargs: dict[str, Any],
    in_reply_to: Missive | None = None,
) -> ActionResult:
    from world.messengers.display import shown_name  # noqa: PLC0415
    from world.messengers.services import send_missive  # noqa: PLC0415

    missive = send_missive(
        sender_persona=sender,
        recipient_persona=recipient,
        body=str(kwargs.get("body") or ""),
        method=kwargs.get("method"),
        coin_amount=int(kwargs.get("coin_amount") or 0),
        items=_items(kwargs),
        in_reply_to=in_reply_to,
    )
    actor.carried_items.invalidate()
    # A fresh letter names the recipient as the writer typed it; a reply names the face it
    # answers through the writer's eyes, so a mask stays a mask.
    if in_reply_to is None:
        recipient_label = recipient.name
    else:
        recipient_label = shown_name(recipient, sender.character_sheet)
    # Identical whether or not a block suppresses it (write-then-suppress).
    return ActionResult(
        success=True,
        message=f"Your missive to {recipient_label} is on its way.",
        data={"missive_id": missive.pk},
    )


def _guarded(run: Any) -> ActionResult:
    """Run ``run()`` and turn a refusal into a failed ``ActionResult``."""
    from world.messengers.exceptions import MissiveError  # noqa: PLC0415

    try:
        return run()
    except _Refusal as exc:
        return ActionResult(success=False, message=exc.message)
    except MissiveError as exc:
        return ActionResult(success=False, message=exc.user_message)
    except Persona.DoesNotExist:
        # active_persona_for_sheet on a sheet whose PRIMARY persona is missing.
        return ActionResult(success=False, message=NO_FACE)


def render_missive(missive: Missive, sheet: CharacterSheet) -> str:
    """The letter as ``sheet``'s character reads it: header, body, and what came with it."""
    from world.currency.constants import format_coppers  # noqa: PLC0415
    from world.game_clock.services import format_ic_date  # noqa: PLC0415
    from world.messengers.display import missive_correspondents  # noqa: PLC0415
    from world.messengers.models import MissiveAttachment  # noqa: PLC0415

    when = format_ic_date(missive.ic_sent_at) if missive.ic_sent_at is not None else UNDATED
    from_name, to_name = missive_correspondents(sheet, missive)
    lines = [
        f"From {from_name} to {to_name}, {when}",
        "",
        missive.body,
    ]
    attachments = list(
        MissiveAttachment.objects.filter(missive=missive)
        .select_related("item__template")
        .order_by("pk")
    )
    if attachments:
        lines.append("")
        lines.append("With it:")
        for attachment in attachments:
            what = (
                format_coppers(attachment.coin_amount)
                if attachment.coin_amount
                else attachment.item.display_name
            )
            lines.append(f"  {what} ({attachment.get_resolution_display()})")
    return "\n".join(lines)


def _letter_inputs(**extra: InputKind) -> dict[str, InputKind]:
    """What a letter carries beyond who it is for: its words, coin, items and way of sending."""
    return {
        **extra,
        "body": Text(optional=True),
        "coin": sent_as("coin_amount", Number(minimum=0, reader=parse_coppers, optional=True)),
        "items": Tool(Carried(), many=True, optional=True, kwarg_for_web="item_ids"),
        "method": Record(TRANSMISSION, optional=True),
        "sender": Record(SENDING_FACE, optional=True, kwarg_for_web="sender_persona_id"),
    }


@dataclass
class SendMissiveAction(Action):
    """Write a missive to another persona (#3289).

    Inputs: ``recipient`` (any primary or established face that is not a system one; the web
    sends ``recipient_persona_id``), ``body``, and optional ``coin_amount`` (in coppers; typed
    ``coin=5s``), ``items`` (typed ``item=<a>, <b>``; the web sends ``item_ids``), ``method``
    (default: the first open to the actor) and ``sender`` (one of the actor's own faces;
    default the active one).
    """

    key: str = "send_missive"
    name: str = "Send a missive"
    icon: str = "mail"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = _letter_inputs(
        recipient=Target(KnownFace(FaceScope.LISTED))
    )

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        def run() -> ActionResult:
            from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

            sheet = _sheet_of(actor)
            sender = kwargs.get("sender") or active_persona_for_sheet(sheet)
            recipient = kwargs["recipient"]
            if isinstance(recipient, PersonInput):
                recipient = recipient.persona
            return _send(actor, sender=sender, recipient=recipient, kwargs=kwargs)

        return _guarded(run)


@dataclass
class ReplyMissiveAction(Action):
    """Answer a missive (#3289).

    Inputs: ``missive`` (the one answered), ``body``, and the optional ones of
    ``send_missive``. A ``sender`` defaults to the face the original was written to when the
    actor received it, or the face it went out under when the actor sent it.

    The reply goes to the original's sender when the actor received it, and to the
    original's recipient when the actor sent it.
    """

    key: str = "reply_missive"
    name: str = "Reply to a missive"
    icon: str = "reply"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = _letter_inputs(missive=Record(MISSIVE))

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        def run() -> ActionResult:
            from world.messengers.services import reply_sender_for, sent_by  # noqa: PLC0415

            sheet = _sheet_of(actor)
            original = kwargs["missive"]
            if sent_by(sheet, original):
                recipient = original.recipient_persona
                default_sender = original.sender_persona
            else:
                recipient = original.sender_persona
                default_sender = reply_sender_for(original)
            sender = kwargs.get("sender") or default_sender
            return _send(
                actor,
                sender=sender,
                recipient=recipient,
                kwargs=kwargs,
                in_reply_to=original,
            )

        return _guarded(run)


@dataclass
class ReadMissiveAction(Action):
    """Read a missive; the first read by its recipient marks it read (#3289).

    Input: ``missive``.
    """

    key: str = "read_missive"
    name: str = "Read a missive"
    icon: str = "mail-open"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"missive": Record(MISSIVE)}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        def run() -> ActionResult:
            from world.messengers.services import read_missive  # noqa: PLC0415

            sheet = _sheet_of(actor)
            missive = read_missive(sheet=sheet, missive=kwargs["missive"])
            return ActionResult(
                success=True,
                message=render_missive(missive, sheet),
                data={"missive_id": missive.pk},
            )

        return _guarded(run)


@dataclass
class AcceptMissiveAction(Action):
    """Take the coin and items that came with a missive (#3289).

    Input: ``missive``.
    """

    key: str = "accept_missive"
    name: str = "Accept what came with a missive"
    icon: str = "check"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"missive": Record(MISSIVE)}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        def run() -> ActionResult:
            from world.messengers.services import accept_missive  # noqa: PLC0415

            missive = kwargs["missive"]
            accept_missive(sheet=_sheet_of(actor), missive=missive)
            actor.carried_items.invalidate()
            return ActionResult(success=True, message=ACCEPTED, data={"missive_id": missive.pk})

        return _guarded(run)


@dataclass
class RefuseMissiveAction(Action):
    """Send the coin and items that came with a missive back to its sender (#3289).

    Input: ``missive``.
    """

    key: str = "refuse_missive"
    name: str = "Refuse what came with a missive"
    icon: str = "x"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"missive": Record(MISSIVE)}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        def run() -> ActionResult:
            from world.messengers.services import refuse_missive  # noqa: PLC0415

            missive = kwargs["missive"]
            refuse_missive(sheet=_sheet_of(actor), missive=missive)
            return ActionResult(success=True, message=REFUSED, data={"missive_id": missive.pk})

        return _guarded(run)


def _render_missives(sheet: CharacterSheet) -> str:
    """One line per visible missive, newest first: ``* #12 From Ada - Come at once...``."""
    from world.messengers.display import (  # noqa: PLC0415
        display_map_for,
        missive_correspondents,
    )
    from world.messengers.services import sent_by, visible_missives_for  # noqa: PLC0415

    missives = list(visible_missives_for(sheet).order_by("-sent_at", "-pk"))
    if not missives:
        return "You have no missives."
    names = display_map_for(sheet, missives)
    lines = ["|wMissives|n"]
    for missive in missives:
        from_name, to_name = missive_correspondents(sheet, missive, names)
        if sent_by(sheet, missive):
            who = f"To {to_name}"
            mark = " "
        else:
            who = f"From {from_name}"
            mark = "*" if missive.read_at is None else " "
        preview = " ".join(missive.body.split())[:_PREVIEW_LENGTH]
        lines.append(f"{mark} #{missive.pk} {who} - {preview}")
    return "\n".join(lines)


@dataclass
class ListMissivesAction(Action):
    """Your missives, newest first; a * marks one not yet read (#3289)."""

    key: str = "list_missives"
    name: str = "Your missives"
    icon: str = "mails"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        def run() -> ActionResult:
            return ActionResult(success=True, message=_render_missives(_sheet_of(actor)))

        return _guarded(run)
