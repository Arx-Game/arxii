"""Keepsake actions (#4530): mark an item you hold as standing for something, and let go.

Thin: the rules live in ``world.items.services.keepsakes``. The web item panel dispatches
these with ids; the telnet ``keepsake`` command dispatches them with names.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, ClassVar

from django.utils import timezone
from evennia.objects.models import ObjectDB

from actions.base import Action, ActionResult
from actions.errors import TARGET_MISSING_MESSAGE
from actions.inputs.kinds import Choice, Flag, InputKind, Record, Target, Text
from actions.inputs.requirements import IsItem
from actions.inputs.shapes import Carried, Shape, item_of
from actions.kwarg_parsing import id_kwarg
from actions.types import ActionContext, TargetType
from world.items.constants import KeepsakeSubject
from world.items.services.keepsakes import KeepsakeSubjectRef


def _sheet_of(actor: ObjectDB):
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    try:
        return actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None


@dataclass(frozen=True)
class KeepsakeSubjectOf(Shape):
    """What the keepsake stands for, read against the kind the player chose: a tie by the face
    it is about, a deed by its title, a being, an organization or a person by name, a place as
    written. The value is a ``KeepsakeSubjectRef``. The web sends the row's number as
    ``subject_id``; it carries no kind of its own, so the action gives it the chosen one."""

    @property
    def reads(self) -> tuple[str, ...]:
        return ("kind",)

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, KeepsakeSubjectRef) and value.kind in ("", str(bound.get("kind")))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.items.exceptions import KeepsakeRefused  # noqa: PLC0415
        from world.items.services.keepsakes import find_subject_by_name  # noqa: PLC0415

        sheet = _sheet_of(actor)
        kind = str(bound.get("kind") or "")
        if sheet is None or not kind:
            return []
        try:
            return [find_subject_by_name(sheet, kind, text)]
        except KeepsakeRefused:
            return []

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        subject_id = id_kwarg(raw_id)
        return None if subject_id is None else KeepsakeSubjectRef(kind="", pk=subject_id)


@dataclass
class ListKeepsakesAction(Action):
    """List the character's keepsakes: what each stands for, whether it counts yet, and the
    slots in use. Never what the words are worth: nothing scores them. A listing."""

    key: str = "keepsake_list"
    name: str = "Your keepsakes"
    icon: str = "heart"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.items.services.keepsakes import (  # noqa: PLC0415
            keepsake_status,
            live_keepsakes,
        )

        sheet = _sheet_of(actor)
        if sheet is None:
            return ActionResult(success=False, message="You have no character sheet.")
        status = keepsake_status(sheet)
        rows = list(live_keepsakes(sheet))
        if not rows:
            return ActionResult(
                success=True,
                message=(
                    f"You keep no keepsakes ({status.used} of {status.limit} kept). "
                    "'keepsake <item> kind=<kind> subject=<subject> text=<your words>' "
                    "keeps one."
                ),
            )
        lines = [f"|wKeepsakes|n ({status.used} of {status.limit} kept)"]
        for row in rows:
            waited = (timezone.now() - row.created_at).days
            counts = (
                "counts now"
                if waited >= status.wait_days
                else f"counts in {status.wait_days - waited} days"
            )
            shown = ", shown on examine" if row.shown_on_examine else ""
            lines.append(f"  {row.item_instance}: stands for {row.subject_name} ({counts}{shown})")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class DeclareKeepsakeAction(Action):
    """Keep an item you hold as a keepsake: it stands for a tie, one of your deeds, a being,
    an organization, a person or a place, in your own words (#4530).

    inputs:
        item: the item (``item_id`` on the web).
        kind: one of ``KeepsakeSubject``.
        subject: the tie, deed, being, organization or person it stands for (``subject_id`` on
            the web); for a place, its name (``subject_label`` on the web).
        text: your words, one to three sentences. Never scored.
        show: whether examine shows them.
        treasured: also mark the item treasured for consent.
    """

    key: str = "keepsake_declare"
    name: str = "Keep as a keepsake"
    icon: str = "heart"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "item": Target(Carried(), needs=(IsItem(),)),
        # ``subject_kind`` and ``shown_on_examine`` are the keys a tab opened before the move
        # to the shared syntax still sends.
        "kind": Choice(KeepsakeSubject, text_keys=("subject_kind",)),
        "subject": Record(KeepsakeSubjectOf(), optional=True),
        "text": Text(),
        "show": Flag(text_keys=("shown_on_examine",)),
        "treasured": Flag(),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.items.exceptions import KeepsakeRefused  # noqa: PLC0415
        from world.items.services.keepsakes import (  # noqa: PLC0415
            MSG_NO_SUCH_SUBJECT,
            declare_keepsake,
        )

        sheet = _sheet_of(actor)
        if sheet is None:
            return ActionResult(success=False, message="You have no character sheet.")
        item = item_of(kwargs["item"])
        kind = str(kwargs["kind"])
        subject = kwargs.get("subject")
        if subject is None:
            label = str(kwargs.get("subject_label") or "").strip()
            if kind != KeepsakeSubject.PLACE or not label:
                return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
            subject = KeepsakeSubjectRef(kind=kind, label=label)
        try:
            keepsake = declare_keepsake(
                sheet,
                item,
                subject=replace(subject, kind=kind),
                text=kwargs["text"],
                shown_on_examine=kwargs["show"],
                treasured=kwargs["treasured"],
            )
        except KeepsakeRefused as exc:
            return ActionResult(success=False, message=exc.user_message)
        except ValueError:
            return ActionResult(success=False, message=MSG_NO_SUCH_SUBJECT)
        return ActionResult(
            success=True,
            message=f"You keep {item} as a keepsake of {keepsake.subject_name}.",
            data={"keepsake_id": keepsake.pk},
        )


@dataclass
class ReleaseKeepsakeAction(Action):
    """Stop keeping an item as a keepsake. Frees the slot; keeping it again later starts the
    wait over (#4530). Input: the ``item`` (``item_id`` on the web)."""

    key: str = "keepsake_release"
    name: str = "Release keepsake"
    icon: str = "heart-off"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "item": Target(Carried(), needs=(IsItem(),)),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.items.exceptions import KeepsakeRefused  # noqa: PLC0415
        from world.items.services.keepsakes import release_keepsake  # noqa: PLC0415

        sheet = _sheet_of(actor)
        if sheet is None:
            return ActionResult(success=False, message="You have no character sheet.")
        item = item_of(kwargs["item"])
        try:
            release_keepsake(sheet, item)
        except KeepsakeRefused as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message=f"You no longer keep {item} as a keepsake.")
