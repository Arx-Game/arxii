"""What the companion commands are typed with (#1918, #5350).

``OwnCompanion`` finds one of the character's active companions by name or number, through the
cached handler. ``ARCHETYPE`` and ``OWNED_GIFT`` find the catalog row and the gift a bind names.
``PromotableOpponent`` finds a live opponent in the room a charm or a summon left to bind.
``OrderTarget``, ``OrderAlly`` and ``OrderAbility`` find what a companion is told to strike,
defend or use. Each action that reads a row's number reads it from ``<name>_id``, written by
the input's ``wire``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.inputs.shapes import NamedRow, Shape, best_named
from actions.kwarg_parsing import id_kwarg
from world.battles.constants import BattleParticipantStatus
from world.battles.models import BattleParticipant, BattleUnit
from world.combat.constants import OpponentStatus, ParticipantStatus
from world.combat.models import CombatOpponent, CombatParticipant
from world.companions.models import Companion, CompanionAbility, CompanionArchetype
from world.magic.models.gifts import CharacterGift, Gift

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

_PROMOTABLE = (OpponentStatus.ACTIVE, OpponentStatus.WON_OVER)


def _archetypes(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    return CompanionArchetype.objects.all()


def _owned_gifts(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    """The gifts the character knows, so a gift is never named that is not hers."""
    sheet = actor.character_sheet
    if sheet is None:
        return Gift.objects.none()
    return Gift.objects.filter(pk__in=CharacterGift.objects.filter(character=sheet).values("gift"))


ARCHETYPE = NamedRow(CompanionArchetype, _archetypes)
OWNED_GIFT = NamedRow(Gift, _owned_gifts)


@dataclass(frozen=True)
class OwnCompanion(Shape):
    """One of the character's active companions, by name or number."""

    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        return isinstance(value, Companion) and any(
            each.pk == value.pk for each in actor.companions.active()
        )

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        found = actor.companions.find(text.strip().lstrip("#"))
        if found is not None:
            return [found]
        return best_named(text, actor.companions.active(), lambda each: [each.name])

    def offered(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        bound: dict[str, Any],
    ) -> list[Any] | None:
        return list(actor.companions.active())

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        companion_id = id_kwarg(raw_id)
        return None if companion_id is None else actor.companions.find(str(companion_id))


@dataclass(frozen=True)
class PromotableOpponent(Shape):
    """A live opponent in the room that is bound-able: a summon, or a charmed enemy whose bind
    window is still open. One that is found but cannot be bound is not told apart from none."""

    def _rows(self, actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
        if actor.location is None:
            return CombatOpponent.objects.none()
        return CombatOpponent.objects.filter(
            objectdb__db_location=actor.location, status__in=_PROMOTABLE
        ).select_related("objectdb")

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
        rows = list(self._rows(actor).order_by("-pk"))
        typed = text.strip().lstrip("#")
        if typed.isascii() and typed.isdigit():
            by_number = [row for row in rows if row.pk == int(typed)]
            if by_number:
                return by_number
        return best_named(text, rows, lambda each: [each.name, each.objectdb.key])

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        row_id = id_kwarg(raw_id)
        return None if row_id is None else self._rows(actor).filter(pk=row_id).first()


def _own_encounters(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    sheet = actor.character_sheet
    return CombatParticipant.objects.filter(
        character_sheet=sheet, status=ParticipantStatus.ACTIVE
    ).values("encounter")


def _own_battles(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    sheet = actor.character_sheet
    return BattleParticipant.objects.filter(
        character_sheet=sheet, status=BattleParticipantStatus.ACTIVE
    ).values("battle")


@dataclass(frozen=True)
class OrderTarget(Shape):
    """What a companion is sent against: an opponent in the character's own fight, by name or
    number, or a unit in her own battle, by number."""

    def _opponents(self, actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
        return CombatOpponent.objects.filter(encounter__in=_own_encounters(actor))

    def _units(self, actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
        return BattleUnit.objects.filter(battle__in=_own_battles(actor))

    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        if isinstance(value, CombatOpponent):
            return self._opponents(actor).filter(pk=value.pk).exists()
        return isinstance(value, BattleUnit) and self._units(actor).filter(pk=value.pk).exists()

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        typed = text.strip().lstrip("#")
        if typed.isascii() and typed.isdigit():
            number = int(typed)
            found = self._opponents(actor).filter(pk=number).first()
            found = found or self._units(actor).filter(pk=number).first()
            return [] if found is None else [found]
        return best_named(text, self._opponents(actor), lambda each: [each.name])

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        row_id = id_kwarg(raw_id)
        if row_id is None:
            return None
        return (
            self._opponents(actor).filter(pk=row_id).first()
            or self._units(actor).filter(pk=row_id).first()
        )


@dataclass(frozen=True)
class OrderAlly(Shape):
    """An ally a companion is told to defend: a participant in the character's own fight, by
    the name she wears or by number, or one in her own battle, by number."""

    def _fighters(self, actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
        return CombatParticipant.objects.filter(
            encounter__in=_own_encounters(actor), status=ParticipantStatus.ACTIVE
        ).select_related("character_sheet__character")

    def _soldiers(self, actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
        return BattleParticipant.objects.filter(battle__in=_own_battles(actor))

    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        if isinstance(value, CombatParticipant):
            return self._fighters(actor).filter(pk=value.pk).exists()
        return (
            isinstance(value, BattleParticipant)
            and self._soldiers(actor).filter(pk=value.pk).exists()
        )

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        from world.scenes.name_search import rows_named  # noqa: PLC0415

        typed = text.strip().lstrip("#")
        if typed.isascii() and typed.isdigit():
            number = int(typed)
            found = self._fighters(actor).filter(pk=number).first()
            found = found or self._soldiers(actor).filter(pk=number).first()
            return [] if found is None else [found]
        return rows_named(
            actor,
            self._fighters(actor),
            text.strip(),
            character=lambda row: row.character_sheet.character,
        )

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        row_id = id_kwarg(raw_id)
        if row_id is None:
            return None
        return (
            self._fighters(actor).filter(pk=row_id).first()
            or self._soldiers(actor).filter(pk=row_id).first()
        )


@dataclass(frozen=True)
class OrderAbility(Shape):
    """An ability of the bound ``companion``'s archetype, by name or number."""

    web_suffixes: ClassVar[tuple[str, ...]] = ("id",)

    @property
    def reads(self) -> tuple[str, ...]:
        return ("companion",)

    def _rows(self, bound: dict[str, Any]) -> Any:
        companion = bound.get("companion")
        if companion is None:
            return CompanionAbility.objects.none()
        return CompanionAbility.objects.filter(archetype=companion.archetype)

    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        return (
            isinstance(value, CompanionAbility) and self._rows(bound).filter(pk=value.pk).exists()
        )

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        rows = list(self._rows(bound))
        typed = text.strip().lstrip("#")
        if typed.isascii() and typed.isdigit():
            by_number = [row for row in rows if row.pk == int(typed)]
            if by_number:
                return by_number
        return best_named(text, rows, lambda each: [each.name])

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        row_id = id_kwarg(raw_id)
        return None if row_id is None else CompanionAbility.objects.filter(pk=row_id).first()
