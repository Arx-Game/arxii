"""The technique picker actions (#4341, #5350): see what a manifesting technique can bring into
a fight, and choose what it brings.

A technique and an option are inputs: the web sends ``technique_id`` + ``option_id``, and telnet
(``manifest <technique>=<option>``) types their names. Both resolve against the character's own
known manifesting techniques and converge on
``world.magic.services.manifestation.set_character_manifestation``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ObjectDoesNotExist

from actions.base import Action
from actions.inputs.kinds import InputKind, Record
from actions.inputs.shapes import Shape
from actions.kwarg_parsing import id_kwarg
from actions.types import ActionContext, ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.companions.models import Companion
    from world.magic.models import Technique, TechniqueManifestOption
    from world.magic.types.manifestation import ManifestChoice

MSG_NO_SHEET = "You have no character sheet."


def choice_lines(choice: ManifestChoice) -> list[str]:
    """One technique's block: what it brings now, then each option."""
    lines = [f"|w{choice.technique_name}|n brings into a fight:"]
    for row in choice.options:
        chosen = choice.chosen is not None and choice.chosen.pk == row.option.pk
        if not row.available:
            lines.append(f"  {row.label} - unavailable: {row.reason}")
        elif chosen:
            lines.append(f"  {row.label} - chosen")
        else:
            lines.append(f"  {row.label}")
    return lines


def _sheet_of(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> CharacterSheet | None:
    try:
        return actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None


@dataclass(frozen=True)
class ManifestingTechnique(Shape):
    """A manifesting technique the actor knows, by its catalog name or her own name for it, or
    by its number on the web. The value is the ``Technique``."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.magic.services.manifestation import manifesting_technique_by_id  # noqa: PLC0415

        sheet = _sheet_of(actor)
        from world.magic.models import Technique  # noqa: PLC0415

        return (
            sheet is not None
            and isinstance(value, Technique)
            and manifesting_technique_by_id(sheet, value.pk) is not None
        )

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.magic.services.manifestation import manifesting_technique_named  # noqa: PLC0415

        sheet = _sheet_of(actor)
        found = None if sheet is None else manifesting_technique_named(sheet, text)
        return [] if found is None else [found]

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.magic.services.manifestation import manifesting_technique_by_id  # noqa: PLC0415

        sheet = _sheet_of(actor)
        technique_id = id_kwarg(raw_id)
        if sheet is None or technique_id is None:
            return None
        return manifesting_technique_by_id(sheet, technique_id)


@dataclass(frozen=True)
class ManifestPick:
    """An option of a technique, and the companion a name picked (None for the first of hers)."""

    option: TechniqueManifestOption
    companion: Companion | None = None

    def __str__(self) -> str:
        entity = self.option.being or self.option.archetype
        return str(entity.name) if entity is not None else str(self.option.pk)


@dataclass(frozen=True)
class ManifestOption(Shape):
    """What the chosen technique can bring: a being's or archetype's name, or the name of one of
    her own companions of an optioned archetype. The value is a ``ManifestPick``."""

    @property
    def reads(self) -> tuple[str, ...]:
        return ("technique",)

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        technique = bound.get("technique")
        return (
            isinstance(value, ManifestPick)
            and technique is not None
            and value.option.technique_id == technique.pk
        )

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.magic.services.manifestation import manifest_option_named  # noqa: PLC0415

        sheet = _sheet_of(actor)
        technique = bound.get("technique")
        if sheet is None or technique is None:
            return []
        found = manifest_option_named(sheet, technique, text)
        return [] if found is None else [ManifestPick(*found)]

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.magic.models import TechniqueManifestOption  # noqa: PLC0415

        option_id = id_kwarg(raw_id)
        option = (
            None
            if option_id is None
            else TechniqueManifestOption.objects.select_related("being", "archetype")
            .filter(pk=option_id)
            .first()
        )
        return None if option is None else ManifestPick(option)


@dataclass
class ListManifestChoicesAction(Action):
    """List each manifesting technique she knows with its options, the chosen one marked and the
    ones whose bond does not hold with the reason. A listing: it changes nothing."""

    key: str = "list_manifest_choices"
    name: str = "What Techniques Bring"
    icon: str = "list"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.magic.services.manifestation import manifest_choices_for  # noqa: PLC0415

        sheet = _sheet_of(actor)
        if sheet is None:
            return ActionResult(success=False, message=MSG_NO_SHEET)
        choices = manifest_choices_for(sheet)
        if not choices:
            return ActionResult(
                success=True, message="You know no technique that brings anyone into a fight."
            )
        lines: list[str] = []
        for choice in choices:
            lines.extend(choice_lines(choice))
        lines.append("Usage: manifest <technique>=<option>")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ManifestSetAction(Action):
    """Choose which bound being or companion a manifesting technique brings (#4341).

    inputs:
        technique: the technique's catalog or own name (``technique_id`` on the web).
        option: a being's, archetype's or own companion's name (``option_id`` on the web).
    """

    key: str = "manifest_set"
    name: str = "Choose What a Technique Brings"
    icon: str = "sparkles"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "technique": Record(ManifestingTechnique()),
        "option": Record(ManifestOption()),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.magic.exceptions import ManifestChoiceError  # noqa: PLC0415
        from world.magic.services.manifestation import set_character_manifestation  # noqa: PLC0415

        sheet = _sheet_of(actor)
        if sheet is None:
            return ActionResult(success=False, message=MSG_NO_SHEET)

        technique: Technique = kwargs["technique"]
        pick: ManifestPick = kwargs["option"]
        option, companion = pick.option, pick.companion
        try:
            row = set_character_manifestation(sheet, technique, option, companion)
        except ManifestChoiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        brought = (
            row.companion.name
            if row.companion is not None
            else str((option.being or option.archetype).name)
        )
        return ActionResult(
            success=True,
            message=f"{technique.name} will bring {brought} into a fight.",
            data={
                "technique_id": technique.pk,
                "option_id": option.pk,
                "companion_id": row.companion_id,
            },
        )
