"""What a battle command names: fronts, units, allies, catalog rows, and the declared aim (#5350).

A typed name is found among the rows the actor has a claim on (the fronts of the battle she
fights in, the fronts of a battle she runs, the active catalog). The web sends the id of a
row it listed and the battle actions check who may act on it, as they did before inputs.
``BattleAimShape`` is the one slot ``battle declare <kind> <aim> with <technique>`` reads:
the kind's own words (``side``, ``place <front>``, ``<unit> to <front>``, a unit, an ally),
found as the kind allows. An input's ``wire`` writes each bound row's number under the id key
the action bodies and the web already read.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

from actions.errors import TARGET_UNAVAILABLE_MESSAGE, InputRefused, RefusalReason, not_found
from actions.inputs.shapes import NamedRow, Shape

if TYPE_CHECKING:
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


def threat_pool() -> NamedRow:
    """What an enemy fights with, by name."""
    from world.combat.models import ThreatPool  # noqa: PLC0415

    return NamedRow(ThreatPool, lambda _actor: ThreatPool.objects.all())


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


def _place_in(participant: BattleParticipant, name: str) -> BattlePlace:
    """The front of the participant's battle called ``name``, else it is not found."""
    from world.battles.models import BattlePlace  # noqa: PLC0415

    found = BattlePlace.objects.filter(battle=participant.battle, name__iexact=name.strip()).first()
    if found is None:
        raise not_found(name.strip())
    return found


def _after_place_word(rest: str) -> str | None:
    """The front name after ``place``, or None when ``rest`` does not begin with it."""
    head, _, tail = rest.partition(" ")
    return tail.strip() if head.lower() == PLACE_WORD and tail.strip() else None


def _enemy_unit(participant: BattleParticipant, name: str) -> BattleUnit:
    from world.battles.constants import BattleUnitStatus  # noqa: PLC0415
    from world.battles.models import BattleUnit  # noqa: PLC0415

    found = BattleUnit.objects.filter(
        battle=participant.battle,
        military_unit__name__iexact=name,
        status=BattleUnitStatus.ACTIVE,
    ).first()
    if found is None:
        raise not_found(name)
    return found


def _own_unit(participant: BattleParticipant, name: str) -> BattleUnit:
    """A unit on the participant's own side, a routed one too: rallying it is the point."""
    from world.battles.constants import BattleUnitStatus  # noqa: PLC0415
    from world.battles.models import BattleUnit  # noqa: PLC0415

    found = BattleUnit.objects.filter(
        battle=participant.battle,
        side=participant.side,
        military_unit__name__iexact=name,
        status__in=(BattleUnitStatus.ACTIVE, BattleUnitStatus.ROUTED),
    ).first()
    if found is None:
        raise not_found(name)
    return found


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
) -> BattleAim:
    """strike, rout and rally: ``side``, ``place <front>`` or a unit."""
    from world.battles.constants import BattleActionScope  # noqa: PLC0415

    if rest.lower() == SIDE_WORD:
        if own_side:
            side = participant.side
        else:
            side = participant.battle.sides.exclude(pk=participant.side_id).first()
        if side is None:
            raise not_found(rest)
        return BattleAim(kind, BattleActionScope.SIDE, side=side)
    front = _after_place_word(rest)
    if front is not None:
        return BattleAim(kind, BattleActionScope.PLACE, place=_place_in(participant, front))
    unit = _own_unit(participant, rest) if own_side else _enemy_unit(participant, rest)
    return BattleAim(kind, BattleActionScope.UNIT, unit=unit)


def _aim_fortification(participant: BattleParticipant, kind: str, rest: str) -> BattleAim:
    """breach and fortify: ``place <front> fortification <kind>``."""
    from world.battles.constants import BattleActionScope  # noqa: PLC0415
    from world.battles.models import Fortification  # noqa: PLC0415

    front = _after_place_word(rest)
    if front is None or f" {FORTIFICATION_WORD} " not in front.lower():
        raise not_found(rest)
    split_at = front.lower().index(f" {FORTIFICATION_WORD} ")
    place = _place_in(participant, front[:split_at])
    wanted = front[split_at + len(FORTIFICATION_WORD) + 2 :].strip()
    fortification = Fortification.objects.filter(
        place=place, kind__iexact=wanted, breached=False
    ).first()
    if fortification is None:
        raise not_found(wanted)
    return BattleAim(kind, BattleActionScope.UNIT, fortification=fortification)


def _aim_move(participant: BattleParticipant, kind: str, rest: str) -> BattleAim:
    """move: ``withdraw``, a front, or ``<unit> to <front>``, a commander's order."""
    from world.battles.constants import BattleActionScope  # noqa: PLC0415

    if rest.lower() == WITHDRAW_WORD:
        return BattleAim(kind, BattleActionScope.UNIT)
    joined = f" {TO_WORD} "
    if joined in rest.lower():
        split_at = rest.lower().index(joined)
        unit = _own_unit(participant, rest[:split_at].strip())
        place = _place_in(participant, rest[split_at + len(joined) :])
        return BattleAim(kind, BattleActionScope.PLACE, unit=unit, place=place)
    return BattleAim(kind, BattleActionScope.UNIT, place=_place_in(participant, rest))


def _aim_reposition(participant: BattleParticipant, kind: str, rest: str) -> BattleAim:
    """reposition: ``<front> <dx> <dy>``."""
    from world.battles.constants import BattleActionScope  # noqa: PLC0415

    words = rest.split()
    if len(words) < 3:  # noqa: PLR2004 - a front and two numbers
        raise not_found(rest)
    place = _place_in(participant, " ".join(words[:-2]))
    dx, dy = _decimal(words[-2]), _decimal(words[-1])
    if dx is None:
        raise not_found(words[-2])
    if dy is None:
        raise not_found(words[-1])
    return BattleAim(kind, BattleActionScope.PLACE, place=place, dx=dx, dy=dy)


def _aim_ally(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    participant: BattleParticipant,
    kind: str,
    rest: str,
) -> BattleAim:
    """support and rescue: an ally of the fight, by the name the actor knows."""
    from world.battles.constants import BattleActionScope  # noqa: PLC0415

    ally = ally_named(actor, participant, rest)
    if ally is None:
        raise not_found(rest)
    return BattleAim(kind, BattleActionScope.UNIT, ally=ally)


def _front_of(participant: BattleParticipant, kind: str, rest: str) -> BattleAim:
    """repel, hold and set_environment: ``place <front>``."""
    from world.battles.constants import BattleActionScope  # noqa: PLC0415

    front = _after_place_word(rest)
    if front is None:
        raise not_found(rest)
    return BattleAim(kind, BattleActionScope.PLACE, place=_place_in(participant, front))


def parse_aim(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    text: str,
) -> BattleAim:
    """The aim ``<kind> <words>`` names for a participant.

    Raises:
        InputRefused: "That cannot be done now." when the actor is in no battle (a state, not
            a name), else not found, quoting the part that was not found: the kind, the unit,
            the front or the fortification, never the whole phrase.
    """
    from world.battles.constants import BattleActionKind, BattleActionScope  # noqa: PLC0415

    participant = participant_of(actor)
    if participant is None:
        raise InputRefused(TARGET_UNAVAILABLE_MESSAGE, RefusalReason.NOT_IN_BATTLE)
    kind, _, rest = text.strip().partition(" ")
    kind, rest = kind.lower(), rest.strip()
    if kind not in BattleActionKind.values:
        raise not_found(kind)
    if kind in (BattleActionKind.STRIKE, BattleActionKind.ROUT, BattleActionKind.RALLY):
        return _aim_unit_scoped(participant, kind, rest, own_side=kind == BattleActionKind.RALLY)
    if kind in (BattleActionKind.SUPPORT, BattleActionKind.RESCUE):
        return _aim_ally(actor, participant, kind, rest)
    if kind in (BattleActionKind.REPEL, BattleActionKind.HOLD):
        return _front_of(participant, kind, rest)
    if kind in (BattleActionKind.BREACH, BattleActionKind.FORTIFY):
        return _aim_fortification(participant, kind, rest)
    if kind == BattleActionKind.SET_ENVIRONMENT:
        if not rest:
            return BattleAim(kind, BattleActionScope.BATTLE)
        return _front_of(participant, kind, rest)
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
        return [parse_aim(actor, text)]

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        return None
