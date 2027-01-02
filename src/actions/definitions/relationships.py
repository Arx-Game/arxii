"""Tie actions (#3957): declare, shift, end, reveal, AP, advance, summary.

Seven Actions converging on ``world.relationships.services`` — the one seam
telnet and the web share (``action.run()``). Plus ``RelationshipBumpAction``,
the ambient +/-1 nudge (#1699), unchanged apart from the service it calls.

A tie is between faces (#5403). A verb takes ``target_persona`` (the face the actor means,
held from the face the actor wears) or ``side`` (one of the actor's existing ties), or
``target_companion``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ValidationError

from actions.base import Action
from actions.definitions.relationship_inputs import OwnTie, TieSubject, TieWithFace
from actions.definitions.row_inputs import RowByNumber
from actions.inputs.kinds import Choice, InputKind, Number, Record, Target, Text
from actions.inputs.shapes import NamedRow
from actions.prerequisites import HasCharacterSheetPrerequisite, Prerequisite, resolve_actor_sheet
from actions.types import ActionResult, TargetType
from world.journals.models import JournalEntry
from world.relationships.constants import LabelAwareness
from world.relationships.models import RelationshipType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.relationships.exceptions import TieError


@dataclass
class BaseRelationshipAction(Action):
    """Shared base for tie-building verbs."""

    target_type: TargetType = TargetType.SINGLE

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def _sheet(self, actor: ObjectDB) -> Any:
        return resolve_actor_sheet(actor)

    def _relationship(
        self, sheet: Any, target_persona: Any, target_companion: Any = None, side: Any = None
    ) -> Any:
        """``side`` when the caller named one, else the side the actor's worn face holds."""
        from world.relationships.services import get_or_create_side  # noqa: PLC0415
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        if side is not None:
            return side
        return get_or_create_side(
            source=active_persona_for_sheet(sheet),
            target=target_persona,
            target_companion=target_companion,
        )

    def _target_name(
        self, actor: ObjectDB, face: Any, target_companion: Any = None, kept_name: str = ""
    ) -> str:
        """The tie's target as the actor knows them (#5403).

        The face the tie names, worded as the room words it while it is worn. A face not
        worn now is given by its own name, so no line ever says who it was.
        """
        from world.relationships.faces import presented_face  # noqa: PLC0415

        if target_companion is not None:
            return target_companion.name
        if face is None:
            return kept_name
        worn = presented_face(face.character_sheet)
        if worn is not None and worn.pk == face.pk:
            return face.character_sheet.character.get_display_name(actor)
        return face.name

    def _side_name(self, actor: ObjectDB, side: Any) -> str:
        return self._target_name(
            actor, side.target_persona, side.target_companion, side.target_name
        )

    def _self_target_error(self, sheet: Any, target_persona: Any) -> str:
        """Return an error message if the actor targets themselves, else "".

        Mirrors the DB-level ``relationship_source_not_target`` CheckConstraint
        so players get a friendly failure rather than a 500/IntegrityError. The
        verbs describe regard for *another* character — a self-relationship is
        nonsensical and would self-award both author + target XP (#1485).
        """
        if (
            target_persona is not None
            and sheet is not None
            and target_persona.character_sheet_id == sheet.pk
        ):
            return "You cannot record a relationship with yourself."
        return ""

    def _preflight_error(
        self, sheet: Any, target_persona: Any, target_companion: Any = None, **required: Any
    ) -> str:
        """Return the first preflight error for a tie verb, else "".

        Consolidates the no-sheet / missing-required-kwarg / self-target / companion-
        ownership checks into a single message so each ``execute()`` needs one early
        return (keeps PLR0911 under the limit). ``required`` maps kwarg label to value;
        the first ``None`` value yields a "No <label> selected." message. A companion
        target (#3575) swaps the self-target check for ``companion_target_error``
        (owner-only, not released).
        """
        if sheet is None:
            return "No active character."
        for label, value in required.items():
            if value is None:
                return f"No {label} selected."
        if target_companion is not None:
            from world.relationships.services import companion_target_error  # noqa: PLC0415

            return companion_target_error(sheet, target_companion)
        return self._self_target_error(sheet, target_persona)

    def _target_kwargs(self, sheet: Any, kwargs: dict[str, Any]) -> tuple[Any, Any, Any]:
        """``(side, target_persona, target_companion)``; a side that is not the actor's is
        refused with ``NotYourTieError``."""
        from world.relationships.exceptions import NotYourTieError  # noqa: PLC0415

        side = kwargs.get("side")
        if side is None:
            return None, kwargs.get("target_persona"), kwargs.get("target_companion")
        if sheet is not None and side.source_id != sheet.pk:
            raise NotYourTieError
        return side, side.target_persona, side.target_companion


def _tenure_for(sheet: Any) -> Any:
    """The sheet's current roster tenure, or None (consent reads it later)."""
    entry = sheet.roster_entry_or_none
    return entry.current_tenure if entry is not None else None


def _tie_error(exc: TieError) -> ActionResult:
    return ActionResult(success=False, message=exc.user_message)


@dataclass
class DeclareLabelAction(BaseRelationshipAction):
    """Name a type on your side of a tie; Private unless told otherwise (#3957)."""

    key: str = "declare_label"
    name: str = "Declare"
    icon: str = "tag"
    category: str = "relationships"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.relationships.constants import LabelAwareness  # noqa: PLC0415
        from world.relationships.exceptions import TieError  # noqa: PLC0415
        from world.relationships.services import declare_label  # noqa: PLC0415

        sheet = self._sheet(actor)
        label_type = kwargs.get("type")
        try:
            side, target_persona, target_companion = self._target_kwargs(sheet, kwargs)
        except TieError as exc:
            return _tie_error(exc)
        err = self._preflight_error(
            sheet,
            target_persona,
            target_companion,
            target=side or target_persona or target_companion,
            type=label_type,
        )
        if err:
            return ActionResult(success=False, message=err)
        side = self._relationship(sheet, target_persona, target_companion, side)
        try:
            label = declare_label(
                side=side,
                type=label_type,
                awareness=kwargs.get("awareness", LabelAwareness.PRIVATE),
                tenure=_tenure_for(sheet),
            )
        except TieError as exc:
            return _tie_error(exc)
        return ActionResult(
            success=True,
            message=f"{label_type.name} declared toward {self._side_name(actor, side)}.",
            data={"relationship_id": side.pk, "label_id": label.pk},
        )


@dataclass
class _LabelRowAction(BaseRelationshipAction):
    """Shared: resolve ``label`` and refuse one the actor does not own."""

    def _own_label(self, actor: ObjectDB, kwargs: dict[str, Any]) -> tuple[Any, Any, str]:
        """Resolve the label, raising ``NotYourTieError`` when it is someone else's.

        Raised rather than returned as a sentence (#3957 final review) so telnet, the web
        viewset and the action all refuse in the exact same words — the exception owns the
        spelling. Each caller already wraps its service call in ``except TieError``, so the
        action's failure shape is unchanged.
        """
        from world.relationships.exceptions import NotYourTieError  # noqa: PLC0415

        sheet = self._sheet(actor)
        label = kwargs.get("label")
        if sheet is None:
            return None, None, "No active character."
        if label is None:
            return None, None, "No label selected."
        if label.relationship.source_id != sheet.pk:
            raise NotYourTieError
        return sheet, label, ""


@dataclass
class ShiftLabelAction(_LabelRowAction):
    """Change one label into another; the old row ends, the new one remembers it (#3957)."""

    key: str = "shift_label"
    name: str = "Relationship Shift"
    icon: str = "shuffle"
    category: str = "relationships"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.relationships.exceptions import TieError  # noqa: PLC0415
        from world.relationships.services import shift_label  # noqa: PLC0415

        try:
            _sheet, label, err = self._own_label(actor, kwargs)
            new_type = kwargs.get("new_type")
            if not err and new_type is None:
                err = "No type selected."
            if err:
                return ActionResult(success=False, message=err)
            new = shift_label(label=label, new_type=new_type, note=kwargs.get("note", ""))
        except TieError as exc:
            return _tie_error(exc)
        return ActionResult(
            success=True,
            message=f"{label.type.name} becomes {new_type.name}.",
            data={"relationship_id": label.relationship_id, "label_id": new.pk},
        )


@dataclass
class EndLabelAction(_LabelRowAction):
    """End an open label; it shows as former from then on (#3957)."""

    key: str = "end_label"
    name: str = "End"
    icon: str = "minus"
    category: str = "relationships"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.relationships.exceptions import TieError  # noqa: PLC0415
        from world.relationships.services import end_label  # noqa: PLC0415

        try:
            _sheet, label, err = self._own_label(actor, kwargs)
            if err:
                return ActionResult(success=False, message=err)
            end_label(label=label)
        except TieError as exc:
            return _tie_error(exc)
        return ActionResult(
            success=True,
            message=f"{label.type.name} ended.",
            data={"relationship_id": label.relationship_id, "label_id": label.pk},
        )


@dataclass
class AdvanceLabelAwarenessAction(_LabelRowAction):
    """Move a label's awareness forward — never backward (#3957)."""

    key: str = "advance_label_awareness"
    name: str = "Make known"
    icon: str = "eye"
    category: str = "relationships"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.relationships.exceptions import TieError  # noqa: PLC0415
        from world.relationships.services import advance_awareness  # noqa: PLC0415

        try:
            _sheet, label, err = self._own_label(actor, kwargs)
            if err:
                return ActionResult(success=False, message=err)
            advance_awareness(label=label, to=kwargs.get("awareness", ""))
        except TieError as exc:
            return _tie_error(exc)
        return ActionResult(
            success=True,
            message=f"{label.type.name} is now {label.awareness}.",
            data={"relationship_id": label.relationship_id, "label_id": label.pk},
        )


@dataclass
class SetTieAllocationAction(BaseRelationshipAction):
    """Set this week's AP toward one side of a tie (#3957)."""

    key: str = "set_tie_allocation"
    name: str = "AP this week"
    icon: str = "clock"
    category: str = "relationships"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.relationships.exceptions import TieError  # noqa: PLC0415
        from world.relationships.services import set_allocation  # noqa: PLC0415

        sheet = self._sheet(actor)
        try:
            side, target_persona, target_companion = self._target_kwargs(sheet, kwargs)
        except TieError as exc:
            return _tie_error(exc)
        err = self._preflight_error(
            sheet,
            target_persona,
            target_companion,
            target=side or target_persona or target_companion,
        )
        if err:
            return ActionResult(success=False, message=err)
        try:
            ap_amount = int(kwargs.get("ap_amount", 0))
        except (TypeError, ValueError):
            return ActionResult(success=False, message="Enter a number of AP.")
        side = self._relationship(sheet, target_persona, target_companion, side)
        try:
            set_allocation(side=side, ap_amount=ap_amount)
        except TieError as exc:
            return _tie_error(exc)
        return ActionResult(
            success=True,
            message=f"{ap_amount} AP this week toward {self._side_name(actor, side)}.",
            data={"relationship_id": side.pk},
        )


@dataclass
class AdvanceRelationshipTierAction(BaseRelationshipAction):
    """Claim the next tier with a capstone journal entry and XP (#3957)."""

    key: str = "advance_relationship_tier"
    name: str = "Advance Relationship Tier"
    icon: str = "crown"
    category: str = "relationships"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.progression.exceptions import InsufficientXPError  # noqa: PLC0415
        from world.relationships.exceptions import TieError  # noqa: PLC0415
        from world.relationships.services import advance_tier  # noqa: PLC0415

        sheet = self._sheet(actor)
        entry = kwargs.get("journal_entry")
        try:
            side, target_persona, _companion = self._target_kwargs(sheet, kwargs)
        except TieError as exc:
            return _tie_error(exc)
        err = self._preflight_error(
            sheet, target_persona, None, target=side or target_persona, journal_entry=entry
        )
        if err:
            return ActionResult(success=False, message=err)
        side = self._relationship(sheet, target_persona, None, side)
        try:
            receipt = advance_tier(side=side, journal_entry=entry)
        except TieError as exc:
            return _tie_error(exc)
        except InsufficientXPError as exc:
            return ActionResult(
                success=False,
                message=f"Not enough XP: {exc.required} needed, {exc.available} available.",
            )
        return ActionResult(
            success=True,
            message=(
                f"You reach tier {receipt.tier_claimed} with {self._side_name(actor, side)}. "
                f"You spend {receipt.xp_spent} XP."
            ),
            data={
                "relationship_id": side.pk,
                "capstone_id": receipt.pk,
                "tier": receipt.tier_claimed,
            },
        )


@dataclass
class SetTieSummaryAction(BaseRelationshipAction):
    """Set the player's own paragraph on one side of a tie (#3957)."""

    key: str = "set_tie_summary"
    name: str = "Summary"
    icon: str = "pen"
    category: str = "relationships"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.relationships.exceptions import TieError  # noqa: PLC0415
        from world.relationships.services import set_summary  # noqa: PLC0415

        sheet = self._sheet(actor)
        try:
            side, target_persona, target_companion = self._target_kwargs(sheet, kwargs)
        except TieError as exc:
            return _tie_error(exc)
        err = self._preflight_error(
            sheet,
            target_persona,
            target_companion,
            target=side or target_persona or target_companion,
        )
        if err:
            return ActionResult(success=False, message=err)
        side = self._relationship(sheet, target_persona, target_companion, side)
        set_summary(side=side, summary=str(kwargs.get("summary", "")))
        return ActionResult(
            success=True, message="Summary saved.", data={"relationship_id": side.pk}
        )


@dataclass
class RelationshipBumpAction(BaseRelationshipAction):
    """Ambient one-keystroke regard nudge, anchored to a specific pose (#1699).

    Telnet passes no ``interaction`` — the action backfill-anchors to the
    target's most recent visible pose in the active scene lacking a bump from
    this relationship. The web door passes the reacted-to ``interaction``
    explicitly. Not consent-gated: a bump is a private write to the actor's
    own relationship data (ADR-0024).
    """

    key: str = "relationship_bump"
    name: str = "Relationship Bump"
    icon: str = "thumbs-up"
    category: str = "relationships"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.relationships.exceptions import RelationshipBumpError  # noqa: PLC0415
        from world.relationships.services import apply_relationship_bump  # noqa: PLC0415
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        sheet = self._sheet(actor)
        target_persona = kwargs.get("target_persona")
        err = self._preflight_error(sheet, target_persona, target=target_persona)
        if err:
            return ActionResult(success=False, message=err)

        try:
            valence = 1 if int(kwargs.get("valence", 0)) > 0 else -1
        except (TypeError, ValueError):
            return ActionResult(success=False, message="Choose whether your regard warms or cools.")

        interaction = kwargs.get("interaction")
        if interaction is None:
            interaction = self._backfill_anchor(actor, sheet, target_persona)
            if interaction is None:
                return ActionResult(
                    success=False,
                    message="You've already acknowledged everything they've done this scene.",
                )

        try:
            apply_relationship_bump(
                source=active_persona_for_sheet(sheet),
                target=target_persona,
                interaction=interaction,
                valence=valence,
                source_emoji=kwargs.get("source_emoji"),
            )
        except RelationshipBumpError as exc:
            return ActionResult(success=False, message=exc.user_message)
        except ValidationError as exc:
            return ActionResult(success=False, message=str(exc))

        target_name = self._target_name(actor, target_persona)
        direction = "warms" if valence > 0 else "cools"
        return ActionResult(
            success=True,
            message=(
                f"Your regard for {target_name} {direction}."
                if target_name
                else f"Your regard {direction}."
            ),
        )

    def _backfill_anchor(self, actor: ObjectDB, sheet: Any, target_persona: Any) -> Any:
        """The most recent visible pose by that face in the active scene without our bump.

        Poses the target made under another face count only once the actor has discovered
        the two are one person (#5403).
        """
        from world.magic.services.gain import visible_poses_of_faces  # noqa: PLC0415
        from world.relationships.models import (  # noqa: PLC0415
            CharacterRelationship,
            RelationshipBump,
        )
        from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
        from world.scenes.services import (  # noqa: PLC0415
            active_persona_for_sheet,
            faces_known_as,
        )

        location = actor.location
        scene = get_active_scene(location) if location is not None else None
        if scene is None:
            return None
        faces = faces_known_as(sheet, target_persona)
        poses = [interaction for _, interaction in visible_poses_of_faces(sheet, faces, scene)]
        if not poses:
            return None
        relationship = CharacterRelationship.objects.filter(
            source_persona=active_persona_for_sheet(sheet), target_persona=target_persona
        ).first()
        bumped_ids: set[int] = set()
        if relationship is not None:
            bumped_ids = set(
                RelationshipBump.objects.filter(
                    relationship=relationship,
                    interaction_id__in=[interaction.pk for interaction in poses],
                ).values_list("interaction_id", flat=True)
            )
        for interaction in reversed(poses):
            if interaction.pk not in bumped_ids:
                return interaction
        return None


# -- the telnet verbs of ``relationship`` (#5350) ---------------------------------------------
#
# One verb is one thin action over the action the web tie panel runs: the typed line names who
# the tie is with (``who``) and the verb's other inputs, and the action hands the base action the
# keys it reads.

_TYPE_SHAPE = NamedRow(
    RelationshipType, lambda _actor: RelationshipType.objects.all(), lists_choices=True
)
_ANY_TYPE = Record(_TYPE_SHAPE)
_NEW_TIE = Target(TieWithFace())
_ONE_OF_MINE = Record(OwnTie())


def _subject_kwargs(subject: TieSubject) -> dict[str, Any]:
    return {
        "side": subject.side,
        "target_persona": subject.persona,
        "target_companion": subject.companion,
    }


def _own_open_label(subject: TieSubject, rel_type: RelationshipType) -> Any:
    """The open label of ``rel_type`` on the tie ``subject`` names, or None."""
    from world.relationships.models import RelationshipLabel  # noqa: PLC0415

    if subject.side is None:
        return None
    return RelationshipLabel.objects.filter(
        relationship=subject.side, type=rel_type, ended_at__isnull=True
    ).first()


@dataclass
class DeclareTieAction(DeclareLabelAction):
    """Name a type on your side of a tie with the person in front of you; Private unless
    ``awareness`` says otherwise."""

    key: str = "declare_tie"

    inputs: ClassVar[dict[str, InputKind]] = {
        "who": _NEW_TIE,
        "type": _ANY_TYPE,
        "awareness": Choice(LabelAwareness, optional=True),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        awareness = kwargs.get("awareness")
        extra = {} if awareness is None else {"awareness": awareness}
        return DeclareLabelAction.execute(
            self,
            actor,
            context,
            type=kwargs["type"],
            **extra,
            **_subject_kwargs(kwargs["who"]),
        )


class _LabelOnTieMixin:
    """A verb on one open label of one of your ties: the tie, and the type the label names."""

    def run_on_label(
        self,
        base: type[_LabelRowAction],
        actor: ObjectDB,
        context: Any,
        kwargs: dict[str, Any],
        **more: Any,
    ) -> ActionResult:
        label = _own_open_label(kwargs["who"], kwargs["type"])
        if label is None:
            return ActionResult(
                success=False,
                message=f"You have not declared {kwargs['type'].name} toward them.",
            )
        return base.execute(self, actor, context, label=label, **more)


@dataclass
class ShiftTieAction(_LabelOnTieMixin, ShiftLabelAction):
    """Turn one open label of a tie into another type, with a note of why."""

    key: str = "shift_tie"

    inputs: ClassVar[dict[str, InputKind]] = {
        "who": _ONE_OF_MINE,
        "type": _ANY_TYPE,
        "to": Record(_TYPE_SHAPE),
        "note": Text(optional=True),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        return self.run_on_label(
            ShiftLabelAction,
            actor,
            context,
            kwargs,
            new_type=kwargs["to"],
            note=(kwargs.get("note") or "").strip(),
        )


@dataclass
class EndTieAction(_LabelOnTieMixin, EndLabelAction):
    """End one open label of a tie."""

    key: str = "end_tie"

    inputs: ClassVar[dict[str, InputKind]] = {"who": _ONE_OF_MINE, "type": _ANY_TYPE}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        return self.run_on_label(EndLabelAction, actor, context, kwargs)


@dataclass
class RevealTieAction(_LabelOnTieMixin, AdvanceLabelAwarenessAction):
    """Let more people know of one open label of a tie: from private to clandestine or public."""

    key: str = "reveal_tie"

    inputs: ClassVar[dict[str, InputKind]] = {
        "who": _ONE_OF_MINE,
        "type": _ANY_TYPE,
        "awareness": Choice(LabelAwareness),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        return self.run_on_label(
            AdvanceLabelAwarenessAction, actor, context, kwargs, awareness=kwargs["awareness"]
        )


@dataclass
class SetTieApAction(SetTieAllocationAction):
    """Set this week's AP toward one of your ties."""

    key: str = "set_tie_ap"

    inputs: ClassVar[dict[str, InputKind]] = {"who": _ONE_OF_MINE, "ap": Number(minimum=0)}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        return SetTieAllocationAction.execute(
            self, actor, context, ap_amount=kwargs["ap"], **_subject_kwargs(kwargs["who"])
        )


def _own_entries(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    return JournalEntry.objects.filter(author=actor.sheet_data)


@dataclass
class AdvanceTieAction(AdvanceRelationshipTierAction):
    """Claim the next tier of a tie with a capstone journal entry of yours."""

    key: str = "advance_tie"

    inputs: ClassVar[dict[str, InputKind]] = {
        "who": _ONE_OF_MINE,
        "entry": Record(RowByNumber(JournalEntry, _own_entries)),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        subject = kwargs["who"]
        if subject.companion is not None or (
            subject.side is not None and subject.side.target_companion_id
        ):
            return ActionResult(
                success=False,
                message="A relationship tier can only be advanced with a character.",
            )
        return AdvanceRelationshipTierAction.execute(
            self, actor, context, journal_entry=kwargs["entry"], **_subject_kwargs(subject)
        )


@dataclass
class SetTieNoteAction(SetTieSummaryAction):
    """Write your own paragraph on one side of a tie."""

    key: str = "set_tie_note"

    inputs: ClassVar[dict[str, InputKind]] = {"who": _ONE_OF_MINE, "summary": Text()}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        return SetTieSummaryAction.execute(
            self, actor, context, summary=kwargs["summary"], **_subject_kwargs(kwargs["who"])
        )


@dataclass
class _BumpTieAction(RelationshipBumpAction):
    """An ambient bump of the person in front of you, up or down."""

    valence: ClassVar[int] = 0

    inputs: ClassVar[dict[str, InputKind]] = {"who": _NEW_TIE}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        return RelationshipBumpAction.execute(
            self,
            actor,
            context,
            target_persona=kwargs["who"].persona,
            target_companion=kwargs["who"].companion,
            valence=self.valence,
        )


@dataclass
class BumpTiePlusAction(_BumpTieAction):
    """Nudge your regard for the person in front of you up by one."""

    key: str = "bump_tie_plus"
    valence: ClassVar[int] = 1


@dataclass
class BumpTieMinusAction(_BumpTieAction):
    """Nudge your regard for the person in front of you down by one."""

    key: str = "bump_tie_minus"
    valence: ClassVar[int] = -1


@dataclass
class ListTiesAction(Action):
    """One line for each tie you have recorded, newest first. A listing."""

    key: str = "list_ties"
    name: str = "Your Ties"
    icon: str = "users"
    category: str = "relationships"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.relationships.models import CharacterRelationship  # noqa: PLC0415
        from world.relationships.reads import labels_by_relationship_id  # noqa: PLC0415

        sheet = actor.sheet_data
        if sheet is None:
            return ActionResult(success=False, message="No active character.")
        ties = list(
            CharacterRelationship.objects.filter(source=sheet)
            .select_related("target_persona", "target_companion")
            .order_by("-updated_at")
        )
        if not ties:
            return ActionResult(success=True, message="You have recorded no relationships.")
        # One batched query rather than a prefetch (#3957): a prefetch caches its rows on the
        # idmapper-shared side, where the next request reads them back.
        labels = labels_by_relationship_id(tie.pk for tie in ties)
        lines = [_tie_row(tie, labels.get(tie.pk, ())) for tie in ties]
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ShowTieAction(Action):
    """One tie in detail: its labels, depth and tier, its gauges, and your AP and paragraph."""

    key: str = "show_tie"
    name: str = "A Tie"
    icon: str = "user"
    category: str = "relationships"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"who": _ONE_OF_MINE}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.relationships.models import RelationshipAllocation  # noqa: PLC0415
        from world.relationships.reads import labels_by_relationship_id  # noqa: PLC0415
        from world.relationships.services import tier_claim_cost  # noqa: PLC0415

        side = kwargs["who"].side
        if side is None:
            return ActionResult(
                success=False, message=f"No relationship with '{kwargs['who']}' found."
            )
        try:
            ap_this_week = side.allocation.ap_amount
        except RelationshipAllocation.DoesNotExist:
            ap_this_week = 0
        labels = labels_by_relationship_id([side.pk]).get(side.pk, ())
        lines = [
            _tie_row(side, labels),
            f"scenes {side.scene_depth} | invested {side.invested_depth} | "
            f"affection {side.affection} | conflict {side.conflict} | "
            f"ap this week {ap_this_week}",
        ]
        if (following := side.next_tier()) is not None:
            lines.append(
                f"tier {following.tier_number} needs depth {following.depth_threshold} and costs "
                f"{tier_claim_cost(following.tier_number)} XP"
            )
        if side.summary:
            lines.append(side.summary)
        return ActionResult(success=True, message="\n".join(lines))


def _label_text(label: Any) -> str:
    """``Lover`` (public), ``Lover (clandestine)``, ``Enemy (private)``, ``Friend (former)``."""
    if label.is_former:
        return f"{label.type.name} (former)"
    if label.awareness == LabelAwareness.PUBLIC:
        return label.type.name
    return f"{label.type.name} ({label.awareness})"


def _tie_row(side: Any, labels: Any) -> str:
    """One summary line for a side of a tie: labels, depth, tier."""
    texts = [_label_text(label) for label in labels]
    rendered = ", ".join(texts) if texts else "no labels"
    return f"{side.target_name}: {rendered} | depth {side.pair_depth()} | tier {side.tier}"
