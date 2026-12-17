"""Quirk authoring actions: write, change and delete a like or a struggle, and write the
note on one use in an entry's record (#5381).

Thin REGISTRY Actions over ``world.quirks.services`` and ``world.quirks.check_context``;
the web ``QuirkViewSet`` / ``TaggedCheckViewSet`` and the telnet ``CmdQuirk`` / ``CmdGoal``
converge on ``action.run()`` (ADR-0001), as the goal actions do.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.definitions.goals import OwnQuirk, OwnRecord
from actions.inputs.kinds import Choice, Flag, InputKind, Number, Record, Text
from actions.inputs.shapes import Shape, best_named
from actions.kwarg_parsing import id_kwarg
from actions.types import ActionResult, TargetType
from world.quirks.constants import QuirkKind, QuirkStatus
from world.quirks.models import Quirk

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.character_sheets.models import CharacterSheet

_QUIRK_ID = "quirk_id"
_TAGGED_CHECK_ID = "tagged_check_id"


def _own_quirk(sheet: CharacterSheet, quirk_id: object) -> Quirk | None:
    """The character's own quirk with this id, or None: another character's is not found."""
    from world.quirks.models import Quirk  # noqa: PLC0415

    if not isinstance(quirk_id, int):
        return None
    return Quirk.objects.filter(pk=quirk_id, character=sheet).first()


@dataclass
class CreateQuirkAction(Action):
    """Write a new like or struggle for the character (#5381)."""

    key: str = "create_quirk"
    name: str = "Add a Quirk"
    icon: str = "sparkles"
    category: str = "quirks"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.quirks.services import clean_quirk_visibility, create_quirk  # noqa: PLC0415
        from world.quirks.types import QuirkError  # noqa: PLC0415

        try:
            quirk = create_quirk(
                character=actor.sheet_data,
                kind=kwargs.get("kind") or "",
                name=kwargs.get("name") or "",
                description=kwargs.get("description") or "",
                visibility=clean_quirk_visibility(kwargs),
            )
        except QuirkError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"{quirk.get_kind_display()} added: {quirk.name}.",
            data={_QUIRK_ID: quirk.pk},
        )


@dataclass
class UpdateQuirkAction(Action):
    """Change one of the character's own quirks: its words, its status, who can see it."""

    key: str = "update_quirk"
    name: str = "Change a Quirk"
    icon: str = "pencil"
    category: str = "quirks"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.quirks.services import clean_quirk_visibility, update_quirk  # noqa: PLC0415
        from world.quirks.types import QuirkError  # noqa: PLC0415

        quirk = _own_quirk(actor.sheet_data, kwargs.get(_QUIRK_ID))
        try:
            if quirk is None:
                raise QuirkError.unknown_quirk()
            update_quirk(
                quirk,
                name=kwargs.get("name"),
                description=kwargs.get("description"),
                status=kwargs.get("status"),
                visibility=clean_quirk_visibility(kwargs),
            )
        except QuirkError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"{quirk.get_kind_display()} changed: {quirk.name}.",
            data={_QUIRK_ID: quirk.pk},
        )


@dataclass
class DeleteQuirkAction(Action):
    """Delete one of the character's own quirks, when it has no record on it (#5381)."""

    key: str = "delete_quirk"
    name: str = "Delete a Quirk"
    icon: str = "trash"
    category: str = "quirks"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.quirks.services import delete_quirk  # noqa: PLC0415
        from world.quirks.types import QuirkError  # noqa: PLC0415

        quirk = _own_quirk(actor.sheet_data, kwargs.get(_QUIRK_ID))
        try:
            if quirk is None:
                raise QuirkError.unknown_quirk()
            label, name = quirk.get_kind_display(), quirk.name
            delete_quirk(quirk)
        except QuirkError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message=f"{label} deleted: {name}.")


@dataclass
class AnnotateTaggedCheckAction(Action):
    """Write the player's note on one use in their own character's record (#5381 ruling 16).

    Inputs: ``record`` (the use's number, which the web sends as ``tagged_check_id``) and
    ``note`` (free text of any length, replaced whole; blank clears it). The record must be the
    actor's own: another character's is not found, the refusal a record that does not exist gets.
    """

    key: str = "annotate_tagged_check"
    name: str = "Write a Note on a Record"
    icon: str = "pencil"
    category: str = "quirks"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "record": Record(OwnRecord(), kwarg_for_web=_TAGGED_CHECK_ID),
        "note": Text(optional=True),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.quirks.check_context import set_tagged_check_note  # noqa: PLC0415

        record = kwargs["record"]
        note = kwargs.get("note")
        set_tagged_check_note(record, note if isinstance(note, str) else "")
        return ActionResult(
            success=True,
            message="Note written." if record.note else "Note cleared.",
            data={_TAGGED_CHECK_ID: record.pk},
        )


# -- the telnet verbs of ``quirk``, ``like`` and ``struggle`` (#5350) ----------------------------
#
# One verb is one thin action over ``create_quirk`` / ``update_quirk`` / ``delete_quirk`` above.
# ``like`` and ``struggle`` act on their own kind and name a quirk by its number among that
# kind's; ``quirk`` names one by kind and number (``like:2``) or by name. A form cannot carry
# the kind, so each verb is made once for each of the three, by ``_for_kind``.


@dataclass(frozen=True)
class QuirkOfAnyKind(Shape):
    """One of the character's own quirks by kind and number as the list prints it (``like:2``),
    else by the start of its name. The web sends the row number."""

    def _rows(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ) -> list[Quirk]:
        return list(Quirk.objects.filter(character=actor.sheet_data).order_by("kind", "id"))

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, Quirk) and any(row.pk == value.pk for row in self._rows(actor))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        typed = text.strip()
        rows = self._rows(actor)
        word, sep, number = typed.lower().partition(":")
        kinds = {kind.names.typed_word: kind for kind in QuirkKind}
        if sep and word in kinds:
            of_kind = [row for row in rows if row.kind == kinds[word]]
            if number.isascii() and number.isdigit() and 1 <= int(number) <= len(of_kind):
                return [of_kind[int(number) - 1]]
            return []
        return best_named(typed, rows, lambda each: [each.name])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._rows(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        pk = id_kwarg(raw_id)
        return next((row for row in self._rows(actor) if row.pk == pk), None)


def _shape_for(kind: str | None) -> Shape:
    return QuirkOfAnyKind() if kind is None else OwnQuirk(kind)


@dataclass
class _QuirkVerb(Action):
    """A verb on quirks: the kind it acts on (None for ``quirk``) and the inputs it reads."""

    key: str = ""
    name: str = ""
    icon: str = "sparkles"
    category: str = "quirks"
    target_type: TargetType = TargetType.SELF

    stem: ClassVar[str] = ""
    label: ClassVar[str] = ""
    kind: ClassVar[str | None] = None

    @classmethod
    def make_inputs(cls, kind: str | None) -> dict[str, InputKind]:
        return {"quirk": Record(_shape_for(kind))}

    def _update(
        self, actor: ObjectDB, context: ActionContext | None, **kwargs: Any
    ) -> ActionResult:
        return UpdateQuirkAction().execute(actor, context, **kwargs)


class _StatusVerb(_QuirkVerb):
    status: ClassVar[str] = ""

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        return self._update(actor, context, quirk_id=kwargs["quirk"].pk, status=self.status)


@dataclass
class AddQuirkAction(_QuirkVerb):
    stem: ClassVar[str] = "add"
    label: ClassVar[str] = "Add a {kind}"

    @classmethod
    def make_inputs(cls, kind: str | None) -> dict[str, InputKind]:
        inputs: dict[str, InputKind] = {} if kind is not None else {"kind": Choice(QuirkKind)}
        inputs["name"] = Text(optional=True)
        inputs["description"] = Text(optional=True)
        return inputs

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        return CreateQuirkAction().execute(
            actor,
            context,
            kind=self.kind or kwargs["kind"],
            name=kwargs.get("name") or "",
            description=kwargs.get("description") or "",
        )


@dataclass
class SetQuirkAction(_QuirkVerb):
    stem: ClassVar[str] = "set"
    label: ClassVar[str] = "Change a {kind}"

    @classmethod
    def make_inputs(cls, kind: str | None) -> dict[str, InputKind]:
        return {
            "quirk": Record(_shape_for(kind)),
            "name": Text(optional=True),
            "description": Text(optional=True),
        }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        return self._update(
            actor,
            context,
            quirk_id=kwargs["quirk"].pk,
            name=kwargs.get("name"),
            description=kwargs.get("description"),
        )


@dataclass
class DropQuirkAction(_QuirkVerb):
    stem: ClassVar[str] = "drop"
    label: ClassVar[str] = "Delete a {kind}"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        return DeleteQuirkAction().execute(actor, context, quirk_id=kwargs["quirk"].pk)


@dataclass
class ActivateQuirkAction(_StatusVerb):
    stem: ClassVar[str] = "active"
    label: ClassVar[str] = "Take up a {kind}"
    status: ClassVar[str] = QuirkStatus.ACTIVE


@dataclass
class DeactivateQuirkAction(_StatusVerb):
    stem: ClassVar[str] = "inactive"
    label: ClassVar[str] = "Set aside a {kind}"
    status: ClassVar[str] = QuirkStatus.INACTIVE


@dataclass
class HideQuirkAction(_StatusVerb):
    stem: ClassVar[str] = "hide"
    label: ClassVar[str] = "Hide a {kind}"
    status: ClassVar[str] = QuirkStatus.HIDDEN


@dataclass
class MakeQuirkPrivateAction(_QuirkVerb):
    stem: ClassVar[str] = "private"
    label: ClassVar[str] = "Make a {kind} private"

    @classmethod
    def make_inputs(cls, kind: str | None) -> dict[str, InputKind]:
        return {"quirk": Record(_shape_for(kind)), "shareable": Flag()}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.secrets.constants import EntryVisibility  # noqa: PLC0415

        return self._update(
            actor,
            context,
            quirk_id=kwargs["quirk"].pk,
            visibility=EntryVisibility.PRIVATE,
            is_shareable=bool(kwargs.get("shareable")),
        )


@dataclass
class MakeQuirkRumorAction(_QuirkVerb):
    stem: ClassVar[str] = "rumor"
    label: ClassVar[str] = "Make a {kind} a rumor"

    @classmethod
    def make_inputs(cls, kind: str | None) -> dict[str, InputKind]:
        return {
            "quirk": Record(_shape_for(kind)),
            "level": Number(minimum=1, maximum=4, optional=True),
        }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.secrets.constants import EntryVisibility, PublicReach  # noqa: PLC0415

        chosen: dict[str, Any] = {
            "visibility": EntryVisibility.PUBLIC,
            "public_reach": PublicReach.RUMOR,
        }
        if kwargs.get("level") is not None:
            chosen["secret_level"] = kwargs["level"]
        return self._update(actor, context, quirk_id=kwargs["quirk"].pk, **chosen)


@dataclass
class MakeQuirkWellKnownAction(_QuirkVerb):
    stem: ClassVar[str] = "wellknown"
    label: ClassVar[str] = "Make a {kind} well known"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.secrets.constants import EntryVisibility, PublicReach  # noqa: PLC0415

        return self._update(
            actor,
            context,
            quirk_id=kwargs["quirk"].pk,
            visibility=EntryVisibility.PUBLIC,
            public_reach=PublicReach.WELL_KNOWN,
        )


@dataclass
class ListQuirksAction(_QuirkVerb):
    """The character's likes and struggles, or one kind of them; ``all`` shows the hidden."""

    stem: ClassVar[str] = "list"
    label: ClassVar[str] = "Your {kind}"

    @classmethod
    def make_inputs(cls, _kind: str | None) -> dict[str, InputKind]:
        return {"all": Flag()}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from commands.quirks import quirk_list_lines  # noqa: PLC0415

        sheet = actor.sheet_data
        rows = list(Quirk.objects.filter(character=sheet).order_by("kind", "id"))
        lines = quirk_list_lines(rows, only_kind=self.kind, show_hidden=bool(kwargs.get("all")))
        if self.kind is None:
            from world.quirks.constants import REVERIES_HELD_LINE  # noqa: PLC0415
            from world.quirks.services import reverie_limit, reveries_held  # noqa: PLC0415

            lines.append(
                REVERIES_HELD_LINE.format(held=reveries_held(sheet), limit=reverie_limit(sheet))
            )
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ListQuirkRecordAction(_QuirkVerb):
    """Each use of one quirk, or of every entry when none is named, newest first."""

    stem: ClassVar[str] = "record"
    label: ClassVar[str] = "The record of a {kind}"

    @classmethod
    def make_inputs(cls, kind: str | None) -> dict[str, InputKind]:
        return {"quirk": Record(_shape_for(kind), optional=True)}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from commands.quirks import record_lines  # noqa: PLC0415

        lines = record_lines(actor.sheet_data, quirk=kwargs.get("quirk"))
        return ActionResult(success=True, message="\n".join(lines))


_QUIRK_VERBS: tuple[type[_QuirkVerb], ...] = (
    ListQuirksAction,
    AddQuirkAction,
    SetQuirkAction,
    DropQuirkAction,
    ActivateQuirkAction,
    DeactivateQuirkAction,
    HideQuirkAction,
    MakeQuirkPrivateAction,
    MakeQuirkRumorAction,
    MakeQuirkWellKnownAction,
    ListQuirkRecordAction,
)


def _for_kind(verb: type[_QuirkVerb], kind: str | None) -> type[_QuirkVerb]:
    """``verb`` made for one kind (``like`` or ``struggle``), or for ``quirk`` when None."""
    word = "quirk" if kind is None else QuirkKind(kind).names.typed_word
    made = type(
        f"{verb.__name__.replace('Quirks', word.title()).replace('Quirk', word.title())}",
        (verb,),
        {
            "__module__": __name__,
            "__annotations__": {"key": "str", "name": "str"},
            "key": f"{verb.stem}_{word}",
            "name": verb.label.format(kind=word.title()),
            "kind": kind,
            "inputs": verb.make_inputs(kind),
        },
    )
    return dataclass(made)


#: Each verb made for each of the three commands, by the verb's own word.
LIKE_VERBS = {verb.stem: _for_kind(verb, QuirkKind.LIKE) for verb in _QUIRK_VERBS}
STRUGGLE_VERBS = {verb.stem: _for_kind(verb, QuirkKind.STRUGGLE) for verb in _QUIRK_VERBS}
QUIRK_VERBS = {verb.stem: _for_kind(verb, None) for verb in _QUIRK_VERBS}
QUIRK_VERB_ACTIONS: tuple[Action, ...] = tuple(
    made() for verbs in (QUIRK_VERBS, LIKE_VERBS, STRUGGLE_VERBS) for made in verbs.values()
)
