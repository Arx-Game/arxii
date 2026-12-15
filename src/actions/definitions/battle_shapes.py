"""What a battle command names: fronts, units, allies, catalog rows, and the declared aim (#5350).

A typed name is found among the rows the actor has a claim on (the fronts of the battle she
fights in, the fronts of a battle she runs, the active catalog). The web sends the id of a
row it listed and the battle actions check who may act on it, as they did before inputs.
``BattleAimShape`` is the one slot ``battle declare <kind> <aim> with <technique>`` reads:
the kind's own words (``side``, ``place <front>``, ``<unit> to <front>``, a unit, an ally),
found as the kind allows. ``IdsFromBound`` writes each bound row's number under the id key the
action bodies and the web already read.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any, ClassVar

from actions.inputs.shapes import NamedRow, Shape

if TYPE_CHECKING:
    from collections.abc import Mapping

    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB

    from world.battles.models import (
        Battle,
        BattleParticipant,
        BattlePlace,
        BattleSide,
        BattleUnit,
        Fortification,
    )

PLACE_WORD = "place"
FORTIFICATION_WORD = "fortification"
SIDE_WORD = "side"
WITHDRAW_WORD = "withdraw"
TO_WORD = "to"


def participant_of(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> BattleParticipant | None:
    """The actor's newest active battle participant in a live battle, or None."""
    from world.battles.constants import BattleParticipantStatus  # noqa: PLC0415
    from world.battles.models import BattleParticipant  # noqa: PLC0415

    sheet = actor.character_sheet
    if sheet is None:
        return None
    return (
        BattleParticipant.objects.filter(
            character_sheet=sheet,
            status=BattleParticipantStatus.ACTIVE,
            battle__scene__is_active=True,
        )
        .select_related("battle", "side", "place")
        .order_by("-battle__created_at")
        .first()
    )


def gm_battles(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    *,
    staff_see_all: bool = True,
) -> QuerySet[Battle]:
    """The unresolved battles the actor's account runs (all of them, for staff), newest first."""
    from commands.utils.gm_resolution import resolve_account_or_none  # noqa: PLC0415
    from world.battles.constants import BattleOutcome  # noqa: PLC0415
    from world.battles.models import Battle  # noqa: PLC0415

    account = resolve_account_or_none(actor)
    if account is None:
        return Battle.objects.none()
    if account.is_staff and staff_see_all:
        return Battle.objects.filter(outcome=BattleOutcome.UNRESOLVED).order_by("-created_at")
    return Battle.objects.filter(
        scene__participations__account=account,
        scene__participations__is_gm=True,
        outcome=BattleOutcome.UNRESOLVED,
    ).order_by("-created_at")


def staging_battle(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> Battle | None:
    """The newest unresolved battle the actor runs: the one ``battle create`` just made."""
    return gm_battles(actor, staff_see_all=False).first()


def my_fronts(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> QuerySet[BattlePlace]:
    """The fronts of the battle the actor fights in."""
    from world.battles.models import BattlePlace  # noqa: PLC0415

    participant = participant_of(actor)
    if participant is None:
        return BattlePlace.objects.none()
    return BattlePlace.objects.filter(battle=participant.battle).order_by("name", "pk")


def gm_fronts(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> QuerySet[BattlePlace]:
    """The fronts of the battles the actor runs."""
    from world.battles.models import BattlePlace  # noqa: PLC0415

    return BattlePlace.objects.filter(battle__in=gm_battles(actor)).order_by("name", "pk")


def active_blueprints(
    _actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> QuerySet[Any]:
    from world.battles.models import BattleMapBlueprint  # noqa: PLC0415

    return BattleMapBlueprint.objects.filter(is_active=True)


def active_templates(
    _actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> QuerySet[Any]:
    from world.battles.models import BattleUnitTemplate  # noqa: PLC0415

    return BattleUnitTemplate.objects.filter(is_active=True)


def my_front() -> NamedRow:
    """A front of the battle the actor fights in, by name."""
    from world.battles.models import BattlePlace  # noqa: PLC0415

    return NamedRow(BattlePlace, my_fronts)


def run_front() -> NamedRow:
    """A front of a battle the actor runs, by name."""
    from world.battles.models import BattlePlace  # noqa: PLC0415

    return NamedRow(BattlePlace, gm_fronts)


def blueprint() -> NamedRow:
    """An active battle-map blueprint, by name."""
    from world.battles.models import BattleMapBlueprint  # noqa: PLC0415

    return NamedRow(BattleMapBlueprint, active_blueprints)


def template() -> NamedRow:
    """An active battle-unit template, by name."""
    from world.battles.models import BattleUnitTemplate  # noqa: PLC0415

    return NamedRow(BattleUnitTemplate, active_templates)


class IdsFromBound:
    """Mixin for an action whose body reads ids: after the inputs are bound, each bound row's
    number is written under the id key the body and the web read (``id_keys`` maps an input's
    name to that key)."""

    id_keys: ClassVar[Mapping[str, str]] = {}

    def _bind_inputs(self, context: Any, actor: ObjectDB | None) -> Any:
        refusal = super()._bind_inputs(context, actor)  # ty: ignore[unresolved-attribute]
        if refusal is None:
            for name, key in self.id_keys.items():
                row = context.kwargs.get(name)
                if row is not None and hasattr(row, "pk"):
                    context.kwargs[key] = row.pk
        return refusal


@dataclass(frozen=True)
class BattleAim:
    """What a declared battle action is aimed at, in the words of the service that takes it."""

    kind: str
    scope: str
    unit: BattleUnit | None = None
    ally: BattleParticipant | None = None
    place: BattlePlace | None = None
    side: BattleSide | None = None
    fortification: Fortification | None = None
    dx: Decimal | None = None
    dy: Decimal | None = None

    def kwargs(self) -> dict[str, Any]:
        """The keyword arguments ``declare_battle_action`` is called with."""
        return {
            "action_kind": self.kind,
            "scope": self.scope,
            "target_unit": self.unit,
            "target_ally": self.ally,
            "target_place": self.place,
            "target_side": self.side,
            "target_fortification": self.fortification,
            "reposition_dx": self.dx,
            "reposition_dy": self.dy,
        }


def _place_in(participant: BattleParticipant, name: str) -> BattlePlace | None:
    from world.battles.models import BattlePlace  # noqa: PLC0415

    return BattlePlace.objects.filter(battle=participant.battle, name__iexact=name.strip()).first()


def _after_place_word(rest: str) -> str | None:
    """The front name after ``place``, or None when ``rest`` does not begin with it."""
    head, _, tail = rest.partition(" ")
    return tail.strip() if head.lower() == PLACE_WORD and tail.strip() else None


def _enemy_unit(participant: BattleParticipant, name: str) -> BattleUnit | None:
    from world.battles.constants import BattleUnitStatus  # noqa: PLC0415
    from world.battles.models import BattleUnit  # noqa: PLC0415

    return BattleUnit.objects.filter(
        battle=participant.battle,
        military_unit__name__iexact=name,
        status=BattleUnitStatus.ACTIVE,
    ).first()


def _own_unit(participant: BattleParticipant, name: str) -> BattleUnit | None:
    """A unit on the participant's own side, a routed one too: rallying it is the point."""
    from world.battles.constants import BattleUnitStatus  # noqa: PLC0415
    from world.battles.models import BattleUnit  # noqa: PLC0415

    return BattleUnit.objects.filter(
        battle=participant.battle,
        side=participant.side,
        military_unit__name__iexact=name,
        status__in=(BattleUnitStatus.ACTIVE, BattleUnitStatus.ROUTED),
    ).first()


def ally_named(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    participant: BattleParticipant,
    name: str,
) -> BattleParticipant | None:
    from world.battles.constants import BattleParticipantStatus  # noqa: PLC0415
    from world.battles.models import BattleParticipant  # noqa: PLC0415
    from world.scenes.name_search import rows_named  # noqa: PLC0415

    found = rows_named(
        actor,
        BattleParticipant.objects.filter(
            battle=participant.battle, status=BattleParticipantStatus.ACTIVE
        ).select_related("character_sheet__character"),
        name,
        character=lambda row: row.character_sheet.character,
    )
    return found[0] if found else None


def _decimal(word: str) -> Decimal | None:
    try:
        return Decimal(word)
    except InvalidOperation:
        return None


def _aim_unit_scoped(
    participant: BattleParticipant, kind: str, rest: str, *, own_side: bool
) -> BattleAim | None:
    """strike, rout and rally: ``side``, ``place <front>`` or a unit."""
    from world.battles.constants import BattleActionScope  # noqa: PLC0415

    if rest.lower() == SIDE_WORD:
        if own_side:
            side = participant.side
        else:
            side = participant.battle.sides.exclude(pk=participant.side_id).first()
        return None if side is None else BattleAim(kind, BattleActionScope.SIDE, side=side)
    front = _after_place_word(rest)
    if front is not None:
        place = _place_in(participant, front)
        return None if place is None else BattleAim(kind, BattleActionScope.PLACE, place=place)
    unit = _own_unit(participant, rest) if own_side else _enemy_unit(participant, rest)
    return None if unit is None else BattleAim(kind, BattleActionScope.UNIT, unit=unit)


def _aim_fortification(participant: BattleParticipant, kind: str, rest: str) -> BattleAim | None:
    """breach and fortify: ``place <front> fortification <kind>``."""
    from world.battles.constants import BattleActionScope  # noqa: PLC0415
    from world.battles.models import Fortification  # noqa: PLC0415

    front = _after_place_word(rest)
    if front is None or f" {FORTIFICATION_WORD} " not in front.lower():
        return None
    split_at = front.lower().index(f" {FORTIFICATION_WORD} ")
    place = _place_in(participant, front[:split_at])
    if place is None:
        return None
    fortification = Fortification.objects.filter(
        place=place,
        kind__iexact=front[split_at + len(FORTIFICATION_WORD) + 2 :].strip(),
        breached=False,
    ).first()
    if fortification is None:
        return None
    return BattleAim(kind, BattleActionScope.UNIT, fortification=fortification)


def _aim_move(participant: BattleParticipant, kind: str, rest: str) -> BattleAim | None:
    """move: ``withdraw``, a front, or ``<unit> to <front>``, a commander's order."""
    from world.battles.constants import BattleActionScope  # noqa: PLC0415

    if rest.lower() == WITHDRAW_WORD:
        return BattleAim(kind, BattleActionScope.UNIT)
    joined = f" {TO_WORD} "
    if joined in rest.lower():
        split_at = rest.lower().index(joined)
        unit = _own_unit(participant, rest[:split_at].strip())
        place = _place_in(participant, rest[split_at + len(joined) :])
        if unit is None or place is None:
            return None
        return BattleAim(kind, BattleActionScope.PLACE, unit=unit, place=place)
    place = _place_in(participant, rest)
    return None if place is None else BattleAim(kind, BattleActionScope.UNIT, place=place)


def _aim_reposition(participant: BattleParticipant, kind: str, rest: str) -> BattleAim | None:
    """reposition: ``<front> <dx> <dy>``."""
    from world.battles.constants import BattleActionScope  # noqa: PLC0415

    words = rest.split()
    if len(words) < 3:  # noqa: PLR2004 - a front and two numbers
        return None
    dx, dy = _decimal(words[-2]), _decimal(words[-1])
    place = _place_in(participant, " ".join(words[:-2]))
    if dx is None or dy is None or place is None:
        return None
    return BattleAim(kind, BattleActionScope.PLACE, place=place, dx=dx, dy=dy)


def parse_aim(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    text: str,
) -> BattleAim | None:
    """The aim ``<kind> <words>`` names for a participant, or None when any part is not found."""
    from world.battles.constants import BattleActionKind, BattleActionScope  # noqa: PLC0415

    participant = participant_of(actor)
    kind, _, rest = text.strip().partition(" ")
    kind, rest = kind.lower(), rest.strip()
    if participant is None or kind not in BattleActionKind.values:
        return None
    if kind in (BattleActionKind.STRIKE, BattleActionKind.ROUT, BattleActionKind.RALLY):
        return _aim_unit_scoped(participant, kind, rest, own_side=kind == BattleActionKind.RALLY)
    if kind in (BattleActionKind.SUPPORT, BattleActionKind.RESCUE):
        ally = ally_named(actor, participant, rest)
        return None if ally is None else BattleAim(kind, BattleActionScope.UNIT, ally=ally)
    if kind in (BattleActionKind.REPEL, BattleActionKind.HOLD):
        front = _after_place_word(rest)
        place = None if front is None else _place_in(participant, front)
        return None if place is None else BattleAim(kind, BattleActionScope.PLACE, place=place)
    if kind in (BattleActionKind.BREACH, BattleActionKind.FORTIFY):
        return _aim_fortification(participant, kind, rest)
    if kind == BattleActionKind.SET_ENVIRONMENT:
        if not rest:
            return BattleAim(kind, BattleActionScope.BATTLE)
        front = _after_place_word(rest)
        place = None if front is None else _place_in(participant, front)
        return None if place is None else BattleAim(kind, BattleActionScope.PLACE, place=place)
    if kind == BattleActionKind.MOVE:
        return _aim_move(participant, kind, rest)
    return _aim_reposition(participant, kind, rest)


@dataclass(frozen=True)
class BattleAimShape(Shape):
    """The kind of a battle declaration and what it is aimed at, as one typed phrase.

    ``strike side``, ``rally place North Gate``, ``breach place Gate fortification wall``,
    ``move Pike Guard to Ridge`` and ``set_environment`` are each one phrase: its first word
    is the kind, the rest is read as that kind reads it. The value is a ``BattleAim``. The web
    names the kind and each target itself, so it never sends this input.
    """

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, BattleAim)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        aim = parse_aim(actor, text)
        return [] if aim is None else [aim]

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        return None
