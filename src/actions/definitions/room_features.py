"""Generic room-feature project actions (#1234) — the player-facing trigger the
ROOM_FEATURE_PROGRESSION project framework never had (also closes the same gap
for the already-merged Command Center kind).

``StartRoomFeatureProjectAction`` is the install/upgrade entry point.
``RepairLabStationAction`` spends coppers to restore a Lab station's durability.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.definitions.doors import OPEN_WAY_MESSAGE, ExitHere
from actions.definitions.state_refusals import cannot_now
from actions.errors import (
    NOT_ABLE_MESSAGE,
    TARGET_INVALID_MESSAGE,
    TARGET_MISSING_MESSAGE,
    InputRefused,
    RefusalReason,
)
from actions.inputs.kinds import Choice, InputKind, Number, Record, Target
from actions.inputs.shapes import Here, NamedRow, Shape, best_named, perceives
from actions.kwarg_parsing import id_kwarg
from actions.types import ActionResult, TargetType
from evennia_extensions.models import ExitProfile, RoomProfile
from evennia_extensions.services.exits import is_open_way
from world.conditions.models import ConditionTemplate
from world.magic.models.affinity import Resonance
from world.room_features.constants import DefenseKind, RoomFeatureInstallMechanism
from world.room_features.exceptions import RoomAlreadyHasFeatureError
from world.scenes.name_search import worn_persona

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

_MSG_NO_ACTIVE_CHARACTER = "No active character."
_MSG_NOT_STANDING = "You don't have standing to build here."
_MSG_WRONG_MECHANISM = "A project cannot install this kind of feature."
_MSG_NOT_AN_UPGRADE = "That would not be an upgrade."

#: Placeholder tuning — content pass owns real per-kind values later.
_THRESHOLD_PER_LEVEL = 500
_TIME_LIMIT_DAYS = 14

_MSG_LEVEL_EXCEEDS_MAX = "Level {level} exceeds the maximum of {max_level}."
_MSG_NO_WARD = "There is no ward here to fund."
_MSG_INSUFFICIENT_RESONANCE = "You don't have enough resonance."


def _the_resonances(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> Any:
    del actor
    return Resonance.objects.all()


def _the_conditions(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> Any:
    del actor
    return ConditionTemplate.objects.all()


class DefenseWord(StrEnum):
    """The kind of defense a player names: bars on an exit, or a ward or an alarm on the room."""

    BARS = "bars"
    WARD = "ward"
    ALARM = "alarm"


_DEFENSE_KINDS = {
    DefenseWord.BARS: DefenseKind.EXIT_BARS,
    DefenseWord.WARD: DefenseKind.ROOM_WARD,
    DefenseWord.ALARM: DefenseKind.ROOM_ALARM,
}

#: What a client that sends the defense kind as the model's value (``EXIT_BARS``) names it by.
DEFENSE_WORDS = {kind: word for word, kind in _DEFENSE_KINDS.items()}

#: The room the actor stands in, which a station or a defense belongs to: left out, it is hers.
_ROOM_INPUT: dict[str, InputKind] = {"room": Target(Here(), default=Here())}


@dataclass(frozen=True)
class RoomOfHers(Shape):
    """The room she stands in, or any room she has standing to build in (#5350).

    The lab view repairs the station of the room it names, wherever she stands, so a room she
    holds standing over is found by its number as it was before the action read its room as an
    input. A room she has no standing over is no room of hers, and reads like a number nobody
    has. Typed, only her own room is named (``here`` or its name). The value is the room.
    """

    needs_room: ClassVar[bool] = False

    def _has_standing(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        room: ObjectDB,  # noqa: OBJECTDB_PARAM - a room, as the standing check takes it
    ) -> bool:
        from world.room_features.services import can_modify_room_features  # noqa: PLC0415

        persona = _resolve_active_persona(actor)
        return persona is not None and can_modify_room_features(persona, room)

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from evennia.objects.models import ObjectDB  # noqa: PLC0415

        if not isinstance(value, ObjectDB):
            return False
        here = actor.location
        return (here is not None and value.pk == here.pk) or self._has_standing(actor, value)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        here = actor.location
        if here is None:
            return []
        return best_named(text, [here], lambda each: ["here", each.key])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        here = actor.location
        return [] if here is None else [here]

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from actions.target_resolution import character_for_web_ref  # noqa: PLC0415

        return character_for_web_ref(actor, object_id=raw_id)


def _room_profile_of(room: ObjectDB) -> RoomProfile:
    """The room's profile, made when it has none."""
    profile, _ = RoomProfile.objects.get_or_create(objectdb=room)
    return profile


def _resolve_active_persona(actor: ObjectDB) -> Any:
    """Return the actor's active persona, or ``None`` if unavailable.

    Shared by every room-feature Action in this module — both the project
    starter and the Lab repair verb need "does this actor have an active
    persona with standing" as their first gate.
    """
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    try:
        sheet = actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None
    try:
        return active_persona_for_sheet(sheet)
    except ObjectDoesNotExist:
        return None


def _debit_resonance_and_credit_ward(cr: Any, ward: Any, amount: int) -> int | None:
    """Atomically debit ``cr.balance`` and credit ``ward.resonance_reserve``.

    Row-locked (``select_for_update``) + wrapped in ``transaction.atomic`` --
    mirrors ``world.currency.services.transfer``'s established pattern
    (#2177 whole-branch review, Important #3; a prior version did two
    separate, unguarded ``.save()`` calls). The locked re-fetch + re-check
    here is the guaranteed backstop against a concurrent debit racing this
    one, and it also ensures the debit and the credit either both land or
    neither does.

    Returns the ward's new ``resonance_reserve``, or ``None`` if the
    locked balance no longer covers ``amount``.
    """
    from django.db import transaction  # noqa: PLC0415

    from world.magic.models.aura import CharacterResonance  # noqa: PLC0415
    from world.room_features.models import RoomWardDetails  # noqa: PLC0415

    with transaction.atomic():
        cr = CharacterResonance.objects.select_for_update().get(pk=cr.pk)
        if cr.balance < amount:
            return None
        cr.balance -= amount
        cr.save(update_fields=["balance"])

        ward = RoomWardDetails.objects.select_for_update().get(pk=ward.pk)
        ward.resonance_reserve += amount
        update_fields = ["resonance_reserve"]
        if ward.lapsed_at is not None:
            ward.lapsed_at = None
            update_fields.append("lapsed_at")
        ward.save(update_fields=update_fields)
        return ward.resonance_reserve


@dataclass
class StartRoomFeatureProjectAction(Action):
    """Create a ROOM_FEATURE_PROGRESSION project to install or upgrade a feature.

    Generic — works for any PROJECT-mechanism RoomFeatureKind (LAB, COMMAND_CENTER,
    future physical kinds). Install requires no active feature instance of ANY kind
    in the room (schema-enforced one-feature-per-room exclusivity, #1234 Decision 7);
    upgrade requires an existing active instance of the SAME target kind, at a lower
    level. Funding/resolution reuse the existing generic Project machinery
    (``project/donate`` telnet, cron `scan_active_projects`) — this Action only
    creates the row.
    """

    key: str = "start_room_feature_project"
    name: str = "Start Room Feature Project"
    icon: str = "hammer"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    @staticmethod
    def _reject_install_or_upgrade(
        existing: Any, feature_kind: Any, target_level: int
    ) -> str | None:
        """Return a failure message if the install/upgrade is not allowed, else ``None``.

        Three-way branch (#1234 Decision 7): no existing instance -> fresh install
        (mechanism-gated); existing instance of the SAME kind -> upgrade (level-gated);
        existing instance of a DIFFERENT kind -> blocked outright (one feature per room).
        ``target_level`` is bounded by ``feature_kind.max_level`` on BOTH the install
        and upgrade paths — this is the only player-reachable write path for
        ``target_level``/``RoomFeatureInstance.level``, so the bound their docstrings
        claim is enforced "at write/project-creation time" has to live here.
        """
        if target_level > feature_kind.max_level:
            return (
                f"Level {target_level} is too high. The highest level for this kind of "
                f"feature is {feature_kind.max_level}."
            )
        if existing is None:
            if feature_kind.install_mechanism != RoomFeatureInstallMechanism.PROJECT:
                return _MSG_WRONG_MECHANISM
            return None
        if existing.feature_kind_id == feature_kind.pk:
            if target_level <= existing.level:
                return _MSG_NOT_AN_UPGRADE
            return None
        return RoomAlreadyHasFeatureError.user_message

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.projects.constants import (  # noqa: PLC0415
            ProjectKind,
        )
        from world.projects.services import open_project  # noqa: PLC0415
        from world.room_features.models import (  # noqa: PLC0415
            RoomFeatureInstance,
            RoomFeatureProgressionDetails,
        )
        from world.room_features.services import (  # noqa: PLC0415
            building_rules_refusal,
            can_modify_room_features,
            feature_slot_refusal,
        )

        room_profile = kwargs["room_profile"]
        feature_kind = kwargs["feature_kind"]
        target_level = kwargs["target_level"]

        persona = _resolve_active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_ACTIVE_CHARACTER)

        if not can_modify_room_features(persona, room_profile.objectdb):
            return ActionResult(success=False, message=_MSG_NOT_STANDING)

        existing = RoomFeatureInstance.objects.filter(room_profile=room_profile).active().first()
        rejection = self._reject_install_or_upgrade(existing, feature_kind, target_level)
        if rejection is None and existing is None:
            # An install, not an upgrade: is the room free, and may this kind stand here.
            taken = feature_slot_refusal(room_profile)
            rejection = (
                taken.user_message
                if taken is not None
                else building_rules_refusal(room_profile, feature_kind)
            )
        if rejection is not None:
            return ActionResult(success=False, message=rejection)

        project = open_project(
            kind=ProjectKind.ROOM_FEATURE_PROGRESSION,
            owner_persona=persona,
            lasts=timedelta(days=_TIME_LIMIT_DAYS),
            threshold_target=_THRESHOLD_PER_LEVEL * target_level,
            description=f"Install/upgrade {feature_kind.name} to level {target_level}",
        )
        RoomFeatureProgressionDetails.objects.create(
            project=project,
            target_room_profile=room_profile,
            target_feature_kind=feature_kind,
            target_level=target_level,
        )
        return ActionResult(
            success=True,
            message=f"A project to raise the {feature_kind.name} to level {target_level} begins.",
            data={"project_id": project.pk},
        )


@dataclass
class StartLabStationProjectAction(StartRoomFeatureProjectAction):
    """Raise the Lab station of the room the actor stands in: install it, or upgrade it to
    ``level`` (1 when left out)."""

    key: str = "start_lab_station_project"
    name: str = "Start Lab Station Project"

    inputs: ClassVar[dict[str, InputKind]] = {
        **_ROOM_INPUT,
        "level": Number(minimum=1, optional=True),
    }

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.room_features.seeds import ensure_lab_kind  # noqa: PLC0415

        return super().execute(
            actor,
            context,
            room_profile=_room_profile_of(kwargs["room"]),
            feature_kind=ensure_lab_kind(),
            target_level=kwargs.get("level", 1),
        )


@dataclass
class UpgradeLabStationProjectAction(StartLabStationProjectAction):
    """Raise the room's Lab station to a ``level`` the actor names."""

    key: str = "upgrade_lab_station_project"
    name: str = "Upgrade Lab Station"

    inputs: ClassVar[dict[str, InputKind]] = {**_ROOM_INPUT, "level": Number(minimum=1)}


_MSG_NO_STATION = "There is no Lab station here."


@dataclass
class RepairLabStationAction(Action):
    """Pay coppers to restore the room's Lab station durability (#1234).

    Thin wrapper over ``world.items.crafting.station.repair_station_durability``
    — resolves the active Lab ``RoomFeatureInstance`` for ``room_profile`` (an
    actions-layer lookup rather than reusing crafting-layer internals, since
    the station's crafting-facing resolver lives one layer down), gates on the
    same owner/tenant standing as installing/upgrading, and charges the actor's
    purse.
    """

    key: str = "repair_lab_station"
    name: str = "Repair Lab Station"
    icon: str = "wrench"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    # The station's room is the one the web names; typed, it is the room she stands in.
    inputs: ClassVar[dict[str, InputKind]] = {
        "room": Target(RoomOfHers(), default=Here()),
        "points": Number(minimum=1),
    }

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from django.core.exceptions import ValidationError  # noqa: PLC0415

        from world.currency.services import get_or_create_purse  # noqa: PLC0415
        from world.items.crafting.models import LabStationDetails  # noqa: PLC0415
        from world.items.crafting.station import repair_station_durability  # noqa: PLC0415
        from world.room_features.constants import RoomFeatureServiceStrategy  # noqa: PLC0415
        from world.room_features.models import RoomFeatureInstance  # noqa: PLC0415
        from world.room_features.services import can_modify_room_features  # noqa: PLC0415

        room_profile = _room_profile_of(kwargs["room"])
        restore_points = kwargs["points"]

        persona = _resolve_active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_ACTIVE_CHARACTER)

        if not can_modify_room_features(persona, room_profile.objectdb):
            return ActionResult(success=False, message=_MSG_NOT_STANDING)

        instance = (
            RoomFeatureInstance.objects.filter(
                room_profile=room_profile,
                feature_kind__service_strategy=RoomFeatureServiceStrategy.LAB,
            )
            .active()
            .first()
        )
        if instance is None:
            return ActionResult(success=False, message=_MSG_NO_STATION)
        station = LabStationDetails.objects.filter(feature_instance=instance).first()
        if station is None:
            return ActionResult(success=False, message=_MSG_NO_STATION)

        purse = get_or_create_purse(persona.character_sheet)
        try:
            repair_station_durability(
                station=station, restore_points=restore_points, payer_purse=purse
            )
        except ValidationError as exc:
            return ActionResult(success=False, message=exc.messages[0])

        station.refresh_from_db()
        return ActionResult(
            success=True,
            message=f"You repair the Lab station: {station.durability}/{station.max_durability}.",
            data={"durability": station.durability, "max_durability": station.max_durability},
        )


@dataclass
class StartDefenseInstallationAction(Action):
    """Create a ROOM_DEFENSE_INSTALLATION project to install/upgrade a defense (#2177).

    Bars target a specific exit (ExitProfile); ward/alarm target the actor's
    current room (RoomProfile). Independent of RoomFeatureKind/
    RoomFeatureInstance (Decision 1) -- a room may hold a RoomFeatureInstance
    AND a ward AND an alarm simultaneously; bars on one exit don't affect
    another exit from the same room.
    """

    key: str = "start_defense_installation"
    name: str = "Start Defense Installation"
    icon: str = "shield"
    category: str = "locations"
    target_type: TargetType = TargetType.SELF

    # ``level`` is 1 when left out. A ward takes a ``resonance`` and may name a harmful
    # ``condition`` and ``damage`` it reacts with; bars take the ``exit`` they are set on.
    inputs: ClassVar[dict[str, InputKind]] = {
        "kind": Choice(DefenseWord),
        "level": Number(minimum=1, optional=True),
        **_ROOM_INPUT,
        "exit": Target(ExitHere(), optional=True),
        "resonance": Record(NamedRow(Resonance, _the_resonances), optional=True),
        "condition": Record(NamedRow(ConditionTemplate, _the_conditions), optional=True),
        "damage": Number(minimum=1, optional=True),
    }

    @staticmethod
    def _max_level_for(defense_kind: str) -> int:
        from world.room_features.constants import (  # noqa: PLC0415
            EXIT_BARS_MAX_LEVEL,
            ROOM_ALARM_MAX_LEVEL,
            ROOM_WARD_MAX_LEVEL,
        )

        return {
            DefenseKind.EXIT_BARS: EXIT_BARS_MAX_LEVEL,
            DefenseKind.ROOM_WARD: ROOM_WARD_MAX_LEVEL,
            DefenseKind.ROOM_ALARM: ROOM_ALARM_MAX_LEVEL,
        }[defense_kind]

    @staticmethod
    def _resolve_bars_target(
        persona: Any, target_level: int, kwargs: dict
    ) -> tuple[Any, str | None]:
        """Resolve the exit bars target; returns ``(target_exit_profile, rejection)``."""
        from world.apartments.doors import exits_bars_go_on  # noqa: PLC0415
        from world.room_features.models import ExitBarsDetails  # noqa: PLC0415
        from world.room_features.services import can_modify_room_features  # noqa: PLC0415

        exit_obj = kwargs.get("exit")
        if exit_obj is None:
            return None, TARGET_MISSING_MESSAGE
        if not can_modify_room_features(persona, exit_obj.location):
            return None, _MSG_NOT_STANDING
        if is_open_way(exit_obj):
            return None, OPEN_WAY_MESSAGE

        target_exit_profile = ExitProfile.get_or_create_for_exit(exit_obj)
        halves = exits_bars_go_on(exit_obj, persona)
        raised = ExitBarsDetails.objects.filter(
            exit_profile_id__in=[each.pk for each in halves], level__gte=target_level
        ).active()
        if raised.count() == len(halves):
            return None, _MSG_NOT_AN_UPGRADE
        return target_exit_profile, None

    @staticmethod
    def _resolve_room_target(
        persona: Any, defense_kind: str, target_level: int, kwargs: dict
    ) -> tuple[Any, Any, str | None]:
        """Resolve the ward/alarm target room.

        Returns ``(target_room_profile, resonance, rejection)``.
        """
        from world.room_features.models import RoomAlarmDetails, RoomWardDetails  # noqa: PLC0415
        from world.room_features.services import can_modify_room_features  # noqa: PLC0415

        room = kwargs["room"]
        if not can_modify_room_features(persona, room):
            return None, None, _MSG_NOT_STANDING

        target_room_profile = _room_profile_of(room)

        resonance = None
        if defense_kind == DefenseKind.ROOM_WARD:
            resonance = kwargs.get("resonance")
            if resonance is None:
                return target_room_profile, None, TARGET_MISSING_MESSAGE
            existing = (
                RoomWardDetails.objects.filter(room_profile=target_room_profile).active().first()
            )
        else:
            existing = (
                RoomAlarmDetails.objects.filter(room_profile=target_room_profile).active().first()
            )
        if existing is not None and target_level <= existing.level:
            return target_room_profile, resonance, _MSG_NOT_AN_UPGRADE
        return target_room_profile, resonance, None

    @staticmethod
    def _resolve_reaction_condition(defense_kind: str, kwargs: dict) -> tuple[Any, str | None]:
        """The optional ward reaction condition: ``(reaction_condition, rejection)``.

        Only meaningful for ``ROOM_WARD`` installs, which may name a ``condition``; a condition
        not ticked as harmful is found and is not a valid target. Returns
        ``(None, None)`` for other kinds.
        """
        if defense_kind != DefenseKind.ROOM_WARD:
            return None, None

        condition = kwargs.get("condition")
        if condition is not None and not condition.is_negative:
            refused = InputRefused(
                TARGET_INVALID_MESSAGE,
                RefusalReason.LACKS_PROPERTY,
                {"target": condition.name, "property": "harmful"},
            )
            return None, refused.user_message

        return condition, None

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.projects.constants import (  # noqa: PLC0415
            ProjectKind,
        )
        from world.projects.services import open_project  # noqa: PLC0415
        from world.room_features.models import DefenseProgressionDetails  # noqa: PLC0415

        defense_kind = _DEFENSE_KINDS[kwargs["kind"]]
        target_level = kwargs.get("level", 1)

        persona = _resolve_active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_ACTIVE_CHARACTER)

        max_level = self._max_level_for(defense_kind)
        if target_level > max_level:
            return ActionResult(
                success=False,
                message=_MSG_LEVEL_EXCEEDS_MAX.format(level=target_level, max_level=max_level),
            )

        target_exit_profile = None
        target_room_profile = None
        resonance = None
        if defense_kind == DefenseKind.EXIT_BARS:
            target_exit_profile, rejection = self._resolve_bars_target(
                persona, target_level, kwargs
            )
        else:
            target_room_profile, resonance, rejection = self._resolve_room_target(
                persona, defense_kind, target_level, kwargs
            )
        if rejection is not None:
            return ActionResult(success=False, message=rejection)

        reaction_condition, rejection = self._resolve_reaction_condition(defense_kind, kwargs)
        if rejection is not None:
            return ActionResult(success=False, message=rejection)

        reaction_damage_amount = kwargs.get("damage") or 0

        project = open_project(
            kind=ProjectKind.ROOM_DEFENSE_INSTALLATION,
            owner_persona=persona,
            lasts=timedelta(days=_TIME_LIMIT_DAYS),
            threshold_target=_THRESHOLD_PER_LEVEL * target_level,
            description=f"Install/upgrade {defense_kind} to level {target_level}",
        )
        DefenseProgressionDetails.objects.create(
            project=project,
            defense_kind=defense_kind,
            target_exit_profile=target_exit_profile,
            target_room_profile=target_room_profile,
            target_level=target_level,
            resonance=resonance,
            reaction_condition=reaction_condition,
            reaction_damage_amount=reaction_damage_amount,
        )
        return ActionResult(
            success=True,
            message=f"A project to raise this defense to level {target_level} begins.",
            data={"project_id": project.pk},
        )


@dataclass
class UpgradeDefenseInstallationAction(StartDefenseInstallationAction):
    """Raise a defense to a ``level`` the actor names."""

    key: str = "upgrade_defense_installation"
    name: str = "Upgrade Defense"

    inputs: ClassVar[dict[str, InputKind]] = {
        **StartDefenseInstallationAction.inputs,
        "level": Number(minimum=1),
    }


@dataclass
class FundRoomWardAction(Action):
    """Spend personal resonance into a room ward's upkeep reserve (#2177).

    Decoupled from the Project-funded install (copper/effort) -- Project
    funding is copper-only (world.projects has no arbitrary-resource funding
    path), so the ward's ongoing resonance upkeep is a separate mechanic.
    """

    key: str = "fund_room_ward"
    name: str = "Fund Room Ward"
    icon: str = "sparkles"
    category: str = "locations"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {**_ROOM_INPUT, "amount": Number(minimum=1)}

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.magic.models.aura import CharacterResonance  # noqa: PLC0415
        from world.room_features.models import RoomWardDetails  # noqa: PLC0415
        from world.room_features.services import can_modify_room_features  # noqa: PLC0415

        amount = kwargs["amount"]

        persona = _resolve_active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_ACTIVE_CHARACTER)

        room = kwargs["room"]
        if not can_modify_room_features(persona, room):
            return ActionResult(success=False, message=_MSG_NOT_STANDING)

        room_profile = RoomProfile.objects.filter(objectdb=room).first()
        ward = (
            RoomWardDetails.objects.filter(room_profile=room_profile).active().first()
            if room_profile is not None
            else None
        )
        if ward is None:
            return ActionResult(success=False, message=_MSG_NO_WARD)

        cr = CharacterResonance.objects.filter(
            character_sheet=persona.character_sheet, resonance=ward.resonance
        ).first()
        reserve = _debit_resonance_and_credit_ward(cr, ward, amount) if cr is not None else None
        if reserve is None:
            return ActionResult(success=False, message=_MSG_INSUFFICIENT_RESONANCE)

        return ActionResult(
            success=True,
            message=f"You channel {amount} resonance into the ward.",
            data={"resonance_reserve": reserve},
        )


@dataclass
class ShowLabStationAction(Action):
    """What the room's Lab station is: its level and how worn it is (#1234)."""

    key: str = "show_lab_station"
    name: str = "Lab Station"
    icon: str = "list"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = _ROOM_INPUT

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.items.crafting.models import LabStationDetails  # noqa: PLC0415
        from world.room_features.constants import RoomFeatureServiceStrategy  # noqa: PLC0415
        from world.room_features.models import RoomFeatureInstance  # noqa: PLC0415

        lines = ["|wStation actions|n: install, upgrade, repair"]
        room_profile = RoomProfile.objects.filter(objectdb=kwargs["room"]).first()
        if room_profile is None:
            return ActionResult(success=True, message="\n".join(lines))

        instance = (
            RoomFeatureInstance.objects.filter(
                room_profile=room_profile,
                feature_kind__service_strategy=RoomFeatureServiceStrategy.LAB,
            )
            .active()
            .first()
        )
        if instance is None:
            lines.append(_MSG_NO_STATION)
            return ActionResult(success=True, message="\n".join(lines))

        station = LabStationDetails.objects.filter(feature_instance=instance).first()
        if station is not None:
            broken = " (BROKEN)" if station.is_broken else ""
            lines.append(
                f"A Lab station stands here: L{instance.level}, "
                f"{station.durability}/{station.max_durability}{broken}"
            )
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ShowDefensesAction(Action):
    """The ward and the alarm of the room the actor stands in (#2177)."""

    key: str = "show_defenses"
    name: str = "Defenses"
    icon: str = "list"
    category: str = "locations"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = _ROOM_INPUT

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.room_features.models import RoomAlarmDetails, RoomWardDetails  # noqa: PLC0415

        lines = ["|wDefense actions|n: install, upgrade, fund"]
        room_profile = RoomProfile.objects.filter(objectdb=kwargs["room"]).first()
        if room_profile is None:
            return ActionResult(success=True, message="\n".join(lines))

        ward = RoomWardDetails.objects.filter(room_profile=room_profile).active().first()
        if ward is not None:
            lapsed = " (LAPSED)" if ward.lapsed_at else ""
            lines.append(
                f"A ward stands here: L{ward.level}, reserve {ward.resonance_reserve}{lapsed}"
            )
        alarm = RoomAlarmDetails.objects.filter(room_profile=room_profile).active().first()
        if alarm is not None:
            lines.append(f"An alarm stands here: L{alarm.level}")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass(frozen=True)
class ThingInRoom(Shape):
    """A thing in the actor's room that she perceives, named by its name or an alias: a door,
    a wall, a vase.

    Damaged or not: a door she sees is found, and the action refuses one that has taken no
    damage ("That is not a valid target. The gate is not damaged."), the way every shape finds
    what has the name and leaves the property to the action's requirement. A person is no
    thing here: a character is found by the face worn, never by the key a mask hides.

    The value is the object. The web sends its number under ``thing_id``.
    """

    needs_room: ClassVar[bool] = True

    @staticmethod
    def _things(
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ) -> list[ObjectDB]:
        room = actor.location
        if room is None:
            return []
        return [
            each
            for each in room.contents
            if each.pk != actor.pk and worn_persona(each) is None and perceives(actor, each)
        ]

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from evennia.objects.models import ObjectDB as _ObjectDB  # noqa: PLC0415

        return isinstance(value, _ObjectDB) and any(
            each.pk == value.pk for each in self._things(actor)
        )

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        return best_named(text, self._things(actor), lambda each: [each.key, *each.aliases.all()])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._things(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        thing_id = id_kwarg(raw_id)
        return next((each for each in self._things(actor) if each.pk == thing_id), None)


@dataclass
class StartStructureRepairAction(Action):
    """Open a project to repair the damage a thing in the room has taken (#5350).

    Repair is a project: it is funded like any other and the damage is emptied when it
    completes. The owner or a tenant of the room it stands in opens it.
    """

    key: str = "start_structure_repair"
    name: str = "Repair"
    icon: str = "hammer"
    category: str = "locations"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"thing": Target(ThingInRoom())}

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.room_features.exceptions import (  # noqa: PLC0415
            NothingToRepair,
            RepairUnderWay,
        )
        from world.room_features.services import (  # noqa: PLC0415
            can_modify_room_features,
            start_structure_repair,
        )

        thing = kwargs["thing"]
        persona = _resolve_active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_ACTIVE_CHARACTER)
        if not can_modify_room_features(persona, thing.location):
            return ActionResult(success=False, message=NOT_ABLE_MESSAGE)

        name = f"The {thing.get_display_name(actor)}"
        try:
            project = start_structure_repair(persona=persona, thing=thing)
        except NothingToRepair:
            refused = InputRefused(
                TARGET_INVALID_MESSAGE,
                RefusalReason.LACKS_PROPERTY,
                {"target": name, "property": "damaged"},
            )
            return ActionResult(success=False, message=refused.user_message)
        except RepairUnderWay:
            return cannot_now(RefusalReason.REPAIR_UNDER_WAY, target=name)
        return ActionResult(
            success=True,
            message=f"A project to repair {thing.get_display_name(actor)} begins.",
            data={"project_id": project.pk},
        )
