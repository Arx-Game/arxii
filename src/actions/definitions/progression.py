"""Progression actions — training allocation and unlock purchase.

All player-facing progression mutations converge on ``action.run()``; these
actions are thin wrappers around the existing service functions in
``world.skills.services``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.definitions.row_inputs import RowByNumber
from actions.inputs.kinds import Flag, InputKind, Number, Record, Target, sent_as
from actions.inputs.shapes import FaceScope, KnownFace, NamedRow, Shape
from actions.kwarg_parsing import id_kwarg
from actions.types import ActionResult, TargetType
from world.magic.models import Thread
from world.progression.models import ClassLevelUnlock
from world.skills.models import Skill, Specialization, TrainingAllocation
from world.species.models import Language

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.progression.types import DetailedUnlockEntry


_UNSET = object()

_OPERATION_ADD = "add"
_OPERATION_REMOVE = "remove"
_OPERATION_UPDATE = "update"

_KWARG_OPERATION = "operation"
_KWARG_SKILL_ID = "skill_id"
_KWARG_SPECIALIZATION_ID = "specialization_id"
_KWARG_AP_AMOUNT = "ap_amount"
_KWARG_MENTOR_PERSONA_ID = "mentor_persona_id"
_KWARG_ALLOCATION_ID = "allocation_id"
_KWARG_MENTOR = "mentor"
_KWARG_REQUEST = "request"
_KWARG_STUDENT = "student"
_KWARG_ACCOUNT = "account"


@dataclass
class ManageTrainingAction(Action):
    """Create, update, or remove a weekly training allocation.

    Training allocations reserve AP from the character's weekly budget; the
    weekly cron consumes the reserved AP and applies development. Because the
    allocation itself only reserves budget, this action costs no AP to manage.
    """

    key: str = "manage_training"
    name: str = "Manage Training"
    icon: str = "book-open"
    category: str = "progression"
    target_type: TargetType = TargetType.SELF
    ap_cost: int = 0

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.models import Persona  # noqa: PLC0415
        from world.skills.models import (  # noqa: PLC0415
            Skill,
            Specialization,
            TrainingAllocation,
        )
        from world.skills.services import (  # noqa: PLC0415
            create_training_allocation,
            remove_training_allocation,
            update_training_allocation,
        )

        operation = kwargs.get(_KWARG_OPERATION)

        try:
            if operation == _OPERATION_ADD:
                return self._add(actor, kwargs, Skill, Specialization, create_training_allocation)
            if operation == _OPERATION_UPDATE:
                return self._update(
                    actor, kwargs, TrainingAllocation, Persona, update_training_allocation
                )
            if operation == _OPERATION_REMOVE:
                return self._remove(actor, kwargs, TrainingAllocation, remove_training_allocation)
        except Skill.DoesNotExist:
            return ActionResult(success=False, message="No such skill.")
        except Specialization.DoesNotExist:
            return ActionResult(success=False, message="No such specialization.")
        except TrainingAllocation.DoesNotExist:
            return ActionResult(success=False, message="No such training allocation.")
        except Persona.DoesNotExist:
            return ActionResult(success=False, message="No such mentor.")
        except ValueError as exc:
            # #3657 tranche 12: an unknown id used to answer with the ORM's own
            # "TrainingAllocation matching query does not exist." line.
            if hasattr(exc, "user_message"):
                msg: str = str(exc.user_message)
            else:
                msg = str(exc)
            return ActionResult(success=False, message=msg)

        return ActionResult(
            success=False,
            message=(
                "Invalid or missing operation. "
                f"Expected '{_OPERATION_ADD}', '{_OPERATION_UPDATE}', or '{_OPERATION_REMOVE}'."
            ),
        )

    def _add(
        self,
        actor: ObjectDB,
        kwargs: dict[str, Any],
        skill_cls: type[Any],
        specialization_cls: type[Any],
        create_training_allocation: Any,
    ) -> ActionResult:
        """Create a new training allocation for skill or specialization."""
        skill_id = kwargs.get(_KWARG_SKILL_ID)
        specialization_id = kwargs.get(_KWARG_SPECIALIZATION_ID)

        has_skill = skill_id is not None
        has_specialization = specialization_id is not None
        if has_skill == has_specialization:
            return ActionResult(
                success=False,
                message="Provide exactly one of skill_id or specialization_id.",
            )

        ap_amount = kwargs.get(_KWARG_AP_AMOUNT)
        if ap_amount is None:
            return ActionResult(success=False, message="ap_amount is required.")

        if has_skill:
            skill = skill_cls.objects.get(pk=skill_id)
            specialization: Any = None
            target_name = skill.name
        else:
            skill = None
            specialization = specialization_cls.objects.get(pk=specialization_id)
            target_name = specialization.name

        mentor = self._resolve_mentor(kwargs.get(_KWARG_MENTOR_PERSONA_ID))
        allocation = create_training_allocation(
            character=actor,
            ap_amount=ap_amount,
            skill=skill,
            specialization=specialization,
            mentor=mentor,
        )
        return ActionResult(
            success=True,
            message=self._asked_line(allocation) or f"Training allocation set for {target_name}.",
            data={"allocation_id": allocation.pk},
        )

    @staticmethod
    def _asked_line(allocation: Any) -> str:
        """The line telling the student her mentor was asked, or "" when none was (#5326)."""
        from world.skills.mentoring import mentor_is_waiting  # noqa: PLC0415

        if not mentor_is_waiting(allocation):
            return ""
        name = allocation.mentor.name
        target = allocation.skill or allocation.specialization
        return (
            f"You ask {name} to teach you {target.name}. Your training waits until {name} agrees."
        )

    def _update(
        self,
        actor: ObjectDB,
        kwargs: dict[str, Any],
        training_allocation_cls: type[Any],
        persona_cls: type[Any],
        update_training_allocation: Any,
    ) -> ActionResult:
        """Update an existing training allocation owned by the actor."""
        allocation = training_allocation_cls.objects.get(pk=kwargs.get(_KWARG_ALLOCATION_ID))
        if allocation.character_id != actor.pk:
            return ActionResult(
                success=False,
                message="You can only update your own training allocations.",
            )

        update_kwargs: dict[str, Any] = {}
        ap_amount = kwargs.get(_KWARG_AP_AMOUNT)
        if ap_amount is not None:
            update_kwargs[_KWARG_AP_AMOUNT] = ap_amount
        if _KWARG_MENTOR_PERSONA_ID in kwargs:
            mentor_persona_id = kwargs.get(_KWARG_MENTOR_PERSONA_ID)
            if mentor_persona_id is None:
                update_kwargs[_KWARG_MENTOR] = None
            elif isinstance(mentor_persona_id, persona_cls):
                update_kwargs[_KWARG_MENTOR] = mentor_persona_id
            else:
                update_kwargs[_KWARG_MENTOR] = persona_cls.objects.get(
                    pk=mentor_persona_id,
                )

        asked_before = allocation.mentor_id
        allocation = update_training_allocation(allocation, **update_kwargs)
        asked_line = self._asked_line(allocation) if allocation.mentor_id != asked_before else ""
        return ActionResult(
            success=True,
            message=asked_line or "Training allocation updated.",
            data={"allocation_id": allocation.pk},
        )

    def _remove(
        self,
        actor: ObjectDB,
        kwargs: dict[str, Any],
        training_allocation_cls: type[Any],
        remove_training_allocation: Any,
    ) -> ActionResult:
        """Remove an existing training allocation owned by the actor."""
        allocation_id = kwargs.get(_KWARG_ALLOCATION_ID)
        allocation = training_allocation_cls.objects.get(pk=allocation_id)
        if allocation.character_id != actor.pk:
            return ActionResult(
                success=False,
                message="You can only remove your own training allocations.",
            )
        remove_training_allocation(allocation)
        return ActionResult(
            success=True,
            message="Training allocation removed.",
            data={"allocation_id": allocation_id},
        )

    def _resolve_mentor(self, mentor_persona_id: Any) -> Any:
        """Resolve a mentor kwarg to a Persona, None, or no mentor."""
        from world.scenes.known_faces import known_persona  # noqa: PLC0415
        from world.scenes.models import Persona  # noqa: PLC0415

        if mentor_persona_id is None:
            return None
        if isinstance(mentor_persona_id, Persona):
            return mentor_persona_id
        mentor = known_persona(mentor_persona_id)
        if mentor is None:
            raise Persona.DoesNotExist
        return mentor


_KWARG_ANSWER = "answer"
_ANSWER_ACCEPT = "accept"
_ANSWER_DECLINE = "decline"
_ANSWER_STOP = "stop"


@dataclass
class AnswerMentoringAction(Action):
    """Answer a student's request to be taught, or stop teaching a student (#5326).

    The mentor answers as an account, not as one character: the account that plays the
    mentor's character now (a game master who holds an NPC answers for it), the account that
    created her roster entry when nobody plays her, or staff. ``world.skills.mentoring`` holds
    that one rule and the three answers. Telnet and the web both reach it here.

    Kwargs: ``answer`` (``accept``, ``decline`` or ``stop``), ``allocation_id``, and
    ``account``, which only server code supplies (the web view passes the requester; telnet
    leaves it out and the actor's own account answers).
    """

    key: str = "answer_mentoring"
    name: str = "Answer Mentoring"
    icon: str = "graduation-cap"
    category: str = "progression"
    target_type: TargetType = TargetType.SELF
    ap_cost: int = 0

    def execute(
        self,
        actor: ObjectDB | None,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from commands.utils.gm_resolution import resolve_account_or_none  # noqa: PLC0415
        from world.skills.mentoring import (  # noqa: PLC0415
            MentoringError,
            accept_mentoring,
            decline_mentoring,
            stop_mentoring,
        )
        from world.skills.models import TrainingAllocation  # noqa: PLC0415

        account = kwargs.get("account")
        if account is None and actor is not None:
            account = resolve_account_or_none(actor)
        if account is None:
            return ActionResult(success=False, message="You must be logged in to answer.")
        answers = {
            _ANSWER_ACCEPT: (accept_mentoring, "You agree to teach {student} {skill}."),
            _ANSWER_DECLINE: (decline_mentoring, "You decline to teach {student} {skill}."),
            _ANSWER_STOP: (stop_mentoring, "You stop teaching {student} {skill}."),
        }
        answer = answers.get(kwargs.get(_KWARG_ANSWER))
        if answer is None:
            return ActionResult(
                success=False,
                message=(
                    f"Invalid or missing answer. Expected '{_ANSWER_ACCEPT}', "
                    f"'{_ANSWER_DECLINE}', or '{_ANSWER_STOP}'."
                ),
            )
        allocation = TrainingAllocation.objects.filter(
            pk=kwargs.get(_KWARG_ALLOCATION_ID), mentor__isnull=False
        ).first()
        if allocation is None:
            return ActionResult(success=False, message="No such mentoring request.")
        service, line = answer
        try:
            outcome = service(allocation, account)
        except MentoringError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=line.format(student=outcome.student_name, skill=outcome.skill_name),
            data={"allocation_id": allocation.pk},
        )


@dataclass
class PurchaseUnlockAction(Action):
    """Purchase a class-level, thread XP-lock, skill-breakthrough, or language-breakthrough
    unlock with XP.

    All four unlock types spend account XP through their respective service
    functions; this action is a thin action.run() wrapper around them.
    """

    key: str = "purchase_unlock"
    name: str = "Purchase Unlock"
    icon: str = "lock-open"
    category: str = "progression"
    target_type: TargetType = TargetType.SELF
    ap_cost: int = 0

    _UNLOCK_TYPE_CLASS_LEVEL = "class_level"
    _UNLOCK_TYPE_THREAD_XP_LOCK = "thread_xp_lock"
    _UNLOCK_TYPE_SKILL_BREAKTHROUGH = "skill_breakthrough"
    _UNLOCK_TYPE_LANGUAGE_BREAKTHROUGH = "language_breakthrough"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
        from world.magic.exceptions import (  # noqa: PLC0415
            AnchorCapExceeded,
            InvalidImbueAmount,
            XPInsufficient,
        )
        from world.magic.models import Thread  # noqa: PLC0415
        from world.magic.types.alterations import AlterationGateError  # noqa: PLC0415
        from world.progression.models import ClassLevelUnlock  # noqa: PLC0415
        from world.skills.models import Skill  # noqa: PLC0415
        from world.species.models import Language  # noqa: PLC0415

        unlock_type = kwargs.get("unlock_type")

        try:
            if unlock_type == self._UNLOCK_TYPE_CLASS_LEVEL:
                return self._purchase_class_level(actor, kwargs)
            if unlock_type == self._UNLOCK_TYPE_THREAD_XP_LOCK:
                return self._purchase_thread_xp_lock(actor, kwargs)
            if unlock_type == self._UNLOCK_TYPE_SKILL_BREAKTHROUGH:
                return self._purchase_skill_breakthrough(actor, kwargs)
            if unlock_type == self._UNLOCK_TYPE_LANGUAGE_BREAKTHROUGH:
                return self._purchase_language_breakthrough(actor, kwargs)
        except (
            ClassLevelUnlock.DoesNotExist,
            Thread.DoesNotExist,
            Skill.DoesNotExist,
            Language.DoesNotExist,
        ) as exc:
            # #3657 tranche 12: an unknown id used to answer with the ORM's own
            # "ClassLevelUnlock matching query does not exist." line.
            no_such = {
                ClassLevelUnlock.DoesNotExist: "No such class-level unlock.",
                Thread.DoesNotExist: "No such thread.",
                Skill.DoesNotExist: "No such skill.",
                Language.DoesNotExist: "No such language.",
            }
            return ActionResult(success=False, message=no_such[type(exc)])
        except (
            CharacterSheet.DoesNotExist,
            AlterationGateError,
            InvalidImbueAmount,
            AnchorCapExceeded,
            XPInsufficient,
            ValueError,
            TypeError,
        ) as exc:
            if hasattr(exc, "user_message"):
                msg: str = str(exc.user_message)
            else:
                msg = str(exc)
            return ActionResult(success=False, message=msg)

        return ActionResult(
            success=False,
            message=(
                "Invalid or missing unlock_type. "
                f"Expected '{self._UNLOCK_TYPE_CLASS_LEVEL}', "
                f"'{self._UNLOCK_TYPE_THREAD_XP_LOCK}', "
                f"'{self._UNLOCK_TYPE_SKILL_BREAKTHROUGH}', or "
                f"'{self._UNLOCK_TYPE_LANGUAGE_BREAKTHROUGH}'."
            ),
        )

    def _purchase_class_level(
        self,
        actor: ObjectDB,
        kwargs: dict[str, Any],
    ) -> ActionResult:
        """Purchase a class-level unlock for the actor."""
        from world.progression.models import ClassLevelUnlock  # noqa: PLC0415
        from world.progression.services.spends import spend_xp_on_unlock  # noqa: PLC0415

        class_level_unlock_id = kwargs.get("class_level_unlock_id")
        if class_level_unlock_id is None:
            return ActionResult(success=False, message="class_level_unlock_id is required.")
        unlock_target = ClassLevelUnlock.objects.get(pk=class_level_unlock_id)
        success, message, unlock = spend_xp_on_unlock(actor, unlock_target)
        if not success:
            return ActionResult(success=False, message=message)
        return ActionResult(
            success=True,
            message=message,
            data={
                "unlock_type": self._UNLOCK_TYPE_CLASS_LEVEL,
                "unlock_id": unlock.pk,
            },
        )

    def _purchase_thread_xp_lock(
        self,
        actor: ObjectDB,
        kwargs: dict[str, Any],
    ) -> ActionResult:
        """Purchase an XP-locked level boundary on a thread owned by the actor."""
        from world.magic.models import Thread  # noqa: PLC0415
        from world.magic.services.threads import cross_thread_xp_lock  # noqa: PLC0415

        thread_id = kwargs.get("thread_id")
        if thread_id is None:
            return ActionResult(success=False, message="thread_id is required.")
        thread = Thread.objects.get(pk=thread_id)
        character_sheet = actor.sheet_data
        if thread.owner_id != character_sheet.pk:
            return ActionResult(
                success=False, message="You can only purchase unlocks for your own threads."
            )
        boundary_level = kwargs.get("boundary_level")
        if boundary_level is None:
            return ActionResult(success=False, message="boundary_level is required.")
        thread_level_unlock = cross_thread_xp_lock(character_sheet, thread, int(boundary_level))
        return ActionResult(
            success=True,
            message=f"Thread boundary {boundary_level} unlocked.",
            data={
                "unlock_type": self._UNLOCK_TYPE_THREAD_XP_LOCK,
                "thread_level_unlock_id": thread_level_unlock.pk,
                "thread_id": thread.pk,
                "boundary_level": boundary_level,
            },
        )

    def _purchase_skill_breakthrough(
        self,
        actor: ObjectDB,
        kwargs: dict[str, Any],
    ) -> ActionResult:
        """Purchase a skill's XP-boundary breakthrough for the actor (#2115)."""
        from world.skills.models import Skill  # noqa: PLC0415
        from world.skills.services import purchase_skill_breakthrough  # noqa: PLC0415

        skill_id = kwargs.get("skill_id")
        if skill_id is None:
            return ActionResult(success=False, message="skill_id is required.")
        skill = Skill.objects.get(pk=skill_id)
        success, message = purchase_skill_breakthrough(actor, skill)
        if not success:
            return ActionResult(success=False, message=message)
        return ActionResult(
            success=True,
            message=message,
            data={
                "unlock_type": self._UNLOCK_TYPE_SKILL_BREAKTHROUGH,
                "skill_id": skill.pk,
            },
        )

    def _purchase_language_breakthrough(
        self,
        actor: ObjectDB,
        kwargs: dict[str, Any],
    ) -> ActionResult:
        """Clear the XP lock the actor's language training is parked at (#4090)."""
        from world.species.language_progression import (  # noqa: PLC0415
            purchase_language_breakthrough,
        )
        from world.species.models import Language  # noqa: PLC0415

        language_id = kwargs.get("language_id")
        if language_id is None:
            return ActionResult(success=False, message="language_id is required.")
        language = Language.objects.get(pk=language_id)
        success, message = purchase_language_breakthrough(actor.sheet_data, language)
        if not success:
            return ActionResult(success=False, message=message)
        return ActionResult(
            success=True,
            message=message,
            data={
                "unlock_type": self._UNLOCK_TYPE_LANGUAGE_BREAKTHROUGH,
                "language_id": language.pk,
            },
        )


# -- the telnet face: thin actions over the three above (#5350) --------------------------


def _own_allocations(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    from world.skills.models import TrainingAllocation  # noqa: PLC0415

    return TrainingAllocation.objects.filter(character_id=actor.pk)


def _all_skills(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    return Skill.objects.all()


def _all_specializations(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    return Specialization.objects.all()


def _all_languages(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    return Language.objects.all()


def _all_class_unlocks(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    return ClassLevelUnlock.objects.all()


def _own_threads(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    sheet = actor.character_sheet
    return Thread.objects.filter(owner=sheet) if sheet is not None else Thread.objects.none()


SKILL = NamedRow(Skill, _all_skills)
SPECIALIZATION = NamedRow(Specialization, _all_specializations)
LANGUAGE = NamedRow(Language, _all_languages)
OWN_ALLOCATION = RowByNumber(TrainingAllocation, _own_allocations)
CLASS_UNLOCK = RowByNumber(ClassLevelUnlock, _all_class_unlocks)
OWN_THREAD = RowByNumber(Thread, _own_threads)
MENTOR = KnownFace(FaceScope.RECORD)


@dataclass(frozen=True)
class MentoringChoice:
    """A mentoring request or student as the list shows it: the allocation it is, and the line
    that tells two apart."""

    allocation_id: int
    label: str

    def __str__(self) -> str:
        return self.label


def _mentoring_rows(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> Any:
    """The actor's account's mentoring lists, or None when no account plays her."""
    from commands.utils.gm_resolution import resolve_account_or_none  # noqa: PLC0415
    from world.skills.mentoring import mentoring_for_account  # noqa: PLC0415

    account = resolve_account_or_none(actor)
    return None if account is None else mentoring_for_account(account)


def _request_label(row: Any) -> str:
    return (
        f"{row.student_name} asks {row.mentor_name} to teach {row.student_pronoun} {row.skill_name}"
    )


def _student_label(row: Any) -> str:
    return f"{row.student_name} ({row.skill_name})"


@dataclass(frozen=True)
class MentoringRequest(Shape):
    """A request to teach that waits on the actor's account, by its number in the list
    ``train skill requests`` prints. The web sends the allocation's number as
    ``allocation_id``. The value is a ``MentoringChoice``."""

    def _rows(self, actor: ObjectDB) -> list[Any]:  # noqa: OBJECTDB_PARAM - the acting character
        rows = _mentoring_rows(actor)
        return [] if rows is None else list(rows.requests)

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, MentoringChoice) and any(
            row.allocation_id == value.allocation_id for row in self._rows(actor)
        )

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        typed = text.strip().lstrip("#")
        rows = self._rows(actor)
        if not (typed.isascii() and typed.isdigit()) or not 1 <= int(typed) <= len(rows):
            return []
        row = rows[int(typed) - 1]
        return [MentoringChoice(row.allocation_id, _request_label(row))]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        rows = self._rows(actor)
        return [MentoringChoice(row.allocation_id, _request_label(row)) for row in rows]

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        allocation_id = id_kwarg(raw_id)
        return next(
            (
                MentoringChoice(row.allocation_id, _request_label(row))
                for row in self._rows(actor)
                if row.allocation_id == allocation_id
            ),
            None,
        )


@dataclass(frozen=True)
class TaughtStudent(Shape):
    """A student the actor's account teaches, by name, or ``<name>/<skill>`` for one who learns
    more than one skill from her. The web sends the allocation's number as ``allocation_id``.
    The value is a ``MentoringChoice``."""

    def _rows(self, actor: ObjectDB) -> list[Any]:  # noqa: OBJECTDB_PARAM - the acting character
        rows = _mentoring_rows(actor)
        return [] if rows is None else list(rows.students)

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, MentoringChoice) and any(
            row.allocation_id == value.allocation_id for row in self._rows(actor)
        )

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        name, _, skill = text.partition("/")
        name, skill = name.strip().lower(), skill.strip().lower()
        if not name:
            return []
        return [
            MentoringChoice(row.allocation_id, _student_label(row))
            for row in self._rows(actor)
            if row.student_name.lower() == name and (not skill or row.skill_name.lower() == skill)
        ]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        rows = self._rows(actor)
        return [MentoringChoice(row.allocation_id, _student_label(row)) for row in rows]

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        allocation_id = id_kwarg(raw_id)
        return next(
            (
                MentoringChoice(row.allocation_id, _student_label(row))
                for row in self._rows(actor)
                if row.allocation_id == allocation_id
            ),
            None,
        )


def _mentor_kwargs(kwargs: dict[str, Any]) -> dict[str, Any]:
    """The mentor the line named, in the key ``ManageTrainingAction`` reads."""
    mentor = kwargs.get("mentor")
    return {} if mentor is None else {_KWARG_MENTOR_PERSONA_ID: mentor.persona}


@dataclass
class _TrainingVerb(ManageTrainingAction):
    """The telnet verbs of ``train skill``: one thin action each over ``manage_training``."""

    operation: ClassVar[str] = ""

    def _manage(
        self, actor: ObjectDB, context: ActionContext | None, **kwargs: Any
    ) -> ActionResult:
        return ManageTrainingAction.execute(
            self, actor, context, operation=self.operation, **kwargs
        )


@dataclass
class AddSkillTrainingAction(_TrainingVerb):
    """Train a skill this week: reserve action points for it, with a mentor if you name one."""

    key: str = "add_skill_training"
    name: str = "Train a Skill"
    operation: ClassVar[str] = _OPERATION_ADD

    inputs: ClassVar[dict[str, InputKind]] = {
        "skill": Record(SKILL),
        "mentor": Target(MENTOR, optional=True, kwarg_for_web="mentor_persona_id"),
        "ap": Number(minimum=1),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        return self._manage(
            actor,
            context,
            skill_id=kwargs["skill"].pk,
            ap_amount=kwargs["ap"],
            **_mentor_kwargs(kwargs),
        )


@dataclass
class AddSpecializationTrainingAction(_TrainingVerb):
    """Train a specialization this week: reserve action points for it."""

    key: str = "add_specialization_training"
    name: str = "Train a Specialization"
    operation: ClassVar[str] = _OPERATION_ADD

    inputs: ClassVar[dict[str, InputKind]] = {
        "specialization": Record(SPECIALIZATION),
        "mentor": Target(MENTOR, optional=True, kwarg_for_web="mentor_persona_id"),
        "ap": Number(minimum=1),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        return self._manage(
            actor,
            context,
            specialization_id=kwargs["specialization"].pk,
            ap_amount=kwargs["ap"],
            **_mentor_kwargs(kwargs),
        )


@dataclass
class UpdateTrainingAction(_TrainingVerb):
    """Change the action points or the mentor of one of your training allocations. Leaving the
    mentor out keeps it; ``nomentor`` takes it away."""

    key: str = "update_training"
    name: str = "Update Training"
    operation: ClassVar[str] = _OPERATION_UPDATE

    inputs: ClassVar[dict[str, InputKind]] = {
        "allocation": Record(OWN_ALLOCATION),
        "mentor": Target(MENTOR, optional=True, kwarg_for_web="mentor_persona_id"),
        "ap": Number(minimum=1, optional=True),
        "nomentor": sent_as("clear_mentor", Flag()),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        changes: dict[str, Any] = _mentor_kwargs(kwargs)
        if kwargs.get("nomentor"):
            changes[_KWARG_MENTOR_PERSONA_ID] = None
        if kwargs.get("ap") is not None:
            changes[_KWARG_AP_AMOUNT] = kwargs["ap"]
        return self._manage(actor, context, allocation_id=kwargs["allocation"].pk, **changes)


@dataclass
class RemoveTrainingAction(_TrainingVerb):
    """Remove one of your training allocations."""

    key: str = "remove_training"
    name: str = "Remove Training"
    operation: ClassVar[str] = _OPERATION_REMOVE

    inputs: ClassVar[dict[str, InputKind]] = {"allocation": Record(OWN_ALLOCATION)}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        return self._manage(actor, context, allocation_id=kwargs["allocation"].pk)


@dataclass
class ListTrainingAction(Action):
    """Your weekly training allocations and the action points they leave. A listing."""

    key: str = "list_training"
    name: str = "Your Training"
    icon: str = "book-open"
    category: str = "progression"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.action_points.models import ActionPointConfig  # noqa: PLC0415
        from world.skills.services import (  # noqa: PLC0415
            remaining_weekly_training_ap,
            skills_at_boundary,
        )

        allocations = list(
            TrainingAllocation.objects.filter(character_id=actor.pk).select_related(
                "skill", "specialization", "mentor"
            )
        )
        gated_skill_ids = {prospect.skill.pk for prospect in skills_at_boundary(actor)}
        total_ap = sum(allocation.ap_amount for allocation in allocations)
        weekly_budget = ActionPointConfig.get_weekly_regen()
        remaining = remaining_weekly_training_ap(actor.pk)
        lines = [f"Weekly training budget: {total_ap}/{weekly_budget} AP used ({remaining} left)"]
        if not allocations:
            lines.append("No training allocations set.")
        else:
            lines.extend(_allocation_line(each, gated_skill_ids) for each in allocations)
        return ActionResult(success=True, message="\n".join(lines))


def _allocation_line(allocation: Any, gated_skill_ids: set[int]) -> str:
    """One allocation's listing line: target, AP, mentor, and a plateau note."""
    from world.skills.mentoring import mentor_is_waiting  # noqa: PLC0415

    plateau = ""
    if allocation.skill is not None:
        target = allocation.skill.name
        if allocation.skill.pk in gated_skill_ids:
            plateau = " [at threshold: breakthrough required]"
    else:
        target = allocation.specialization.name
    mentor = ""
    if allocation.mentor is not None:
        name = allocation.mentor.name
        mentor = (
            f" (mentor: {name}, waiting for {name} to agree)"
            if mentor_is_waiting(allocation)
            else f" (mentor: {name})"
        )
    return f"[{allocation.pk}] {target}: {allocation.ap_amount} AP{mentor}{plateau}"


@dataclass
class ListMentoringRequestsAction(Action):
    """Who asked your account to teach, and who it teaches. A listing."""

    key: str = "list_mentoring_requests"
    name: str = "Mentoring Requests"
    icon: str = "graduation-cap"
    category: str = "progression"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        rows = _mentoring_rows(actor)
        if rows is None:
            return ActionResult(
                success=False, message="You must be logged in to answer mentoring requests."
            )
        lines: list[str] = []
        if rows.requests:
            lines.append("Asked to teach:")
            lines.extend(
                f"  {number}. {_request_label(row)}"
                for number, row in enumerate(rows.requests, start=1)
            )
        if rows.students:
            lines.append("Teaching:")
            lines.extend(
                f"  {row.mentor_name} teaches {row.student_name} {row.skill_name}"
                for row in rows.students
            )
        if not lines:
            lines.append("Nobody has asked you to teach, and you teach nobody.")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class _MentoringAnswer(AnswerMentoringAction):
    """One answer to a mentoring request, as the telnet verbs say it."""

    answer: ClassVar[str] = ""

    def execute(
        self, actor: ObjectDB | None, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        return AnswerMentoringAction.execute(
            self,
            actor,
            context,
            answer=self.answer,
            allocation_id=(kwargs.get(_KWARG_REQUEST) or kwargs[_KWARG_STUDENT]).allocation_id,
            **({_KWARG_ACCOUNT: kwargs[_KWARG_ACCOUNT]} if _KWARG_ACCOUNT in kwargs else {}),
        )


@dataclass
class AcceptMentoringAction(_MentoringAnswer):
    """Agree to teach the student of request number ``request`` in ``train skill requests``."""

    key: str = "accept_mentoring"
    name: str = "Accept Mentoring"
    answer: ClassVar[str] = _ANSWER_ACCEPT

    inputs: ClassVar[dict[str, InputKind]] = {
        "request": Record(MentoringRequest(), kwarg_for_web="allocation_id")
    }


@dataclass
class DeclineMentoringAction(_MentoringAnswer):
    """Decline to teach the student of request number ``request``."""

    key: str = "decline_mentoring"
    name: str = "Decline Mentoring"
    answer: ClassVar[str] = _ANSWER_DECLINE

    inputs: ClassVar[dict[str, InputKind]] = {
        "request": Record(MentoringRequest(), kwarg_for_web="allocation_id")
    }


@dataclass
class StopMentoringAction(_MentoringAnswer):
    """Stop teaching a student."""

    key: str = "stop_mentoring"
    name: str = "Stop Mentoring"
    answer: ClassVar[str] = _ANSWER_STOP

    inputs: ClassVar[dict[str, InputKind]] = {
        "student": Record(TaughtStudent(), kwarg_for_web="allocation_id")
    }


@dataclass
class _UnlockVerb(PurchaseUnlockAction):
    """One kind of unlock, as the telnet verbs buy it: a thin action over ``purchase_unlock``."""

    unlock_type: ClassVar[str] = ""

    def _buy(self, actor: ObjectDB, context: ActionContext | None, **kwargs: Any) -> ActionResult:
        return PurchaseUnlockAction.execute(
            self, actor, context, unlock_type=self.unlock_type, **kwargs
        )


@dataclass
class PurchaseClassUnlockAction(_UnlockVerb):
    """Buy a class-level unlock with XP."""

    key: str = "purchase_class_unlock"
    name: str = "Purchase Class Unlock"
    unlock_type: ClassVar[str] = "class_level"

    inputs: ClassVar[dict[str, InputKind]] = {"unlock": Record(CLASS_UNLOCK)}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        return self._buy(actor, context, class_level_unlock_id=kwargs["unlock"].pk)


@dataclass
class PurchaseThreadUnlockAction(_UnlockVerb):
    """Buy a thread's XP-locked level boundary."""

    key: str = "purchase_thread_unlock"
    name: str = "Purchase Thread Unlock"
    unlock_type: ClassVar[str] = "thread_xp_lock"

    inputs: ClassVar[dict[str, InputKind]] = {
        "thread": Record(OWN_THREAD),
        "level": Number(minimum=1),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        return self._buy(
            actor, context, thread_id=kwargs["thread"].pk, boundary_level=kwargs["level"]
        )


@dataclass
class PurchaseSkillBreakthroughAction(_UnlockVerb):
    """Buy a skill's breakthrough, clearing an XP-boundary plateau so training resumes."""

    key: str = "purchase_skill_breakthrough"
    name: str = "Purchase Skill Breakthrough"
    unlock_type: ClassVar[str] = "skill_breakthrough"

    inputs: ClassVar[dict[str, InputKind]] = {"skill": Record(SKILL)}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        return self._buy(actor, context, skill_id=kwargs["skill"].pk)


@dataclass
class PurchaseLanguageBreakthroughAction(_UnlockVerb):
    """Buy a language's breakthrough, clearing the XP lock its training is parked at."""

    key: str = "purchase_language_breakthrough"
    name: str = "Purchase Language Breakthrough"
    unlock_type: ClassVar[str] = "language_breakthrough"

    inputs: ClassVar[dict[str, InputKind]] = {"language": Record(LANGUAGE)}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        return self._buy(actor, context, language_id=kwargs["language"].pk)


_RECENT_XP_TRANSACTION_COUNT = 5
_AVAILABLE_KEY = "available"
_LOCKED_KEY = "locked"
_UNLOCK_KEY = "unlock"
_XP_COST_KEY = "xp_cost"
_REQUIREMENTS_MET_KEY = "requirements_met"
_FAILED_REQUIREMENTS_KEY = "failed_requirements"


def _unlock_listing_lines(character: Any) -> list[str]:
    """Render the caller's XP balance/history, then available unlocks."""
    from world.progression.services.spends import (  # noqa: PLC0415
        get_available_unlocks_for_character,
    )

    try:
        sheet = character.sheet_data
    except AttributeError:
        sheet = None

    available = get_available_unlocks_for_character(character)
    entries = list(available[_AVAILABLE_KEY]) + list(available[_LOCKED_KEY])

    lines = _render_xp_balance(character)
    lines.append("Available progression unlocks:")
    lines.extend(_render_class_unlock_entries(entries))
    if sheet is not None:
        lines.extend(_render_thread_unlocks(sheet, has_entries=bool(entries)))
    lines.extend(_render_skill_breakthroughs(character, has_entries=bool(entries)))
    if sheet is not None:
        lines.extend(_render_language_breakthroughs(sheet))

    return lines


def _render_xp_balance(character: Any) -> list[str]:
    """Return the caller's XP balance + last-5 XPTransaction lines (#2122).

    Mirrors ``CmdKudos._show_balance``'s account-scoped lookup pattern so telnet
    players don't have to trigger a failed purchase just to see what they have.
    """
    from world.progression.models import (  # noqa: PLC0415
        ExperiencePointsData,
        XPTransaction,
    )
    from world.progression.services.xp_ledger import locked_xp_available  # noqa: PLC0415
    from world.roster.selectors import get_account_for_character  # noqa: PLC0415

    account = get_account_for_character(character)
    if account is None:
        return ["XP available: 0 (no active character on the roster)", ""]

    points = ExperiencePointsData.objects.filter(account=account).first()
    locked = locked_xp_available(character.sheet_data)
    available = locked + (points.current_available if points else 0)
    suffix = f" ({locked} locked from creation)" if locked else ""
    lines = [f"XP available: {available}{suffix}"]

    recent = XPTransaction.objects.filter(account=account)[:_RECENT_XP_TRANSACTION_COUNT]
    if recent:
        lines.append("Recent XP transactions:")
        lines.extend(
            f"  {'+' if txn.amount >= 0 else ''}{txn.amount} XP — "
            f"{txn.get_reason_display()} ({txn.transaction_date:%Y-%m-%d})"
            for txn in recent
        )
    lines.append("")
    return lines


def _render_class_unlock_entries(entries: list[DetailedUnlockEntry]) -> list[str]:
    """Return rendered lines for class-level unlocks."""
    if not entries:
        return ["No class-level unlocks available."]
    lines: list[str] = []
    for entry in entries:
        unlock = entry[_UNLOCK_KEY]
        failed = entry.get(_FAILED_REQUIREMENTS_KEY, [])
        status = "" if entry[_REQUIREMENTS_MET_KEY] else " (locked)"
        reason = "; ".join(failed) if failed else ""
        lines.append(
            f"[class] {unlock.character_class.name} level {unlock.target_level}: "
            f"{entry[_XP_COST_KEY]} XP{status}"
        )
        if reason:
            lines.append(f"        {reason}")
    return lines


def _render_thread_unlocks(
    sheet: Any,
    *,
    has_entries: bool,
) -> list[str]:
    """Return rendered lines for thread XP-lock boundaries."""
    from world.magic.services.threads import near_xp_lock_threads  # noqa: PLC0415

    thread_prospects = near_xp_lock_threads(sheet)
    if not thread_prospects:
        if has_entries:
            return []
        return ["No thread XP-lock boundaries available."]
    lines = ["", "Thread XP-lock boundaries:"]
    for prospect in thread_prospects:
        thread = prospect.thread
        thread_name = thread.name or "Unnamed Thread"
        lines.append(
            f"[thread] {thread_name} level {prospect.boundary_level}: {prospect.xp_cost} XP"
        )
    return lines


def _render_skill_breakthroughs(
    character: Any,
    *,
    has_entries: bool,
) -> list[str]:
    """Return rendered lines for skill XP-boundary breakthroughs (#2115)."""
    from world.skills.services import skills_at_boundary  # noqa: PLC0415

    prospects = skills_at_boundary(character)
    if not prospects:
        if has_entries:
            return []
        return ["No skill breakthroughs available."]
    lines = ["", "Skill breakthroughs:"]
    for prospect in prospects:
        # Skills display their true stored value (ADR-0193): rung 20 reads 20.
        rating = prospect.next_rating
        if prospect.authored:
            lines.append(
                f"[skill] {prospect.skill.name} breakthrough to {rating}: {prospect.xp_cost} XP"
            )
        else:
            lines.append(f"[skill] {prospect.skill.name} at threshold {rating}: not yet authored")
    return lines


def _render_language_breakthroughs(sheet: Any) -> list[str]:
    """Rendered lines for languages parked at an XP lock (#4090)."""
    from world.species.language_progression import languages_at_lock  # noqa: PLC0415

    prospects = languages_at_lock(sheet)
    if not prospects:
        return []
    lines = ["", "Language breakthroughs:"]
    for prospect in prospects:
        language_name = prospect.language.name
        lines.append(
            f"[language] {language_name} breakthrough to "
            f"{prospect.next_rating}: {prospect.xp_cost} XP"
        )
    return lines


@dataclass
class ListUnlocksAction(Action):
    """Your XP balance and history, then the class-level, thread XP-lock, skill-breakthrough and
    language-breakthrough unlocks you can buy. A listing."""

    key: str = "list_unlocks"
    name: str = "Progression Unlocks"
    icon: str = "lock-open"
    category: str = "progression"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        return ActionResult(success=True, message="\n".join(_unlock_listing_lines(actor)))
