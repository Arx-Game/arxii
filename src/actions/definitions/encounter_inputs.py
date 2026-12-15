"""What the encounter commands are typed with (#1494, #5350).

Each shape reads the rows of the encounter running in the actor's room, and only for the one
who may run it: anyone else is told nothing is found, so a name typed cannot be used to learn
who is in a fight or what a real name is. The web sends the same rows by number under the
input's usual ``<name>_id`` key.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.inputs.shapes import Shape
from actions.kwarg_parsing import id_kwarg
from world.character_sheets.models import CharacterSheet
from world.combat.constants import OpponentStatus
from world.combat.models import CombatOpponent, CombatParticipant
from world.scenes.models import Persona

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.combat.models import CombatEncounter


def encounter_run_by(actor: ObjectDB) -> CombatEncounter | None:  # noqa: OBJECTDB_PARAM
    """The active encounter in the actor's room, when the actor may run it."""
    from actions.definitions.gm_combat import (  # noqa: PLC0415
        _active_encounter_in_room,
        _actor_may_gm_encounter,
    )

    encounter = _active_encounter_in_room(actor)
    if encounter is None or not _actor_may_gm_encounter(actor, encounter):
        return None
    return encounter


def _digits(text: str) -> int | None:
    typed = text.strip().lstrip("#")
    return int(typed) if typed.isascii() and typed.isdigit() else None


@dataclass(frozen=True)
class EncounterOpponent(Shape):
    """A live opponent of the encounter the actor runs, by number or by its name."""

    def _rows(self, actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
        encounter = encounter_run_by(actor)
        if encounter is None:
            return CombatOpponent.objects.none()
        return CombatOpponent.objects.filter(encounter=encounter, status=OpponentStatus.ACTIVE)

    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        return (
            isinstance(value, CombatOpponent)
            and value.pk is not None
            and self._rows(actor).filter(pk=value.pk).exists()
        )

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        number = _digits(text)
        if number is not None:
            return list(self._rows(actor).filter(pk=number))
        return list(self._rows(actor).filter(name__iexact=text.strip()))

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        row_id = id_kwarg(raw_id)
        return None if row_id is None else self._rows(actor).filter(pk=row_id).first()


@dataclass(frozen=True)
class EncounterParticipant(Shape):
    """A fighter of the encounter the actor runs, by number or by their character's real name
    (the one running the fight is told who is who)."""

    def _rows(self, actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
        encounter = encounter_run_by(actor)
        if encounter is None:
            return CombatParticipant.objects.none()
        return CombatParticipant.objects.filter(encounter=encounter).select_related(
            "character_sheet__character"
        )

    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        return (
            isinstance(value, CombatParticipant)
            and value.pk is not None
            and self._rows(actor).filter(pk=value.pk).exists()
        )

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        from world.scenes.real_person import rows_by_real_name  # noqa: PLC0415

        number = _digits(text)
        if number is not None:
            return list(self._rows(actor).filter(pk=number))
        return list(rows_by_real_name(self._rows(actor), "character_sheet", text.strip()))

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        row_id = id_kwarg(raw_id)
        return None if row_id is None else self._rows(actor).filter(pk=row_id).first()


@dataclass(frozen=True)
class CharacterHere(Shape):
    """A character in the actor's room, as a character sheet.

    ``for_encounter`` reads it as a GM tool of the encounter the actor runs (a real name
    answers); otherwise as the actor knows the character, for a scene's GM or owner or staff
    (``who_may_run_scene``).
    """

    for_encounter: bool = False
    needs_room: ClassVar[bool] = True

    def _gated(self, actor: ObjectDB) -> bool:  # noqa: OBJECTDB_PARAM - the acting character
        if self.for_encounter:
            return encounter_run_by(actor) is not None
        from actions.definitions.duels import _actor_may_gm_scene  # noqa: PLC0415
        from world.scenes.place_services import ensure_scene_for_location  # noqa: PLC0415

        room = actor.location
        return room is not None and _actor_may_gm_scene(actor, ensure_scene_for_location(room))

    def _sheets(self, actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
        if not self._gated(actor):
            return CharacterSheet.objects.none()
        return CharacterSheet.objects.filter(character__db_location=actor.location)

    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        return (
            isinstance(value, CharacterSheet)
            and value.pk is not None
            and self._sheets(actor).filter(pk=value.pk).exists()
        )

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[CharacterSheet]:
        from commands.exceptions import CommandError  # noqa: PLC0415
        from commands.utils.gm_resolution import resolve_character_sheet_in_room  # noqa: PLC0415
        from world.scenes.real_person import sheet_in_room_for_gm_tool  # noqa: PLC0415

        if not self._gated(actor) or not text.strip():
            return []
        find = sheet_in_room_for_gm_tool if self.for_encounter else resolve_character_sheet_in_room
        try:
            return [find(actor, text.strip(), room=actor.location)]
        except CommandError:
            return []

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        row_id = id_kwarg(raw_id)
        return None if row_id is None else self._sheets(actor).filter(pk=row_id).first()


@dataclass(frozen=True)
class NamedNpc(Shape):
    """A face a story may stand as an opponent, by the exact name it is called (any case)."""

    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        return isinstance(value, Persona) and value.pk is not None

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        from world.scenes.known_faces import faces_named  # noqa: PLC0415

        return faces_named(text)

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        from world.scenes.known_faces import known_persona  # noqa: PLC0415

        return known_persona(raw_id)
