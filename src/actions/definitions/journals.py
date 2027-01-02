"""Journal authoring actions — create, respond, edit (#1350).

Thin REGISTRY Actions over the existing ``world.journals.services`` write
functions, so both the web ViewSet and the telnet ``CmdJournal`` converge on
``action.run()`` (ADR-0001).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from django.db import transaction

from actions.base import Action
from actions.inputs.kinds import Choice, Flag, InputKind, Record, Target, Text, sent_as
from actions.inputs.shapes import FaceScope, KnownFace, Shape, best_named
from actions.kwarg_parsing import id_kwarg
from actions.prerequisites import HasCharacterSheetPrerequisite, Prerequisite, resolve_actor_sheet
from actions.types import ActionResult, PersonInput, TargetType
from world.character_sheets.types import PosthumousJournalDisposition, RetortConsent
from world.journals.constants import PosthumousOverride, ResponseType

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.character_sheets.models import CharacterSheet
    from world.journals.models import JournalEntry
    from world.magic.models import Reflection
    from world.magic.types.marking import PendingMark


_BROWSE_SIZE = 10
_MSG_NO_ACTIVE_CHARACTER = "No active character."
_MSG_ENTRY_NOT_FOUND = "That journal entry was not found."
_MSG_INVALID_DISPOSITION = "Choose reveal or seal."
_MSG_INVALID_OVERRIDE = "Choose inherit, reveal, or seal."  # noqa: PLAYER_COPY - a list of choices
_MSG_ABOUT_NOT_FOUND = "That character was not found."
_MSG_INVALID_CONSENT = "Choose rivals or anyone."
_MSG_MARK_NEEDS_ACT = (
    "To add a resonance, choose the act this entry is about. Otherwise leave the resonance out."
)


def _resolve_about(kwargs: dict[str, Any]) -> tuple[Any, str | None]:
    """The face an entry is about, or an error message (#5403).

    ``about_persona_id`` names a face the writer met. ``about_id`` names a character and
    means their primary face.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.scenes.known_faces import known_persona  # noqa: PLC0415

    person = kwargs.get("about")
    if isinstance(person, PersonInput):
        return person.persona, None
    persona_id = kwargs.get("about_persona_id")
    if persona_id is not None:
        face = known_persona(persona_id)
        return face, None if face is not None else _MSG_ABOUT_NOT_FOUND
    about_id = kwargs.get("about_id")
    if about_id is None:
        return None, None
    try:
        return CharacterSheet.objects.get(pk=int(about_id)).primary_persona, None
    except (CharacterSheet.DoesNotExist, TypeError, ValueError):
        return None, _MSG_ABOUT_NOT_FOUND


def _sheet_of(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> Any:
    return resolve_actor_sheet(actor)


@dataclass(frozen=True)
class JournalEntryByNumber(Shape):
    """A journal entry by its number (``#12`` or ``12``): the one another character wrote, to
    respond to. Whether the writer may see or answer it is the service's own check."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.journals.models import JournalEntry  # noqa: PLC0415

        return isinstance(value, JournalEntry)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.journals.models import JournalEntry  # noqa: PLC0415

        typed = text.strip().lstrip("#")
        return list(JournalEntry.objects.filter(pk=int(typed))) if typed.isdigit() else []

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.journals.models import JournalEntry  # noqa: PLC0415

        entry_id = id_kwarg(raw_id)
        return None if entry_id is None else JournalEntry.objects.filter(pk=entry_id).first()


@dataclass(frozen=True)
class OwnJournalEntry(Shape):
    """One of your own journal entries, by its number (``#12`` or ``12``) or its title."""

    def _own(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ) -> Any:
        from world.journals.models import JournalEntry  # noqa: PLC0415

        sheet = _sheet_of(actor)
        return (
            JournalEntry.objects.filter(author=sheet)
            if sheet is not None
            else JournalEntry.objects.none()
        )

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.journals.models import JournalEntry  # noqa: PLC0415

        sheet = _sheet_of(actor)
        return isinstance(value, JournalEntry) and sheet is not None and value.author_id == sheet.pk

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        typed = text.strip().lstrip("#")
        if typed.isdigit():
            return list(self._own(actor).filter(pk=int(typed)))
        return best_named(typed, self._own(actor), lambda entry: [entry.title])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return list(self._own(actor).filter(parent__isnull=True).order_by("-created_at")[:20])

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        entry_id = id_kwarg(raw_id)
        return None if entry_id is None else self._own(actor).filter(pk=entry_id).first()


@dataclass(frozen=True)
class ReflectedOn(Shape):
    """What an entry reflects on (#5124): a deed's number from the ``reflect`` list, the
    resonance unsettling you by name, or ``mire:`` and a Sinner's name. The value is the
    service's ``ReflectionTarget``."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.magic.types.reflection import ReflectionTarget  # noqa: PLC0415

        return isinstance(value, ReflectionTarget)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.magic.exceptions import ReflectionError  # noqa: PLC0415
        from world.magic.services.reflection import resolve_reflection_target  # noqa: PLC0415

        sheet = _sheet_of(actor)
        if sheet is None:
            return []
        try:
            return [resolve_reflection_target(sheet, text)]
        except ReflectionError:
            return []

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        return None


def _reflection_kwargs(target: Any, choice_text: str) -> dict[str, Any]:
    """The reflection a typed ``on`` and ``choice`` name, in the keys the web sends it under."""
    from world.magic.services.reflection import parse_reflection_choice  # noqa: PLC0415

    kwargs: dict[str, Any] = {"reflect_choice": parse_reflection_choice(choice_text, target)}
    if target.grant is not None:
        kwargs["reflect_grant_id"] = target.grant.pk
    elif target.tether is not None:
        kwargs["reflect_tether_id"] = target.tether.pk
    else:
        kwargs["reflect_resonance_id"] = target.resonance.pk
    return kwargs


@dataclass
class _BaseJournalAction(Action):
    """Shared base: sheet resolution + sheet-required prerequisite."""

    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    @staticmethod
    def _sheet(actor: ObjectDB) -> Any:
        return resolve_actor_sheet(actor)


def _written_result(
    entry: JournalEntry,
    reflection: Reflection | None,
    mark_line: str,
    *,
    mark_paid: bool,
) -> ActionResult:
    """The result of a written entry, with the lines its reflection and its mark add."""
    from world.magic.services.reflection import recorded_line  # noqa: PLC0415

    message = f"You write a new journal entry: {entry.title}."
    data: dict[str, Any] = {"entry_id": entry.pk}
    if reflection is not None:
        message += f" {recorded_line(reflection)}"
        data["reflection_line"] = recorded_line(reflection)
    if mark_line:
        message += f" {mark_line}"
        data.update(mark_line=mark_line, mark_recorded=mark_paid)
    return ActionResult(success=True, message=message, data=data)


def _record_journal_mark(
    sheet: CharacterSheet, pending_mark: PendingMark, entry: JournalEntry
) -> tuple[str, bool]:
    """Pay the mark a journal entry carries, as ``(line, paid)``.

    A mark refused late (the week's table at 0 percent, a worn payer) is not an error for the
    entry: its refusal line comes back with ``paid`` false and the act stays pointable.
    """
    from world.magic.exceptions import MarkError  # noqa: PLC0415
    from world.magic.services.marking import record_pending_mark  # noqa: PLC0415

    try:
        result = record_pending_mark(sheet, pending_mark, journal_entry=entry)
    except MarkError as exc:
        return exc.user_message, False
    return result.line, result.paid


@dataclass
class CreateJournalEntryAction(_BaseJournalAction):
    """Write a new journal entry (optionally public, with tags).

    A reflection (#5124) rides with it: ``reflect_choice`` and one target. A mark (#5327) rides
    with it too: ``reach_act_id`` (one of the writer's recorded acts) and ``reach_resonance_id``,
    both needed, since a journal entry marks an act and has no bare reach. Both are checked
    before the entry is written and recorded in the same transaction as it. A reflection that
    fails late takes the entry back with it; a mark that is refused late does not: the entry
    stays, the act stays pointable and the refusal comes back in ``mark_line`` with
    ``mark_recorded`` false.
    """

    key: str = "create_journal_entry"
    name: str = "Write Journal Entry"
    icon: str = "feather"
    category: str = "journals"

    # A typed line names a reflection by ``on`` and ``choice``; the web sends it as
    # ``reflect_choice`` and one target id, which the body reads as it always has.
    inputs: ClassVar[dict[str, InputKind]] = {
        "title": Text(),
        "body": Text(),
        "tags": Text(optional=True, many=True),
        "about": Target(KnownFace(FaceScope.RECORD), optional=True),
        "public": Flag(),
        "on": Record(ReflectedOn(), optional=True),
        "choice": Text(optional=True),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.journals.constants import PosthumousOverride  # noqa: PLC0415
        from world.journals.services import create_journal_entry  # noqa: PLC0415
        from world.magic.exceptions import MarkError, ReflectionError  # noqa: PLC0415
        from world.magic.services.marking import pending_mark_from  # noqa: PLC0415
        from world.magic.services.reflection import (  # noqa: PLC0415
            pending_reflection_from,
            record_pending_reflection,
        )

        sheet = self._sheet(actor)
        if sheet is None:
            return ActionResult(success=False, message=_MSG_NO_ACTIVE_CHARACTER)

        posthumous_override = kwargs.get("posthumous_override", PosthumousOverride.INHERIT)
        if posthumous_override not in PosthumousOverride.values:
            return ActionResult(success=False, message=_MSG_INVALID_OVERRIDE)

        about, error = _resolve_about(kwargs)
        if error is not None:
            return ActionResult(success=False, message=error)

        # A reflection (#5124) is checked before the entry is written, so a refused one costs
        # the writer nothing.
        try:
            if kwargs.get("on") is not None:
                kwargs = {**kwargs, **_reflection_kwargs(kwargs["on"], kwargs.get("choice", ""))}
            pending = pending_reflection_from(sheet, kwargs)
        except ReflectionError as exc:
            return ActionResult(success=False, message=exc.user_message)

        # A mark (#5327) is checked the same way. A journal entry marks an act, so a resonance
        # with no act is refused here.
        if kwargs.get("reach_act_id") is None and kwargs.get("reach_resonance_id") is not None:
            return ActionResult(success=False, message=_MSG_MARK_NEEDS_ACT)
        try:
            pending_mark = pending_mark_from(sheet, kwargs)
        except MarkError as exc:
            return ActionResult(success=False, message=exc.user_message)

        # Entry and reflection are one transaction: a reflection that fails late (a race on the
        # same deed) takes the entry back with it, and the writer is told why. A mark that is
        # refused late (the week's table at 0 percent, a worn payer) does not: the entry stays,
        # the act stays pointable and the writer reads the refusal beside the entry. Catching
        # it inside the block keeps the entry's other writes (counters, cached rows) true.
        mark_line = ""
        mark_paid = False
        try:
            with transaction.atomic():
                entry = create_journal_entry(
                    author=sheet,
                    title=kwargs.get("title", ""),
                    body=kwargs.get("body", ""),
                    is_public=bool(kwargs.get("public") or kwargs.get("is_public")),
                    tags=kwargs.get("tags"),
                    posthumous_override=posthumous_override,
                    about=about,
                )
                reflection = (
                    record_pending_reflection(sheet, pending, writing=entry)
                    if pending is not None
                    else None
                )
                if pending_mark is not None:
                    mark_line, mark_paid = _record_journal_mark(sheet, pending_mark, entry)
        except ReflectionError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return _written_result(entry, reflection, mark_line, mark_paid=mark_paid)


@dataclass
class RespondToJournalAction(_BaseJournalAction):
    """Praise or retort another character's public journal entry."""

    key: str = "respond_to_journal"
    name: str = "Respond to Journal"
    icon: str = "message-circle"
    category: str = "journals"

    inputs: ClassVar[dict[str, InputKind]] = {
        "parent": Record(JournalEntryByNumber(), kwarg_for_web="parent_id"),
        "type": Choice(ResponseType),
        "title": Text(),
        "body": Text(),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.journals.constants import ResponseType  # noqa: PLC0415
        from world.journals.models import JournalEntry  # noqa: PLC0415
        from world.journals.services import create_journal_response  # noqa: PLC0415
        from world.journals.types import JournalError  # noqa: PLC0415

        sheet = self._sheet(actor)
        if sheet is None:
            return ActionResult(success=False, message=_MSG_NO_ACTIVE_CHARACTER)

        parent = kwargs.get("parent")
        parent_id = kwargs.get("parent_id")
        response_type = kwargs.get("type")
        if isinstance(parent, JournalEntry):
            pass
        elif parent_id is not None:
            try:
                parent = JournalEntry.objects.get(pk=parent_id)
            except JournalEntry.DoesNotExist:
                return ActionResult(success=False, message=_MSG_ENTRY_NOT_FOUND)
        else:
            return ActionResult(success=False, message="No journal entry selected.")
        if response_type not in ResponseType.values:
            return ActionResult(
                success=False,
                message="Choose praise, retort, or condemn.",  # noqa: PLAYER_COPY - a list of choices
            )

        try:
            response_entry = create_journal_response(
                author=sheet,
                parent=parent,
                response_type=response_type,
                title=kwargs.get("title", ""),
                body=kwargs.get("body", ""),
            )
        except JournalError as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(
            success=True,
            message=f"You respond to '{parent.title}' with {response_type}.",
            data={"entry_id": response_entry.pk},
        )


@dataclass
class EditJournalEntryAction(_BaseJournalAction):
    """Edit the title and/or body of one of the actor's own entries."""

    key: str = "edit_journal_entry"
    name: str = "Edit Journal Entry"
    icon: str = "edit-3"
    category: str = "journals"

    inputs: ClassVar[dict[str, InputKind]] = {
        "entry": Record(OwnJournalEntry(), kwarg_for_web="entry_id"),
        "title": Text(optional=True),
        "body": Text(optional=True),
        "about": Target(KnownFace(FaceScope.RECORD), optional=True),
        "noabout": sent_as("clear_about", Flag()),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.journals.constants import PosthumousOverride  # noqa: PLC0415
        from world.journals.models import JournalEntry  # noqa: PLC0415
        from world.journals.services import edit_journal_entry  # noqa: PLC0415
        from world.journals.types import JournalError  # noqa: PLC0415

        sheet = self._sheet(actor)
        if sheet is None:
            return ActionResult(success=False, message=_MSG_NO_ACTIVE_CHARACTER)

        entry = kwargs.get("entry")
        entry_id = kwargs.get("entry_id")
        if isinstance(entry, JournalEntry):
            if entry.author_id != sheet.pk:
                return ActionResult(success=False, message=_MSG_ENTRY_NOT_FOUND)
        elif entry_id is not None:
            try:
                entry = JournalEntry.objects.get(pk=entry_id, author_id=sheet.pk)
            except JournalEntry.DoesNotExist:
                return ActionResult(success=False, message=_MSG_ENTRY_NOT_FOUND)
        else:
            return ActionResult(success=False, message="No journal entry selected.")

        posthumous_override = kwargs.get("posthumous_override")
        if posthumous_override is not None and posthumous_override not in PosthumousOverride.values:
            return ActionResult(success=False, message=_MSG_INVALID_OVERRIDE)

        about, error = _resolve_about(kwargs)
        if error is not None:
            return ActionResult(success=False, message=error)

        try:
            updated = edit_journal_entry(
                entry=entry,
                title=kwargs.get("title"),
                body=kwargs.get("body"),
                posthumous_override=posthumous_override,
                about=about,
                clear_about=bool(kwargs.get("noabout", False)),
            )
        except JournalError as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(
            success=True,
            message=f"You revise '{updated.title}'.",
            data={"entry_id": updated.pk},
        )


@dataclass
class SetJournalDispositionAction(_BaseJournalAction):
    """Set the actor's sheet-level default posthumous journal disposition (#3287)."""

    key: str = "set_journal_disposition"
    name: str = "Set Posthumous Journal Disposition"
    icon: str = "shield"
    category: str = "journals"

    inputs: ClassVar[dict[str, InputKind]] = {
        "disposition": Choice(PosthumousJournalDisposition),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.character_sheets.types import PosthumousJournalDisposition  # noqa: PLC0415
        from world.journals.services import set_sheet_posthumous_disposition  # noqa: PLC0415

        sheet = self._sheet(actor)
        if sheet is None:
            return ActionResult(success=False, message=_MSG_NO_ACTIVE_CHARACTER)

        disposition = kwargs.get("disposition")
        if disposition not in PosthumousJournalDisposition.values:
            return ActionResult(success=False, message=_MSG_INVALID_DISPOSITION)

        set_sheet_posthumous_disposition(sheet=sheet, disposition=disposition)
        shown = "revealed" if disposition == PosthumousJournalDisposition.REVEAL else "sealed"
        return ActionResult(
            success=True,
            message=f"By default, your private journals are {shown} after your death.",
            data={"disposition": disposition},
        )


@dataclass
class SetRetortConsentAction(_BaseJournalAction):
    """Set who may Retort or Condemn the actor's entries (#3941, ADR-0307)."""

    key: str = "set_retort_consent"
    name: str = "Set Retort Consent"
    icon: str = "shield"
    category: str = "journals"

    inputs: ClassVar[dict[str, InputKind]] = {
        "consent": Choice(RetortConsent),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.character_sheets.types import RetortConsent  # noqa: PLC0415
        from world.journals.services import set_retort_consent  # noqa: PLC0415

        sheet = self._sheet(actor)
        if sheet is None:
            return ActionResult(success=False, message=_MSG_NO_ACTIVE_CHARACTER)
        consent = kwargs.get("consent")
        if consent not in RetortConsent.values:
            return ActionResult(success=False, message=_MSG_INVALID_CONSENT)
        set_retort_consent(sheet=sheet, consent=consent)
        who = "anyone" if consent == RetortConsent.ANYONE else "rivals only"
        return ActionResult(
            success=True,
            message=f"Who may retort or condemn your journals: {who}.",
            data={"consent": consent},
        )


@dataclass
class SetEntryDispositionAction(_BaseJournalAction):
    """Pin what happens to one private entry after death: inherit the sheet default, reveal or
    seal it (#3287). The same write ``edit_journal_entry`` makes for the web."""

    key: str = "set_journal_entry_disposition"
    name: str = "Set Entry Posthumous Disposition"
    icon: str = "shield"
    category: str = "journals"

    inputs: ClassVar[dict[str, InputKind]] = {
        "entry": Record(OwnJournalEntry(), kwarg_for_web="entry_id"),
        "value": Choice(PosthumousOverride),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return EditJournalEntryAction().execute(
            actor, context, entry=kwargs["entry"], posthumous_override=kwargs["value"]
        )


@dataclass
class ListJournalEntriesAction(_BaseJournalAction):
    """List your five most recent journal entries. A listing: it changes nothing."""

    key: str = "list_journal_entries"
    name: str = "Your Journal Entries"
    icon: str = "feather"
    category: str = "journals"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.journals.models import JournalEntry  # noqa: PLC0415

        sheet = self._sheet(actor)
        if sheet is None:
            return ActionResult(success=False, message=_MSG_NO_ACTIVE_CHARACTER)
        entries = list(
            JournalEntry.objects.filter(author=sheet, parent__isnull=True).order_by("-created_at")[
                :5
            ]
        )
        if not entries:
            return ActionResult(success=True, message="You have written no journal entries.")
        lines = ["|wYour recent journal entries:|n"]
        lines.extend(f"  [#{e.pk}] {e.title}" for e in entries)
        lines.append(
            "Use 'journal read <entry>' to read one or 'journal edit <entry>' to revise it."
        )
        return ActionResult(success=True, message="\n".join(lines))


def _readable(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> QuerySet[JournalEntry]:
    """The entries the actor may read, newest first: the same rule as the web's stream."""
    from world.journals.services import base_entries_queryset, entries_readable_by  # noqa: PLC0415

    return entries_readable_by(
        base_entries_queryset(), viewer_sheet=_sheet_of(actor), viewer_account=actor.account
    )


def _heading(entry: JournalEntry) -> str:
    about = f", about {entry.about_shown_name}" if entry.about_shown_name else ""
    private = "" if entry.is_public or entry.revealed_at else " (private)"
    return f"[#{entry.pk}] {entry.title} by {entry.author.character.db_key}{about}{private}"


@dataclass
class BrowseJournalsAction(_BaseJournalAction):
    """The newest journal entries you may read, by anyone. A listing: it changes nothing."""

    key: str = "browse_journals"
    name: str = "Browse Journals"
    icon: str = "feather"
    category: str = "journals"

    inputs: ClassVar[dict[str, InputKind]] = {
        "by": Text(optional=True),
        "about": Target(KnownFace(FaceScope.RECORD), optional=True),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        entries = _readable(actor).filter(parent__isnull=True)
        if writer := str(kwargs.get("by") or "").strip():
            entries = entries.filter(
                author__character__db_key__icontains=writer  # noqa: PERSON_LOOKUP - the list prints it
            )
        if (about := kwargs.get("about")) is not None:
            entries = entries.filter(about_persona=about.persona)
        lines = [f"  {_heading(entry)}" for entry in entries[:_BROWSE_SIZE]]
        if not lines:
            return ActionResult(success=True, message="No journal entries found.")
        return ActionResult(success=True, message="\n".join(["|wJournal entries:|n", *lines]))


@dataclass
class ReadJournalEntryAction(_BaseJournalAction):
    """Read one journal entry and the titles of its responses. It changes nothing."""

    key: str = "read_journal_entry"
    name: str = "Read Journal Entry"
    icon: str = "feather"
    category: str = "journals"

    inputs: ClassVar[dict[str, InputKind]] = {"entry": Record(JournalEntryByNumber())}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.journals.services import entry_visible_via_bequest  # noqa: PLC0415

        entry: JournalEntry = kwargs["entry"]
        readable = _readable(actor)
        if not readable.filter(pk=entry.pk).exists() and not entry_visible_via_bequest(
            entry, _sheet_of(actor)
        ):
            return ActionResult(success=False, message=_MSG_ENTRY_NOT_FOUND)
        lines = [f"|w{_heading(entry)}|n", entry.body]
        lines.extend(
            f"  {answer.get_response_type_display()}: {_heading(answer)}"
            for answer in readable.filter(parent=entry)
        )
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ReflectInJournalAction(CreateJournalEntryAction):
    """Write an entry that reflects on a deed, a resonance or a Mire (#5124): the entry action
    with the target and the choice both required. The web sends them as ``reflect_*`` keys to
    ``create_journal_entry``."""

    key: str = "reflect_in_journal"
    name: str = "Reflect in Journal"
    icon: str = "feather"
    category: str = "journals"

    inputs: ClassVar[dict[str, InputKind]] = {
        **CreateJournalEntryAction.inputs,
        "on": Record(ReflectedOn()),
        "choice": Text(),
    }
