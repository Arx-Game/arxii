"""Bind Companion action (#672) — attempt to bind a wild beast as a companion."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.constants import ActionCategory
from actions.definitions.communication import _record_and_broadcast
from actions.definitions.companion_inputs import (
    ARCHETYPE,
    OWNED_GIFT,
    OrderAbility,
    OrderAlly,
    OrderTarget,
    OwnCompanion,
    PromotableOpponent,
)
from actions.inputs.kinds import IdUnder, InputKind, Record, Text
from actions.prerequisites import (
    CompanionFitToFightPrerequisite,
    CompanionPresentPrerequisite,
    HasCompanionCapacityPrerequisite,
    Prerequisite,
)
from actions.types import ActionContext, ActionResult, TargetType
from core.message_text import as_written
from world.companions.constants import CompanionOrderKind

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


_MAX_NAME_LENGTH = 100
_NAME_TOO_LONG = "Companion names must be 100 characters or fewer."

# The companion a verb names: the web sends its number as ``companion_id``, and the body below
# reads the number from the same key whichever way it was named.
_COMPANION = Record(OwnCompanion(), wire=IdUnder("companion_id"))
_BOUND_ARCHETYPE = Record(ARCHETYPE, wire=IdUnder("archetype_id"))
_BOUND_GIFT = Record(OWNED_GIFT, wire=IdUnder("gift_id"))


def _resolve_owned_companion(actor, companion_id: int):
    """Fetch a companion, validating it belongs to the actor and is active.

    Returns ``(companion, None)`` on success, or ``(None, ActionResult)``
    with a failure result explaining why the companion can't be used.
    """
    from world.companions.models import Companion  # noqa: PLC0415

    try:
        companion = Companion.objects.select_related("archetype", "owner").get(
            pk=companion_id,
        )
    except Companion.DoesNotExist:
        return None, ActionResult(success=False, message="No such companion.")

    if not companion.is_active:
        return None, ActionResult(success=False, message=f"{companion.name} is no longer active.")
    if companion.owner != actor.sheet_data:
        return None, ActionResult(success=False, message="That is not your companion.")
    if companion.objectdb is None:
        return None, ActionResult(
            success=False, message=f"{companion.name} is not present in the world."
        )
    return companion, None


@dataclass
class BindCompanionAction(Action):
    key: str = "bind_companion"
    name: str = "Bind Companion"
    icon: str = "paw"
    category: str = "companions"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "archetype": _BOUND_ARCHETYPE,
        "gift": _BOUND_GIFT,
        "name": Text(),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCompanionCapacityPrerequisite()]

    def execute(self, actor, context=None, **kwargs) -> ActionResult:
        from world.checks.models import CheckType  # noqa: PLC0415
        from world.checks.services import difficulty_points, perform_check  # noqa: PLC0415
        from world.companions.content import BIND_ATTEMPT_CHECK_NAME  # noqa: PLC0415
        from world.companions.models import CompanionArchetype  # noqa: PLC0415
        from world.companions.services import bind_companion  # noqa: PLC0415
        from world.magic.models.gifts import Gift  # noqa: PLC0415

        gift_id = kwargs.get("gift_id")
        archetype_id = kwargs.get("archetype_id")
        name = kwargs.get("name")
        if not gift_id or not archetype_id or not name:
            return ActionResult(success=False, message="Pick a gift, an archetype, and a name.")
        if len(str(name)) > _MAX_NAME_LENGTH:
            return ActionResult(success=False, message=_NAME_TOO_LONG)

        gift = Gift.objects.get(pk=gift_id)
        archetype = CompanionArchetype.objects.get(pk=archetype_id)
        sheet = actor.sheet_data
        check_type = CheckType.objects.get(name=BIND_ATTEMPT_CHECK_NAME)

        result = perform_check(
            actor, check_type, target_difficulty=difficulty_points(archetype.bind_difficulty_level)
        )
        if result.outcome is None or result.outcome.success_level < 0:
            return ActionResult(
                success=False,
                message=f"The {archetype.name} resists your attempt to bind it.",
            )

        companion = bind_companion(owner=sheet, archetype=archetype, granting_gift=gift, name=name)
        return ActionResult(
            success=True,
            message=f"{name} the {archetype.name} is now bonded to you.",
            data={"companion_id": companion.pk},
        )


@dataclass
class CompanionFightAction(Action):
    """Commit a bonded companion into a duel-scale encounter (#1873)."""

    key: str = "companion_fight"
    name: str = "Companion Fight"
    icon: str = "sword"
    category: str = "companions"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"companion": _COMPANION}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [CompanionFitToFightPrerequisite()]

    def execute(self, actor, context=None, **kwargs) -> ActionResult:
        from world.combat.constants import ParticipantStatus  # noqa: PLC0415
        from world.combat.models import CombatParticipant  # noqa: PLC0415
        from world.companions.services import (  # noqa: PLC0415
            materialize_companion_as_combat_opponent,
        )

        companion_id = kwargs.get("companion_id")
        if not companion_id:
            return ActionResult(success=False, message="Pick a companion to commit.")

        companion, failure = _resolve_owned_companion(actor, companion_id)
        if failure is not None:
            return failure

        participant = (
            CombatParticipant.objects.filter(
                character_sheet=actor.sheet_data,
                status=ParticipantStatus.ACTIVE,
            )
            .select_related("encounter")
            .first()
        )
        if participant is None:
            return ActionResult(success=False, message="You are not in active combat.")

        opponent = materialize_companion_as_combat_opponent(companion, participant.encounter)
        return ActionResult(
            success=True,
            message=f"{companion.name} joins the fight!",
            data={"opponent_id": opponent.pk},
        )


@dataclass
class DeployCompanionAction(Action):
    """Deploy a bonded companion into a battle-scale BattleVehicle (#1873)."""

    key: str = "deploy_companion"
    name: str = "Deploy Companion"
    icon: str = "flag"
    category: str = "companions"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"companion": _COMPANION}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [CompanionFitToFightPrerequisite()]

    def execute(self, actor, context=None, **kwargs) -> ActionResult:
        from world.battles.constants import BattleParticipantStatus  # noqa: PLC0415
        from world.battles.models import BattleParticipant  # noqa: PLC0415
        from world.companions.services import (  # noqa: PLC0415
            materialize_companion_as_battle_vehicle,
        )

        companion_id = kwargs.get("companion_id")
        if not companion_id:
            return ActionResult(success=False, message="Pick a companion to deploy.")

        companion, failure = _resolve_owned_companion(actor, companion_id)
        if failure is not None:
            return failure

        battle_participant = (
            BattleParticipant.objects.filter(
                character_sheet=actor.sheet_data,
                status=BattleParticipantStatus.ACTIVE,
            )
            .select_related("battle", "side")
            .first()
        )
        if battle_participant is None:
            return ActionResult(success=False, message="You are not in a battle.")

        vehicle = materialize_companion_as_battle_vehicle(
            companion,
            battle_participant.battle,
            battle_participant.side,
        )
        return ActionResult(
            success=True,
            message=f"{companion.name} is deployed into the battle!",
            data={"vehicle_id": vehicle.pk},
        )


@dataclass
class ReleaseCompanionAction(Action):
    """Release a bonded companion — destroy its live object, keep the row (#1918)."""

    key: str = "release_companion"
    name: str = "Release Companion"
    icon: str = "door-open"
    category: str = "companions"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"companion": _COMPANION}

    def execute(self, actor, context=None, **kwargs) -> ActionResult:
        from world.companions.services import release_companion  # noqa: PLC0415

        companion_id = kwargs.get("companion_id")
        if not companion_id:
            return ActionResult(success=False, message="Pick a companion to release.")
        companion, failure = _resolve_owned_companion(actor, companion_id)
        if failure is not None:
            return failure
        name = companion.name
        release_companion(companion)
        return ActionResult(success=True, message=f"{name} is released from your bond.")


@dataclass
class MountCompanionAction(Action):
    """Mount a bonded, ridable companion (#1843)."""

    key: str = "mount_companion"
    name: str = "Mount"
    icon: str = "horse"
    category: str = "companions"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"companion": _COMPANION}

    def execute(self, actor, context=None, **kwargs) -> ActionResult:
        from world.companions.services import MountError, mount_companion  # noqa: PLC0415

        companion_id = kwargs.get("companion_id")
        if not companion_id:
            return ActionResult(success=False, message="Mount which companion?")
        companion, failure = _resolve_owned_companion(actor, companion_id)
        if failure is not None:
            return failure
        try:
            mount_companion(actor.sheet_data, companion)
        except MountError as err:
            return ActionResult(success=False, message=err.user_message)
        return ActionResult(success=True, message=f"You mount {companion.name}.")


@dataclass
class DismountCompanionAction(Action):
    """Dismount from whichever companion the actor is currently riding (#1843)."""

    key: str = "dismount_companion"
    name: str = "Dismount"
    icon: str = "horse"
    category: str = "companions"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def execute(self, actor, context=None, **kwargs) -> ActionResult:
        from world.companions.services import MountError, dismount_companion  # noqa: PLC0415

        try:
            companion = dismount_companion(actor.sheet_data)
        except MountError as err:
            return ActionResult(success=False, message=err.user_message)
        return ActionResult(success=True, message=f"You dismount {companion.name}.")


def _resolve_order_ability(ability_id: int | None) -> tuple[Any | None, ActionResult | None]:
    """Fetch the optional CompanionAbility named by *ability_id*.

    Returns ``(ability, None)`` on success (``ability`` is ``None`` when no id
    was given), or ``(None, ActionResult)`` with a failure result when the id
    doesn't resolve.
    """
    if not ability_id:
        return None, None
    from world.companions.models import CompanionAbility  # noqa: PLC0415

    try:
        return CompanionAbility.objects.get(pk=ability_id), None
    except CompanionAbility.DoesNotExist:
        return None, ActionResult(success=False, message="No such ability.")


def _order_reply(actor: Any, companion: Any, order: Any) -> str:
    """What the player is told about an order that was taken.

    A target or ally is named as the fight shows them: an opponent or unit by its name, a
    character by the face worn now, never the name behind a mask.
    """
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    if order.order_kind == CompanionOrderKind.HOLD:
        return f"You order {companion.name} to hold back."
    target = order.target_opponent or order.target_unit
    if order.order_kind == CompanionOrderKind.ATTACK_TARGET and target is not None:
        return f"You order {companion.name} to attack {target.name}."
    ally = order.defending_participant or order.target_ally
    # Name only an ally of the order's own battle.
    if order.target_ally is not None and order.target_ally.battle_id != order.battle_id:
        ally = None
    if order.order_kind == CompanionOrderKind.DEFEND_ALLY and ally is not None:
        if ally.character_sheet_id == actor.sheet_data.pk:
            return f"You order {companion.name} to defend you."
        name = active_persona_for_sheet(ally.character_sheet).name
        return f"You order {companion.name} to defend {name}."
    return f"You give {companion.name} an order."


def _order_companion_duel_scale(  # noqa: PLR0913 - split from a 22-complexity execute()
    actor: Any,
    companion: Any,
    order_kind: str,
    ability: Any | None,
    target_id: int | None,
    ally_id: int | None,
) -> ActionResult | None:
    """Order *companion* into the actor's active duel-scale combat, if any.

    Returns ``None`` when the actor has no active ``CombatParticipant`` (the
    caller should then try battle-scale), otherwise the order's result.
    """
    from world.combat.constants import ParticipantStatus  # noqa: PLC0415
    from world.combat.models import CombatOpponent, CombatParticipant  # noqa: PLC0415
    from world.companions.services import CompanionOrderError, order_companion  # noqa: PLC0415

    participant = (
        CombatParticipant.objects.filter(
            character_sheet=actor.sheet_data,
            status=ParticipantStatus.ACTIVE,
        )
        .select_related("encounter")
        .first()
    )
    if participant is None:
        return None

    target_opponent = CombatOpponent.objects.filter(pk=target_id).first() if target_id else None
    defending_participant = (
        CombatParticipant.objects.filter(pk=ally_id).first() if ally_id else None
    )

    try:
        order = order_companion(
            companion=companion,
            order_kind=order_kind,
            encounter=participant.encounter,
            round_number=participant.encounter.round_number,
            target_opponent=target_opponent,
            ability=ability,
            defending_participant=defending_participant,
        )
    except CompanionOrderError as exc:
        return ActionResult(success=False, message=exc.user_message)
    return ActionResult(
        success=True,
        message=_order_reply(actor, companion, order),
        data={"order_id": order.pk},
    )


def _order_companion_battle_scale(  # noqa: PLR0913 - split from a 22-complexity execute()
    actor: Any,
    companion: Any,
    order_kind: str,
    ability: Any | None,
    target_id: int | None,
    ally_id: int | None,
) -> ActionResult | None:
    """Order *companion* into the actor's active battle-scale participation, if any.

    Returns ``None`` when the actor has no active ``BattleParticipant``
    (the caller should then report "not in combat or a battle"), otherwise
    the order's result.
    """
    from world.battles.constants import BattleParticipantStatus  # noqa: PLC0415
    from world.battles.models import BattleParticipant, BattleUnit  # noqa: PLC0415
    from world.companions.services import CompanionOrderError, order_companion  # noqa: PLC0415

    battle_participant = (
        BattleParticipant.objects.filter(
            character_sheet=actor.sheet_data,
            status=BattleParticipantStatus.ACTIVE,
        )
        .select_related("battle")
        .first()
    )
    if battle_participant is None:
        return None

    target_unit = BattleUnit.objects.filter(pk=target_id).first() if target_id else None
    target_ally_bp = BattleParticipant.objects.filter(pk=ally_id).first() if ally_id else None

    battle_round = battle_participant.battle.current_round
    round_number = battle_round.round_number if battle_round else 1

    try:
        order = order_companion(
            companion=companion,
            order_kind=order_kind,
            battle=battle_participant.battle,
            round_number=round_number,
            target_unit=target_unit,
            ability=ability,
            target_ally=target_ally_bp,
        )
    except CompanionOrderError as exc:
        return ActionResult(success=False, message=exc.user_message)
    return ActionResult(
        success=True,
        message=_order_reply(actor, companion, order),
        data={"order_id": order.pk},
    )


@dataclass
class OrderCompanionAction(Action):
    """Direct a deployed companion in combat (#1921).

    A free directive — does not consume the player's round action or AP.
    The companion's NPC round-tick action is modified by the order.
    """

    key: str = "order_companion"
    name: str = "Order Companion"
    icon: str = "bullhorn"
    category: str = "companions"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def execute(self, actor, context=None, **kwargs) -> ActionResult:
        companion_id = kwargs.get("companion_id")
        order_kind = kwargs.get("order_kind")
        if not companion_id or not order_kind:
            return ActionResult(success=False, message="Choose a companion and give it an order.")

        companion, failure = _resolve_owned_companion(actor, companion_id)
        if failure is not None:
            return failure

        target_id = kwargs.get("target_id")
        ally_id = kwargs.get("ally_id")
        ability, ability_failure = _resolve_order_ability(kwargs.get("ability_id"))
        if ability_failure is not None:
            return ability_failure

        duel_result = _order_companion_duel_scale(
            actor, companion, order_kind, ability, target_id, ally_id
        )
        if duel_result is not None:
            return duel_result

        battle_result = _order_companion_battle_scale(
            actor, companion, order_kind, ability, target_id, ally_id
        )
        if battle_result is not None:
            return battle_result

        return ActionResult(
            success=False,
            message="You are not in active combat or a battle.",
        )


@dataclass
class OrderCompanionAttackAction(OrderCompanionAction):
    """Send a companion against a target, with one of its abilities if one is named (#1921)."""

    key: str = "order_companion_attack"
    name: str = "Order Companion to Attack"

    inputs: ClassVar[dict[str, InputKind]] = {
        "companion": _COMPANION,
        "target": Record(OrderTarget(), wire=IdUnder("target_id")),
        "ability": Record(OrderAbility(), optional=True, wire=IdUnder("ability_id")),
    }

    def execute(self, actor, context=None, **kwargs) -> ActionResult:
        kwargs["order_kind"] = CompanionOrderKind.ATTACK_TARGET
        return super().execute(actor, context, **kwargs)


@dataclass
class OrderCompanionHoldAction(OrderCompanionAction):
    """Tell a companion to hold (#1921)."""

    key: str = "order_companion_hold"
    name: str = "Order Companion to Hold"

    inputs: ClassVar[dict[str, InputKind]] = {"companion": _COMPANION}

    def execute(self, actor, context=None, **kwargs) -> ActionResult:
        kwargs["order_kind"] = CompanionOrderKind.HOLD
        return super().execute(actor, context, **kwargs)


@dataclass
class OrderCompanionDefendAction(OrderCompanionAction):
    """Tell a companion to defend an ally (#1921)."""

    key: str = "order_companion_defend"
    name: str = "Order Companion to Defend"

    inputs: ClassVar[dict[str, InputKind]] = {
        "companion": _COMPANION,
        "ally": Record(OrderAlly(), wire=IdUnder("ally_id")),
    }

    def execute(self, actor, context=None, **kwargs) -> ActionResult:
        kwargs["order_kind"] = CompanionOrderKind.DEFEND_ALLY
        return super().execute(actor, context, **kwargs)


@dataclass
class PromoteSummonAction(Action):
    """Promote an ephemeral summon or charmed enemy into a Companion (#2502).

    Resolves a CombatOpponent from combat_opponent_id and an archetype from
    archetype_id. Two validation paths (see promote_summon_to_companion):
    summon-path (summoned_by + ALLY) or charmed-enemy-path (Charmed condition
    + source_character check). Charm difficulty reduction applies on the
    charmed-enemy path.
    """

    key: str = "promote_summon"
    name: str = "Promote Summon"
    icon: str = "sparkles"
    category: str = "companions"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "npc": Record(
            PromotableOpponent(),
            kwarg_for_web="combat_opponent_id",
            wire=IdUnder("combat_opponent_id"),
        ),
        "archetype": _BOUND_ARCHETYPE,
        "gift": _BOUND_GIFT,
        "name": Text(),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCompanionCapacityPrerequisite()]

    def execute(self, actor, context=None, **kwargs) -> ActionResult:
        from world.combat.models import CombatOpponent  # noqa: PLC0415
        from world.companions.models import CompanionArchetype  # noqa: PLC0415
        from world.companions.services import (  # noqa: PLC0415
            PromoteSummonError,
            promote_summon_to_companion,
        )
        from world.magic.models.gifts import Gift  # noqa: PLC0415

        opponent_id = kwargs.get("combat_opponent_id")
        archetype_id = kwargs.get("archetype_id")
        gift_id = kwargs.get("gift_id")
        name = kwargs.get("name")
        if not opponent_id or not archetype_id or not gift_id or not name:
            return ActionResult(
                success=False,
                message="Pick a target, a gift, an archetype, and a name.",
            )
        if len(str(name)) > _MAX_NAME_LENGTH:
            return ActionResult(success=False, message=_NAME_TOO_LONG)

        opponent = CombatOpponent.objects.filter(pk=opponent_id).first()
        if opponent is None:
            return ActionResult(success=False, message="No such combat target.")
        archetype = CompanionArchetype.objects.get(pk=archetype_id)
        gift = Gift.objects.get(pk=gift_id)
        sheet = actor.sheet_data

        try:
            companion = promote_summon_to_companion(
                caster_sheet=sheet,
                combat_opponent=opponent,
                archetype=archetype,
                granting_gift=gift,
                name=name,
            )
        except PromoteSummonError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"{name} the {archetype.name} is now bonded to you.",
            data={"companion_id": companion.pk},
        )


def _resolve_present_companion(actor: ObjectDB, companion_id: int):
    """Resolve a companion for :class:`CompanionEmoteAction` (#3294).

    Layers a room-presence check on top of ``_resolve_owned_companion``'s
    owner/active/objectdb checks — the standard the tactical companion verbs
    (``DeployCompanionAction``/``OrderCompanionAction``, via
    ``_resolve_owned_companion``) already use, extended here because an emote
    is a room-level pose: a bonded companion that isn't physically standing in
    the actor's room can't be puppeted into one (no ghost-posing an absent pet).
    """
    companion, failure = _resolve_owned_companion(actor, companion_id)
    if failure is not None:
        return None, failure
    if companion.objectdb.db_location_id != actor.db_location_id:
        return None, ActionResult(success=False, message=f"{companion.name} is not here.")
    return companion, None


@dataclass
class CompanionEmoteAction(Action):
    """Pose *as* a bonded, present companion (#3294) — cosmetic attribution only.

    The room sees the companion as the actor (with an owner tell in the
    feed); authorship for consent/moderation/block/mute stays entirely on
    the owner's own persona — ``record_interaction`` resolves that persona
    exactly as a plain ``companion emote`` pose would. POSE-level delivery:
    the player writes the companion's own name into the text, same MUSH-pose
    convention as ``PoseAction``.
    """

    key: str = "companion_emote"
    name: str = "Companion Emote"
    icon: str = "paw"
    category: str = "companions"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.AREA

    inputs: ClassVar[dict[str, InputKind]] = {"companion": _COMPANION, "text": Text()}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [CompanionPresentPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from flows.scene_data_manager import SceneDataManager  # noqa: PLC0415
        from flows.service_functions.communication import message_location  # noqa: PLC0415
        from world.scenes.constants import InteractionMode  # noqa: PLC0415
        from world.scenes.interaction_services import (  # noqa: PLC0415
            idempotent_record_interaction,
            record_interaction,
        )
        from world.scenes.line_rendering import render_line  # noqa: PLC0415
        from world.scenes.thread_services import coerce_reply_target  # noqa: PLC0415

        text = kwargs.get("text", "")
        if not text:
            return ActionResult(success=False, message="Emote what?")

        companion_id = kwargs.get("companion_id")
        if not companion_id:
            return ActionResult(success=False, message="Pick a companion to emote as.")

        companion, failure = _resolve_present_companion(actor, companion_id)
        if failure is not None:
            return failure

        # A malformed reference raises, and ``run`` answers it with the shared refusal (#5778).
        reply_to = coerce_reply_target(kwargs.get("reply_to"))
        sdm = context.scene_data if context else SceneDataManager()
        caller_state = sdm.initialize_state_for_object(actor)

        def _broadcast() -> None:
            # The companion is the actor in the line (#3858); a pose the player
            # already opened with the companion's name is left alone.
            message_location(
                caller_state,
                as_written(render_line(companion.name, InteractionMode.POSE, text)),
                echo_of=InteractionMode.POSE,
            )

        client_request_id = kwargs.get("client_request_id")
        if client_request_id is not None:
            from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

            persona = active_persona_for_sheet(actor.character_sheet)
            result = idempotent_record_interaction(
                persona=persona,
                client_request_id=client_request_id,
                comparison_fields={
                    "content": text,
                    "attributed_companion": lambda stored: stored.attributed_companion_id
                    == companion.pk,
                },
                character=actor,
                content=text,
                mode=InteractionMode.POSE,
                attributed_companion=companion,
                reply_to=reply_to,
            )
            if result.conflict:
                return ActionResult(
                    success=False, message="This request was already used for different text."
                )
            # Broadcast AFTER recording, gated on `not result.replayed` -- same
            # fix as PoseAction/submit_pose (#3760): a retry must not
            # double-broadcast even though the DB side is correctly deduped.
            if not result.replayed:
                _broadcast()
        else:
            # Record + push: the interaction's `persona` stays the owner's worn
            # face (authorship, block/mute, consent); `attributed_companion` is
            # cosmetic.
            _record_and_broadcast(
                _broadcast,
                record_fn=record_interaction,
                character=actor,
                content=text,
                mode=InteractionMode.POSE,
                attributed_companion=companion,
                reply_to=reply_to,
            )

        return ActionResult(success=True)


@dataclass
class ListCompanionsAction(Action):
    """The companion hub: the active companions and the capacity left per gift (#1918)."""

    key: str = "list_companions"
    name: str = "Companions"
    icon: str = "paw"
    category: str = "companions"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def execute(self, actor, context=None, **kwargs) -> ActionResult:
        lines = [
            "|wCompanion actions|n: bind, release, fight, deploy, order, mount, dismount, emote"
        ]
        sheet = actor.character_sheet
        if sheet is None:
            return ActionResult(success=True, message="\n".join(lines))

        active = actor.companions.active()
        if not active:
            lines.append("You have no active companions.")
        else:
            lines.append("Your active companions:")
            lines.extend(
                f"  #{c.pk} — {c.name} ({c.archetype.name}, cost {c.archetype.capacity_cost})"
                for c in active
            )
        lines.extend(self._capacity_lines(sheet))
        return ActionResult(success=True, message="\n".join(lines))

    @staticmethod
    def _capacity_lines(sheet: Any) -> list[str]:
        """Lines showing remaining Companion Capacity per granting gift."""
        from world.companions.services import (  # noqa: PLC0415
            NoCompanionThreadError,
            companion_capacity,
            used_companion_capacity,
        )

        lines: list[str] = []
        for char_gift in sheet.character_gifts.all():
            gift = char_gift.gift
            try:
                used = used_companion_capacity(sheet, gift)
                total = companion_capacity(sheet, gift)
            except NoCompanionThreadError:
                continue  # gift has no GIFT thread, so no capacity to show
            lines.append(f"  {gift.name}: {used}/{total} capacity ({total - used} remaining)")
        return lines
