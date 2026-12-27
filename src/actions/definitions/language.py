"""Language actions (#2993): sticky spoken-language switching + weekly training.

``SetLanguageAction`` flips the actor's sticky ``current_language`` (the
default a bare ``say`` speaks in) -- it never teaches, only requires the actor
already knows the tongue (fluency >= 1). ``TrainLanguageAction`` is the
weekly-gated dp-award session, mirroring ``TrainTechniqueAction``'s
teacher-vs-self-study split (`technique_training.py`) but against the
cumulative ``DevelopmentPoints``/``CharacterTraitValue`` fluency track instead
of a meter. Session dp rates come from ``LanguageTrainingConfig``
(`world.species.language_progression.get_language_training_config`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from evennia.utils.utils import iter_to_str

from actions.base import Action
from actions.errors import RefusalReason
from actions.inputs.kinds import InputKind, Record, Target
from actions.inputs.requirements import Miss, Requirement
from actions.inputs.shapes import NamedRow, PersonSeen
from actions.prerequisites import HasCharacterSheetPrerequisite, Prerequisite
from actions.types import ActionResult, PersonInput, TargetType, character_of
from world.species.models import Language

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext


def _all_languages(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    return Language.objects.all()


# A language, by its name (any case, else the start of one) or its number.
ANY_LANGUAGE = NamedRow(Language, _all_languages)


@dataclass(frozen=True)
class KnownTongue(Requirement):
    """The actor already knows the language (fluency 1 or more): speaking switches a sticky
    default and never teaches."""

    line: ClassVar[str] = "You do not know that language."

    def check(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
    ) -> Miss | None:
        from world.species.language_services import fluency_value  # noqa: PLC0415

        sheet = actor.character_sheet
        if sheet is not None and isinstance(value, Language) and fluency_value(sheet, value) >= 1:
            return None
        known = list(
            Language.objects.filter(
                trait__character_values__character=sheet, trait__character_values__value__gte=1
            )
            .order_by("name")
            .values_list("name", flat=True)
        )
        if not known:
            return (None, {})
        return (RefusalReason.CHOICES, {"choices": iter_to_str(known, endsep=", and")})


def _fluent_teacher(language: Language, teacher: PersonInput | ObjectDB | None) -> ObjectDB | None:
    """The bound ``teacher`` when they are FLUENT in ``language``.

    Silent fallback to ``None`` (self-study rates) whenever the teacher is left out or isn't
    fluent -- never a hard block (mirrors ``_co_present_teacher``,
    `technique_training.py:44`). That the teacher is here and seen is the input's shape.
    """
    teacher = character_of(teacher)
    if teacher is None:
        return None
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    try:
        teacher_sheet = teacher.sheet_data
    except ObjectDoesNotExist:
        return None

    from world.species.language_constants import FLUENT_GRANT_VALUE  # noqa: PLC0415
    from world.species.language_services import fluency_value  # noqa: PLC0415

    if fluency_value(teacher_sheet, language) < FLUENT_GRANT_VALUE:
        return None
    return teacher


@dataclass
class SetLanguageAction(Action):
    """Set (or reset) the actor's sticky spoken language.

    inputs:
        language: the ``Language`` to speak going forward, or left out to reset to the
            universal default. The actor must already know it (fluency >= 1) -- this action
            switches the sticky default, it never teaches. The web sends ``language_id``.
    """

    key: str = "set_language"
    name: str = "Set Language"
    icon: str = "chat"
    category: str = "communication"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "language": Record(ANY_LANGUAGE, optional=True, needs=(KnownTongue(),)),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        *,
        language: Language | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        sheet = actor.sheet_data

        if language is None:
            sheet.current_language = None
            sheet.save(update_fields=["current_language"])
            return ActionResult(success=True, message="You will now speak the universal tongue.")

        sheet.current_language = language
        sheet.save(update_fields=["current_language"])
        return ActionResult(success=True, message=f"You will now speak {language.name}.")


@dataclass
class TrainLanguageAction(Action):
    """Run one weekly language-training session.

    inputs:
        language: the ``Language`` to train (required; the web sends ``language_id``).
        teacher: optional person here whose sheet is FLUENT in the language. A teacher who
            is not fluent silently falls back to self-study rates -- never a hard block
            (mirrors ``TrainTechniqueAction``'s teacher resolution). The web sends
            ``teacher_persona_id``.
    """

    key: str = "train_language"
    name: str = "Train Language"
    icon: str = "book"
    category: str = "communication"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "language": Record(ANY_LANGUAGE),
        "teacher": Target(PersonSeen(not_self=True), optional=True),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        *,
        language: Language,
        teacher: PersonInput | ObjectDB | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.game_clock.week_services import get_current_game_week  # noqa: PLC0415
        from world.progression.models.rewards import (  # noqa: PLC0415
            DevelopmentPoints,
            DevelopmentTransaction,
        )
        from world.progression.types import DevelopmentSource, ProgressionReason  # noqa: PLC0415

        if language.trait_id is None:
            return ActionResult(
                success=False,
                message=f"You cannot train {language.name}.",
            )

        sheet = actor.sheet_data
        game_week = get_current_game_week()

        already_trained = DevelopmentTransaction.objects.filter(
            character_sheet=sheet,
            trait=language.trait,
            source__in=(DevelopmentSource.TRAINING, DevelopmentSource.PRACTICE),
            game_week=game_week,
        ).exists()
        if already_trained:
            return ActionResult(
                success=False,
                message=f"You've already studied {language.name} this week.",
            )

        teacher = _fluent_teacher(language, teacher)

        from world.species.language_services import fluency_value  # noqa: PLC0415

        if language.restricted and fluency_value(sheet, language) < 1 and teacher is None:
            return ActionResult(
                success=False,
                message=(
                    f"No one can teach you {language.name}, and it is not a tongue "
                    "you can puzzle out alone."
                ),
            )

        from world.species.language_progression import (  # noqa: PLC0415
            get_language_training_config,
        )

        config = get_language_training_config()
        if teacher is not None:
            amount = config.teacher_dp_per_session
            source = DevelopmentSource.TRAINING
        else:
            amount = config.self_study_dp_per_session
            source = DevelopmentSource.PRACTICE

        dev_tracker, _created = DevelopmentPoints.objects.get_or_create(
            character_sheet=sheet, trait=language.trait
        )
        level_ups = dev_tracker.award_points(amount)

        DevelopmentTransaction.objects.create(
            character_sheet=sheet,
            trait=language.trait,
            source=source,
            amount=amount,
            reason=ProgressionReason.SYSTEM_AWARD,
            game_week=game_week,
            description=f"Language training: {amount} dp for {language.name}",
        )

        from world.species.language_progression import language_lock_rating  # noqa: PLC0415

        breakthrough_rating = language_lock_rating(sheet, language)
        mode = "with a teacher" if teacher is not None else "through self-study"
        if breakthrough_rating is not None and not level_ups:
            # Parked at an authored XP lock: the session's dp dissipated in
            # award_points, so the message says what skills say at a plateau
            # (world.skills.services._boundary_message) instead of claiming a gain.
            message = f"You study {language.name} {mode}."
        else:
            message = f"You study {language.name} {mode}, gaining {amount} development points."
        if level_ups:
            _old_level, new_level = level_ups[-1]
            message += f" Your fluency deepens to {new_level}."
        if breakthrough_rating is not None:
            message += (
                f" Your {language.name} has reached {breakthrough_rating}. Training keeps it "
                "there until you unlock the breakthrough."
            )

        return ActionResult(
            success=True,
            message=message,
            data={
                "language_id": language.pk,
                "amount": amount,
                "self_study": teacher is None,
                "level_ups": level_ups,
                "breakthrough_rating": breakthrough_rating,
            },
        )
